"""Environment configuration. Every value is injected by template.yaml."""
import os


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


USERS_TABLE = env("USERS_TABLE", "Users")
CLASSES_TABLE = env("CLASSES_TABLE", "Classes")
MEMBERS_TABLE = env("MEMBERS_TABLE", "Members")
ASSIGNMENTS_TABLE = env("ASSIGNMENTS_TABLE", "Assignments")
SUBMISSIONS_TABLE = env("SUBMISSIONS_TABLE", "Submissions")
LEDGER_TABLE = env("LEDGER_TABLE", "Ledger")
INSIGHTS_TABLE = env("INSIGHTS_TABLE", "Insights")

INCOMING_BUCKET = env("INCOMING_BUCKET", "incoming")
ARCHIVE_BUCKET = env("ARCHIVE_BUCKET", "archive")
ARTIFACTS_BUCKET = env("ARTIFACTS_BUCKET", "artifacts")

STATE_MACHINE_ARN = env("STATE_MACHINE_ARN")
SENDER_EMAIL = env("SENDER_EMAIL")
APP_URL = env("APP_URL", "http://localhost:5173")

MAX_UPLOAD_BYTES = int(env("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
MIN_UPLOAD_BYTES = 1024
UPLOAD_URL_TTL_SECONDS = 300
DOWNLOAD_URL_TTL_SECONDS = 300
