"""Sign-up and sign-in for deployments without Cognito (the Azure build).

Passwords are stored as salted scrypt hashes. Sign-in returns an HS256 JWT that the Azure HTTP adapter
verifies on every other route. Teachers are the emails listed in TEACHER_EMAILS (checked at sign-up);
everyone else becomes a student. On AWS this function is simply not deployed (Cognito does this job).
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import time

import jwt

import logging

from cloudstream import cloud, db, ids
from cloudstream.http import ApiError, bad_request, body, router

log = logging.getLogger()

TOKEN_TTL_SECONDS = 8 * 3600
CODE_TTL_SECONDS = 15 * 60
CODE_MAX_TRIES = 5
RESEND_AFTER_SECONDS = 30
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1, "dklen": 32}


def _secret() -> str:
    value = os.environ.get("JWT_SECRET", "")
    if len(value) < 32:
        raise ApiError(500, "internal", "Sign-in is not configured on this deployment.")
    return value


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_b64, digest_b64 = stored.split("$")
        expected = base64.b64decode(digest_b64)
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), **_SCRYPT)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def issue_token(user: dict) -> str:
    now = int(time.time())
    claims = {
        "iss": "cloudstream", "sub": user["userId"], "email": user["email"], "name": user.get("name") or user["email"],
        "cognito:groups": [user.get("role", "student")], "iat": now, "exp": now + TOKEN_TTL_SECONDS,
    }
    return jwt.encode(claims, _secret(), algorithm="HS256")


def verify_token(token: str) -> dict:
    """Return the claims or raise jwt.InvalidTokenError."""
    return jwt.decode(token, _secret(), algorithms=["HS256"], issuer="cloudstream", options={"require": ["exp", "sub"]})


def _public_user(user: dict) -> dict:
    return {"userId": user["userId"], "email": user["email"], "name": user.get("name", ""), "role": user.get("role", "student")}


def _verification_on() -> bool:
    """EMAIL_VERIFICATION=on makes new accounts confirm a 6-digit code first. Accounts that
    already exist (no emailVerified field) keep working."""
    return os.environ.get("EMAIL_VERIFICATION", "off").strip().lower() in ("on", "true", "1", "yes")


def _code_hash(user_id: str, code: str) -> str:
    return hmac.new(_secret().encode(), f"verify:{user_id}:{code}".encode(), hashlib.sha256).hexdigest()


def _send_code(user: dict) -> None:
    """Make a fresh code, store only its hash, and email it. Raises ApiError(502) if the mail fails."""
    now = int(time.time())
    last = int(user.get("verifySentAt", 0) or 0)
    if now - last < RESEND_AFTER_SECONDS:
        raise ApiError(429, "too_many_requests", f"Wait {RESEND_AFTER_SECONDS - (now - last)} seconds before asking for another code.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    user.update({
        "verifyHash": _code_hash(user["userId"], code), "verifyExpires": now + CODE_TTL_SECONDS,
        "verifyTries": 0, "verifySentAt": now,
    })
    db.users().put(user)
    try:
        cloud.send_email(
            user["email"], "Your CloudStream verification code",
            f"Hi {user.get('name') or 'there'},\n\nYour CloudStream verification code is {code}.\n"
            f"It works for {CODE_TTL_SECONDS // 60} minutes. If you didn't create an account, ignore this email.\n",
        )
    except cloud.MailError as exc:
        log.warning("verification email failed: %s", exc)
        raise ApiError(502, "email_failed", "We couldn't send the verification email. Check the address and try again.") from exc


def _find(email: str):
    found = db.users().query(email, index="byEmail") if email else []
    return found[0] if found else None


def sign_up(event):
    data = body(event)
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    name = str(data.get("name", "")).strip()
    if not EMAIL_RE.match(email) or len(email) > 120:
        raise bad_request("Enter a valid email address.")
    if len(password) < 8 or len(password) > 128:
        raise bad_request("Use a password of 8 to 128 characters.")
    if not 2 <= len(name) <= 80:
        raise bad_request("Enter your name (2 to 80 characters).")
    existing = _find(email)
    if existing:
        if existing.get("emailVerified") is False:
            # Half-finished sign-up: send a new code, leave the stored password alone.
            _send_code(existing)
            return {"verify": True, "email": email}
        raise ApiError(409, "conflict", "An account with this email already exists. Try signing in.")
    teachers = {e.strip().lower() for e in os.environ.get("TEACHER_EMAILS", "").split(",") if e.strip()}
    user = {
        "userId": ids.new_id(), "email": email, "name": name, "role": "teacher" if email in teachers else "student",
        "pwHash": hash_password(password), "calendarToken": ids.new_id() + ids.new_id(), "createdAt": ids.now_iso(),
    }
    if _verification_on():
        user["emailVerified"] = False
        db.users().put(user, if_absent=True)
        _send_code(user)
        return {"verify": True, "email": email}
    db.users().put(user, if_absent=True)
    return {"token": issue_token(user), "user": _public_user(user)}


def sign_in(event):
    data = body(event)
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    user = _find(email)
    # Same work and same message whether the email exists or not, so it can't be probed.
    stored = (user or {}).get("pwHash") or hash_password("x" * 8, b"\0" * 16)
    if not verify_password(password, stored) or not user:
        raise ApiError(401, "bad_credentials", "Email or password is incorrect.")
    if user.get("emailVerified") is False:
        raise ApiError(403, "email_unverified", "Confirm your email first. Enter the code we sent you.")
    return {"token": issue_token(user), "user": _public_user(user)}


def verify_email(event):
    data = body(event)
    email = str(data.get("email", "")).strip().lower()
    code = str(data.get("code", "")).strip()
    user = _find(email)
    bad = ApiError(400, "bad_code", "That code is wrong or has expired. Ask for a new one.")
    if not user or user.get("emailVerified") is not False:
        raise bad
    if int(user.get("verifyTries", 0)) >= CODE_MAX_TRIES or int(time.time()) > int(user.get("verifyExpires", 0)):
        raise bad
    if not hmac.compare_digest(_code_hash(user["userId"], code), str(user.get("verifyHash", ""))):
        user["verifyTries"] = int(user.get("verifyTries", 0)) + 1
        db.users().put(user)
        raise bad
    for k in ("verifyHash", "verifyExpires", "verifyTries", "verifySentAt"):
        user.pop(k, None)
    user["emailVerified"] = True
    db.users().put(user)
    return {"token": issue_token(user), "user": _public_user(user)}


def resend_code(event):
    email = str(body(event).get("email", "")).strip().lower()
    user = _find(email)
    # Always the same answer, so the endpoint can't be used to learn which emails have accounts.
    if user and user.get("emailVerified") is False:
        try:
            _send_code(user)
        except ApiError as exc:
            if exc.status != 429:  # asking again too soon looks the same as success
                raise
    return {"sent": True}


handler = router({
    "POST /auth/signup": sign_up, "POST /auth/login": sign_in,
    "POST /auth/verify": verify_email, "POST /auth/resend": resend_code,
})
