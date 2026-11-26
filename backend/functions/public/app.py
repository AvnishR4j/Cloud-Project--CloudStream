"""Public, unauthenticated routes: receipt verification and personal calendar feeds.

The verify page hashes the file in the browser; this endpoint only returns the ledger record and
whether the class's hash chain is intact. Names are masked.
"""
import re


from cloudstream import db, ledger, students
from cloudstream.http import not_found, path, raw, router

RECEIPT_RE = re.compile(r"^CS-[0-9A-Z]{4}-[0-9A-Z]{4}$")


def mask_name(name: str) -> str:
    parts = [p for p in name.split() if p]
    if not parts:
        return "Student"
    first = parts[0]
    masked = first[0] + "***" + (first[-1] if len(first) > 2 else "")
    if len(parts) > 1:
        masked += f" {parts[-1][0]}."
    return masked


def verify_receipt(event):
    receipt_id = path(event, "receiptId").strip().upper()
    if not RECEIPT_RE.match(receipt_id):
        raise not_found("That doesn't look like a CloudStream receipt ID (format CS-XXXX-XXXX).")
    entry = ledger.find_by_receipt(receipt_id)
    if not entry:
        raise not_found("No submission has this receipt ID.")

    chain = ledger.verify_chain(ledger.load_chain(entry["classId"]))
    entry_ok = ledger.entry_hash(entry["prevHash"], entry) == entry["entryHash"]

    assignment = db.get(db.assignments(), {"classId": entry["classId"], "assignmentId": entry["assignmentId"]}) or {}
    member = db.get_membership(entry["classId"], entry["studentId"]) or {}
    cls = db.get(db.classes(), {"classId": entry["classId"]}) or {}
    return {
        "receiptId": receipt_id,
        "receivedAt": entry["receivedAt"],
        "fileSha256": entry["fileSha256"],
        "ledgerSeq": int(entry["seq"]),
        "entryHash": entry["entryHash"],
        "entryValid": entry_ok,
        "chain": {"intact": chain["intact"], "length": chain["length"]},
        "assignmentTitle": assignment.get("title", ""),
        "className": cls.get("name", ""),
        "student": mask_name(member.get("name", "")),
    }


def _ics_time(iso: str) -> str:
    from cloudstream.deadlines import parse_iso

    return parse_iso(iso).strftime("%Y%m%dT%H%M%SZ")


def _ics_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def calendar_feed(event):
    """iCalendar feed of a user's deadlines. The unguessable token in the URL is the only credential."""
    token = path(event, "token").removesuffix(".ics")
    if not re.fullmatch(r"[0-9a-f]{24}", token):
        raise not_found("Calendar not found.")
    users = db.users().query(token, index="byCalendarToken")
    if not users:
        raise not_found("Calendar not found.")
    user = users[0]
    from cloudstream.ids import now_iso

    stamp = _ics_time(now_iso())
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//CloudStream//Deadlines//EN", "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH", "X-WR-CALNAME:CloudStream deadlines", "X-PUBLISHED-TTL:PT1H",
    ]
    for a in students.assignments_of(user["userId"]):
        due = _ics_time(a["dueAt"])
        lines += [
            "BEGIN:VEVENT",
            f"UID:{a['assignmentId']}@cloudstream",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{due}",
            f"DTEND:{due}",
            f"SUMMARY:{_ics_text('Due: ' + a['title'])}",
            f"DESCRIPTION:{_ics_text((a.get('instructions') or '')[:500])}",
            "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-PT24H", f"DESCRIPTION:{_ics_text(a['title'] + ' is due tomorrow')}", "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return raw("\r\n".join(lines) + "\r\n", "text/calendar; charset=utf-8",
               headers={"Content-Disposition": 'inline; filename="cloudstream.ics"', "Cache-Control": "max-age=900"})


handler = router({
    "GET /verify/{receiptId}": verify_receipt,
    "GET /calendar/{token}": calendar_feed,
})
