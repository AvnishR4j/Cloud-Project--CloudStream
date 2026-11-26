"""The submission pipeline on Azure: the same steps, in the same order, as statemachine/pipeline.asl.json.

A message on the `pipeline` queue calls run(). Queue retries (then the poison queue) take the place of the
state machine's outer error handling, and each step is idempotent so a retried run never double-counts.

  validate -> hash_extract -> record_ledger -> [send_receipt, ai_review, similarity] -> finalize
  a rejected or repeatedly failing validate/hash step -> reject
  an AI, receipt or similarity failure never blocks the submission.
"""
import json
import logging
import re
import time
from typing import Any, Callable, Dict, List
from urllib.parse import unquote

log = logging.getLogger()

# Mirrors the Retry blocks in the state machine: (attempts, first delay seconds).
RETRY_CORE = (3, 1.0)
RETRY_BRANCH = (2, 1.0)


def _with_retry(fn: Callable, evt: Dict[str, Any], policy, never_retry=()) -> Any:
    attempts, delay = policy
    for i in range(attempts):
        try:
            return fn(evt, None)
        except never_retry:
            raise
        except Exception:  # noqa: BLE001
            if i == attempts - 1:
                raise
            log.warning("Step %s failed, retrying", getattr(fn, "__name__", "?"), exc_info=True)
            time.sleep(delay * (2 ** i))


def run(pipeline, payload: Dict[str, Any]) -> Dict[str, Any]:
    """`pipeline` is the handlers module functions/pipeline/app.py."""
    evt = dict(payload)
    try:
        evt = _with_retry(pipeline.validate, evt, RETRY_CORE, never_retry=(pipeline.SubmissionRejected,))
        evt = _with_retry(pipeline.hash_extract, evt, RETRY_CORE, never_retry=(pipeline.SubmissionRejected,))
    except Exception as exc:  # noqa: BLE001 - any failure before the ledger rejects the file
        log.warning("Submission rejected: %s", exc)
        cause = json.dumps({"errorMessage": str(exc) or exc.__class__.__name__})
        return pipeline.reject({**payload, "error": {"Error": exc.__class__.__name__, "Cause": cause}}, None)

    evt = _with_retry(pipeline.record_ledger, evt, (5, 1.0))
    branches = []
    for name, fn, fallback in (
        ("receipt", pipeline.send_receipt, {"email": "failed"}),
        ("ai", pipeline.ai_review, {"ai": "unavailable"}),
        ("similarity", pipeline.similarity, {"similarity": "unavailable"}),
    ):
        try:
            branches.append(_with_retry(fn, evt, RETRY_BRANCH))
        except Exception:  # noqa: BLE001 - these never block a submission
            log.exception("Optional step %s failed; continuing", name)
            branches.append(fallback)
    return pipeline.finalize({**evt, "branches": branches}, None)


BLOB_SUBJECT = re.compile(r"^/blobServices/default/containers/([^/]+)/blobs/(.+)$")


def _load_event_body(raw: str):
    """Event Grid writes queue messages base64-encoded; tests and local tools send plain JSON. Take either."""
    text = raw.strip()
    if text[:1] in ("{", "["):
        return json.loads(text)
    import base64

    return json.loads(base64.b64decode(text).decode("utf-8"))


def parse_blob_events(raw: str) -> List[Dict[str, Any]]:
    """Event Grid BlobCreated message(s) -> [{container, key, eventTime, size}]. Other events are ignored."""
    parsed = _load_event_body(raw)
    out = []
    for ev in parsed if isinstance(parsed, list) else [parsed]:
        kind = ev.get("eventType") or ev.get("type") or ""
        hit = BLOB_SUBJECT.match(ev.get("subject", ""))
        if "BlobCreated" not in kind or not hit:
            continue
        out.append({
            "container": hit.group(1), "key": unquote(hit.group(2)),
            "eventTime": ev.get("eventTime") or ev.get("time"), "size": (ev.get("data") or {}).get("contentLength"),
        })
    return out
