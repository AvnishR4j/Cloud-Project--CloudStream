"""Submission pipeline steps.

S3 (incoming) -> SQS -> start -> Step Functions:
  validate -> hash_extract -> record_ledger -> parallel(receipt, [AI branches]) -> finalize
  any SubmissionRejected -> reject
Each step is idempotent so a retried execution never double-counts anything.
"""
import base64
import hashlib
import io
import json
import logging
from datetime import datetime, timezone
from functools import lru_cache
from urllib.parse import unquote_plus
from zoneinfo import ZoneInfo

from cloudstream import cloud, config, db, deadlines, ids, ledger

log = logging.getLogger()
log.setLevel(logging.INFO)

TEXT_CHAR_LIMIT = 200_000
PAGE_LIMIT = 60


class SubmissionRejected(Exception):
    """Raised when a file must not count as a submission. The message is shown to the student."""


def _sub_key(evt):
    return {"assignmentId": evt["assignmentId"], "sk": ids.version_sk(evt["studentId"], int(evt["version"]))}


def _set(evt, **fields):
    db.submissions().update(_sub_key(evt), set=fields)


def _normalise_time(event_time: str) -> str:
    dt = datetime.fromisoformat(event_time.replace("Z", "+00:00")).astimezone(timezone.utc)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


# --------------------------------------------------------------------------------------------
# SQS -> Step Functions
# --------------------------------------------------------------------------------------------

def start(event, _context):
    failures = []
    for record in event.get("Records", []):
        try:
            payload = json.loads(record["body"])
            for s3rec in payload.get("Records", []):  # s3:TestEvent has no Records
                _start_one(
                    s3rec["s3"]["bucket"]["name"], unquote_plus(s3rec["s3"]["object"]["key"]),
                    s3rec["eventTime"], s3rec["s3"]["object"].get("size"),
                )
        except Exception:  # noqa: BLE001 - report this message as failed; SQS retries, then DLQ
            log.exception("Failed to start pipeline for message %s", record.get("messageId"))
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


def _start_one(bucket, key, event_time, size=None):
    """Provider-neutral: create the submission row and start the pipeline for one uploaded file."""
    parts = ids.parse_submission_key(key)
    if not parts:
        log.warning("Ignoring object that is not a submission: %s", key)
        return
    received_at = _normalise_time(event_time)
    head = cloud.head_blob(bucket, key)
    channel = head["metadata"].get("channel", "web")

    receipt_id = ids.new_receipt_id()
    item = {
        "assignmentId": parts["assignmentId"],
        "sk": ids.version_sk(parts["studentId"], parts["version"]),
        "classId": parts["classId"],
        "studentId": parts["studentId"],
        "version": parts["version"],
        "channel": channel,
        "receivedAt": received_at,
        "sizeBytes": int(size if size is not None else head["size"]),
        "incomingKey": key,
        "receiptId": receipt_id,
        "pipelineStatus": "UPLOADED",
    }
    try:
        db.submissions().put(item, if_absent=True)
    except db.Conflict:
        existing = db.get(db.submissions(), {"assignmentId": item["assignmentId"], "sk": item["sk"]}, True)
        receipt_id = existing["receiptId"]
        received_at = existing["receivedAt"]

    execution_input = {
        "bucket": bucket,
        "key": key,
        "classId": parts["classId"],
        "assignmentId": parts["assignmentId"],
        "studentId": parts["studentId"],
        "version": parts["version"],
        "receivedAt": received_at,
        "receiptId": receipt_id,
        "channel": channel,
    }
    name = f"{parts['assignmentId']}-{parts['studentId'][:40]}-v{parts['version']:03d}"
    try:
        cloud.start_pipeline(name, execution_input)
    except cloud.AlreadyStarted:
        pass  # This file already has a run (the event was delivered twice). Nothing to do.


# --------------------------------------------------------------------------------------------
# Step 1: validate
# --------------------------------------------------------------------------------------------

