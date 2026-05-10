"""R2/S3-compatible storage client for Cloudflare R2."""

from __future__ import annotations

import asyncio
import hashlib
import hmac as _hmac
import os
import time
from base64 import urlsafe_b64encode
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import boto3
from botocore.config import Config as BotoConfig

from core.infrastructure.config import settings

# Large .egorec files (multi-GB) need generous timeouts for R2 transfers.
_R2_BOTO_CONFIG = BotoConfig(
    connect_timeout=30,
    read_timeout=900,
    retries={"max_attempts": 3, "mode": "adaptive"},
)

TELEOP_R2_BUCKET_ALIAS = "teleop"
EGO_R2_BUCKET_ALIAS = "ego"
EGO_OUTPUT_R2_BUCKET_ALIAS = "ego-output"


def is_ego_r2_key(key: str) -> bool:
    """Return True when an object key belongs to the ego data namespace."""
    return key.startswith("ego/")


def get_teleop_r2_bucket_name() -> str:
    """Primary cloud bucket for teleop datasets and generic ingestion artifacts."""
    return settings.r2_bucket_name


def get_ego_r2_bucket_name(configured_bucket: str | None = None) -> str:
    """Resolve the cloud bucket for ego data.

    Cloud-side ego records should live in the dedicated ego R2 bucket. If an
    explicit bucket already matches that configured bucket, keep it. Otherwise
    fall back to the dedicated ego bucket and only collapse to the teleop bucket
    when no dedicated bucket is configured.
    """
    if configured_bucket == settings.r2_ego_bucket_name:
        return configured_bucket
    return settings.r2_ego_bucket_name or settings.r2_bucket_name


def get_r2_bucket_name_for_key(key: str, bucket: str | None = None) -> str:
    """Resolve the cloud bucket for a given object key.

    Explicit cloud bucket overrides win. Otherwise, infer ego objects from
    their key namespace and route everything else to the teleop bucket.
    """
    if bucket and bucket == settings.r2_ego_output_bucket_name:
        return bucket
    if bucket == settings.r2_ego_bucket_name:
        return bucket
    if bucket == settings.r2_bucket_name:
        return bucket
    if is_ego_r2_key(key):
        return get_ego_r2_bucket_name(bucket)
    return get_teleop_r2_bucket_name()


def get_r2_bucket_alias(key: str, bucket: str | None = None) -> str:
    """Return the Worker-facing bucket alias for a key/bucket pair."""
    resolved_bucket = get_r2_bucket_name_for_key(key, bucket=bucket)
    if resolved_bucket == settings.r2_ego_output_bucket_name:
        return EGO_OUTPUT_R2_BUCKET_ALIAS
    if resolved_bucket == get_ego_r2_bucket_name():
        return EGO_R2_BUCKET_ALIAS
    return TELEOP_R2_BUCKET_ALIAS


@lru_cache(maxsize=1)
def _get_boto3_client():
    """Cached module-level boto3 S3 client (avoids re-creating per request)."""
    return boto3.client(
        "s3",
        endpoint_url=settings.r2_endpoint_url,
        aws_access_key_id=settings.r2_access_key_id,
        aws_secret_access_key=settings.r2_secret_access_key,
        region_name="auto",
        config=_R2_BOTO_CONFIG,
    )


