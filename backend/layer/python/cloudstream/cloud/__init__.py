"""Cloud-provider seam: blobs, workflow start, email and secrets.

Handlers call these functions and never import boto3 or azure-* directly. CLOUD_PROVIDER picks the
implementation ("aws" by default, "azure" on the Azure Functions deployment).
"""
import os
from importlib import import_module
from typing import Any, Dict, Iterator, List, Optional


class BlobMissing(Exception):
    """The object does not exist."""


class MailError(Exception):
    """The email could not be sent (for example an unverified recipient in a sandbox)."""


class AlreadyStarted(Exception):
    """A pipeline run with this name already exists (duplicate event)."""


def provider_name() -> str:
    return os.environ.get("CLOUD_PROVIDER", "aws").strip().lower() or "aws"


def _impl():
    return import_module(f"cloudstream.cloud.{provider_name()}_impl")


# --- Blobs ----------------------------------------------------------------------------------

def put_blob(container: str, key: str, data: bytes, content_type: str,
             metadata: Optional[Dict[str, str]] = None, sha256_b64: Optional[str] = None) -> None:
    """Store bytes. With sha256_b64 the store itself verifies the checksum on arrival."""
    _impl().put_blob(container, key, data, content_type, metadata or {}, sha256_b64)


def get_blob(container: str, key: str) -> bytes:
    return _impl().get_blob(container, key)


def stream_blob(container: str, key: str, chunk: int = 1024 * 1024) -> Iterator[bytes]:
    return _impl().stream_blob(container, key, chunk)


def head_blob(container: str, key: str) -> Dict[str, Any]:
    """{"size": int, "metadata": {...}}"""
    return _impl().head_blob(container, key)


def list_blobs(container: str, prefix: str) -> List[str]:
    return _impl().list_blobs(container, prefix)


def upload_file(path: str, container: str, key: str, content_type: str) -> None:
    _impl().upload_file(path, container, key, content_type)


def presign_upload(container: str, key: str, min_bytes: int, max_bytes: int, ttl: int,
                   content_type: str = "application/pdf") -> Dict[str, Any]:
    """Return {"method","url","fields","headers"} the browser uses to upload straight to storage."""
    return _impl().presign_upload(container, key, min_bytes, max_bytes, ttl, content_type)


def presign_download(container: str, key: str, ttl: int, filename: str, content_type: Optional[str] = None,
                     inline: bool = False) -> str:
    return _impl().presign_download(container, key, ttl, filename, content_type, inline)


# --- Workflow, email, secrets ---------------------------------------------------------------

def start_pipeline(name: str, payload: Dict[str, Any]) -> None:
    """Start the submission pipeline. Raises AlreadyStarted if this name already ran."""
    _impl().start_pipeline(name, payload)


def send_email(to: str, subject: str, text: str) -> None:
    """Raises MailError on failure."""
    _impl().send_email(to, subject, text)


def secret(name: str) -> str:
    """Read a secret (SSM parameter on AWS, app setting / Key Vault on Azure)."""
    return _impl().secret(name)
