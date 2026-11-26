"""Azure-specific pieces: sign-in service, HTTP adapter, queue-driven pipeline, SAS upload URLs."""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "azure"))

import azure_http  # noqa: E402
import fakes_azure  # noqa: E402
import pipeline_runner  # noqa: E402
from conftest import load_function  # noqa: E402
from pdfs import answer_pdf  # noqa: E402

from cloudstream import cloud, db  # noqa: E402

authsvc = load_function("authsvc")
pipeline = load_function("pipeline")
ROUTER_NAMES = ["authsvc", "users", "assignments", "submissions", "grading", "insights", "telegram", "public"]


@pytest.fixture
def az(monkeypatch):
    monkeypatch.setenv("COSMOS_CONNECTION_STRING", "AccountEndpoint=https://x/;AccountKey=eA==;")
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setenv("TEACHER_EMAILS", "ishani@thapar.test")
    monkeypatch.setattr(pipeline_runner.time, "sleep", lambda _s: None)
    fakes = fakes_azure.install(monkeypatch)
    handlers = {n: load_function(n).handler for n in ROUTER_NAMES}
    handlers["authsvc"] = authsvc.handler  # same module instance the tests patch
    fakes.router = azure_http.Router(handlers)
    return fakes


def http(az, method, path, body=None, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    resp = az_dispatch(az, method, path, headers, json.dumps(body).encode() if body is not None else b"")
    return resp["statusCode"], json.loads(resp["body"]) if resp["body"] and resp["headers"]["Content-Type"].startswith("application/json") else resp["body"]


def az_dispatch(az, method, path, headers, body):
    return azure_http.dispatch(az.router, method, path, headers, {}, body, "app.example.test", authsvc.verify_token)


def signup(az, email, name="Some One", password="correct horse"):
    status, out = http(az, "POST", "/auth/signup", {"email": email, "name": name, "password": password})
    assert status == 200, out
    return out["data"]["token"], out["data"]["user"]


def test_signup_login_and_roles(az):
    _, student = signup(az, "Avnish@thapar.test", "Avnish Raj")
    _, teacher = signup(az, "ishani@thapar.test", "Ishani Rana")
    assert student["role"] == "student" and teacher["role"] == "teacher"
    assert student["email"] == "avnish@thapar.test"  # emails are case-insensitive

    status, out = http(az, "POST", "/auth/login", {"email": "AVNISH@thapar.test", "password": "correct horse"})
    assert status == 200 and out["data"]["user"]["userId"] == student["userId"]
    assert http(az, "POST", "/auth/login", {"email": "avnish@thapar.test", "password": "wrong"})[0] == 401
    assert http(az, "POST", "/auth/login", {"email": "nobody@thapar.test", "password": "x" * 9})[0] == 401
    assert http(az, "POST", "/auth/signup", {"email": "avnish@thapar.test", "name": "Dup", "password": "longenough"})[0] == 409
    assert http(az, "POST", "/auth/signup", {"email": "bad", "name": "Dup", "password": "longenough"})[0] == 400


def test_protected_routes_need_a_valid_token(az):
    assert http(az, "GET", "/me")[0] == 401
    assert http(az, "GET", "/me", token="not.a.jwt")[0] == 401
    token, user = signup(az, "a@thapar.test")
    status, out = http(az, "GET", "/me", token=token)
    assert status == 200 and out["data"]["userId"] == user["userId"] and out["data"]["role"] == "student"
    assert out["data"]["calendarUrl"].startswith("https://app.example.test/calendar/")
    assert http(az, "GET", "/nope", token=token)[0] == 404
    assert http(az, "GET", "/verify/CS-DOESNOTEXIST")[0] in (400, 404)  # public: reaches the handler, no sign-in needed


def test_expired_token_is_refused(az, monkeypatch):
    monkeypatch.setattr(authsvc, "TOKEN_TTL_SECONDS", -10)  # issue a token that is already expired
    token, _ = signup(az, "a@thapar.test")
    assert http(az, "GET", "/me", token=token)[0] == 401


def test_static_routes_win_over_parameterised_ones(az):
    teacher, _ = signup(az, "ishani@thapar.test", "Ishani Rana")
    student, _ = signup(az, "s@thapar.test", "Stu Dent")
    status, out = http(az, "POST", "/classes", {"name": "UCS531 3Q15"}, teacher)
    assert status == 200, out
    status, out2 = http(az, "POST", "/classes/join", {"joinCode": out["data"]["joinCode"]}, student)
    assert status == 200, out2


def make_assignment(az, teacher, student):
    _, out = http(az, "POST", "/classes", {"name": "UCS531 3Q15"}, teacher)
    class_id = out["data"]["classId"]
    http(az, "POST", "/classes/join", {"joinCode": out["data"]["joinCode"]}, student)
    due = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    status, out = http(az, "POST", f"/classes/{class_id}/assignments", {
        "title": "Lab 7", "instructions": "x", "dueAt": due, "graceMinutes": 5, "allowLate": True, "maxMarks": 10,
        "rubric": [{"criterion": "Correctness", "marks": 10, "description": "right"}],
    }, teacher)
    assert status == 200, out
    return class_id, out["data"]["assignmentId"]


def upload_through_event_grid(az, student_token, assignment_id, data):
    """Browser PUT -> storage event -> blob-events queue -> start -> pipeline queue, as in production."""
    status, out = http(az, "POST", f"/assignments/{assignment_id}/upload-url", {}, student_token)
    assert status == 200, out
    up = out["data"]
    assert up["method"] == "PUT" and "sig=" in up["url"] and up["headers"]["x-ms-blob-type"] == "BlockBlob"
    assert "sp=cw" in up["url"] or "sp=wc" in up["url"]  # write-only: the SAS cannot read or delete
    cloud.put_blob("incoming", up["key"], data, "application/pdf")  # what the browser's PUT does

    event = {"eventType": "Microsoft.Storage.BlobCreated", "eventTime": "2026-11-29T10:01:02.1234567Z",
             "subject": f"/blobServices/default/containers/incoming/blobs/{up['key']}", "data": {"contentLength": len(data)}}
    for ev in pipeline_runner.parse_blob_events(json.dumps(event)):
        pipeline._start_one(ev["container"], ev["key"], ev["eventTime"], ev["size"])
    return up["key"]


def test_event_grid_to_pipeline_end_to_end(az):
    teacher, _ = signup(az, "ishani@thapar.test", "Ishani Rana")
    student, user = signup(az, "s@thapar.test", "Stu Dent")
    class_id, aid = make_assignment(az, teacher, student)

    pdf = answer_pdf("Stu Dent")
    key = upload_through_event_grid(az, student, aid, pdf)
    assert len(az.queue.messages) == 1  # exactly one run queued

    job = json.loads(az.queue.messages[0])
    assert job["input"]["key"] == key and job["name"].endswith("-v001")
    result = pipeline_runner.run(pipeline, job["input"])
    assert result["status"] == "ANALYSED"

    # The student sees a verified receipt; the archive holds the same bytes.
    status, out = http(az, "GET", f"/assignments/{aid}/my-submissions", token=student)
    v1 = out["data"]["versions"][0]
    assert v1["pipelineStatus"] == "ANALYSED" and v1["ledgerSeq"] == 1 and v1["receiptId"]
    assert cloud.get_blob("archive", key) == pdf
    status, out = http(az, "GET", f"/verify/{v1['receiptId']}")
    assert status == 200 and out["data"]["entryValid"] is True and out["data"]["chain"]["intact"] is True

    # Download link is a read-only SAS with the right headers.
    status, out = http(az, "GET", f"/submissions/{aid}/{user['userId']}/1/file", token=student)
    assert status == 200 and "sp=r" in out["data"]["url"] and "rscd=" in out["data"]["url"]


def test_duplicate_storage_event_starts_only_one_run(az):
    teacher, _ = signup(az, "ishani@thapar.test", "Ishani Rana")
    student, _ = signup(az, "s@thapar.test", "Stu Dent")
    _, aid = make_assignment(az, teacher, student)
    key = upload_through_event_grid(az, student, aid, answer_pdf())
    ev = {"eventType": "Microsoft.Storage.BlobCreated", "eventTime": "2026-11-29T10:05:00Z",
          "subject": f"/blobServices/default/containers/incoming/blobs/{key}", "data": {"contentLength": 5000}}
    for e in pipeline_runner.parse_blob_events(json.dumps(ev)):
        pipeline._start_one(e["container"], e["key"], e["eventTime"], e["size"])
    assert len(az.queue.messages) == 1


def test_non_pdf_is_rejected_by_the_pipeline(az):
    teacher, _ = signup(az, "ishani@thapar.test", "Ishani Rana")
    student, _ = signup(az, "s@thapar.test", "Stu Dent")
    _, aid = make_assignment(az, teacher, student)
    upload_through_event_grid(az, student, aid, b"MZ" + b"\0" * 4000)  # an executable, not a PDF
    result = pipeline_runner.run(pipeline, json.loads(az.queue.messages[0])["input"])
    assert result["status"] == "REJECTED"
    status, out = http(az, "GET", f"/assignments/{aid}/my-submissions", token=student)
    assert out["data"]["versions"][0]["pipelineStatus"] == "REJECTED"


def test_optional_steps_failing_never_block_a_submission(az, monkeypatch):
    teacher, _ = signup(az, "ishani@thapar.test", "Ishani Rana")
    student, _ = signup(az, "s@thapar.test", "Stu Dent")
    _, aid = make_assignment(az, teacher, student)
    upload_through_event_grid(az, student, aid, answer_pdf())

    def boom(_evt, _ctx):
        raise RuntimeError("model down")

    monkeypatch.setattr(pipeline, "ai_review", boom)
    monkeypatch.setattr(pipeline, "similarity", boom)
    assert pipeline_runner.run(pipeline, json.loads(az.queue.messages[0])["input"])["status"] == "ANALYSED"


def test_blob_event_parser_ignores_other_events():
    other = [{"eventType": "Microsoft.Storage.BlobDeleted", "subject": "/blobServices/default/containers/incoming/blobs/a.pdf"},
             {"eventType": "Microsoft.Storage.BlobCreated", "subject": "/something/else"}]
    assert pipeline_runner.parse_blob_events(json.dumps(other)) == []
    cloud_event = {"type": "Microsoft.Storage.BlobCreated", "time": "2026-01-01T00:00:00Z",
                   "subject": "/blobServices/default/containers/incoming/blobs/submissions/c/a%20b.pdf", "data": {}}
    (ev,) = pipeline_runner.parse_blob_events(json.dumps(cloud_event))
    assert ev["key"] == "submissions/c/a b.pdf" and ev["container"] == "incoming"


def test_cosmos_ledger_append_is_conflict_safe(az):
    from cloudstream import ledger

    a = ledger.append("c1", {"receiptId": "R1", "studentId": "s", "assignmentId": "a", "fileSha256": "h1", "receivedAt": "t1"})
    # A second writer that read the old head and tries the same seq gets a Conflict, then retries onto seq 2.
    with pytest.raises(db.Conflict):
        db.ledger().put({**a, "receiptId": "RX"}, if_absent=True)
    b = ledger.append("c1", {"receiptId": "R2", "studentId": "s", "assignmentId": "a", "fileSha256": "h2", "receivedAt": "t2"})
    assert (a["seq"], b["seq"]) == (1, 2) and b["prevHash"] == a["entryHash"]
    assert ledger.verify_chain(ledger.load_chain("c1"))["intact"] is True


def test_counter_update_is_atomic_under_interleaving(az, monkeypatch):
    """Two uploaders read the same counter; the etag check makes one retry instead of both getting version 1."""
    key = {"assignmentId": "a1", "sk": "counter#s1"}
    table = db.submissions()
    real_read = table._read
    state = {"first": True}

    def racing_read(k):
        doc = real_read(k)
        if state["first"]:  # between our read and our write, another writer bumps the counter
            state["first"] = False
            db.submissions().update(key, add={"nextVersion": 1})
        return doc

    db.submissions().update(key, add={"nextVersion": 0})
    monkeypatch.setattr(table, "_read", racing_read)
    out = table.update(key, add={"nextVersion": 1})
    assert out["nextVersion"] == 2


def test_archive_write_is_idempotent_for_identical_bytes(az):
    """Retrying hash_extract must not fail on the immutable archive: same SHA-256 means already stored."""
    data = b"%PDF-1.4 same bytes"
    meta = {"sha256": "abc", "receipt-id": "R1"}
    cloud.put_blob("archive", "k.pdf", data, "application/pdf", metadata=meta)
    cloud.put_blob("archive", "k.pdf", data, "application/pdf", metadata=meta)  # no error, no second write
    assert cloud.get_blob("archive", "k.pdf") == data
    assert cloud.head_blob("archive", "k.pdf")["metadata"]["receipt-id"] == "R1"  # hyphen names round-trip


def test_blob_event_parser_accepts_base64_from_event_grid():
    """Real Event Grid writes the storage-queue message base64-encoded (found on the first live run)."""
    import base64

    ev = [{"eventType": "Microsoft.Storage.BlobCreated",
           "subject": "/blobServices/default/containers/incoming/blobs/c/a/s/1.pdf",
           "eventTime": "2026-11-24T05:00:00Z", "data": {"contentLength": 10}}]
    body = base64.b64encode(json.dumps(ev).encode()).decode()
    (got,) = pipeline_runner.parse_blob_events(body)
    assert got["container"] == "incoming" and got["key"] == "c/a/s/1.pdf" and got["size"] == 10


def test_email_verification_flow(az, monkeypatch):
    monkeypatch.setenv("EMAIL_VERIFICATION", "on")
    sent = []
    monkeypatch.setattr(cloud, "send_email", lambda to, subject, text: sent.append((to, text)))
    monkeypatch.setattr(authsvc.time, "time", lambda: 1_000_000)

    status, out = http(az, "POST", "/auth/signup", {"email": "new@thapar.test", "name": "New Student", "password": "longenough"})
    assert status == 200 and out["data"] == {"verify": True, "email": "new@thapar.test"}  # no token yet
    assert len(sent) == 1 and sent[0][0] == "new@thapar.test"
    code = [w for w in sent[0][1].split() if w.strip(".").isdigit() and len(w.strip(".")) == 6][0].strip(".")

    # Signing in before confirming is refused, with a code the UI uses to show the code box.
    status, out = http(az, "POST", "/auth/login", {"email": "new@thapar.test", "password": "longenough"})
    assert status == 403 and out["error"]["code"] == "email_unverified"

    # Wrong code, then the right one.
    assert http(az, "POST", "/auth/verify", {"email": "new@thapar.test", "code": "000000"})[0] == 400
    status, out = http(az, "POST", "/auth/verify", {"email": "new@thapar.test", "code": code})
    assert status == 200 and out["data"]["token"] and out["data"]["user"]["email"] == "new@thapar.test"
    assert http(az, "POST", "/auth/login", {"email": "new@thapar.test", "password": "longenough"})[0] == 200
    # A code works once.
    assert http(az, "POST", "/auth/verify", {"email": "new@thapar.test", "code": code})[0] == 400


def test_email_verification_limits(az, monkeypatch):
    monkeypatch.setenv("EMAIL_VERIFICATION", "on")
    sent = []
    monkeypatch.setattr(cloud, "send_email", lambda to, subject, text: sent.append(text))
    clock = {"t": 1_000_000}
    monkeypatch.setattr(authsvc.time, "time", lambda: clock["t"])
    http(az, "POST", "/auth/signup", {"email": "lim@thapar.test", "name": "Lim It", "password": "longenough"})
    code = [w.strip(".") for w in sent[0].split() if w.strip(".").isdigit() and len(w.strip(".")) == 6][0]

    # Resend too soon looks like success but sends nothing; after the wait it sends a new code.
    assert http(az, "POST", "/auth/resend", {"email": "lim@thapar.test"})[0] == 200 and len(sent) == 1
    clock["t"] += 40
    assert http(az, "POST", "/auth/resend", {"email": "lim@thapar.test"})[0] == 200 and len(sent) == 2
    assert http(az, "POST", "/auth/resend", {"email": "nobody@thapar.test"})[0] == 200  # no account probing
    # The old code no longer works; five wrong tries lock the new one.
    assert http(az, "POST", "/auth/verify", {"email": "lim@thapar.test", "code": code})[0] == 400
    new = [w.strip(".") for w in sent[1].split() if w.strip(".").isdigit() and len(w.strip(".")) == 6][0]
    for _ in range(5):
        http(az, "POST", "/auth/verify", {"email": "lim@thapar.test", "code": "111111"})
    assert http(az, "POST", "/auth/verify", {"email": "lim@thapar.test", "code": new})[0] == 400
    # An expired code is refused too.
    clock["t"] += 40
    http(az, "POST", "/auth/resend", {"email": "lim@thapar.test"})
    fresh = [w.strip(".") for w in sent[2].split() if w.strip(".").isdigit() and len(w.strip(".")) == 6][0]
    clock["t"] += 16 * 60
    assert http(az, "POST", "/auth/verify", {"email": "lim@thapar.test", "code": fresh})[0] == 400


def test_email_failure_is_reported_and_verification_off_by_default(az, monkeypatch):
    monkeypatch.setenv("EMAIL_VERIFICATION", "on")

    def boom(*_a, **_k):
        raise cloud.MailError("down")

    monkeypatch.setattr(cloud, "send_email", boom)
    status, out = http(az, "POST", "/auth/signup", {"email": "x@thapar.test", "name": "Xx Yy", "password": "longenough"})
    assert status == 502 and out["error"]["code"] == "email_failed"

    monkeypatch.setenv("EMAIL_VERIFICATION", "off")
    status, out = http(az, "POST", "/auth/signup", {"email": "y@thapar.test", "name": "Yy Zz", "password": "longenough"})
    assert status == 200 and out["data"]["token"]