def validate(evt, _context):
    assignment = db.get(db.assignments(), {"classId": evt["classId"], "assignmentId": evt["assignmentId"]})
    if not assignment:
        raise SubmissionRejected("This assignment no longer exists.")

    timing = deadlines.evaluate(
        evt["receivedAt"], assignment["dueAt"], int(assignment.get("graceMinutes", 0)),
        bool(assignment.get("allowLate", True)),
    )
    if not timing["accepted"]:
        raise SubmissionRejected("The deadline had passed when this file arrived, and late work is not accepted.")

    data = cloud.get_blob(evt["bucket"], evt["key"])
    pages = check_pdf(data)
    return {**evt, "timing": timing, "pages": pages, "sizeBytes": len(data)}


def check_pdf(data: bytes) -> int:
    """Return the page count or raise SubmissionRejected with a plain-language reason."""
    if len(data) < config.MIN_UPLOAD_BYTES:
        raise SubmissionRejected("This file is empty or too small to be a real PDF.")
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise SubmissionRejected("This file is larger than the 10 MB limit.")
    if not data[:1024].lstrip().startswith(b"%PDF"):
        raise SubmissionRejected("This file is not a valid PDF.")
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise SubmissionRejected("This PDF is password-protected. Please upload an unlocked copy.")
        pages = len(reader.pages)
    except SubmissionRejected:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise SubmissionRejected("This PDF is damaged and can't be opened.") from exc
    if pages < 1:
        raise SubmissionRejected("This PDF has no pages.")
    return pages


# --------------------------------------------------------------------------------------------
# Step 2: hash, extract text, archive to the write-once bucket
# --------------------------------------------------------------------------------------------

def hash_extract(evt, _context):
    data = cloud.get_blob(evt["bucket"], evt["key"])
    digest = hashlib.sha256(data)
    sha_hex = digest.hexdigest()

    # The store recomputes the SHA-256 on arrival where it can (S3) and rejects a mismatching write.
    cloud.put_blob(
        config.ARCHIVE_BUCKET, evt["key"], data, "application/pdf",
        metadata={"receipt-id": evt["receiptId"], "received-at": evt["receivedAt"], "sha256": sha_hex},
        sha256_b64=base64.b64encode(digest.digest()).decode(),
    )

    text = extract_text(data)
    text_key = f"text/{evt['assignmentId']}/{evt['studentId']}/v{int(evt['version']):03d}.txt"
    cloud.put_blob(config.ARTIFACTS_BUCKET, text_key, text.encode("utf-8"), "text/plain; charset=utf-8")

    timing = evt["timing"]
    _set(
        evt,
        pipelineStatus="CHECKED",
        sha256=sha_hex,
        pages=int(evt["pages"]),
        sizeBytes=int(evt["sizeBytes"]),
        late=bool(timing["late"]),
        inGrace=bool(timing["inGrace"]),
        minutesLate=int(timing["minutesLate"]),
        archiveKey=evt["key"],
        textKey=text_key,
        textChars=len(text),
    )
    return {**evt, "sha256": sha_hex, "textKey": text_key, "textChars": len(text)}


