"""Assignments: list, create, read, edit."""
from typing import Any, Dict


from cloudstream import auth, db, deadlines, ids, subs
from cloudstream.http import bad_request, body, path, router

EDITABLE = ("title", "instructions", "dueAt", "graceMinutes", "allowLate", "latePenaltyPercent", "maxMarks", "rubric")


def _clean(data: Dict[str, Any], partial: bool = False) -> Dict[str, Any]:
    out: Dict[str, Any] = {}

    if not partial or "title" in data:
        title = str(data.get("title", "")).strip()
        if not 3 <= len(title) <= 120:
            raise bad_request("Title must be 3 to 120 characters.")
        out["title"] = title

    if not partial or "instructions" in data:
        instructions = str(data.get("instructions", "")).strip()
        if len(instructions) > 5000:
            raise bad_request("Instructions can be at most 5,000 characters.")
        out["instructions"] = instructions

    if not partial or "dueAt" in data:
        try:
            due = deadlines.parse_iso(str(data.get("dueAt", "")))
        except ValueError as exc:
            raise bad_request("Deadline must be a date and time.") from exc
        out["dueAt"] = due.isoformat(timespec="seconds").replace("+00:00", "Z")

    if not partial or "graceMinutes" in data:
        grace = int(data.get("graceMinutes", 0) or 0)
        if not 0 <= grace <= 1440:
            raise bad_request("Grace period must be between 0 and 1,440 minutes.")
        out["graceMinutes"] = grace

    if not partial or "allowLate" in data:
        out["allowLate"] = bool(data.get("allowLate", True))

    if not partial or "latePenaltyPercent" in data:
        try:
            penalty = int(data.get("latePenaltyPercent", 0) or 0)
        except (TypeError, ValueError) as exc:
            raise bad_request("Late penalty must be a whole number from 0 to 100.") from exc
        if not 0 <= penalty <= 100:
            raise bad_request("Late penalty must be between 0 and 100 percent.")
        out["latePenaltyPercent"] = penalty

    if not partial or "maxMarks" in data:
        max_marks = int(data.get("maxMarks", 10) or 10)
        if not 1 <= max_marks <= 1000:
            raise bad_request("Maximum marks must be between 1 and 1,000.")
        out["maxMarks"] = max_marks

    if not partial or "rubric" in data:
        rubric = data.get("rubric") or []
        if not isinstance(rubric, list) or len(rubric) > 10:
            raise bad_request("A rubric can have at most 10 criteria.")
        clean = []
        for row in rubric:
            criterion = str(row.get("criterion", "")).strip()
            if not criterion:
                raise bad_request("Every rubric row needs a criterion name.")
            clean.append({
                "criterion": criterion[:120],
                "marks": int(row.get("marks", 0) or 0),
                "description": str(row.get("description", "")).strip()[:500],
            })
        if clean and "maxMarks" in out and sum(r["marks"] for r in clean) != out["maxMarks"]:
            raise bad_request("Rubric marks must add up to the maximum marks.")
        out["rubric"] = clean

    return out


def _student_summary(assignment: Dict[str, Any], student_id: str) -> Dict[str, Any]:
    grouped = subs.group_by_student(subs.load_assignment_items(assignment["assignmentId"], student_id))
    mine = grouped.get(student_id)
    latest = mine["latest"] if mine else None
    return {
        "submitted": bool(latest and latest.get("pipelineStatus") != "REJECTED"),
        "latest": subs.public_version(latest, for_student=True) if latest else None,
        "grade": subs.public_grade(mine["grade"], for_student=True) if mine else None,
    }


def _teacher_summary(assignment: Dict[str, Any], roster_size: int) -> Dict[str, Any]:
    grouped = subs.group_by_student(subs.load_assignment_items(assignment["assignmentId"]))
    submitted = late = flagged = graded = 0
    for entry in grouped.values():
        latest = entry["latest"]
        if latest and latest.get("pipelineStatus") != "REJECTED":
            submitted += 1
            late += 1 if latest.get("late") else 0
            ai = latest.get("ai") or {}
            sim = latest.get("similarity") or {}
            if (ai.get("injection") or {}).get("flag") or sim.get("level") == "flag":
                flagged += 1
        if entry["grade"] and entry["grade"].get("releasedAt"):
            graded += 1
    return {
        "students": roster_size,
        "submitted": submitted,
        "pending": max(0, roster_size - submitted),
        "late": late,
        "flagged": flagged,
        "graded": graded,
    }


def _public(assignment: Dict[str, Any]) -> Dict[str, Any]:
    keys = ("assignmentId", "classId", "title", "instructions", "dueAt", "graceMinutes", "allowLate",
            "latePenaltyPercent", "maxMarks", "rubric", "createdAt")
    return {k: assignment[k] for k in keys if k in assignment}


def list_assignments(event):
    c = auth.caller(event)
    class_id = path(event, "classId")
    auth.require_member(c, class_id)
    items = db.assignments().query(class_id)
    items.sort(key=lambda a: a["dueAt"])
    is_class_teacher = c.is_teacher and (db.get(db.classes(), {"classId": class_id}) or {}).get("teacherId") == c.sub
    out = []
    if is_class_teacher:
        roster_size = len([m for m in db.class_roster(class_id) if m.get("role") == "student"])
        for a in items:
            out.append({**_public(a), "progress": _teacher_summary(a, roster_size)})
    else:
        for a in items:
            out.append({**_public(a), "mine": _student_summary(a, c.sub)})
    return out


def create_assignment(event):
    c = auth.caller(event)
    class_id = path(event, "classId")
    auth.require_class_teacher(c, class_id)
    data = _clean(body(event))
    if deadlines.parse_iso(data["dueAt"]) <= deadlines.parse_iso(ids.now_iso()):
        raise bad_request("The deadline must be in the future.")
    item = {
        "classId": class_id,
        "assignmentId": ids.new_id(),
        **data,
        "createdBy": c.sub,
        "createdAt": ids.now_iso(),
    }
    db.assignments().put(item)
    return _public(item)


def get_assignment(event):
    c = auth.caller(event)
    assignment = auth.load_assignment_for(c, path(event, "assignmentId"))
    out = _public(assignment)
    cls = db.get(db.classes(), {"classId": assignment["classId"]}) or {}
    if c.is_teacher and cls.get("teacherId") == c.sub:
        roster_size = len([m for m in db.class_roster(assignment["classId"]) if m.get("role") == "student"])
        out["progress"] = _teacher_summary(assignment, roster_size)
    else:
        out["mine"] = _student_summary(assignment, c.sub)
    out["className"] = cls.get("name", "")
    return out


def update_assignment(event):
    c = auth.caller(event)
    assignment = auth.load_assignment_for(c, path(event, "assignmentId"), teacher_only=True)
    changes = _clean(body(event), partial=True)
    if "rubric" in changes and "maxMarks" not in changes and changes["rubric"]:
        if sum(r["marks"] for r in changes["rubric"]) != int(assignment["maxMarks"]):
            raise bad_request("Rubric marks must add up to the maximum marks.")
    if not changes:
        return _public(assignment)
    assignment.update(changes)
    assignment["updatedAt"] = ids.now_iso()
    db.assignments().put(assignment)
    return _public(assignment)


handler = router(
    {
        "GET /classes/{classId}/assignments": list_assignments,
        "POST /classes/{classId}/assignments": create_assignment,
        "GET /assignments/{assignmentId}": get_assignment,
        "PATCH /assignments/{assignmentId}": update_assignment,
    }
)
