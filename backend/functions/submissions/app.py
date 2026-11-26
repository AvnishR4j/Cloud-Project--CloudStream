"""Submissions: upload URLs, my versions, teacher roster view, secure downloads."""
from cloudstream import auth, cloud, config, db, deadlines, ids, subs
from cloudstream.http import ApiError, bad_request, conflict, forbidden, not_found, path, router

ARCHIVED_STATES = {"CHECKED", "RECORDED", "ANALYSED"}


def create_upload_url(event):
    c = auth.caller(event)
    assignment = auth.load_assignment_for(c, path(event, "assignmentId"))
    membership = db.get_membership(assignment["classId"], c.sub)
    if not membership or membership.get("role") != "student":
        raise forbidden("Only students in this class can submit.")
    if not deadlines.submissions_open(
        ids.now_iso(), assignment["dueAt"], int(assignment.get("graceMinutes", 0)), bool(assignment.get("allowLate", True))
    ):
        raise ApiError(403, "deadline_passed", "The deadline has passed and late submissions are not accepted.")

    counter = db.submissions().update(
        {"assignmentId": assignment["assignmentId"], "sk": ids.counter_sk(c.sub)}, add={"nextVersion": 1}
    )
    version = int(counter["nextVersion"])
    if version > 50:
        raise bad_request("You have reached the limit of 50 uploads for this assignment.")
    key = ids.submission_key(assignment["classId"], assignment["assignmentId"], c.sub, version)

    post = cloud.presign_upload(
        config.INCOMING_BUCKET, key, config.MIN_UPLOAD_BYTES, config.MAX_UPLOAD_BYTES,
        config.UPLOAD_URL_TTL_SECONDS, "application/pdf",
    )
    return {
        "key": key,
        "method": post["method"],
        "url": post["url"],
        "fields": post["fields"],
        "headers": post["headers"],
        "version": version,
        "maxBytes": config.MAX_UPLOAD_BYTES,
        "expiresIn": config.UPLOAD_URL_TTL_SECONDS,
    }


def my_submissions(event):
    c = auth.caller(event)
    assignment = auth.load_assignment_for(c, path(event, "assignmentId"))
    grouped = subs.group_by_student(subs.load_assignment_items(assignment["assignmentId"], c.sub))
    mine = grouped.get(c.sub, {"versions": [], "latest": None, "grade": None})
    return {
        "versions": [subs.public_version(v, for_student=True) for v in mine["versions"]],
        "latestVersion": int(mine["latest"]["version"]) if mine["latest"] else None,
        "grade": subs.public_grade(mine["grade"], for_student=True),
    }


def roster_submissions(event):
    c = auth.caller(event)
    assignment = auth.load_assignment_for(c, path(event, "assignmentId"), teacher_only=True)
    grouped = subs.group_by_student(subs.load_assignment_items(assignment["assignmentId"]))
    rows = []
    for m in db.class_roster(assignment["classId"]):
        if m.get("role") != "student":
            continue
        entry = grouped.get(m["userId"], {"versions": [], "latest": None, "grade": None})
        latest = entry["latest"]
        rows.append({
            "studentId": m["userId"],
            "name": m.get("name", ""),
            "email": m.get("email", ""),
            "latest": subs.public_version(latest) if latest else None,
            "versions": [subs.public_version(v) for v in entry["versions"]],
            "grade": subs.public_grade(entry["grade"], for_student=False),
        })
    return {"assignmentId": assignment["assignmentId"], "rows": rows}


def download_url(event):
    c = auth.caller(event)
    assignment_id = path(event, "assignmentId")
    student_id = path(event, "studentId")
    try:
        version = int(path(event, "version"))
    except ValueError as exc:
        raise bad_request("Version must be a number.") from exc

    assignment = auth.load_assignment_for(c, assignment_id)
    if c.sub != student_id:
        auth.require_class_teacher(c, assignment["classId"])

    item = db.get(db.submissions(), {"assignmentId": assignment_id, "sk": ids.version_sk(student_id, version)})
    if not item:
        raise not_found("That submission doesn't exist.")
    if item.get("pipelineStatus") not in ARCHIVED_STATES:
        raise conflict("This file is still being checked. Try again in a few seconds.")

    url = cloud.presign_download(
        config.ARCHIVE_BUCKET, item["archiveKey"], config.DOWNLOAD_URL_TTL_SECONDS,
        f"submission-v{version:03d}.pdf", "application/pdf", inline=True,
    )
    return {"url": url, "expiresIn": config.DOWNLOAD_URL_TTL_SECONDS}


handler = router(
    {
        "POST /assignments/{assignmentId}/upload-url": create_upload_url,
        "GET /assignments/{assignmentId}/my-submissions": my_submissions,
        "GET /assignments/{assignmentId}/submissions": roster_submissions,
        "GET /submissions/{assignmentId}/{studentId}/{version}/file": download_url,
    }
)
