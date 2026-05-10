"""Rename cameras for a single episode: S3 video copy, parquet column rename, DB update."""

from __future__ import annotations

import io
import json
import logging
import re

import pyarrow.parquet as pq
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import resolve_s3_for_upload
from core.infrastructure.s3_keys import parquet_key as make_parquet_key, video_key as make_video_key
from core.infrastructure.s3 import (
    async_copy_object,
    async_delete_object,
    async_get_object,
    async_put_object,
)
from core.repository import DatasetUploadRepo, EpisodeRepo

logger = logging.getLogger(__name__)

CAMERA_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def validate_mappings(mappings: dict[str, str]) -> None:
    """Raise ValueError if mappings are invalid."""
    if not mappings:
        raise ValueError("At least one camera rename mapping is required")

    # Filter out identity mappings
    effective = {k: v for k, v in mappings.items() if k != v}
    if not effective:
        raise ValueError("All mappings are identity (old == new)")

    # Validate new names
    for old, new in effective.items():
        if not CAMERA_NAME_RE.match(new):
            raise ValueError(
                f"Invalid camera name '{new}': must match [a-z][a-z0-9_]*"
            )

    # Check for duplicate new names
    new_names = list(effective.values())
    if len(new_names) != len(set(new_names)):
        raise ValueError("Duplicate new camera names")

    # Check for swap conflicts (a->b and b->a)
    for old, new in effective.items():
        if new in effective and effective[new] == old:
            raise ValueError(
                f"Swap conflict: {old}->{new} and {new}->{old}. "
                "Use a temporary name to perform swaps."
            )


async def rename_episode_cameras(
    db: AsyncSession,
    episode_id: str,
    mappings: dict[str, str],
) -> None:
    """Rename cameras for a single episode.

    1. Copy video files to new S3 keys
    2. Update parquet column names
    3. Update meta/info.json camera references
    4. Update Episode.video_paths DB field
    5. Delete old S3 video files
    """
    # Filter to effective mappings only
    mappings = {k: v for k, v in mappings.items() if k != v}
    validate_mappings(mappings)

    episode = await EpisodeRepo.get(db, episode_id)
    if episode is None:
        raise ValueError(f"Episode {episode_id} not found")

    upload = await DatasetUploadRepo.get_verified_for_episode(db, episode.id)
    if not upload or not upload.s3_prefix:
        raise ValueError("No verified upload found for this episode")

    cfg, bucket = await resolve_s3_for_upload(db, upload)

    ep_idx = episode.episode_index

    # ── 1. Copy video files ──────────────────────────────────────────────────
    old_keys: list[str] = []
    for old_name, new_name in mappings.items():
        src_key = make_video_key(upload.s3_prefix, ep_idx, old_name)
        dst_key = make_video_key(upload.s3_prefix, ep_idx, new_name)
        await async_copy_object(cfg, bucket, src_key, dst_key)
        old_keys.append(src_key)
        logger.info("Copied %s -> %s", src_key, dst_key)

    # ── 2. Update parquet columns ────────────────────────────────────────────
    parquet_s3_key = make_parquet_key(upload.s3_prefix, ep_idx)
    try:
        parquet_bytes = await async_get_object(cfg, bucket, parquet_s3_key)
        table = pq.read_table(io.BytesIO(parquet_bytes))

        col_map = {
            f"observation.images.{old}": f"observation.images.{new}"
            for old, new in mappings.items()
        }
        new_col_names = [col_map.get(c, c) for c in table.column_names]
        table = table.rename_columns(new_col_names)

        buf = io.BytesIO()
        pq.write_table(table, buf)
        await async_put_object(
            cfg, bucket, parquet_s3_key, buf.getvalue(),
            content_type="application/octet-stream",
        )
        logger.info("Updated parquet columns in %s", parquet_s3_key)
    except Exception:
        logger.warning("Failed to update parquet for episode %s — skipping", episode_id, exc_info=True)

    # ── 3. Update meta/info.json ─────────────────────────────────────────────
    info_key = f"{upload.s3_prefix}/meta/info.json"
    try:
        info_bytes = await async_get_object(cfg, bucket, info_key)
        info = json.loads(info_bytes)

        if "features" in info:
            features = info["features"]
            for old_name, new_name in mappings.items():
                old_feat = f"observation.images.{old_name}"
                new_feat = f"observation.images.{new_name}"
                if old_feat in features:
                    features[new_feat] = features.pop(old_feat)

            # Also update video_path references inside feature defs
            for feat_key, feat_val in features.items():
                if isinstance(feat_val, dict) and "video_info" in feat_val:
                    vi = feat_val["video_info"]
                    if isinstance(vi, dict) and "video_path" in vi:
                        for old_name, new_name in mappings.items():
                            vi["video_path"] = vi["video_path"].replace(
                                f"observation.images.{old_name}",
                                f"observation.images.{new_name}",
                            )

        await async_put_object(
            cfg, bucket, info_key,
            json.dumps(info, indent=2).encode(),
            content_type="application/json",
        )
        logger.info("Updated meta/info.json at %s", info_key)
    except Exception:
        logger.warning("Failed to update info.json for episode %s — skipping", episode_id, exc_info=True)

    # ── 4. Update Episode.video_paths in DB ──────────────────────────────────
    video_paths = dict(episode.video_paths) if episode.video_paths else {}
    for old_name, new_name in mappings.items():
        if old_name in video_paths:
            old_val = video_paths.pop(old_name)
            # Update the path string to reflect the new camera name
            new_val = old_val.replace(
                f"observation.images.{old_name}",
                f"observation.images.{new_name}",
            ) if isinstance(old_val, str) else old_val
            video_paths[new_name] = new_val

    await EpisodeRepo.update(db, episode_id, video_paths=video_paths)

    # ── 5. Delete old video files ────────────────────────────────────────────
    for key in old_keys:
        try:
            await async_delete_object(cfg, bucket, key)
            logger.info("Deleted old video %s", key)
        except Exception:
            logger.warning("Failed to delete old video %s", key, exc_info=True)
