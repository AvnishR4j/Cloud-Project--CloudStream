"""Identifiers and S3 key conventions."""
import re
import secrets
import uuid
from datetime import datetime, timezone

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # no I, L, O, U: easy to read aloud
_JOIN = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def new_receipt_id() -> str:
    chars = "".join(secrets.choice(_CROCKFORD) for _ in range(8))
    return f"CS-{chars[:4]}-{chars[4:]}"


def new_join_code() -> str:
    return "".join(secrets.choice(_JOIN) for _ in range(6))


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def version_sk(student_id: str, version: int) -> str:
    return f"{student_id}#v{version:03d}"


def counter_sk(student_id: str) -> str:
    return f"CTR#{student_id}"


def grade_sk(student_id: str) -> str:
    return f"GRADE#{student_id}"


def submission_key(class_id: str, assignment_id: str, student_id: str, version: int) -> str:
    return f"submissions/{class_id}/{assignment_id}/{student_id}/v{version:03d}.pdf"


_KEY_RE = re.compile(
    r"^submissions/(?P<classId>[^/]+)/(?P<assignmentId>[^/]+)/(?P<studentId>[^/]+)/v(?P<version>\d{3})\.pdf$"
)


def parse_submission_key(key: str):
    """Return the ids encoded in an S3 key, or None if it isn't a submission."""
    m = _KEY_RE.match(key)
    if not m:
        return None
    parts = m.groupdict()
    parts["version"] = int(parts["version"])
    return parts


def is_submission_sk(sk: str) -> bool:
    return "#v" in sk and not sk.startswith(("CTR#", "GRADE#"))
