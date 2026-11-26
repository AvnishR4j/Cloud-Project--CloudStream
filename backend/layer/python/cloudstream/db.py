"""Data access behind one small table interface (DynamoDB on AWS, Cosmos DB on Azure).

Handlers use only: get, put, update, query, scan. No provider expressions leak out of this module.
Tables are created lazily so tests can patch the environment first.
"""
from decimal import Decimal
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from . import config
from .cloud import provider_name


class Conflict(Exception):
    """A conditional put found the item already there."""


# Table -> (partition attr, sort attr | None); indexes -> (name, partition attr, sort attr | None).
SCHEMA: Dict[str, Dict[str, Any]] = {
    "users": {"pk": "userId", "sk": None, "indexes": {"byTelegramChat": ("telegramChatId", None), "byCalendarToken": ("calendarToken", None), "byEmail": ("email", None)}},
    "classes": {"pk": "classId", "sk": None, "indexes": {"byJoinCode": ("joinCode", None)}},
    "members": {"pk": "classId", "sk": "userId", "indexes": {"byUser": ("userId", "classId")}},
    "assignments": {"pk": "classId", "sk": "assignmentId", "indexes": {"byId": ("assignmentId", None)}},
    "submissions": {"pk": "assignmentId", "sk": "sk", "indexes": {"byStudent": ("studentId", "receivedAt")}},
    "ledger": {"pk": "classId", "sk": "seq", "indexes": {"byReceipt": ("receiptId", None)}},
    "insights": {"pk": "assignmentId", "sk": "generatedAt", "indexes": {}},
}


def table_name(logical: str) -> str:
    return getattr(config, f"{logical.upper()}_TABLE")


@lru_cache(maxsize=None)
def _table(logical: str):
    if provider_name() == "azure":
        from .db_cosmos import CosmosTable

        return CosmosTable(table_name(logical), SCHEMA[logical])
    from .db_dynamo import DynamoTable

    return DynamoTable(table_name(logical), SCHEMA[logical])


def reset_cache() -> None:
    _table.cache_clear()


def users():
    return _table("users")


def classes():
    return _table("classes")


def members():
    return _table("members")


def assignments():
    return _table("assignments")


def submissions():
    return _table("submissions")


def ledger():
    return _table("ledger")


def insights():
    return _table("insights")


def get(tbl, key: Dict[str, Any], consistent: bool = False) -> Optional[Dict[str, Any]]:
    return tbl.get(key, consistent)


# ---- Domain lookups used by several functions -------------------------------------------

def get_assignment(assignment_id: str) -> Optional[Dict[str, Any]]:
    items = assignments().query(assignment_id, index="byId")
    if not items:
        return None
    return get(assignments(), {"classId": items[0]["classId"], "assignmentId": assignment_id})


def get_membership(class_id: str, user_id: str) -> Optional[Dict[str, Any]]:
    return get(members(), {"classId": class_id, "userId": user_id})


def class_roster(class_id: str) -> List[Dict[str, Any]]:
    return members().query(class_id)


def to_dynamo(value):
    """Convert floats to Decimal, recursively (DynamoDB rejects floats). Decimals pass through."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: to_dynamo(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_dynamo(v) for v in value]
    return value
