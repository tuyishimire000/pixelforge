"""Backfill missing episode metadata (frame_count, duration_secs, video_paths).

Finds completed episodes where frame_count=0 or duration_secs<=0, reads the
actual parquet file from S3 to derive the correct values, discovers camera
video paths, and updates the DB records.

Idempotent: skips episodes that already have frame_count > 0 and duration > 0.

Usage:
    cd teleop-manager/backend
    PYTHONPATH=. python scripts/seed/backfill_episode_metadata.py
    PYTHONPATH=. python scripts/seed/backfill_episode_metadata.py --dry-run
"""

import argparse
import asyncio
import io
import json
import logging

import boto3
import pyarrow.parquet as pq
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import (
    get_r2_s3_config,
    get_s3_config,
    settings,
    MINIO_BUCKET,
)
from core.infrastructure.database import async_session_factory, engine
from core.infrastructure.s3_keys import parquet_key as make_parquet_key, video_dir_prefix as make_video_dir_prefix, episode_video_suffix as make_episode_suffix

logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
logger = logging.getLogger(__name__)

# Reuse the same S3 clients across the script
_r2_client = None
_minio_client = None


def get_r2_client():
    global _r2_client
    if _r2_client is None:
        _r2_client = boto3.client("s3", **get_r2_s3_config())
    return _r2_client


def get_minio_client():
    global _minio_client
    if _minio_client is None:
        _minio_client = boto3.client("s3", **get_s3_config())
    return _minio_client


def read_parquet_row_count(s3_client, bucket: str, prefix: str, episode_index: int) -> int | None:
    """Read the parquet file and return its row count."""
    key = make_parquet_key(prefix, episode_index)
    try:
        resp = s3_client.get_object(Bucket=bucket, Key=key)
        buf = io.BytesIO(resp["Body"].read())
        pf = pq.ParquetFile(buf)
        return pf.metadata.num_rows
    except Exception as e:
        logger.debug("Could not read parquet at %s/%s: %s", bucket, key, e)
        return None


def read_dataset_fps(s3_client, bucket: str, prefix: str) -> int | None:
    """Read target FPS from the dataset's meta/info.json."""
    key = f"{prefix}/meta/info.json"
    try:
        resp = s3_client.get_object(Bucket=bucket, Key=key)
        info = json.loads(resp["Body"].read())
        fps = info.get("fps")
        return int(fps) if fps is not None else None
    except Exception:
        return None


def discover_video_paths(s3_client, bucket: str, prefix: str, episode_index: int) -> dict[str, str] | None:
    """List video objects for an episode and return {camera_name: s3_key}."""
    video_prefix = make_video_dir_prefix(prefix, episode_index)
    episode_suffix = make_episode_suffix(episode_index)

    try:
        paginator = s3_client.get_paginator("list_objects_v2")
        objects = []
        for page in paginator.paginate(Bucket=bucket, Prefix=video_prefix):
            objects.extend(page.get("Contents", []))
    except Exception as e:
        logger.debug("Could not list videos at %s/%s: %s", bucket, video_prefix, e)
        return None

    if not objects:
        return None

    paths: dict[str, str] = {}
    for obj in objects:
        key = obj["Key"]
        if not key.endswith(episode_suffix):
            continue
        # Extract camera name from directory structure
        rel = key[len(video_prefix):]
        dir_name = rel.split("/")[0]
        camera_name = dir_name.removeprefix("observation.images.")
        paths[camera_name] = key

    return paths if paths else None


