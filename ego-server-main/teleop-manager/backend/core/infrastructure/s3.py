"""Shared S3/MinIO client factory functions.

Clients are cached per unique config to avoid re-creating boto3 clients
on every request. Async wrappers offload sync boto3 I/O via asyncio.to_thread.
"""
import asyncio

import boto3

from core.infrastructure.config import get_s3_config, get_s3_presign_config


def _make_cache_key(cfg: dict) -> tuple:
    """Convert a config dict to a hashable tuple for caching."""
    return tuple(sorted(cfg.items()))


_client_cache: dict[tuple, object] = {}


def _get_cached_client(cfg: dict):
    """Return a boto3 S3 client, cached by config."""
    key = _make_cache_key(cfg)
    if key not in _client_cache:
        _client_cache[key] = boto3.client("s3", **cfg)
    return _client_cache[key]


def get_s3_client():
    """Return a boto3 S3 client for internal MinIO/S3 access."""
    return _get_cached_client(get_s3_config())


def get_s3_presign_client():
    """Return a boto3 S3 client configured for presigned URL generation."""
    return _get_cached_client(get_s3_presign_config())


# ── Async helpers (offload sync boto3 to thread) ─────────────


async def async_presign_url(
    cfg: dict, bucket: str, key: str, expires_in: int = 3600
) -> str:
    """Generate a presigned GET URL without blocking the event loop."""
    client = _get_cached_client(cfg)
    return await asyncio.to_thread(
        client.generate_presigned_url,
        "get_object",
        Params={"Bucket": bucket, "Key": key},
        ExpiresIn=expires_in,
    )


async def async_list_objects(
    cfg: dict, bucket: str, prefix: str
) -> list[dict]:
    """List objects under a prefix without blocking the event loop."""
    client = _get_cached_client(cfg)

    def _sync_list():
        paginator = client.get_paginator("list_objects_v2")
        objects = []
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            objects.extend(page.get("Contents", []))
        return objects

    return await asyncio.to_thread(_sync_list)


async def async_copy_object(
    cfg: dict, bucket: str, src_key: str, dst_key: str
) -> None:
    """Server-side copy within the same bucket without blocking the event loop."""
    client = _get_cached_client(cfg)
    await asyncio.to_thread(
        client.copy_object,
        Bucket=bucket,
        Key=dst_key,
        CopySource={"Bucket": bucket, "Key": src_key},
    )


async def async_delete_object(
    cfg: dict, bucket: str, key: str
) -> None:
    """Delete an object without blocking the event loop."""
    client = _get_cached_client(cfg)
    await asyncio.to_thread(
        client.delete_object,
        Bucket=bucket,
        Key=key,
    )


async def async_get_object(
    cfg: dict, bucket: str, key: str
) -> bytes:
    """Download an object's body without blocking the event loop."""
    client = _get_cached_client(cfg)

    def _sync_get():
        resp = client.get_object(Bucket=bucket, Key=key)
        return resp["Body"].read()

    return await asyncio.to_thread(_sync_get)


async def async_put_object(
    cfg: dict, bucket: str, key: str, body: bytes, content_type: str = "application/octet-stream"
) -> None:
    """Upload bytes to an object without blocking the event loop."""
    client = _get_cached_client(cfg)
    await asyncio.to_thread(
        client.put_object,
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType=content_type,
    )


# ── Camera video discovery + presign ─────────────────────────


async def async_discover_camera_videos(
    s3_cfg: dict,
    bucket: str,
    s3_prefix: str,
    episode_index: int,
) -> list[dict]:
    """Discover per-camera video files for an episode in S3.

    Returns a sorted list of dicts:
        [{"name": "cam_high", "key": "observation.images.cam_high", "s3_key": "full/s3/key.mp4"}]
    """
    from core.infrastructure.s3_keys import video_dir_prefix, episode_video_suffix

    prefix = video_dir_prefix(s3_prefix, episode_index)
    suffix = episode_video_suffix(episode_index)

    objects = await async_list_objects(s3_cfg, bucket, prefix)

    found: list[dict] = []
    for obj in objects:
        key = obj["Key"]
        if not key.endswith(suffix):
            continue
        rel = key[len(prefix):]
        dir_name = rel.split("/")[0]
        short_name = dir_name.removeprefix("observation.images.")
        found.append({
            "name": short_name,
            "key": f"observation.images.{dir_name}",
            "s3_key": key,
        })

    found.sort(key=lambda c: c["name"])
    return found


async def async_presign_camera_videos(
    presign_cfg: dict,
    bucket: str,
    cameras: list[dict],
    expires_in: int = 3600,
    only_cameras: set[str] | None = None,
) -> list[dict]:
    """Presign camera video URLs in parallel.

    Mutates camera dicts in-place, adding 'url' and 'expires_in'.
    If only_cameras is provided, only those camera names get presigned;
    others get url=None.

    Returns the cameras list for convenience.
    """
    if only_cameras is not None:
        to_presign = [(i, c) for i, c in enumerate(cameras) if c["name"] in only_cameras]
    else:
        to_presign = list(enumerate(cameras))

    if to_presign:
        urls = await asyncio.gather(*(
            async_presign_url(presign_cfg, bucket, c["s3_key"], expires_in=expires_in)
            for _, c in to_presign
        ))
        for (idx, _cam), url in zip(to_presign, urls):
            cameras[idx]["url"] = url
            cameras[idx]["expires_in"] = expires_in

    return cameras
