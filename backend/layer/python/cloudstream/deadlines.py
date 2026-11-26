"""Deadline rules. The submission time always comes from AWS (the S3 event), never the client."""
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict


def parse_iso(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def evaluate(received_at: str, due_at: str, grace_minutes: int = 0, allow_late: bool = True) -> Dict[str, Any]:
    """Classify a submission.

    - Up to and including the deadline: on time.
    - Inside the grace window: on time, but `inGrace` is true.
    - After the grace window: late; `accepted` depends on allow_late.
    `minutesLate` is counted from the deadline itself and rounded up.
    """
    received = parse_iso(received_at)
    due = parse_iso(due_at)
    grace_end = due + timedelta(minutes=int(grace_minutes or 0))

    seconds_after_due = (received - due).total_seconds()
    minutes_after_due = max(0, math.ceil(seconds_after_due / 60))

    if received <= due:
        return {"late": False, "inGrace": False, "minutesLate": 0, "accepted": True}
    if received <= grace_end:
        return {"late": False, "inGrace": True, "minutesLate": minutes_after_due, "accepted": True}
    return {"late": True, "inGrace": False, "minutesLate": minutes_after_due, "accepted": bool(allow_late)}


def submissions_open(now_iso: str, due_at: str, grace_minutes: int = 0, allow_late: bool = True) -> bool:
    return evaluate(now_iso, due_at, grace_minutes, allow_late)["accepted"]


def ist_label(iso: str, seconds: bool = False) -> str:
    """'25 Nov, 23:59' in India time, for messages."""
    from zoneinfo import ZoneInfo

    dt = parse_iso(iso).astimezone(ZoneInfo("Asia/Kolkata"))
    return dt.strftime("%d %b, %H:%M:%S" if seconds else "%d %b, %H:%M").lstrip("0")


def time_left(iso: str, now_iso: str) -> str:
    seconds = int((parse_iso(iso) - parse_iso(now_iso)).total_seconds())
    if seconds <= 0:
        return "deadline passed"
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d} d {h} h left"
    if h:
        return f"{h} h {m} min left"
    return f"{max(m, 1)} min left"