async def backfill(dry_run: bool = False) -> tuple[int, int]:
    """Find and fix episodes with missing metadata. Returns (found, updated)."""
    async with async_session_factory() as db:
        # Find completed episodes missing frame_count or duration
        result = await db.execute(text("""
            SELECT e.id, e.episode_index, e.frame_count, e.duration_secs,
                   e.video_paths, e.collection_id,
                   du.s3_prefix, du.s3_bucket, du.cloud_sync_status
            FROM episodes e
            JOIN dataset_uploads du ON du.episode_id = e.id
                AND du.status IN ('completed', 'verified')
            WHERE e.status = 'completed'
              AND (e.frame_count = 0 OR e.duration_secs <= 0 OR e.video_paths IS NULL)
            ORDER BY e.created_at
        """))
        rows = result.fetchall()

        if not rows:
            logger.info("No episodes need backfill.")
            return 0, 0

        logger.info("Found %d episodes with missing metadata.", len(rows))

        updated = 0
        for row in rows:
            ep_id, ep_index, db_frames, db_duration, db_video_paths, col_id, \
                s3_prefix, s3_bucket, cloud_sync = row

            if not s3_prefix:
                logger.warning("  Episode %s: no s3_prefix in upload, skipping.", ep_id)
                continue

            # Pick the right S3 client + bucket
            if cloud_sync == "direct":
                s3_client = get_r2_client()
                bucket = s3_bucket or settings.r2_bucket_name
            else:
                s3_client = get_minio_client()
                bucket = s3_bucket or MINIO_BUCKET

            # Read parquet row count
            new_frames = db_frames
            new_duration = db_duration
            if db_frames == 0 or db_duration <= 0:
                parquet_rows = await asyncio.to_thread(
                    read_parquet_row_count, s3_client, bucket, s3_prefix, ep_index
                )
                if parquet_rows is not None and parquet_rows > 0:
                    new_frames = parquet_rows
                    if db_duration <= 0:
                        fps = await asyncio.to_thread(
                            read_dataset_fps, s3_client, bucket, s3_prefix
                        )
                        fps = fps or 30
                        new_duration = round(parquet_rows / fps, 2)
                else:
                    logger.warning("  Episode %s (idx=%d): parquet unreadable, skipping.", ep_id, ep_index)
                    continue

            # Discover video paths if missing
            new_video_paths = db_video_paths
            if not db_video_paths:
                videos = await asyncio.to_thread(
                    discover_video_paths, s3_client, bucket, s3_prefix, ep_index
                )
                if videos:
                    new_video_paths = videos

            # Check if anything actually changed
            frames_changed = new_frames != db_frames
            duration_changed = new_duration != db_duration
            videos_changed = new_video_paths != db_video_paths
            if not (frames_changed or duration_changed or videos_changed):
                continue

            cameras = list(new_video_paths.keys()) if new_video_paths else []
            logger.info(
                "  Episode %s (idx=%d): frames %d→%d, duration %.1f→%.1fs, cameras=%s",
                ep_id, ep_index, db_frames, new_frames, db_duration, new_duration, cameras,
            )

            if not dry_run:
                await db.execute(text("""
                    UPDATE episodes
                    SET frame_count = :frames,
                        duration_secs = :duration,
                        video_paths = COALESCE(:videos, video_paths)
                    WHERE id = :id
                """), {
                    "id": ep_id,
                    "frames": new_frames,
                    "duration": new_duration,
                    "videos": json.dumps(new_video_paths) if new_video_paths and videos_changed else None,
                })
            updated += 1

        if not dry_run and updated > 0:
            await db.commit()

        return len(rows), updated


async def main():
    parser = argparse.ArgumentParser(description="Backfill missing episode metadata from S3")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be updated without modifying DB")
    args = parser.parse_args()

    print("=== Backfill Episode Metadata ===\n")
    if args.dry_run:
        print("  [DRY RUN — no changes will be made]\n")

    found, updated = await backfill(dry_run=args.dry_run)

    print(f"\n=== Summary ===")
    print(f"  Episodes needing backfill: {found}")
    print(f"  Episodes {'would update' if args.dry_run else 'updated'}: {updated}")

    # Show remaining gaps
    async with engine.connect() as conn:
        r = await conn.execute(text("""
            SELECT
                COUNT(*) AS total_completed,
                COUNT(*) FILTER (WHERE frame_count = 0) AS zero_frames,
                COUNT(*) FILTER (WHERE duration_secs <= 0) AS zero_duration,
                COUNT(*) FILTER (WHERE video_paths IS NULL) AS no_videos
            FROM episodes
            WHERE status = 'completed'
        """))
        row = r.fetchone()
        print(f"\n=== Remaining Gaps (completed episodes) ===")
        print(f"  Total completed: {row[0]}")
        print(f"  Zero frames:     {row[1]}")
        print(f"  Zero duration:   {row[2]}")
        print(f"  No video_paths:  {row[3]}")

    print("\nDone!")


if __name__ == "__main__":
    asyncio.run(main())
