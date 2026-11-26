"""Azure implementation: Blob Storage (SAS), Storage Queue pipeline, Communication Services email.

Settings (Function App application settings): STORAGE_CONNECTION, ACS_CONNECTION_STRING, SENDER_EMAIL.
The "bucket" names used by the handlers are blob container names.
"""
import base64
import json
import os
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Dict, Iterator, List

from . import AlreadyStarted, BlobMissing, MailError

PIPELINE_QUEUE = os.environ.get("PIPELINE_QUEUE", "pipeline")
RUN_LOCKS_CONTAINER = os.environ.get("RUN_LOCKS_CONTAINER", "artifacts")


def _conn() -> str:
    return os.environ.get("STORAGE_CONNECTION") or os.environ["AzureWebJobsStorage"]


@lru_cache(maxsize=None)
def _service():
    from azure.storage.blob import BlobServiceClient

    return BlobServiceClient.from_connection_string(_conn())


@lru_cache(maxsize=None)
def _account() -> Dict[str, str]:
    parts = dict(p.split("=", 1) for p in _conn().split(";") if "=" in p)
    return {"name": parts.get("AccountName", ""), "key": parts.get("AccountKey", "")}


def _blob(container: str, key: str):
    return _service().get_blob_client(container, key)


# Azure metadata names must be identifiers: receipt-id <-> receipt_id.
def _enc_meta(meta: Dict[str, str]) -> Dict[str, str]:
    return {re.sub(r"[^A-Za-z0-9_]", "_", k): str(v) for k, v in (meta or {}).items()}


def _dec_meta(meta: Dict[str, str]) -> Dict[str, str]:
    return {k.replace("_", "-") if k in ("receipt_id", "received_at", "original_name") else k: v for k, v in (meta or {}).items()}


def _not_found(exc: Exception) -> bool:
    from azure.core.exceptions import ResourceNotFoundError

    return isinstance(exc, ResourceNotFoundError)


def put_blob(container, key, data, content_type, metadata, sha256_b64):
    from azure.storage.blob import ContentSettings

    # The archive container is immutable: a retried step must not try to overwrite a finished copy.
    # If the same bytes (same SHA-256) are already there, the earlier attempt succeeded.
    if metadata.get("sha256"):
        try:
            if _blob(container, key).get_blob_properties().metadata.get("sha256") == metadata["sha256"]:
                return
        except Exception as exc:  # noqa: BLE001
            if not _not_found(exc):
                raise

    # validate_content makes the SDK send and check a transactional checksum on the upload itself.
    _blob(container, key).upload_blob(
        data, overwrite=True, metadata=_enc_meta(metadata), validate_content=True,
        content_settings=ContentSettings(content_type=content_type),
    )


def get_blob(container, key) -> bytes:
    try:
        return _blob(container, key).download_blob().readall()
    except Exception as exc:  # noqa: BLE001
        if _not_found(exc):
            raise BlobMissing(key) from exc
        raise


def stream_blob(container, key, chunk) -> Iterator[bytes]:
    try:
        return iter(_blob(container, key).download_blob().chunks())
    except Exception as exc:  # noqa: BLE001
        if _not_found(exc):
            raise BlobMissing(key) from exc
        raise


def head_blob(container, key) -> Dict[str, Any]:
    try:
        props = _blob(container, key).get_blob_properties()
    except Exception as exc:  # noqa: BLE001
        if _not_found(exc):
            raise BlobMissing(key) from exc
        raise
    return {"size": int(props.size), "metadata": _dec_meta(props.metadata)}


def list_blobs(container, prefix) -> List[str]:
    return [b.name for b in _service().get_container_client(container).list_blobs(name_starts_with=prefix)]


def upload_file(path, container, key, content_type):
    from azure.storage.blob import ContentSettings

    with open(path, "rb") as fh:
        _blob(container, key).upload_blob(fh, overwrite=True, content_settings=ContentSettings(content_type=content_type))


def _sas(container, key, permission, ttl, **extra) -> str:
    from azure.storage.blob import generate_blob_sas

    acct = _account()
    return generate_blob_sas(
        account_name=acct["name"], account_key=acct["key"], container_name=container, blob_name=key,
        permission=permission, expiry=datetime.now(timezone.utc) + timedelta(seconds=ttl), **extra,
    )


def presign_upload(container, key, min_bytes, max_bytes, ttl, content_type):
    """A write-only SAS URL for exactly this blob. SAS cannot cap size, so the pipeline checks it."""
    from azure.storage.blob import BlobSasPermissions

    token = _sas(container, key, BlobSasPermissions(create=True, write=True), ttl)
    return {
        "method": "PUT",
        "url": f"{_blob(container, key).url}?{token}",
        "fields": {},
        "headers": {"x-ms-blob-type": "BlockBlob", "Content-Type": content_type},
    }


def presign_download(container, key, ttl, filename, content_type, inline):
    from azure.storage.blob import BlobSasPermissions

    token = _sas(
        container, key, BlobSasPermissions(read=True), ttl,
        content_disposition=f'{"inline" if inline else "attachment"}; filename="{filename}"',
        content_type=content_type,
    )
    return f"{_blob(container, key).url}?{token}"


@lru_cache(maxsize=None)
def _queue():
    from azure.storage.queue import QueueClient

    # Plain-text messages: host.json sets queues.messageEncoding to "none" (Event Grid writes plain JSON too).
    return QueueClient.from_connection_string(_conn(), PIPELINE_QUEUE)


def start_pipeline(name, payload):
    """Claim the run name (create-if-absent), then enqueue. A duplicate event finds the claim and stops."""
    from azure.core.exceptions import ResourceExistsError

    try:
        _blob(RUN_LOCKS_CONTAINER, f"runs/{name}.json").upload_blob(json.dumps(payload), overwrite=False)
    except ResourceExistsError as exc:
        raise AlreadyStarted(name) from exc
    _queue().send_message(json.dumps({"name": name, "input": payload}))


def send_email(to, subject, text):
    from azure.communication.email import EmailClient

    try:
        client = EmailClient.from_connection_string(os.environ["ACS_CONNECTION_STRING"])
        client.begin_send({
            "senderAddress": os.environ["SENDER_EMAIL"],
            "recipients": {"to": [{"address": to}]},
            "content": {"subject": subject, "plainText": text},
        }).result()
    except Exception as exc:  # noqa: BLE001 - any send failure is non-fatal for callers
        raise MailError(str(exc)) from exc


def secret(name):
    """/cloudstream/telegram-bot-token -> app setting TELEGRAM_BOT_TOKEN (can be a Key Vault reference)."""
    env_name = re.sub(r"[^A-Za-z0-9]", "_", name.rsplit("/", 1)[-1]).upper()
    value = os.environ.get(env_name)
    if not value:
        raise KeyError(env_name)
    return value
