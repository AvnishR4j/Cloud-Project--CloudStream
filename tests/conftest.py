"""Test fixtures: an in-memory AWS (moto) with the same tables and buckets as template.yaml."""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "layer" / "python"))

os.environ.update(
    {
        "AWS_DEFAULT_REGION": "ap-south-1",
        "AWS_REGION": "ap-south-1",
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "USERS_TABLE": "Users",
        "CLASSES_TABLE": "Classes",
        "MEMBERS_TABLE": "Members",
        "ASSIGNMENTS_TABLE": "Assignments",
        "SUBMISSIONS_TABLE": "Submissions",
        "LEDGER_TABLE": "Ledger",
        "INSIGHTS_TABLE": "Insights",
        "INCOMING_BUCKET": "incoming",
        "ARCHIVE_BUCKET": "archive",
        "ARTIFACTS_BUCKET": "artifacts",
        "STATE_MACHINE_ARN": "arn:aws:states:ap-south-1:123456789012:stateMachine:test",
        "APP_URL": "https://example.test",
        "AI_PROVIDER": "off",
        "SIM_FLAG_THRESHOLD": "0.9",
        "SIM_REVIEW_THRESHOLD": "0.8",
    }
)

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402

_TABLES = {
    "Users": ([("userId", "S", "HASH")], [("byTelegramChat", [("telegramChatId", "S", "HASH")]),
                                          ("byCalendarToken", [("calendarToken", "S", "HASH")])]),
    "Classes": ([("classId", "S", "HASH")], [("byJoinCode", [("joinCode", "S", "HASH")])]),
    "Members": ([("classId", "S", "HASH"), ("userId", "S", "RANGE")],
                [("byUser", [("userId", "S", "HASH"), ("classId", "S", "RANGE")])]),
    "Assignments": ([("classId", "S", "HASH"), ("assignmentId", "S", "RANGE")],
                    [("byId", [("assignmentId", "S", "HASH")])]),
    "Submissions": ([("assignmentId", "S", "HASH"), ("sk", "S", "RANGE")],
                    [("byStudent", [("studentId", "S", "HASH"), ("receivedAt", "S", "RANGE")])]),
    "Ledger": ([("classId", "S", "HASH"), ("seq", "N", "RANGE")], [("byReceipt", [("receiptId", "S", "HASH")])]),
    "Insights": ([("assignmentId", "S", "HASH"), ("generatedAt", "S", "RANGE")], []),
}


def _create_tables(ddb):
    for name, (keys, gsis) in _TABLES.items():
        attrs = {k: t for k, t, _ in keys}
        for _, gkeys in gsis:
            attrs.update({k: t for k, t, _ in gkeys})
        kwargs = {
            "TableName": name,
            "BillingMode": "PAY_PER_REQUEST",
            "AttributeDefinitions": [{"AttributeName": k, "AttributeType": t} for k, t in attrs.items()],
            "KeySchema": [{"AttributeName": k, "KeyType": r} for k, _, r in keys],
        }
        if gsis:
            kwargs["GlobalSecondaryIndexes"] = [
                {
                    "IndexName": gname,
                    "KeySchema": [{"AttributeName": k, "KeyType": r} for k, _, r in gkeys],
                    "Projection": {"ProjectionType": "ALL"},
                }
                for gname, gkeys in gsis
            ]
        ddb.create_table(**kwargs)


def load_function(name: str, module: str = "app"):
    """Import backend/functions/<name>/<module>.py under a unique module name."""
    path = ROOT / "backend" / "functions" / name / f"{module}.py"
    spec = importlib.util.spec_from_file_location(f"fn_{name}_{module}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(params=["aws", "azure"])
def aws(request, monkeypatch):
    """The whole backend, once on in-memory AWS (moto) and once on in-memory Azure (fakes)."""
    from cloudstream import db

    if request.param == "azure":
        import fakes_azure

        monkeypatch.setenv("COSMOS_CONNECTION_STRING", "AccountEndpoint=https://x/;AccountKey=eA==;")
        yield fakes_azure.install(monkeypatch)
        db.reset_cache()
        return

    with mock_aws():
        from cloudstream import db_dynamo

        db_dynamo._resource.cache_clear()
        db.reset_cache()
        _create_tables(boto3.client("dynamodb"))
        s3 = boto3.client("s3")
        for bucket in ("incoming", "archive", "artifacts"):
            s3.create_bucket(Bucket=bucket, CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        yield
        db_dynamo._resource.cache_clear()
        db.reset_cache()


def api_event(route: str, sub: str, groups=None, body=None, path_params=None, name="Test User"):
    return {
        "routeKey": route,
        "pathParameters": path_params or {},
        "body": json.dumps(body) if body is not None else None,
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": {
                        "sub": sub,
                        "email": f"{sub}@example.test",
                        "name": name,
                        "cognito:groups": f"[{' '.join(groups or [])}]",
                    }
                }
            }
        },
    }


def call(handler, event):
    resp = handler(event, None)
    payload = json.loads(resp["body"]) if resp.get("headers", {}).get("Content-Type", "").startswith("application/json") else resp["body"]
    return resp["statusCode"], payload