class R2Client:
    """R2 storage client that reads credentials from ``core.infrastructure.config.settings``.

    All I/O is offloaded to a thread via ``asyncio.to_thread`` so the async
    event loop is never blocked by sync boto3 calls.
    """

    def __init__(self) -> None:
        self._client = _get_boto3_client()
        self.default_bucket = settings.r2_bucket_name

    def _bucket(self, bucket: str | None) -> str:
        return bucket or self.default_bucket

    # ── Single-object operations ─────────────────────────────────

    async def upload_file(
        self, local_path: Path, key: str, bucket: str | None = None,
        content_type: str | None = None,
    ) -> int:
        """Upload a single local file. Returns bytes uploaded."""
        target_bucket = self._bucket(bucket)
        extra_args = {}
        if content_type:
            extra_args["ContentType"] = content_type
        await asyncio.to_thread(
            self._client.upload_file,
            str(local_path), target_bucket, key,
            ExtraArgs=extra_args or None,
        )
        return local_path.stat().st_size

    async def download_file(
        self, key: str, local_path: Path, bucket: str | None = None
    ) -> None:
        """Download a single object to a local file path."""
        target_bucket = self._bucket(bucket)
        local_path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(
            self._client.download_file, target_bucket, key, str(local_path)
        )

    async def delete_object(
        self, key: str, bucket: str | None = None
    ) -> None:
        """Delete a single object by key."""
        target_bucket = self._bucket(bucket)
        await asyncio.to_thread(
            self._client.delete_object, Bucket=target_bucket, Key=key
        )

    async def presigned_get(
        self, key: str, expires_in: int = 3600, bucket: str | None = None
    ) -> str:
        target_bucket = self._bucket(bucket)
        return await asyncio.to_thread(
            self._client.generate_presigned_url,
            "get_object",
            Params={"Bucket": target_bucket, "Key": key},
            ExpiresIn=expires_in,
        )

    def proxy_url(
        self, key: str, bucket: str | None = None, expires_in: int | None = None
    ) -> str:
        """Generate an HMAC-signed URL for the R2 proxy Cloudflare Worker.

        Falls back to a direct boto3 presigned URL when the proxy secret is not
        configured (local dev without the Worker).
        """
        secret = settings.r2_proxy_hmac_secret
        if not secret:
            target_bucket = self._bucket(bucket)
            return self._client.generate_presigned_url(
                "get_object",
                Params={"Bucket": target_bucket, "Key": key},
                ExpiresIn=expires_in or 3600,
            )
        alias = get_r2_bucket_alias(key, bucket=bucket)
        ttl = expires_in or settings.r2_proxy_token_ttl_seconds
        exp = int(time.time()) + ttl
        message = f"{alias}:{key}:{exp}"
        sig = _hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest()
        token = urlsafe_b64encode(sig).rstrip(b"=").decode()
        return f"{settings.r2_proxy_base_url}/{quote(key, safe='/')}?bucket={alias}&token={token}&expires={exp}"

    async def head_object(
        self, key: str, bucket: str | None = None
    ) -> dict:
        """Return object metadata (ContentLength, etc.) without downloading."""
        target_bucket = self._bucket(bucket)
        return await asyncio.to_thread(
            self._client.head_object,
            Bucket=target_bucket,
            Key=key,
        )

    async def get_object_range(
        self, key: str, range_spec: str, bucket: str | None = None
    ) -> bytes:
        """Fetch a byte range. range_spec e.g. 'bytes=0-471'."""
        target_bucket = self._bucket(bucket)
        resp = await asyncio.to_thread(
            self._client.get_object,
            Bucket=target_bucket,
            Key=key,
            Range=range_spec,
        )
        return resp["Body"].read()

    async def stream_object(
        self,
        key: str,
        bucket: str | None = None,
        chunk_size: int = 1024 * 1024,
    ):
        """Async generator yielding chunks of object content."""
        target_bucket = self._bucket(bucket)
        resp = await asyncio.to_thread(
            self._client.get_object,
            Bucket=target_bucket,
            Key=key,
        )
        body = resp["Body"]
        try:
            while True:
                chunk = await asyncio.to_thread(body.read, chunk_size)
                if not chunk:
                    break
                yield chunk
        finally:
            body.close()

    async def list_object_keys(
        self, prefix: str = "", bucket: str | None = None
    ) -> list[str]:
        """List object keys under prefix."""
        target_bucket = self._bucket(bucket)

        def _list() -> list[str]:
            keys: list[str] = []
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=target_bucket, Prefix=prefix):
                for obj in page.get("Contents", []):
                    keys.append(obj["Key"])
            return keys

        return await asyncio.to_thread(_list)

    # ── Directory / prefix operations ────────────────────────────

    async def upload_directory(
        self, local_dir: Path, key_prefix: str, bucket: str | None = None
    ) -> int:
        """Upload every file under *local_dir*, preserving relative structure.

        Returns total bytes uploaded.
        """
        target_bucket = self._bucket(bucket)

        def _sync_upload_dir() -> int:
            total_bytes = 0
            for root, _dirs, files in os.walk(local_dir):
                for fname in files:
                    lp = Path(root) / fname
                    relative = lp.relative_to(local_dir)
                    r2_key = f"{key_prefix}/{relative}"
                    self._client.upload_file(str(lp), target_bucket, r2_key)
                    total_bytes += lp.stat().st_size
            return total_bytes

        return await asyncio.to_thread(_sync_upload_dir)

    async def delete_prefix(
        self, prefix: str, bucket: str | None = None
    ) -> int:
        """Delete all objects under *prefix*. Returns count of deleted objects."""
        target_bucket = self._bucket(bucket)

        def _sync_delete_prefix() -> int:
            deleted = 0
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=target_bucket, Prefix=prefix):
                objects = page.get("Contents", [])
                if not objects:
                    continue
                delete_keys = [{"Key": obj["Key"]} for obj in objects]
                self._client.delete_objects(
                    Bucket=target_bucket, Delete={"Objects": delete_keys}
                )
                deleted += len(delete_keys)
            return deleted

        return await asyncio.to_thread(_sync_delete_prefix)
