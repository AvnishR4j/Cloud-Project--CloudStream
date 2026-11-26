"""Helpers to read submissions, counters and grades for one assignment."""
from typing import Any, Dict, List


from . import db, ids

PUBLIC_FIELDS = (
    "version", "channel", "receivedAt", "late", "inGrace", "minutesLate", "sha256", "sizeBytes",
    "pages", "pipelineStatus", "rejectReason", "receiptId", "ledgerSeq", "ai", "similarity",
)


def load_assignment_items(assignment_id: str, student_id: str | None = None) -> List[Dict[str, Any]]:
    if student_id is None:
        return db.submissions().query(assignment_id, consistent=True)
    items = db.submissions().query(assignment_id, sk_prefix=f"{student_id}#v", consistent=True)
    grade = db.get(db.submissions(), {"assignmentId": assignment_id, "sk": ids.grade_sk(student_id)}, True)
    if grade:
        items.append(grade)
    return items


def group_by_student(items: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """studentId -> {"versions": [...newest first], "latest": {...} | None, "grade": {...} | None}"""
    out: Dict[str, Dict[str, Any]] = {}
    for item in items:
        sk = item["sk"]
        if sk.startswith("CTR#"):
            continue
        if sk.startswith("GRADE#"):
            sid = sk[len("GRADE#"):]
            out.setdefault(sid, {"versions": [], "latest": None, "grade": None})["grade"] = item
            continue
        sid = item["studentId"]
        out.setdefault(sid, {"versions": [], "latest": None, "grade": None})["versions"].append(item)
    for entry in out.values():
        entry["versions"].sort(key=lambda v: int(v["version"]), reverse=True)
        counted = [v for v in entry["versions"] if v.get("pipelineStatus") != "REJECTED"]
        entry["latest"] = counted[0] if counted else (entry["versions"][0] if entry["versions"] else None)
    return out


TEACHER_ONLY_FIELDS = ("ai", "similarity")


def public_version(item: Dict[str, Any], for_student: bool = False) -> Dict[str, Any]:
    """Fields safe to return. AI drafts and integrity flags are for the teacher only."""
    hidden = TEACHER_ONLY_FIELDS if for_student else ()
    return {k: item[k] for k in PUBLIC_FIELDS if k in item and k not in hidden}


def public_grade(grade: Dict[str, Any] | None, for_student: bool) -> Dict[str, Any] | None:
    if not grade:
        return None
    if for_student and not grade.get("releasedAt"):
        return None
    out = {
        "marks": grade.get("marks"),
        "criteria": grade.get("criteria", []),
        "feedback": grade.get("feedback", ""),
        "releasedAt": grade.get("releasedAt"),
    }
    if grade.get("latePenalty") is not None:
        out["rawMarks"] = grade.get("rawMarks")
        out["latePenalty"] = grade.get("latePenalty")
    if not for_student:
        out["updatedAt"] = grade.get("updatedAt")
    return out
