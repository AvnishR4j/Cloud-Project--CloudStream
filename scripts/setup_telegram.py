"""Connect a Telegram bot to a deployed stack.

1. In Telegram, talk to @BotFather, send /newbot, and copy the token it gives you.
2. Run:  python scripts/setup_telegram.py --stack cloudstream --token 123456:ABC...
3. Redeploy with the bot's username so the web app shows "Connect Telegram":
      sam deploy --parameter-overrides TelegramBotUsername=<name printed below>

The token and a random webhook secret are stored as SecureString parameters in SSM Parameter Store.
Telegram sends that secret with every webhook call, and the Lambda rejects calls without it.
"""
import argparse
import json
import secrets
import urllib.request

import boto3

from stack import outputs


def tg(token: str, method: str, payload: dict) -> dict:
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read())
    if not data.get("ok"):
        raise SystemExit(f"Telegram {method} failed: {data}")
    return data["result"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stack", default="cloudstream")
    ap.add_argument("--token", required=True, help="Bot token from @BotFather")
    args = ap.parse_args()

    me = tg(args.token, "getMe", {})
    secret = secrets.token_urlsafe(32)
    ssm = boto3.client("ssm")
    ssm.put_parameter(Name="/cloudstream/telegram-bot-token", Value=args.token, Type="SecureString", Overwrite=True)
    ssm.put_parameter(Name="/cloudstream/telegram-webhook-secret", Value=secret, Type="SecureString", Overwrite=True)

    url = outputs(args.stack)["TelegramWebhookUrl"]
    tg(args.token, "setWebhook", {"url": url, "secret_token": secret, "allowed_updates": ["message", "callback_query"],
                                  "drop_pending_updates": True})
    tg(args.token, "setMyCommands", {"commands": [
        {"command": "pending", "description": "What I still need to submit"},
        {"command": "help", "description": "How to submit with this bot"},
        {"command": "stop", "description": "Unlink this chat"},
    ]})
    tg(args.token, "setMyDescription", {"description": "Submit CloudStream assignments by sending a PDF. You get a verifiable receipt."})

    print(f"Bot @{me['username']} is connected to {url}")
    print(f"Now run: sam deploy --parameter-overrides TelegramBotUsername={me['username']}")


if __name__ == "__main__":
    main()
