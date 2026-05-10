#!/usr/bin/env python3
"""Backfill missing QC results for completed episodes with verified uploads.

Finds episodes that have a completed/verified DatasetUpload but no QcResult row,
runs ensure_qc_result() for each, then applies retroactive z-score flags per
collection.

Idempotent: ensure_qc_result skips episodes that already have a QcResult.

Run from teleop-manager root with backend venv:
  cd backend && PYTHONPATH=. uv run python ../scripts/backfill-qc.py [--dry-run] [--collection ID] [--batch-size N]

Options:
  --dry-run              List episodes that need QC without creating any
  --collection ID        Limit to a specific collection
  --batch-size N         Commit every N episodes (default 50)
  --concurrency N        Parallel S3 downloads / analyses (default 8)
  --database-url URL     Override TELEOP_DATABASE_URL (e.g. for prod)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

# Load .env from project root
_env_path = ROOT / ".env"
if _env_path.exists():
    for line in _env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            val = val.strip().strip("'\"")
            os.environ.setdefault(key, val)


def _apply_cli_overrides() -> argparse.Namespace:
    """Parse args early and apply env overrides BEFORE any backend imports.

    The SQLAlchemy engine is created at import time in core.infrastructure.database,
    so TELEOP_DATABASE_URL must be set before that module is first imported.
    """
    parser = argparse.ArgumentParser(
        description="Backfill missing QC results for completed episodes."
    )
    parser.add_argument("--dry-run", action="store_true", help="List gaps without creating QC results")
    parser.add_argument("--collection", default=None, help="Limit to a specific collection ID")
    parser.add_argument("--batch-size", type=int, default=50, help="Commit every N episodes (default 50)")
    parser.add_argument("--concurrency", type=int, default=8, help="Parallel S3 downloads / analyses (default 8)")
    parser.add_argument(
        "--database-url",
        default=None,
        help="Override TELEOP_DATABASE_URL (e.g. prod connection string)",
    )
    args = parser.parse_args()

    if args.database_url:
        # asyncpg doesn't understand ?sslmode=require — rewrite to ?ssl=require
        url = args.database_url.replace("sslmode=", "ssl=")
        os.environ["TELEOP_DATABASE_URL"] = url

    return args


async def run(
    dry_run: bool,
    collection_id: str | None,
    batch_size: int,
    concurrency: int,
) -> None:
    import asyncio
    import time

    from sqlalchemy import select

    from core.domains.episode.model import Episode
    from core.domains.upload.model import DatasetUpload, QcResult
    from core.infrastructure.database import async_session_factory

    # Build the gap query: completed episodes with a completed/verified upload
    # but no QcResult row.
    query = (
        select(Episode)
        .join(DatasetUpload, DatasetUpload.episode_id == Episode.id)
        .outerjoin(QcResult, QcResult.episode_id == Episode.id)
        .where(Episode.status == "completed")
        .where(DatasetUpload.status.in_(("completed", "verified")))
        .where(QcResult.id.is_(None))
        .order_by(Episode.created_at)
    )

    if collection_id:
        query = query.where(Episode.collection_id == collection_id)

    async with async_session_factory() as db:
        result = await db.execute(query)
        episodes = result.scalars().all()

    total = len(episodes)
    if total == 0:
        print("No episodes with missing QC results found.")
        return

    print(f"Found {total} episode(s) missing QC results (concurrency={concurrency}).")

    if dry_run:
        collections: dict[str, int] = {}
        for ep in episodes:
            collections[ep.collection_id] = collections.get(ep.collection_id, 0) + 1
        print("\nBreakdown by collection:")
        for cid, count in sorted(collections.items(), key=lambda x: -x[1]):
            print(f"  {cid}: {count} episodes")
        return

    # Process episodes concurrently in batches.
    # Each task gets its own DB session to avoid SQLAlchemy session sharing issues.
    from core.domains.episode.lifecycle import ensure_qc_result, retroactive_zscore_pass

    created = 0
    failed = 0
    affected_collections: set[str] = set()
    sem = asyncio.Semaphore(concurrency)
    t0 = time.monotonic()

    async def _process_one(episode_id: str, collection_id: str) -> bool:
        """Process a single episode. Returns True on success."""
        async with sem:
            async with async_session_factory() as db:
                try:
                    ep = await db.get(Episode, episode_id)
                    if ep is None:
                        return False
                    await ensure_qc_result(db, ep)
                    await db.commit()
                    return True
                except Exception as e:
                    print(f"  Failed episode {episode_id}: {e}")
                    await db.rollback()
                    return False

    # Launch in chunks of batch_size so we get progress updates
    for start in range(0, total, batch_size):
        chunk = episodes[start : start + batch_size]
        tasks = [
            asyncio.create_task(_process_one(ep.id, ep.collection_id))
            for ep in chunk
        ]
        results = await asyncio.gather(*tasks)
        for ep, ok in zip(chunk, results):
            if ok:
                created += 1
                affected_collections.add(ep.collection_id)
            else:
                failed += 1
        done = min(start + batch_size, total)
        elapsed = time.monotonic() - t0
        rate = done / elapsed if elapsed > 0 else 0
        eta = (total - done) / rate if rate > 0 else 0
        print(f"  Processed {done}/{total}  ({rate:.1f} ep/s, ~{eta:.0f}s remaining)")

    # Z-score pass for affected collections
    zscore_updated = 0
    async with async_session_factory() as db:
        for cid in affected_collections:
            try:
                updated = await retroactive_zscore_pass(db, cid)
                zscore_updated += updated
            except Exception as e:
                print(f"  Z-score failed for collection {cid}: {e}")
                await db.rollback()

        if zscore_updated:
            await db.commit()

    elapsed = time.monotonic() - t0
    print(
        f"\nDone in {elapsed:.0f}s: {created} QC results created, {failed} failed, "
        f"{len(affected_collections)} collection(s) affected, "
        f"{zscore_updated} z-score updates."
    )


def main() -> None:
    args = _apply_cli_overrides()

    # Print which DB we're targeting (mask password)
    db_url = os.environ.get("TELEOP_DATABASE_URL", "")
    if db_url:
        from urllib.parse import urlparse
        parsed = urlparse(db_url)
        safe = f"{parsed.scheme}://{parsed.username}:***@{parsed.hostname}:{parsed.port}{parsed.path}"
        print(f"Target database: {safe}")

    import asyncio
    asyncio.run(run(
        dry_run=args.dry_run,
        collection_id=args.collection,
        batch_size=args.batch_size,
        concurrency=args.concurrency,
    ))


if __name__ == "__main__":
    main()
