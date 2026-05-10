"""Backfill missing parquet_path on episodes.

The station never sets parquet_path when creating episodes, but the QC parquet
viewer and ensemble pipeline need it. The path follows the LeRobot v2.1
convention: data/chunk-{chunk}/episode_{index}.parquet

Optionally verifies the file actually exists in R2/MinIO before updating.

Idempotent: skips episodes that already have parquet_path set.

Usage:
    cd teleop-manager/backend
    PYTHONPATH=. python scripts/seed/backfill_parquet_path.py --dry-run
    PYTHONPATH=. python scripts/seed/backfill_parquet_path.py
    PYTHONPATH=. python scripts/seed/backfill_parquet_path.py --verify
"""

import argparse
import asyncio
import logging

import boto3
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import (
    get_r2_s3_config,
    get_s3_config,
    settings,
    MINIO_BUCKET,
)
from core.infrastructure.database import async_session_factory, engine

logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
logger = logging.getLogger(__name__)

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


from core.infrastructure.s3_keys import parquet_path as derive_parquet_path  # noqa: E402


def verify_exists(s3_client, bucket: str, key: str) -> bool:
    """Check if an S3 object exists via HEAD request."""
    try:
        s3_client.head_object(Bucket=bucket, Key=key)
        return True
    except Exception:
        return False


VERIFY_CONCURRENCY = 50
BATCH_SIZE = 500


async def _verify_batch(rows, semaphore) -> tuple[list[tuple[str, str]], int]:
    """Verify S3 existence concurrently. Returns (valid_pairs, skipped_count)."""
    valid: list[tuple[str, str]] = []  # (ep_id, relative_path)
    skipped = 0

    async def check_one(ep_id, ep_index, s3_prefix, s3_bucket, cloud_sync):
        nonlocal skipped
        relative_path = derive_parquet_path(ep_index)
        if cloud_sync == "direct":
            s3_client = get_r2_client()
            bucket = s3_bucket or settings.r2_bucket_name
        else:
            s3_client = get_minio_client()
            bucket = s3_bucket or MINIO_BUCKET

        full_key = f"{s3_prefix}/{relative_path}"
        async with semaphore:
            exists = await asyncio.to_thread(verify_exists, s3_client, bucket, full_key)
        if not exists:
            logger.warning("  %s (idx=%d): NOT FOUND at %s/%s", ep_id, ep_index, bucket, full_key)
            skipped += 1
            return
        valid.append((ep_id, relative_path))

    tasks = []
    for row in rows:
        ep_id, ep_index, s3_prefix, s3_bucket, cloud_sync = row
        if ep_index is None or not s3_prefix:
            skipped += 1
            continue
        tasks.append(check_one(ep_id, ep_index, s3_prefix, s3_bucket, cloud_sync))

    await asyncio.gather(*tasks)
    return valid, skipped


async def backfill(dry_run: bool = False, verify: bool = False) -> tuple[int, int, int]:
    """Backfill parquet_path. Returns (found, updated, skipped_missing)."""
    async with async_session_factory() as db:
        result = await db.execute(text("""
            SELECT e.id, e.episode_index,
                   du.s3_prefix, du.s3_bucket, du.cloud_sync_status
            FROM episodes e
            JOIN dataset_uploads du ON du.episode_id = e.id
                AND du.status IN ('completed', 'verified')
            WHERE e.parquet_path IS NULL
              AND e.episode_index IS NOT NULL
            ORDER BY e.created_at
        """))
        rows = result.fetchall()

        if not rows:
            logger.info("No episodes need parquet_path backfill.")
            return 0, 0, 0

        logger.info("Found %d episodes with NULL parquet_path.", len(rows))

        skipped = 0

        if verify:
            semaphore = asyncio.Semaphore(VERIFY_CONCURRENCY)
            pairs, skipped = await _verify_batch(rows, semaphore)
            logger.info("Verified: %d valid, %d skipped.", len(pairs), skipped)
        else:
            pairs = []
            for row in rows:
                ep_id, ep_index, s3_prefix, s3_bucket, cloud_sync = row
                if ep_index is None:
                    skipped += 1
                    continue
                pairs.append((ep_id, derive_parquet_path(ep_index)))

        if not pairs:
            logger.info("Nothing to update.")
            return len(rows), 0, skipped

        logger.info("Updating %d episodes...", len(pairs))

        if not dry_run:
            # Batch update in chunks to avoid oversized queries
            for i in range(0, len(pairs), BATCH_SIZE):
                batch = pairs[i:i + BATCH_SIZE]
                # Use UPDATE FROM VALUES for a single round-trip per batch
                values_clause = ", ".join(
                    f"(:id_{j}, :path_{j})" for j in range(len(batch))
                )
                params = {}
                for j, (ep_id, path) in enumerate(batch):
                    params[f"id_{j}"] = ep_id
                    params[f"path_{j}"] = path

                await db.execute(text(f"""
                    UPDATE episodes SET parquet_path = v.path
                    FROM (VALUES {values_clause}) AS v(id, path)
                    WHERE episodes.id = v.id
                """), params)
                logger.info("  Batch %d–%d committed.", i, i + len(batch))

            await db.commit()

        return len(rows), len(pairs), skipped


async def main():
    parser = argparse.ArgumentParser(description="Backfill missing parquet_path on episodes")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be updated without modifying DB")
    parser.add_argument("--verify", action="store_true", help="HEAD-check each parquet file in S3 before updating")
    args = parser.parse_args()

    print("=== Backfill Episode parquet_path ===\n")
    if args.dry_run:
        print("  [DRY RUN — no changes will be made]\n")
    if args.verify:
        print("  [VERIFY — checking S3 existence before updating]\n")

    found, updated, skipped = await backfill(dry_run=args.dry_run, verify=args.verify)

    print(f"\n=== Summary ===")
    print(f"  Episodes with NULL parquet_path: {found}")
    print(f"  Episodes {'would update' if args.dry_run else 'updated'}: {updated}")
    if skipped:
        print(f"  Skipped (missing in S3): {skipped}")

    # Show remaining gaps
    async with engine.connect() as conn:
        r = await conn.execute(text("""
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE parquet_path IS NULL) AS null_parquet,
                COUNT(*) FILTER (WHERE parquet_path IS NOT NULL) AS has_parquet
            FROM episodes
            WHERE status = 'completed'
        """))
        row = r.fetchone()
        print(f"\n=== Current State (completed episodes) ===")
        print(f"  Total completed:    {row[0]}")
        print(f"  NULL parquet_path:  {row[1]}")
        print(f"  Has parquet_path:   {row[2]}")

    print("\nDone!")


if __name__ == "__main__":
    asyncio.run(main())