def extract_text(data: bytes) -> str:
    """Extract all text, including white or tiny 'hidden' text (which the injection guard needs to see)."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        chunks = []
        for page in reader.pages[:PAGE_LIMIT]:
            chunks.append(page.extract_text() or "")
            if sum(len(c) for c in chunks) > TEXT_CHAR_LIMIT:
                break
        return "\n\n".join(chunks)[:TEXT_CHAR_LIMIT]
    except Exception:  # noqa: BLE001 - text is optional; the submission still counts
        log.exception("Text extraction failed")
        return ""


# --------------------------------------------------------------------------------------------
# Step 3: append to the hash-chained ledger
# --------------------------------------------------------------------------------------------

def record_ledger(evt, _context):
    current = db.get(db.submissions(), _sub_key(evt), consistent=True) or {}
    if current.get("ledgerSeq"):
        return {**evt, "ledgerSeq": int(current["ledgerSeq"])}
    entry = ledger.append(
        evt["classId"],
        {
            "receiptId": evt["receiptId"],
            "studentId": evt["studentId"],
            "assignmentId": evt["assignmentId"],
            "fileSha256": evt["sha256"],
            "receivedAt": evt["receivedAt"],
        },
    )
    _set(evt, pipelineStatus="RECORDED", ledgerSeq=int(entry["seq"]), entryHash=entry["entryHash"])
    return {**evt, "ledgerSeq": int(entry["seq"])}


# --------------------------------------------------------------------------------------------
# Step 4a: receipt by email (Telegram receipts are added by the Telegram function)
# --------------------------------------------------------------------------------------------

def send_receipt(evt, _context):
    from cloudstream import telegram as tg

    member = db.get_membership(evt["classId"], evt["studentId"]) or {}
    user = db.get(db.users(), {"userId": evt["studentId"]}) or {}
    assignment = db.get(db.assignments(), {"classId": evt["classId"], "assignmentId": evt["assignmentId"]}) or {}
    received = deadlines.parse_iso(evt["receivedAt"])
    ist = received.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %H:%M:%S")
    verify_link = f"{config.APP_URL.rstrip('/')}/verify?r={evt['receiptId']}"
    title = assignment.get("title", "your submission")
    timing = evt.get("timing") or {}
    status = f"late by {timing.get('minutesLate')} min" if timing.get("late") else "on time"
    result = {"email": "skipped", "telegram": "skipped"}

    if tg.try_send(user.get("telegramChatId"), (
        f"✅ <b>Submission recorded</b> ({status})\n"
        f"{tg.esc(title)}, v{int(evt['version'])}\n\n"
        f"Receipt: <code>{evt['receiptId']}</code>\n"
        f"Time: {ist} IST (server)\n"
        f"Ledger entry: #{evt.get('ledgerSeq', '')}\n"
        f"SHA-256: <code>{evt['sha256'][:16]}…</code>\n\n"
        f"Verify: {verify_link}"
    )):
        result["telegram"] = "sent"

    to = member.get("email")
    if config.SENDER_EMAIL and to:
        text = (
            f"Hi {member.get('name', '')},\n\n"
            f"CloudStream received your submission for \"{title}\" ({status}).\n\n"
            f"Receipt ID:   {evt['receiptId']}\n"
            f"Received at:  {ist} IST (server time)\n"
            f"Version:      v{int(evt['version'])}\n"
            f"Ledger entry: #{evt.get('ledgerSeq', '')}\n"
            f"SHA-256:      {evt['sha256']}\n\n"
            f"Anyone can check this receipt at {verify_link}\n"
        )
        try:
            cloud.send_email(to, f"Receipt {evt['receiptId']}: {title}", text)
            result["email"] = "sent"
        except cloud.MailError:
            # In the SES sandbox, unverified recipients fail. The receipt is still on screen.
            log.exception("Receipt email failed")
            result["email"] = "failed"
    return result


# --------------------------------------------------------------------------------------------
# Finish
# --------------------------------------------------------------------------------------------

def finalize(evt, _context):
    _set(evt, pipelineStatus="ANALYSED", finishedAt=ids.now_iso())
    return {"status": "ANALYSED", "receiptId": evt["receiptId"]}


def reject(evt, _context):
    reason = "This file could not be accepted."
    err = evt.get("error") or {}
    try:
        cause = json.loads(err.get("Cause", "{}"))
        if err.get("Error") == "SubmissionRejected" and cause.get("errorMessage"):
            reason = cause["errorMessage"]
    except (TypeError, ValueError):
        pass
    _set(evt, pipelineStatus="REJECTED", rejectReason=reason, finishedAt=ids.now_iso())
    from cloudstream import telegram as tg

    user = db.get(db.users(), {"userId": evt["studentId"]}) or {}
    tg.try_send(user.get("telegramChatId"), f"❌ <b>File not accepted</b>\n{tg.esc(reason)}\nIt does not count as a submission. Please send a valid PDF.")
    return {"status": "REJECTED", "reason": reason}


# --------------------------------------------------------------------------------------------
# Step 4b: AI review (injection guard + rubric draft). Never blocks the submission.
# --------------------------------------------------------------------------------------------

def _load_text(evt) -> str:
    key = evt.get("textKey")
    if not key:
        return ""
    try:
        return cloud.get_blob(config.ARTIFACTS_BUCKET, key).decode("utf-8", "replace")
    except cloud.BlobMissing:
        return ""


def ai_review(evt, _context):
    from cloudstream import ai

    text = _load_text(evt)
    evidence = ai.scan_injection(text)  # rule layer runs even when the model is off
    result = {"status": "off", "injection": {"flag": bool(evidence), "evidence": evidence, "source": "rules" if evidence else ""}}

    if not text.strip():
        result["status"] = "no_text"
    elif ai.enabled():
        assignment = db.get(db.assignments(), {"classId": evt["classId"], "assignmentId": evt["assignmentId"]}) or {}
        try:
            draft = ai.review(assignment, text)
            result.update({"status": "ready", "draft": draft, "feedback": ai.feedback_text(draft)})
            if draft["modelInjection"]:
                quote = draft["modelInjectionQuote"]
                result["injection"] = {
                    "flag": True,
                    "evidence": (evidence + ([quote] if quote and quote not in evidence else []))[:5],
                    "source": "rules+model" if evidence else "model",
                }
        except ai.AiUnavailable as exc:
            result["status"] = "unavailable"
            result["error"] = str(exc)[:200]

    _set(evt, ai=db.to_dynamo(result))
    return {"ai": result["status"], "injection": result["injection"]["flag"]}


# --------------------------------------------------------------------------------------------
# Step 4c: similarity between submissions of the same assignment
# --------------------------------------------------------------------------------------------

def _emb_key(assignment_id: str, student_id: str) -> str:
    return f"emb/{assignment_id}/{student_id}.json"


def _latest_version_item(assignment_id: str, student_id: str):
    items = db.submissions().query(assignment_id, sk_prefix=f"{student_id}#v", consistent=True)
    ok = [i for i in items if i.get("pipelineStatus") != "REJECTED"]
    return max(ok, key=lambda i: int(i["version"])) if ok else None


def similarity(evt, _context):
    from cloudstream import ai

    if not ai.enabled():
        _set(evt, similarity={"status": "off"})
        return {"similarity": "off"}
    text = _load_text(evt)
    try:
        vector = ai.embed(text)
    except ai.AiUnavailable:
        _set(evt, similarity={"status": "unavailable"})
        return {"similarity": "unavailable"}

    aid, sid = evt["assignmentId"], evt["studentId"]
    cloud.put_blob(
        config.ARTIFACTS_BUCKET, _emb_key(aid, sid),
        json.dumps({"version": int(evt["version"]), "vector": vector}).encode(), "application/json",
    )

    best = {"score": 0.0, "studentId": None}
    for okey in cloud.list_blobs(config.ARTIFACTS_BUCKET, f"emb/{aid}/"):
        other = okey.rsplit("/", 1)[-1].removesuffix(".json")
        if other == sid:
            continue
        data = json.loads(cloud.get_blob(config.ARTIFACTS_BUCKET, okey))
        score = ai.cosine(vector, data["vector"])
        if score > best["score"]:
            best = {"score": score, "studentId": other}

    record = {"status": "ready", "score": round(best["score"], 4), "level": ai.similarity_level(best["score"])}
    if best["studentId"]:
        member = db.get_membership(evt["classId"], best["studentId"]) or {}
        record.update({"matchStudentId": best["studentId"], "matchName": member.get("name", "")})
        # Keep the other student's flag in sync if this pair is now their closest match.
        other_item = _latest_version_item(aid, best["studentId"])
        if other_item and float((other_item.get("similarity") or {}).get("score", 0)) < best["score"]:
            me = db.get_membership(evt["classId"], sid) or {}
            db.submissions().update(
                {"assignmentId": aid, "sk": other_item["sk"]},
                set={"similarity": {
                    "status": "ready", "score": round(best["score"], 4), "level": ai.similarity_level(best["score"]),
                    "matchStudentId": sid, "matchName": me.get("name", ""),
                }},
            )
    _set(evt, similarity=db.to_dynamo(record))
    return {"similarity": record["score"]}
