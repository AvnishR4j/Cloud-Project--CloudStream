"""What a student can see and submit across their classes (used by Telegram, calendar and reminders)."""
from typing import Any, Dict, List


from . import db, deadlines, ids, subs


def classes_of(user_id: str) -> List[Dict[str, Any]]:
    return db.members().query(user_id, index="byUser")


def assignments_of(user_id: str) -> List[Dict[str, Any]]:
    out = []
    for m in classes_of(user_id):
        out.extend(db.assignments().query(m["classId"]))
    return sorted(out, key=lambda a: a["dueAt"])


def has_submitted(assignment_id: str, user_id: str) -> bool:
    grouped = subs.group_by_student(subs.load_assignment_items(assignment_id, user_id))
    latest = (grouped.get(user_id) or {}).get("latest")
    return bool(latest and latest.get("pipelineStatus") != "REJECTED")


def open_for(user_id: str) -> List[Dict[str, Any]]:
    """Assignments still accepting work from this student, with a 'submitted' flag. Not-yet-submitted first."""
    now = ids.now_iso()
    rows = []
    for a in assignments_of(user_id):
        if deadlines.submissions_open(now, a["dueAt"], int(a.get("graceMinutes", 0)), bool(a.get("allowLate", True))):
            rows.append({**a, "submitted": has_submitted(a["assignmentId"], user_id)})
    return sorted(rows, key=lambda a: (a["submitted"], a["dueAt"]))
