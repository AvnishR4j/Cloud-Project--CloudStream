"""DynamoDB implementation of the table interface."""
from typing import Any, Dict, List, Optional

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from .db import Conflict, to_dynamo


@__import__("functools").lru_cache(maxsize=None)
def _resource():
    return boto3.resource("dynamodb")


class DynamoTable:
    def __init__(self, name: str, schema: Dict[str, Any]):
        self.t = _resource().Table(name)
        self.schema = schema

    def get(self, key, consistent=False) -> Optional[Dict[str, Any]]:
        return self.t.get_item(Key=key, ConsistentRead=consistent).get("Item")

    def put(self, item, if_absent=False) -> None:
        kwargs: Dict[str, Any] = {"Item": to_dynamo(item)}
        if if_absent:
            kwargs["ConditionExpression"] = "attribute_not_exists(#k)"
            kwargs["ExpressionAttributeNames"] = {"#k": self.schema["pk"]}
        try:
            self.t.put_item(**kwargs)
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise Conflict() from exc
            raise

    def update(self, key, set=None, add=None, remove=None, init=None) -> Dict[str, Any]:
        """set: overwrite; add: numeric increment; remove: delete attrs; init: set only if missing."""
        names: Dict[str, str] = {}
        values: Dict[str, Any] = {}
        clauses = {"SET": [], "ADD": [], "REMOVE": []}

        def n(attr):
            ph = f"#a{len(names)}"
            names[ph] = attr
            return ph

        def v(val):
            ph = f":v{len(values)}"
            values[ph] = to_dynamo(val)
            return ph

        for attr, val in (set or {}).items():
            clauses["SET"].append(f"{n(attr)} = {v(val)}")
        for attr, val in (init or {}).items():
            ph = n(attr)
            clauses["SET"].append(f"{ph} = if_not_exists({ph}, {v(val)})")
        for attr, val in (add or {}).items():
            clauses["ADD"].append(f"{n(attr)} {v(val)}")
        for attr in remove or []:
            clauses["REMOVE"].append(n(attr))
        expr = " ".join(f"{k} " + ", ".join(parts) for k, parts in clauses.items() if parts)
        kwargs: Dict[str, Any] = {"Key": key, "UpdateExpression": expr, "ReturnValues": "ALL_NEW"}
        if names:
            kwargs["ExpressionAttributeNames"] = names
        if values:
            kwargs["ExpressionAttributeValues"] = values
        return self.t.update_item(**kwargs)["Attributes"]

    def query(self, pk_value, index=None, sk_prefix=None, desc=False, limit=None, consistent=False) -> List[Dict[str, Any]]:
        if index:
            pk_attr, sk_attr = self.schema["indexes"][index]
        else:
            pk_attr, sk_attr = self.schema["pk"], self.schema["sk"]
        cond = Key(pk_attr).eq(pk_value)
        if sk_prefix is not None:
            cond = cond & Key(sk_attr).begins_with(sk_prefix)
        kwargs: Dict[str, Any] = {"KeyConditionExpression": cond, "ScanIndexForward": not desc}
        if index:
            kwargs["IndexName"] = index
        elif consistent:
            kwargs["ConsistentRead"] = True
        items: List[Dict[str, Any]] = []
        while True:
            if limit:
                kwargs["Limit"] = limit - len(items)
            resp = self.t.query(**kwargs)
            items.extend(resp.get("Items", []))
            last = resp.get("LastEvaluatedKey")
            if not last or (limit and len(items) >= limit):
                return items[:limit] if limit else items
            kwargs["ExclusiveStartKey"] = last

    def scan(self) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        kwargs: Dict[str, Any] = {}
        while True:
            resp = self.t.scan(**kwargs)
            items.extend(resp.get("Items", []))
            if not resp.get("LastEvaluatedKey"):
                return items
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
