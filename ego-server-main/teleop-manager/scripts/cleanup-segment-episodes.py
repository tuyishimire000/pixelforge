#!/usr/bin/env python3
"""Delete ego episodes that were incorrectly ingested from pipeline output prefixes.

The backfill-ego-from-r2.py script previously ingested .egorec files from ALL
R2 prefixes, including clean/, hamer/, previews/, and rrd/. Files under these
prefixes are pipeline outputs (cropped segments, HaMeR results, etc.), not raw
episodes. This script identifies and removes them along with their dependent
rows (ego_processing_jobs, ego_segments).

Uses raw SQL to avoid ORM model drift between local code and production schema.
Idempotent: safe to run multiple times.

Run against production (Neon):
  cd backend
  TELEOP_DATABASE_URL="postgresql+asyncpg://..." PYTHONPATH=. uv run python ../scripts/cleanup-segment-episodes.py

Options:
  --dry-run   Show what would be deleted without modifying the database
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

_env_path = ROOT / ".env"
if _env_path.exists():
    for line in _env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            val = val.strip().strip("'\"")
            os.environ.setdefault(key, val)


async def run(dry_run: bool) -> None:
    from sqlalchemy import text
    from core.infrastructure.database import async_session_factory

    async with async_session_factory() as db:
        # Find episodes whose s3_key starts with a pipeline prefix
        bad_episodes = (await db.execute(text("""
            SELECT id, s3_key, dataset_id
            FROM ego_episodes
            WHERE s3_key LIKE 'clean/%'
               OR s3_key LIKE 'hamer/%'
               OR s3_key LIKE 'previews/%'
               OR s3_key LIKE 'rrd/%'
        """))).all()

        if not bad_episodes:
            print("No pipeline-output episodes found. Database is clean.")
            return

        bad_ids = [row.id for row in bad_episodes]
        affected_datasets = {row.dataset_id for row in bad_episodes}

        # Count by prefix
        prefix_counts: dict[str, int] = {}
        for row in bad_episodes:
            prefix = row.s3_key.split("/")[0]
            prefix_counts[prefix] = prefix_counts.get(prefix, 0) + 1

        print(f"Found {len(bad_episodes)} episode(s) from pipeline prefixes:")
        for prefix, count in sorted(prefix_counts.items()):
            print(f"  {prefix}/: {count}")

        if dry_run:
            print("\n--dry-run: no changes made")
            return

        # Delete dependents first (FK constraints), then episodes
        seg_result = await db.execute(text("""
            DELETE FROM ego_segments WHERE episode_id = ANY(:ids)
        """), {"ids": bad_ids})

        ep_result = await db.execute(text("""
            DELETE FROM ego_episodes WHERE id = ANY(:ids)
        """), {"ids": bad_ids})

        print(f"\nDeleted:")
        print(f"  {seg_result.rowcount} segment(s)")
        print(f"  {ep_result.rowcount} episode(s)")

        # Clean up orphaned pipeline-named datasets
        for ds_id in affected_datasets:
            remaining = (await db.execute(text("""
                SELECT count(*) FROM ego_episodes WHERE dataset_id = :ds_id
            """), {"ds_id": ds_id})).scalar_one()

            if remaining == 0:
                ds_name = (await db.execute(text("""
                    SELECT name FROM ego_datasets WHERE id = :ds_id
                """), {"ds_id": ds_id})).scalar_one_or_none()

                if ds_name in ("clean", "hamer", "previews", "rrd"):
                    await db.execute(text("""
                        DELETE FROM ego_datasets WHERE id = :ds_id
                    """), {"ds_id": ds_id})
                    print(f"  Deleted orphaned dataset '{ds_name}' ({ds_id})")
            else:
                # Re-sync denormalized counts
                stats = (await db.execute(text("""
                    SELECT count(*),
                           coalesce(sum(duration_s), 0),
                           coalesce(sum(file_size_bytes), 0)
                    FROM ego_episodes WHERE dataset_id = :ds_id
                """), {"ds_id": ds_id})).one()

                await db.execute(text("""
                    UPDATE ego_datasets
                    SET episode_count = :cnt,
                        total_duration_s = :dur,
                        total_size_bytes = :sz
                    WHERE id = :ds_id
                """), {"cnt": stats[0], "dur": float(stats[1]), "sz": stats[2], "ds_id": ds_id})

        await db.commit()
        print("\nCleanup committed successfully.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Delete pipeline-output episodes from ego DB")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be deleted")
    args = parser.parse_args()
    asyncio.run(run(dry_run=args.dry_run))


if __name__ == "__main__":
    main()
