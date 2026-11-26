"""AWS implementation: S3, Step Functions, SES, SSM."""
import base64
import json
import os
from functools import lru_cache
from typing import Any, Dict, Iterator, List, Optional

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from . import AlreadyStarted, BlobMissing, MailError


@lru_cache(maxsize=None)
def _s3():
    # SigV4 + virtual-hosted URLs are required for presigned POSTs in newer regions such as ap-south-1.
    return boto3.client(
        "s3", region_name=os.environ.get("AWS_REGION"),
        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
    )


@lru_cache(maxsize=None)
def _sfn():
    return boto3.client("stepfunctions")


@lru_cache(maxsize=None)
def _ses():
    return boto3.client("ses")


@lru_cache(maxsize=None)
def _ssm():
    return boto3.client("ssm")


def _missing(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound")


def put_blob(container, key, data, content_type, metadata, sha256_b64):
    kwargs: Dict[str, Any] = {"Bucket": container, "Key": key, "Body": data, "ContentType": content_type}
    if metadata:
        kwargs["Metadata"] = metadata
    if sha256_b64:
        kwargs["ChecksumSHA256"] = sha256_b64
    _s3().put_object(**kwargs)


def get_blob(container, key) -> bytes:
    try:
        return _s3().get_object(Bucket=container, Key=key)["Body"].read()
    except ClientError as exc:
        if _missing(exc):
            raise BlobMissing(key) from exc
        raise


def stream_blob(container, key, chunk) -> Iterator[bytes]:
    try:
        body = _s3().get_object(Bucket=container, Key=key)["Body"]
    except ClientError as exc:
        if _missing(exc):
            raise BlobMissing(key) from exc
        raise
    return body.iter_chunks(chunk)


def head_blob(container, key) -> Dict[str, Any]:
    try:
        head = _s3().head_object(Bucket=container, Key=key)
    except ClientError as exc:
        if _missing(exc):
            raise BlobMissing(key) from exc
        raise
    return {"size": int(head.get("ContentLength", 0)), "metadata": head.get("Metadata", {})}


def list_blobs(container, prefix) -> List[str]:
    keys: List[str] = []
    for page in _s3().get_paginator("list_objects_v2").paginate(Bucket=container, Prefix=prefix):
        keys.extend(o["Key"] for o in page.get("Contents", []))
    return keys


def upload_file(path, container, key, content_type):
    _s3().upload_file(path, container, key, ExtraArgs={"ContentType": content_type})


def presign_upload(container, key, min_bytes, max_bytes, ttl, content_type):
    post = _s3().generate_presigned_post(
        Bucket=container, Key=key,
        Fields={"Content-Type": content_type},
        Conditions=[{"Content-Type": content_type}, ["content-length-range", min_bytes, max_bytes]],
        ExpiresIn=ttl,
    )
    return {"method": "POST", "url": post["url"], "fields": post["fields"], "headers": {}}


def presign_download(container, key, ttl, filename, content_type, inline):
    params: Dict[str, Any] = {
        "Bucket": container, "Key": key,
        "ResponseContentDisposition": f'{"inline" if inline else "attachment"}; filename="{filename}"',
    }
    if content_type:
        params["ResponseContentType"] = content_type
    return _s3().generate_presigned_url("get_object", Params=params, ExpiresIn=ttl)


def start_pipeline(name, payload):
    try:
        _sfn().start_execution(
            stateMachineArn=os.environ.get("STATE_MACHINE_ARN", ""), name=name, input=json.dumps(payload)
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ExecutionAlreadyExists":
            raise AlreadyStarted(name) from exc
        raise


def send_email(to, subject, text):
    try:
        _ses().send_email(
            Source=os.environ.get("SENDER_EMAIL", ""),
            Destination={"ToAddresses": [to]},
            Message={"Subject": {"Data": subject}, "Body": {"Text": {"Data": text}}},
        )
    except ClientError as exc:
        raise MailError(str(exc)) from exc


def secret(name):
    return _ssm().get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
