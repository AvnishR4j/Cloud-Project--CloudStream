"""Users and classes: profile, create class, join class, roster."""
import os


from cloudstream import auth, db, ids
from cloudstream.http import bad_request, conflict, not_found, path, router, body


def get_me(event):
    c = auth.caller(event)
    user = db.get(db.users(), {"userId": c.sub}) or {}
    if not user.get("calendarToken"):
        token = ids.new_id() + ids.new_id()
        db.users().update(
            {"userId": c.sub}, set={"calendarToken": token},
            init={"email": c.email, "name": c.name, "role": "teacher" if c.is_teacher else "student"},
        )
        user["calendarToken"] = token
    domain = event.get("requestContext", {}).get("domainName", "")
    memberships = db.members().query(c.sub, index="byUser")
    classes = []
    for m in memberships:
        cls = db.get(db.classes(), {"classId": m["classId"]})
        if cls:
            entry = {"classId": cls["classId"], "name": cls["name"], "role": m.get("role", "student")}
            if c.is_teacher and cls.get("teacherId") == c.sub:
                entry["joinCode"] = cls.get("joinCode")
            classes.append(entry)
    return {
        "userId": c.sub,
        "name": user.get("name") or c.name,
        "email": user.get("email") or c.email,
        "role": "teacher" if c.is_teacher else "student",
        "telegramLinked": bool(user.get("telegramChatId")),
        "telegramAvailable": bool(os.environ.get("TELEGRAM_BOT_USERNAME")),
        "calendarUrl": f"https://{domain}/calendar/{user['calendarToken']}.ics" if domain else "",
        "classes": sorted(classes, key=lambda x: x["name"]),
    }


def create_class(event):
    c = auth.caller(event)
    auth.require_teacher(c)
    data = body(event)
    name = str(data.get("name", "")).strip()
    if not 2 <= len(name) <= 80:
        raise bad_request("Class name must be 2 to 80 characters.")
    class_id = ids.new_id()
    join_code = ids.new_join_code()
    db.classes().put(
        {"classId": class_id, "name": name, "teacherId": c.sub, "joinCode": join_code, "createdAt": ids.now_iso()}
    )
    db.members().put(
        {"classId": class_id, "userId": c.sub, "role": "teacher", "name": c.name, "email": c.email, "joinedAt": ids.now_iso()}
    )
    return {"classId": class_id, "name": name, "joinCode": join_code}


def join_class(event):
    c = auth.caller(event)
    code = str(body(event).get("joinCode", "")).strip().upper()
    if len(code) != 6:
        raise bad_request("Join codes are 6 characters long.")
    found = db.classes().query(code, index="byJoinCode")
    if not found:
        raise not_found("No class matches that code. Check it with your teacher.")
    class_id = found[0]["classId"]
    if db.get_membership(class_id, c.sub):
        raise conflict("You are already in this class.")
    user = db.get(db.users(), {"userId": c.sub}) or {}
    db.members().put(
        {
            "classId": class_id,
            "userId": c.sub,
            "role": "teacher" if c.is_teacher else "student",
            "name": user.get("name") or c.name,
            "email": user.get("email") or c.email,
            "joinedAt": ids.now_iso(),
        }
    )
    cls = db.get(db.classes(), {"classId": class_id})
    return {"classId": class_id, "name": cls["name"] if cls else ""}


def list_members(event):
    c = auth.caller(event)
    class_id = path(event, "classId")
    auth.require_class_teacher(c, class_id)
    roster = db.class_roster(class_id)
    return [
        {"userId": m["userId"], "name": m.get("name", ""), "email": m.get("email", ""), "role": m.get("role", "student")}
        for m in sorted(roster, key=lambda m: m.get("name", ""))
    ]


handler = router(
    {
        "GET /me": get_me,
        "POST /classes": create_class,
        "POST /classes/join": join_class,
        "GET /classes/{classId}/members": list_members,
    }
)
