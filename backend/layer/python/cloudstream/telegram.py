"""Minimal Telegram Bot API client. The bot token lives in SSM Parameter Store, never in code."""
import json
import logging
import os
import urllib.error
import urllib.request
from functools import lru_cache
from typing import Any, Dict, Optional

log = logging.getLogger()


class TelegramUnavailable(Exception):
    pass


@lru_cache(maxsize=None)
def _param(name: str) -> str:
    from . import cloud

    return cloud.secret(name)


def token() -> str:
    try:
        return _param(os.environ.get("TELEGRAM_TOKEN_PARAM", "/cloudstream/telegram-bot-token"))
    except Exception as exc:  # noqa: BLE001 - missing parameter means Telegram is not set up
        raise TelegramUnavailable("Telegram bot token is not configured") from exc


def webhook_secret() -> str:
    try:
        return _param(os.environ.get("TELEGRAM_SECRET_PARAM", "/cloudstream/telegram-webhook-secret"))
    except Exception as exc:  # noqa: BLE001
        raise TelegramUnavailable("Telegram webhook secret is not configured") from exc


def bot_username() -> str:
    return os.environ.get("TELEGRAM_BOT_USERNAME", "")


def call(method: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    url = f"https://api.telegram.org/bot{token()}/{method}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 - fixed https endpoint
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        log.error("Telegram %s failed: %s %s", method, exc.code, body)
        raise TelegramUnavailable(f"Telegram {method} failed ({exc.code})") from exc
    except urllib.error.URLError as exc:
        raise TelegramUnavailable(f"Telegram unreachable: {exc}") from exc
    if not data.get("ok"):
        raise TelegramUnavailable(data.get("description", "Telegram error"))
    return data["result"]


def send(chat_id: str, text: str, buttons: Optional[list] = None) -> None:
    payload: Dict[str, Any] = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": buttons}
    call("sendMessage", payload)


def try_send(chat_id: Optional[str], text: str) -> bool:
    """Send if possible; never raise (used for receipts and reminders)."""
    if not chat_id:
        return False
    try:
        send(chat_id, text)
        return True
    except TelegramUnavailable:
        return False


def download(file_id: str, max_bytes: int) -> bytes:
    info = call("getFile", {"file_id": file_id})
    if int(info.get("file_size", 0)) > max_bytes:
        raise ValueError("too_large")
    url = f"https://api.telegram.org/file/bot{token()}/{info['file_path']}"
    with urllib.request.urlopen(url, timeout=30) as resp:  # noqa: S310 - fixed https endpoint
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("too_large")
    return data


def esc(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
