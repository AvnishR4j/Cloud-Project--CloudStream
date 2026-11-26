"""Class insights: patterns across the whole class, drawn from the per-submission AI drafts."""

from cloudstream import ai, auth, db, ids, subs
from cloudstream.http import ApiError, path, router

MIN_SUBMISSIONS = 2


def _latest(assignment_id: str):
    items = db.insights().query(assignment_id, desc=True, limit=1)
    return items[0] if items else None


def get_insights(event):
    c = auth.caller(event)
    assignment = auth.load_assignment_for(c, path(event, "assignmentId"), teacher_only=True)
    return _latest(assignment["assignmentId"])


def generate(event):
    c = auth.caller(event)
    assignment = auth.load_assignment_for(c, path(event, "assignmentId"), teacher_only=True)
    if not ai.enabled():
        raise ApiError(409, "ai_off", "AI is switched off for this deployment, so insights can't be generated.")
    grouped = subs.group_by_student(subs.load_assignment_items(assignment["assignmentId"]))
    notes = []
    for entry in grouped.values():
        latest = entry["latest"]
        draft = ((latest or {}).get("ai") or {}).get("draft")
        if latest and latest.get("pipelineStatus") != "REJECTED" and draft:
            notes.append(draft)
    if len(notes) < MIN_SUBMISSIONS:
        raise ApiError(409, "too_few", f"Insights need at least {MIN_SUBMISSIONS} analysed submissions. Right now there are {len(notes)}.")
    try:
        result = ai.insights(assignment, notes)
    except (ai.AiUnavailable, ValueError) as exc:
        raise ApiError(503, "ai_unavailable", "The AI service didn't respond. Please try again in a minute.") from exc
    item = {"assignmentId": assignment["assignmentId"], "generatedAt": ids.now_iso(), "generatedBy": c.sub, **result}
    db.insights().put(item)
    return item


handler = router(
    {
        "GET /assignments/{assignmentId}/insights": get_insights,
        "POST /assignments/{assignmentId}/insights": generate,
    }
)
