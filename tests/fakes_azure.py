"""In-memory stand-ins for Cosmos DB and Blob/Queue Storage, so the whole flow runs on 'Azure' offline.

They raise the real Azure exception classes, so the production code paths are the ones exercised.
"""
import base64
import re
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from azure.core import MatchConditions
from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

# ----------------------------------------------------------------------------- Cosmos


class FakeCosmosContainer:
    def __init__(self):
        self.docs = {}  # (pk, id) -> doc

    @staticmethod
    def _copy(doc):
        import copy

        return copy.deepcopy(doc)

    def _stamp(self, doc):
        doc["_etag"] = uuid.uuid4().hex
        doc["_ts"] = int(datetime.now(timezone.utc).timestamp())
        return doc

    @staticmethod
    def _check_id(body):
        # The real Cosmos SDK rejects these in an id ("Id contains illegal chars"); the fake must too.
        if any(ch in body["id"] for ch in "/\\?#") or len(body["id"]) > 255:
            raise ValueError("Id contains illegal chars.")

    def create_item(self, body):
        self._check_id(body)
        k = (body["_pk"], body["id"])
        if k in self.docs:
            raise CosmosResourceExistsError(message="conflict")
        self.docs[k] = self._stamp(self._copy(body))
        return self._copy(self.docs[k])

    def upsert_item(self, body):
        self._check_id(body)
        self.docs[(body["_pk"], body["id"])] = self._stamp(self._copy(body))

    def read_item(self, item, partition_key):
        doc = self.docs.get((partition_key, item))
        if doc is None:
            raise CosmosResourceNotFoundError(message="not found")
        return self._copy(doc)

    def replace_item(self, item, body, etag=None, match_condition=None):
        k = (body["_pk"], item)
        cur = self.docs.get(k)
        if cur is None:
            raise CosmosResourceNotFoundError(message="not found")
        if match_condition == MatchConditions.IfNotModified and cur["_etag"] != etag:
            raise CosmosAccessConditionFailedError(message="etag mismatch")
        self.docs[k] = self._stamp(self._copy(body))

    _Q = re.compile(
        r"^SELECT \* FROM c(?: WHERE c\.(?P<attr>\w+) = @pk(?: AND STARTSWITH\(c\.(?P<pattr>\w+), @prefix\))?)?"
        r"(?: ORDER BY c\.(?P<sort>\w+) (?P<dir>ASC|DESC))?(?: OFFSET 0 LIMIT (?P<limit>\d+))?$"
    )

    def query_items(self, query, parameters=None, partition_key=None, enable_cross_partition_query=None):
        m = self._Q.match(query)
        assert m, f"fake Cosmos cannot parse: {query}"
        params = {p["name"]: p["value"] for p in (parameters or [])}
        rows = list(self.docs.values())
        if m["attr"]:
            rows = [d for d in rows if d.get(m["attr"]) == params["@pk"]]
            if partition_key is None:
                assert enable_cross_partition_query, "a query without partition_key must opt in to cross-partition"
        if m["pattr"]:
            rows = [d for d in rows if str(d.get(m["pattr"], "")).startswith(params["@prefix"])]
        if m["sort"]:
            rows.sort(key=lambda d: d.get(m["sort"]), reverse=m["dir"] == "DESC")
        if m["limit"]:
            rows = rows[: int(m["limit"])]
        return [self._copy(d) for d in rows]


# ----------------------------------------------------------------------------- Blob / Queue


class _Download:
    def __init__(self, data):
        self._d = data

    def readall(self):
        return self._d

    def chunks(self):
        for i in range(0, len(self._d), 1 << 20):
            yield self._d[i : i + (1 << 20)]


class FakeBlobClient:
    def __init__(self, store, container, key):
        self.store, self.container, self.key = store, container, key
        self.url = f"https://fakeacct.blob.core.windows.net/{container}/{key}"

    def upload_blob(self, data, overwrite=False, metadata=None, validate_content=False, content_settings=None):
        if not isinstance(data, (bytes, bytearray)):
            data = data.read() if hasattr(data, "read") else data.encode()
        k = (self.container, self.key)
        if k in self.store and not overwrite:
            raise ResourceExistsError("blob exists")
        self.store[k] = SimpleNamespace(
            data=bytes(data), metadata=dict(metadata or {}),
            content_type=getattr(content_settings, "content_type", None),
        )

    def download_blob(self):
        obj = self.store.get((self.container, self.key))
        if obj is None:
            raise ResourceNotFoundError("no such blob")
        return _Download(obj.data)

    def get_blob_properties(self):
        obj = self.store.get((self.container, self.key))
        if obj is None:
            raise ResourceNotFoundError("no such blob")
        return SimpleNamespace(size=len(obj.data), metadata=obj.metadata)


class FakeContainerClient:
    def __init__(self, store, name):
        self.store, self.name = store, name

    def list_blobs(self, name_starts_with=""):
        return [SimpleNamespace(name=k) for (c, k) in sorted(self.store) if c == self.name and k.startswith(name_starts_with)]


class FakeBlobService:
    def __init__(self):
        self.store = {}

    def get_blob_client(self, container, key):
        return FakeBlobClient(self.store, container, key)

    def get_container_client(self, name):
        return FakeContainerClient(self.store, name)


class FakeQueue:
    def __init__(self):
        self.messages = []

    def send_message(self, text):
        self.messages.append(text)


def install(monkeypatch):
    """Point cloudstream's Azure code at the fakes. Returns the fakes for assertions."""
    from cloudstream import db, db_cosmos
    from cloudstream.cloud import azure_impl

    monkeypatch.setenv("CLOUD_PROVIDER", "azure")
    containers = {}
    monkeypatch.setattr(db_cosmos, "container_for", lambda name: containers.setdefault(name, FakeCosmosContainer()))
    db.reset_cache()
    blobs, queue = FakeBlobService(), FakeQueue()
    monkeypatch.setattr(azure_impl, "_service", lambda: blobs)
    monkeypatch.setattr(azure_impl, "_queue", lambda: queue)
    monkeypatch.setattr(azure_impl, "_account", lambda: {"name": "fakeacct", "key": base64.b64encode(b"k" * 32).decode()})
    return SimpleNamespace(blobs=blobs, queue=queue, containers=containers)
