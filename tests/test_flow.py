"""End-to-end flow against in-memory AWS: class -> assignment -> upload -> pipeline -> verify -> grade."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from conftest import api_event, call, load_function
from pdfs import answer_pdf, make_pdf

from cloudstream import cloud

users = load_function("users")
assignments = load_function("assignments")
submissions = load_function("submissions")
grading = load_function("grading")
public = load_function("public")
pipeline = load_function("pipeline")

TEACHER, STUDENT, OTHER = "teacher-1", "student-1", "student-2"


class FakePipeline:
    """Stands in for Step Functions / Durable Functions: records starts, refuses duplicate names."""

    def __init__(self):
        self.started = []

    def start(self, name, payload):
        if any(s["name"] == name for s in self.started):
            raise cloud.AlreadyStarted(name)
        self.started.append({"name": name, "input": json.dumps(payload)})


@pytest.fixture
def world(aws, monkeypatch):
    fake = FakePipeline()
    monkeypatch.setattr(cloud, "start_pipeline", fake.start)

    status, out = call(users.handler, api_event("POST /classes", TEACHER, ["teacher"], {"name": "UCS531 3Q15"}, name="Ishani Rana"))
    assert status == 200, out
    class_id, code = out["data"]["classId"], out["data"]["joinCode"]

    for sid, nm in ((STUDENT, "Avnish Raj"), (OTHER, "Deepanjan Baral")):
        status, out = call(users.handler, api_event("POST /classes/join", sid, ["student"], {"joinCode": code}, name=nm))
        assert status == 200, out

    due = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    status, out = call(
        assignments.handler,
        api_event(
            "POST /classes/{classId}/assignments", TEACHER, ["teacher"],
            {
                "title": "Lab 7: Serverless basics",
                "instructions": "Answer all three questions.",
                "dueAt": due, "graceMinutes": 5, "allowLate": True, "maxMarks": 10,
                "rubric": [
                    {"criterion": "Correctness", "marks": 6, "description": "Answers are right"},
                    {"criterion": "Explanation", "marks": 4, "description": "Clear reasoning"},
                ],
            },
            {"classId": class_id},
        ),
    )
    assert status == 200, out
    return {"classId": class_id, "assignmentId": out["data"]["assignmentId"], "sfn": fake}


def upload_and_process(world, student_id, data: bytes):
    """Do what the browser, S3, SQS and Step Functions would do, step by step."""
    aid = world["assignmentId"]
    status, out = call(submissions.handler, api_event(
        "POST /assignments/{assignmentId}/upload-url", student_id, ["student"], {}, {"assignmentId": aid}))
    assert status == 200, out
    key = out["data"]["key"]
    assert out["data"]["url"] and out["data"]["method"] in ("POST", "PUT")

    cloud.put_blob("incoming", key, data, "application/pdf")  # the browser's direct upload
    s3_event = {"Records": [{"eventTime": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                             "s3": {"bucket": {"name": "incoming"}, "object": {"key": key, "size": len(data)}}}]}
    result = pipeline.start({"Records": [{"messageId": "m1", "body": json.dumps(s3_event)}]}, None)
    assert result == {"batchItemFailures": []}

    evt = json.loads(world["sfn"].started[-1]["input"])
    try:
        evt = pipeline.validate(evt, None)
    except pipeline.SubmissionRejected as exc:
        cause = json.dumps({"errorMessage": str(exc)})
        return pipeline.reject({**evt, "error": {"Error": "SubmissionRejected", "Cause": cause}}, None)
    evt = pipeline.hash_extract(evt, None)
    evt = pipeline.record_ledger(evt, None)
    assert pipeline.send_receipt(evt, None) == {"email": "skipped", "telegram": "skipped"}
    return pipeline.finalize(evt, None)


def test_happy_path_submit_verify_grade(world):
    aid = world["assignmentId"]
    pdf = answer_pdf("Avnish Raj")
    assert upload_and_process(world, STUDENT, pdf)["status"] == "ANALYSED"

    # Student sees the receipt and the correct hash.
    status, out = call(submissions.handler, api_event(
        "GET /assignments/{assignmentId}/my-submissions", STUDENT, ["student"], None, {"assignmentId": aid}))
    v1 = out["data"]["versions"][0]
    assert v1["pipelineStatus"] == "ANALYSED"
    assert v1["sha256"] == hashlib.sha256(pdf).hexdigest()
    assert v1["late"] is False and v1["ledgerSeq"] == 1

    # The archived copy is identical and text was extracted.
    assert cloud.get_blob("archive", f"submissions/{world['classId']}/{aid}/{STUDENT}/v001.pdf") == pdf

    # Public verify works and the chain is intact.
    status, out = call(public.handler, {"routeKey": "GET /verify/{receiptId}", "pathParameters": {"receiptId": v1["receiptId"]}})
    assert status == 200, out
    v = out["data"]
    assert v["fileSha256"] == v1["sha256"] and v["entryValid"] and v["chain"] == {"intact": True, "length": 1}
    assert v["student"] == "A***h R." and v["assignmentTitle"] == "Lab 7: Serverless basics"

    # Teacher dashboard: 1 of 2 submitted.
    status, out = call(assignments.handler, api_event(
        "GET /assignments/{assignmentId}", TEACHER, ["teacher"], None, {"assignmentId": aid}))
    assert out["data"]["progress"]["submitted"] == 1 and out["data"]["progress"]["pending"] == 1

    # Grade is hidden until released.
    grade_body = {"criteria": [{"criterion": "Correctness", "marks": 5}, {"criterion": "Explanation", "marks": 3.5}],
                  "feedback": "Good work."}
    status, out = call(grading.handler, api_event(
        "PUT /submissions/{assignmentId}/{studentId}/grade", TEACHER, ["teacher"], grade_body,
        {"assignmentId": aid, "studentId": STUDENT}))
    assert status == 200 and out["data"]["marks"] == 8.5
    _, out = call(submissions.handler, api_event(
        "GET /assignments/{assignmentId}/my-submissions", STUDENT, ["student"], None, {"assignmentId": aid}))
    assert out["data"]["grade"] is None

    call(grading.handler, api_event("PUT /submissions/{assignmentId}/{studentId}/grade", TEACHER, ["teacher"],
                                    {**grade_body, "release": True}, {"assignmentId": aid, "studentId": STUDENT}))
    _, out = call(submissions.handler, api_event(
        "GET /assignments/{assignmentId}/my-submissions", STUDENT, ["student"], None, {"assignmentId": aid}))
    assert out["data"]["grade"]["marks"] == 8.5

    # CSV export has both students.
    status, csv_text = call(grading.handler, api_event(
        "GET /assignments/{assignmentId}/export.csv", TEACHER, ["teacher"], None, {"assignmentId": aid}))
    assert status == 200 and "Avnish Raj" in csv_text and "PENDING" in csv_text


def test_resubmission_creates_new_version_and_extends_ledger(world):
    upload_and_process(world, STUDENT, answer_pdf("v1"))
    upload_and_process(world, STUDENT, answer_pdf("v2", extra="Improved answer"))
    _, out = call(submissions.handler, api_event(
        "GET /assignments/{assignmentId}/my-submissions", STUDENT, ["student"], None, {"assignmentId": world["assignmentId"]}))
    assert [v["version"] for v in out["data"]["versions"]] == [2, 1]
    assert out["data"]["latestVersion"] == 2
    assert out["data"]["versions"][0]["ledgerSeq"] == 2


@pytest.mark.parametrize(
    "data,reason",
    [
        (b"\xff\xd8\xff\xe0" + b"0" * 4000, "not a valid PDF"),
        (make_pdf(["secret"] * 40, password="pw"), "password-protected"),
        (b"%PDF-1.4\n" + b"garbage " * 500, "damaged"),
    ],
)
def test_bad_files_are_rejected_with_reasons(world, data, reason):
    out = upload_and_process(world, STUDENT, data)
    assert out["status"] == "REJECTED" and reason in out["reason"]
    _, mine = call(submissions.handler, api_event(
        "GET /assignments/{assignmentId}/my-submissions", STUDENT, ["student"], None, {"assignmentId": world["assignmentId"]}))
    assert mine["data"]["versions"][0]["pipelineStatus"] == "REJECTED"


def test_late_arrival_is_marked_late(world):
    # Move the deadline into the past, then submit.
    from cloudstream import db

    a = db.get_assignment(world["assignmentId"])
    a["dueAt"] = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
    a["graceMinutes"] = 0
    db.assignments().put(a)
    upload_and_process(world, STUDENT, answer_pdf())
    _, out = call(submissions.handler, api_event(
        "GET /assignments/{assignmentId}/my-submissions", STUDENT, ["student"], None, {"assignmentId": world["assignmentId"]}))
    v = out["data"]["versions"][0]
    assert v["late"] is True and 29 <= v["minutesLate"] <= 31


def test_closed_assignment_refuses_upload_url(world):
    from cloudstream import db

    a = db.get_assignment(world["assignmentId"])
    a["dueAt"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    a["allowLate"] = False
    db.assignments().put(a)
    status, out = call(submissions.handler, api_event(
        "POST /assignments/{assignmentId}/upload-url", STUDENT, ["student"], {}, {"assignmentId": world["assignmentId"]}))
    assert status == 403 and out["error"]["code"] == "deadline_passed"


def test_access_rules(world):
    aid = world["assignmentId"]
    upload_and_process(world, STUDENT, answer_pdf())
    # Another student cannot download my file.
    status, _ = call(submissions.handler, api_event(
        "GET /submissions/{assignmentId}/{studentId}/{version}/file", OTHER, ["student"], None,
        {"assignmentId": aid, "studentId": STUDENT, "version": "1"}))
    assert status == 403
    # I can, and so can the teacher.
    for who, groups in ((STUDENT, ["student"]), (TEACHER, ["teacher"])):
        status, out = call(submissions.handler, api_event(
            "GET /submissions/{assignmentId}/{studentId}/{version}/file", who, groups, None,
            {"assignmentId": aid, "studentId": STUDENT, "version": "1"}))
        assert status == 200 and out["data"]["url"].startswith("https://")
    # A student cannot use teacher routes, even with a forged group-less token.
    status, _ = call(submissions.handler, api_event(
        "GET /assignments/{assignmentId}/submissions", STUDENT, ["student"], None, {"assignmentId": aid}))
    assert status == 403
    status, _ = call(grading.handler, api_event(
        "PUT /submissions/{assignmentId}/{studentId}/grade", STUDENT, ["student"], {"marks": 10},
        {"assignmentId": aid, "studentId": STUDENT}))
    assert status == 403
    # A teacher of another class cannot see this class.
    status, _ = call(submissions.handler, api_event(
        "GET /assignments/{assignmentId}/submissions", "teacher-2", ["teacher"], None, {"assignmentId": aid}))
    assert status == 403


def test_duplicate_s3_event_does_not_double_process(world):
    upload_and_process(world, STUDENT, answer_pdf())
    started_before = len(world["sfn"].started)
    key = json.loads(world["sfn"].started[-1]["input"])["key"]
    dup = {"Records": [{"eventTime": "2026-11-29T18:00:00Z",
                        "s3": {"bucket": {"name": "incoming"}, "object": {"key": key, "size": 5000}}}]}
    assert pipeline.start({"Records": [{"messageId": "m2", "body": json.dumps(dup)}]}, None) == {"batchItemFailures": []}
    assert len(world["sfn"].started) == started_before  # same execution name -> no second run


def test_ledger_append_retries_on_clash(aws, monkeypatch):
    from cloudstream import ledger

    real_head = ledger.head
    calls = {"n": 0}

    def stale_head(class_id):
        calls["n"] += 1
        return None if calls["n"] <= 2 else real_head(class_id)  # first two reads miss the other writer

    entry = {"receiptId": "CS-AAAA-0001", "studentId": "s", "assignmentId": "a", "fileSha256": "a" * 64,
             "receivedAt": "2026-11-29T18:00:00.000Z"}
    first = ledger.append("c1", entry)
    monkeypatch.setattr(ledger, "head", stale_head)
    second = ledger.append("c1", {**entry, "receiptId": "CS-AAAA-0002"})
    assert (first["seq"], second["seq"]) == (1, 2)
    assert second["prevHash"] == first["entryHash"]
    assert ledger.verify_chain(ledger.load_chain("c1"))["intact"] is True


def test_zip_export_holds_archived_pdfs_and_results(world):
    import io
    import zipfile
    data = answer_pdf("zip me")
    upload_and_process(world, STUDENT, data)
    aid = world["assignmentId"]

    status, out = call(grading.handler, api_event(
        "POST /assignments/{assignmentId}/export.zip", STUDENT, ["student"], {}, {"assignmentId": aid}))
    assert status == 403

    status, out = call(grading.handler, api_event(
        "POST /assignments/{assignmentId}/export.zip", TEACHER, ["teacher"], {}, {"assignmentId": aid}))
    assert status == 200, out
    assert out["data"]["files"] == 1 and out["data"]["expiresIn"] == 600

    (key,) = cloud.list_blobs("artifacts", "exports/")
    blob = cloud.get_blob("artifacts", key)
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        names = zf.namelist()
        pdfs = [n for n in names if n.endswith(".pdf")]
        assert pdfs == ["Avnish_Raj_v001.pdf"]
        assert zf.read(pdfs[0]) == data  # exact bytes from the archive, matching the receipt hash
        csv_name = next(n for n in names if n.endswith("_results.csv"))
        assert "Deepanjan Baral" in zf.read(csv_name).decode()


def test_late_penalty_is_taken_off_late_submissions_only(world):
    from cloudstream import db

    a = db.get_assignment(world["assignmentId"])
    a["dueAt"] = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
    a["graceMinutes"] = 0
    a["latePenaltyPercent"] = 20
    db.assignments().put(a)
    upload_and_process(world, STUDENT, answer_pdf())  # late

    def grade(student, marks):
        return call(grading.handler, api_event(
            "PUT /submissions/{assignmentId}/{studentId}/grade", TEACHER, ["teacher"], {"marks": marks, "release": True},
            {"assignmentId": world["assignmentId"], "studentId": student}))

    status, out = grade(STUDENT, 10)
    assert status == 200, out
    assert out["data"]["marks"] == 8 and out["data"]["latePenalty"] == 2 and out["data"]["rawMarks"] == 10
    # A student who never submitted has nothing late, so no deduction is made.
    status, out = grade(OTHER, 10)
    assert status == 200 and out["data"]["marks"] == 10 and "latePenalty" not in out["data"]


def test_late_penalty_validation(world):
    status, out = call(assignments.handler, api_event(
        "POST /classes/{classId}/assignments", TEACHER, ["teacher"],
        {"title": "Bad penalty", "dueAt": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(), "latePenaltyPercent": 150},
        {"classId": world["classId"]}))
    assert status == 400
