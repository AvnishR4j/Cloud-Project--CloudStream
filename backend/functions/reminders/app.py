"""Deadline reminders by Telegram and email.

Runs hourly from EventBridge Scheduler: for each assignment due within 24 hours (and again within
1 hour), message every student who hasn't submitted yet. Each window is sent once per assignment.
Teachers can also send a reminder right away from the dashboard (POST /assignments/{id}/remind).
"""
import logging
from datetime import datetime, timedelta, timezone

from cloudstream import auth, cloud, config, db, deadlines, ids, subs
from cloudstream import telegram as tg
from cloudstream.http import ApiError, path, router

log = logging.getLogger()
log.setLevel(logging.INFO)

WINDOWS = (("1h", timedelta(hours=1)), ("24h", timedelta(hours=24)))
MANUAL_COOLDOWN = timedelta(minutes=10)


def pending_students(assignment):
    grouped = subs.group_by_student(subs.load_assignment_items(assignment["assignmentId"]))
    out = []
    for m in db.class_roster(assignment["classId"]):
        if m.get("role") != "student":
            continue
        latest = (grouped.get(m["userId"]) or {}).get("latest")
        if not latest or latest.get("pipelineStatus") == "REJECTED":
            out.append(m)
    return out


def remind(assignment, reason: str):
    now = ids.now_iso()
    due = deadlines.ist_label(assignment["dueAt"])
    left = deadlines.time_left(assignment["dueAt"], now)
    link = f"{config.APP_URL.rstrip('/')}/s/a/{assignment['assignmentId']}"
    counts = {"students": 0, "telegram": 0, "email": 0}
    for m in pending_students(assignment):
        counts["students"] += 1
        user = db.get(db.users(), {"userId": m["userId"]}) or {}
        text = (
            f"⏰ <b>{tg.esc(assignment['title'])}</b> is due {due} IST ({left}).\n"
            f"You haven't submitted yet. Send the PDF here, or upload at {link}"
        )
        if tg.try_send(user.get("telegramChatId"), text):
            counts["telegram"] += 1
        if config.SENDER_EMAIL and m.get("email"):
            try:
                cloud.send_email(
                    m["email"], f"Reminder: {assignment['title']} is due {due} IST",
                    f"Hi {m.get('name', '')},\n\n\"{assignment['title']}\" is due {due} IST ({left}) "
                    f"and we haven't received your submission yet.\n\nSubmit here: {link}\n\n({reason})",
                )
                counts["email"] += 1
            except cloud.MailError:
                log.exception("Reminder email failed for %s", m.get("email"))
    return counts


def scheduled(_event, _context):
    now = datetime.now(timezone.utc)
    sent = []
    for a in db.assignments().scan():  # small table; a scan is fine at class scale
        due = deadlines.parse_iso(a["dueAt"])
        if due <= now:
            continue
        already = set(a.get("remindersSent") or [])
        for name, window in WINDOWS:
            if due - now <= window and name not in already:
                counts = remind(a, f"automatic {name} reminder")
                # Mark this window and any wider one as done, so a 1 h reminder never triggers a 24 h one later.
                done = {n for n, w in WINDOWS if w >= window}
                db.assignments().update(
                    {"classId": a["classId"], "assignmentId": a["assignmentId"]},
                    set={"remindersSent": sorted(already | done)},
                )
                sent.append({"assignmentId": a["assignmentId"], "window": name, **counts})
                break
    log.info("Reminders sent: %s", sent)
    return {"sent": sent}


def remind_now(event):
    c = auth.caller(event)
    a = auth.load_assignment_for(c, path(event, "assignmentId"), teacher_only=True)
    last = a.get("lastManualReminderAt")
    if last and deadlines.parse_iso(last) > datetime.now(timezone.utc) - MANUAL_COOLDOWN:
        raise ApiError(429, "too_soon", "A reminder was sent less than 10 minutes ago.")
    counts = remind(a, "sent by your teacher")
    db.assignments().update(
        {"classId": a["classId"], "assignmentId": a["assignmentId"]}, set={"lastManualReminderAt": ids.now_iso()}
    )
    return counts


_api = router({"POST /assignments/{assignmentId}/remind": remind_now})


def handler(event, context):
    if "routeKey" in event:
        return _api(event, context)
    return scheduled(event, context)
