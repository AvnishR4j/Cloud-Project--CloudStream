"""Telegram bot: link an account, submit a PDF from the chat, check what's pending.

Webhook flow: Telegram -> API Gateway (public route, secret header checked here) -> this Lambda.
A PDF sent to the bot is written to the same S3 incoming path as a web upload, so it goes through the
same pipeline and gets the same receipt and ledger entry.
"""
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone


from cloudstream import auth, cloud, config, db, deadlines, ids, students
from cloudstream import telegram as tg
from cloudstream.http import ApiError, body, ok, router

log = logging.getLogger()
log.setLevel(logging.INFO)

LINK_TTL_MINUTES = 15


# ------------------------------------------------------------------------------------------ web route

def create_link(event):
    c = auth.caller(event)
    if not tg.bot_username():
        raise ApiError(409, "telegram_off", "Telegram isn't set up for this deployment yet.")
    code = secrets.token_urlsafe(9)[:12].replace("-", "x").replace("_", "y")
    expires = (datetime.now(timezone.utc) + timedelta(minutes=LINK_TTL_MINUTES)).isoformat(timespec="seconds")
    db.users().update({"userId": c.sub}, set={"telegramLinkCode": code, "telegramLinkExpires": expires})
    payload = f"{c.sub}_{code}"  # 49 chars; Telegram allows up to 64 of [A-Za-z0-9_-]
    return {
        "deepLink": f"https://t.me/{tg.bot_username()}?start={payload}",
        "botUsername": tg.bot_username(),
        "expiresAt": expires,
    }


def unlink(event):
    c = auth.caller(event)
    db.users().update({"userId": c.sub}, remove=["telegramChatId", "telegramPendingFile"])
    return {"linked": False}


# ------------------------------------------------------------------------------------------ webhook

def _user_by_chat(chat_id: str):
    items = db.users().query(chat_id, index="byTelegramChat")
    return items[0] if items else None


HELP = (
    "<b>CloudStream bot</b>\n"
    "Send me a PDF to submit it.\n"
    "/pending  what you still need to submit\n"
    "/stop  unlink this chat"
)


