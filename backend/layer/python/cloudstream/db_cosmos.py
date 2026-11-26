"""Cosmos DB (NoSQL API) implementation of the table interface.

One container per logical table, partition key /_pk (the table's partition attribute as a string),
document id = the sort attribute as a string. DynamoDB's conditional put maps to create_item (409 if
the id exists in the partition); counters and updates use optimistic concurrency on the etag.
"""
import os
from urllib.parse import quote
from decimal import Decimal
from functools import lru_cache
from typing import Any, Dict, List, Optional

from .db import Conflict

SYSTEM_FIELDS = {"id", "_pk", "_rid", "_self", "_etag", "_attachments", "_ts"}
MAX_UPDATE_ATTEMPTS = 12


@lru_cache(maxsize=None)
def _database():
    from azure.cosmos import CosmosClient

    client = CosmosClient.from_connection_string(os.environ["COSMOS_CONNECTION_STRING"])
    return client.get_database_client(os.environ.get("COSMOS_DATABASE", "cloudstream"))


def container_for(name: str):
    return _database().get_container_client(name)


def _plain(value):
    """JSON-safe: Decimal -> int/float (Cosmos stores JSON numbers)."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(v) for v in (sorted(value) if isinstance(value, set) else value)]
    return value


def _clean(doc: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in doc.items() if k not in SYSTEM_FIELDS}


class CosmosTable:
    def __init__(self, name: str, schema: Dict[str, Any], container=None):
        self.name = name
        self.schema = schema
        self.c = container if container is not None else container_for(name)

    # -- keys ------------------------------------------------------------------------------
    def _ids(self, source: Dict[str, Any]):
        pk = str(source[self.schema["pk"]])
        sk_attr = self.schema["sk"]
        # Cosmos ids cannot contain / \\ ? # (and a few others), so percent-encode them. The real sort
        # attribute stays in the document untouched; only the id is encoded.
        return pk, (quote(str(source[sk_attr]), safe="") if sk_attr else "_")

    def _doc(self, item: Dict[str, Any]) -> Dict[str, Any]:
        pk, did = self._ids(item)
        return {**_plain(item), "_pk": pk, "id": did}

    # -- reads / writes --------------------------------------------------------------------
    def _read(self, key):
        from azure.cosmos.exceptions import CosmosResourceNotFoundError

        pk, did = self._ids(key)
        try:
            return self.c.read_item(item=did, partition_key=pk)
        except CosmosResourceNotFoundError:
            return None

    def get(self, key, consistent=False) -> Optional[Dict[str, Any]]:
        doc = self._read(key)
        return _clean(doc) if doc else None

    def put(self, item, if_absent=False) -> None:
        from azure.cosmos.exceptions import CosmosResourceExistsError

        doc = self._doc(item)
        if not if_absent:
            self.c.upsert_item(doc)
            return
        try:
            self.c.create_item(doc)
        except CosmosResourceExistsError as exc:
            raise Conflict() from exc

    def update(self, key, set=None, add=None, remove=None, init=None) -> Dict[str, Any]:
        from azure.core import MatchConditions
        from azure.cosmos.exceptions import CosmosAccessConditionFailedError, CosmosResourceExistsError

        for _ in range(MAX_UPDATE_ATTEMPTS):
            doc = self._read(key)
            etag = doc["_etag"] if doc else None
            work = dict(doc) if doc else self._doc(dict(key))
            for attr, val in (init or {}).items():
                work.setdefault(attr, _plain(val))
            for attr, val in (set or {}).items():
                work[attr] = _plain(val)
            for attr, val in (add or {}).items():
                work[attr] = work.get(attr, 0) + _plain(val)
            for attr in remove or []:
                work.pop(attr, None)
            try:
                if doc is None:
                    self.c.create_item(work)
                else:
                    self.c.replace_item(item=doc["id"], body=work, etag=etag, match_condition=MatchConditions.IfNotModified)
                return _clean(work)
            except (CosmosAccessConditionFailedError, CosmosResourceExistsError):
                continue  # someone else changed it between our read and write; try again
        raise RuntimeError("Could not update after several attempts")

    # -- queries ---------------------------------------------------------------------------
    def query(self, pk_value, index=None, sk_prefix=None, desc=False, limit=None, consistent=False) -> List[Dict[str, Any]]:
        if index:
            pk_attr, sk_attr = self.schema["indexes"][index]
        else:
            pk_attr, sk_attr = self.schema["pk"], self.schema["sk"]
        sql = f"SELECT * FROM c WHERE c.{pk_attr} = @pk"
        params = [{"name": "@pk", "value": _plain(pk_value)}]
        if sk_prefix is not None:
            sql += f" AND STARTSWITH(c.{sk_attr}, @prefix)"
            params.append({"name": "@prefix", "value": sk_prefix})
        if sk_attr:
            sql += f" ORDER BY c.{sk_attr} {'DESC' if desc else 'ASC'}"
        if limit:
            sql += f" OFFSET 0 LIMIT {int(limit)}"
        kwargs: Dict[str, Any] = {"query": sql, "parameters": params}
        if index:
            kwargs["enable_cross_partition_query"] = True
        else:
            kwargs["partition_key"] = str(pk_value)
        return [_clean(d) for d in self.c.query_items(**kwargs)]

    def scan(self) -> List[Dict[str, Any]]:
        return [_clean(d) for d in self.c.query_items(query="SELECT * FROM c", enable_cross_partition_query=True)]