def _handle_start(chat_id: str, arg: str):
    if not arg or "_" not in arg:
        existing = _user_by_chat(chat_id)
        if existing:
            return tg.send(chat_id, f"You're linked as <b>{tg.esc(existing.get('name', ''))}</b>.\n\n{HELP}")
        return tg.send(chat_id, "Open CloudStream, go to <b>Profile</b> and tap <b>Connect Telegram</b> to link this chat.")
    user_id, code = arg.rsplit("_", 1)
    user = db.get(db.users(), {"userId": user_id}, consistent=True)
    valid = (
        user
        and user.get("telegramLinkCode")
        and hmac.compare_digest(str(user["telegramLinkCode"]), code)
        and user.get("telegramLinkExpires", "") > datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    if not valid:
        return tg.send(chat_id, "That link has expired. Make a new one from your CloudStream profile.")
    db.users().update(
        {"userId": user["userId"]}, set={"telegramChatId": chat_id}, remove=["telegramLinkCode", "telegramLinkExpires"]
    )
    tg.send(chat_id, f"Linked to CloudStream as <b>{tg.esc(user.get('name', ''))}</b>.\n\n{HELP}")


def _handle_pending(chat_id: str, user):
    rows = [a for a in students.open_for(user["userId"]) if not a["submitted"]]
    if not rows:
        return tg.send(chat_id, "Nothing pending. You're all caught up.")
    now = ids.now_iso()
    lines = [f"• <b>{tg.esc(a['title'])}</b>\n  due {deadlines.ist_label(a['dueAt'])} IST ({deadlines.time_left(a['dueAt'], now)})" for a in rows]
    tg.send(chat_id, "<b>Still to submit</b>\n" + "\n".join(lines) + "\n\nSend a PDF here to submit.")


def _submit(chat_id: str, user, assignment, file_id: str, file_name: str):
    try:
        data = tg.download(file_id, config.MAX_UPLOAD_BYTES)
    except ValueError:
        return tg.send(chat_id, "That file is larger than the 10 MB limit.")
    if not data[:1024].lstrip().startswith(b"%PDF"):
        return tg.send(chat_id, "That doesn't look like a PDF. Please send a PDF file.")
    counter = db.submissions().update(
        {"assignmentId": assignment["assignmentId"], "sk": ids.counter_sk(user["userId"])}, add={"nextVersion": 1}
    )
    version = int(counter["nextVersion"])
    key = ids.submission_key(assignment["classId"], assignment["assignmentId"], user["userId"], version)
    cloud.put_blob(
        config.INCOMING_BUCKET, key, data, "application/pdf",
        metadata={"channel": "telegram", "original-name": file_name[:100].encode("ascii", "ignore").decode()},
    )
    tg.send(chat_id, f"Received for <b>{tg.esc(assignment['title'])}</b> (v{version}). Checking it now; your receipt follows in a few seconds.")


def _handle_document(chat_id: str, user, doc):
    name = doc.get("file_name", "file.pdf")
    if doc.get("mime_type") != "application/pdf" and not name.lower().endswith(".pdf"):
        return tg.send(chat_id, "Please send a PDF. Other file types can't be submitted.")
    if int(doc.get("file_size", 0)) > config.MAX_UPLOAD_BYTES:
        return tg.send(chat_id, "That file is larger than the 10 MB limit.")
    options = students.open_for(user["userId"])
    if not options:
        return tg.send(chat_id, "There's nothing open to submit right now.")
    if len(options) == 1:
        return _submit(chat_id, user, options[0], doc["file_id"], name)
    db.users().update(
        {"userId": user["userId"]},
        set={"telegramPendingFile": {"fileId": doc["file_id"], "fileName": name, "at": ids.now_iso()}},
    )
    buttons = [[{"text": ("✓ " if a["submitted"] else "") + a["title"][:50], "callback_data": f"sub:{a['assignmentId']}"}] for a in options[:8]]
    tg.send(chat_id, "Which assignment is this for?", buttons)


def _handle_callback(cb):
    chat_id = str(cb["message"]["chat"]["id"])
    user = _user_by_chat(chat_id)
    try:
        tg.call("answerCallbackQuery", {"callback_query_id": cb["id"]})
    except tg.TelegramUnavailable:
        pass
    data = cb.get("data", "")
    if not user or not data.startswith("sub:"):
        return
    pending = user.get("telegramPendingFile")
    if not pending:
        return tg.send(chat_id, "I no longer have that file. Please send it again.")
    assignment = db.get_assignment(data[4:])
    if not assignment or assignment["assignmentId"] not in {a["assignmentId"] for a in students.open_for(user["userId"])}:
        return tg.send(chat_id, "That assignment is no longer open.")
    db.users().update({"userId": user["userId"]}, remove=["telegramPendingFile"])
    _submit(chat_id, user, assignment, pending["fileId"], pending.get("fileName", "file.pdf"))


def handle_update(update):
    if "callback_query" in update:
        return _handle_callback(update["callback_query"])
    msg = update.get("message") or {}
    if not msg or msg.get("chat", {}).get("type") != "private":
        return
    chat_id = str(msg["chat"]["id"])
    text = (msg.get("text") or "").strip()
    if text.startswith("/start"):
        return _handle_start(chat_id, text[len("/start"):].strip())
    user = _user_by_chat(chat_id)
    if not user:
        return tg.send(chat_id, "This chat isn't linked yet. Open CloudStream, go to <b>Profile</b> and tap <b>Connect Telegram</b>.")
    if text.startswith("/pending"):
        return _handle_pending(chat_id, user)
    if text.startswith("/stop"):
        db.users().update({"userId": user["userId"]}, remove=["telegramChatId", "telegramPendingFile"])
        return tg.send(chat_id, "Unlinked. You won't get messages here any more.")
    if msg.get("document"):
        return _handle_document(chat_id, user, msg["document"])
    tg.send(chat_id, HELP)


def webhook(event):
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    try:
        expected = tg.webhook_secret()
    except tg.TelegramUnavailable:
        return ok({"ignored": True})
    if not hmac.compare_digest(headers.get("x-telegram-bot-api-secret-token", ""), expected):
        raise ApiError(403, "forbidden", "Bad secret")
    try:
        handle_update(body(event))
    except Exception:  # noqa: BLE001 - always 200 so Telegram doesn't retry forever
        log.exception("Telegram update failed")
    return ok({"handled": True})


handler = router(
    {
        "POST /telegram/link": create_link,
        "POST /telegram/unlink": unlink,
        "POST /telegram/webhook": webhook,
    }
)

