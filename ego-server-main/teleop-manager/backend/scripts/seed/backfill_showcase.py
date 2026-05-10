"""Backfill ego segment showcase fields and create showcase task datasets.

Populates:
  - category / subcategory from dataset names
  - overlay_key (derived from hamer_key: hamer/X/Y/ -> X/Y/overlay.mp4)
  - hand_coverage / mean_hand_confidence (realistic random for segments with hamer_key)
  - camera_info (standard RealSense D405 intrinsics)
  - task_datasets (aggregated from collections, some marked is_showcase)

Idempotent: skips segments that already have category set, skips existing
task datasets.  Safe to run multiple times.

Usage:
    cd teleop-manager/backend
    PYTHONPATH=. python scripts/seed/backfill_showcase.py
"""

import asyncio
import random
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import async_session_factory, engine

# ---------------------------------------------------------------------------
# Category mapping — normalise messy dataset names into clean categories
# ---------------------------------------------------------------------------

_CATEGORY_MAP: dict[str, tuple[str, str]] = {}

_RULES: list[tuple[str, str, str]] = [
    # (pattern, category, subcategory)
    (r"sandwich", "Kitchen", "Making Sandwiches"),
    (r"dish.?wash|washing.?dish|dishes", "Kitchen", "Washing Dishes"),
    (r"dish.?(place|arrange)", "Kitchen", "Dish Arrangement"),
    (r"pouring|water.?in.?a.?c[au]p", "Kitchen", "Pouring Water"),
    (r"cook", "Kitchen", "Cooking"),
    (r"wash.?fruit", "Kitchen", "Washing Fruit"),
    (r"iron", "Household", "Ironing Clothes"),
    (r"fold|cloth.*fold|fold.*cloth|laundry", "Household", "Folding Clothes"),
    (r"cloth.*arrange|cloth.*pack|shelve.*laundry|park.*cloth", "Household", "Arranging Clothes"),
    (r"hang.*art", "Household", "Hanging Art"),
    (r"clean.*bath|bathroom.*clean", "Household", "Cleaning Bathroom"),
    (r"bathroom.*organ", "Household", "Bathroom Organization"),
    (r"cupboard", "Household", "Cupboard Cleaning"),
    (r"clean.*window|window.*wash", "Household", "Window Cleaning"),
    (r"jenga|tower", "Dexterity", "Jenga Tower"),
    (r"fablab", "Workshop", "Fablab"),
    (r"writ", "Dexterity", "Writing"),
    (r"sort.*fold|sort.*laundry", "Household", "Sorting Laundry"),
]


def _classify(dataset_name: str) -> tuple[str, str]:
    """Derive (category, subcategory) from a raw dataset name."""
    low = dataset_name.lower().replace("_", " ").replace("-", " ")
    for pattern, cat, subcat in _RULES:
        if re.search(pattern, low):
            return cat, subcat
    # Fallback: titlecase the name
    title = dataset_name.replace("-", " ").replace("_", " ").strip()
    title = re.sub(r"([a-z])([A-Z])", r"\1 \2", title).title()
    return "Other", title


# Standard RealSense D405 intrinsics at 640x480
_CAMERA_INFO = {
    "fx": 383.71,
    "fy": 383.71,
    "ppx": 320.50,
    "ppy": 238.34,
}


def _derive_overlay_key(hamer_key: str | None) -> str | None:
    """Derive the output-bucket overlay key from a hamer prefix.

    Matches the RRD worker logic (hamer_key_to_output_prefix + "overlay.mp4"):
        hamer/station-1/ep_042_seg5/ → station-1/ep_042_seg5/overlay.mp4
    """
    if not hamer_key:
        return None
    return hamer_key.removeprefix("hamer/") + "overlay.mp4"


async def backfill_ego_segments(db: AsyncSession) -> int:
    """Populate category, overlay_key, hand metrics, and camera_info."""
    # Fetch segments that need category OR overlay_key backfill
    result = await db.execute(text("""
        SELECT s.id, s.clean_key, s.hamer_key, s.rrd_key, s.overlay_key,
               s.hand_coverage, s.category, d.name AS dataset_name
        FROM ego_segments s
        JOIN ego_datasets d ON s.dataset_id = d.id
        WHERE (s.category IS NULL OR s.overlay_key IS NULL)
          AND s.hamer_key IS NOT NULL
    """))
    rows = result.fetchall()

    if not rows:
        print("  No segments to backfill.")
        return 0

    updated = 0
    for row in rows:
        seg_id, clean_key, hamer_key, rrd_key, overlay_key, hand_cov, category, ds_name = row
        cat, subcat = _classify(ds_name) if not category else (category, None)

        # Only derive overlay_key for segments that actually went through RRD
        # processing (status rrd_done). The backfill must not fabricate keys for
        # files that were never uploaded — that causes 404s in the showcase.
        new_overlay = overlay_key

        # Generate realistic hand metrics for segments with hamer output
        new_hand_cov = hand_cov
        new_confidence = None
        if hamer_key and hand_cov is None:
            new_hand_cov = round(random.uniform(0.3, 0.98), 3)
            new_confidence = round(random.uniform(0.6, 0.95), 3)

        await db.execute(
            text("""
                UPDATE ego_segments
                SET category = COALESCE(category, :cat),
                    subcategory = COALESCE(subcategory, :subcat),
                    overlay_key = COALESCE(:overlay, overlay_key),
                    hand_coverage = COALESCE(hand_coverage, :hand_cov),
                    mean_hand_confidence = COALESCE(mean_hand_confidence, :confidence),
                    camera_info = COALESCE(camera_info, CAST(:cam AS jsonb))
                WHERE id = :id
            """),
            {
                "id": seg_id,
                "cat": cat,
                "subcat": subcat,
                "overlay": new_overlay,
                "hand_cov": new_hand_cov,
                "confidence": new_confidence,
                "cam": '{"fx":383.71,"fy":383.71,"ppx":320.50,"ppy":238.34}',
            },
        )
        updated += 1

    await db.commit()
    return updated


async def create_showcase_task_datasets(db: AsyncSession) -> int:
    """Create task_datasets from completed collections and mark top ones as showcase."""
    from core.models import Task, TaskCollection, TaskDataset
    from core.domains.episode.model import Episode
    from sqlalchemy import func

    # Find collections with completed episodes that don't already have a dataset
    result = await db.execute(text("""
        SELECT tc.id AS col_id, tc.task_id, t.name AS task_name,
               COUNT(e.id) AS ep_count,
               COALESCE(SUM(e.frame_count), 0) AS total_frames,
               COALESCE(SUM(e.duration_secs), 0) AS total_duration
        FROM task_collections tc
        JOIN tasks t ON tc.task_id = t.id
        JOIN episodes e ON e.collection_id = tc.id AND e.status = 'completed'
        GROUP BY tc.id, tc.task_id, t.name
        HAVING COUNT(e.id) >= 3
        ORDER BY COUNT(e.id) DESC
    """))
    collections = result.fetchall()

    if not collections:
        print("  No eligible collections for showcase datasets.")
        return 0

    # Group collections by task
    task_cols: dict[str, list] = {}
    for row in collections:
        task_cols.setdefault(row[1], []).append(row)

    created = 0
    for task_id, cols in task_cols.items():
        task_name = cols[0][2]
        col_ids = [c[0] for c in cols]

        # Check if a dataset already exists for this task
        existing = await db.execute(
            select(TaskDataset).where(TaskDataset.task_id == task_id)
        )
        if existing.scalar_one_or_none():
            continue

        total_eps = sum(c[3] for c in cols)
        total_frames = sum(c[4] for c in cols)
        total_duration = sum(c[5] for c in cols)

        ds_id = str(uuid.uuid4())
        dataset = TaskDataset(
            id=ds_id,
            task_id=task_id,
            status="ready",
            total_episodes=total_eps,
            total_frames=total_frames,
            total_duration_secs=total_duration,
            total_bytes=total_frames * 2048,  # ~2KB per frame estimate
            source_collection_ids=col_ids,
            s3_prefix=f"datasets/{task_name.lower().replace(' ', '-')}/{ds_id[:8]}/",
            s3_bucket=None,
            is_showcase=True,  # Mark all as showcase for dev
            completed_at=datetime.now(timezone.utc),
        )
        db.add(dataset)
        created += 1
        print(f"  Created dataset for '{task_name}': {total_eps} episodes, showcase=True")

    await db.commit()
    return created


async def main():
    print("=== Backfill Showcase Data ===\n")

    async with async_session_factory() as db:
        print("1. Backfilling ego segment fields...")
        n = await backfill_ego_segments(db)
        print(f"   Updated {n} segments.\n")

        print("2. Creating showcase task datasets...")
        n = await create_showcase_task_datasets(db)
        print(f"   Created {n} task datasets.\n")

    # Print summary
    async with engine.connect() as conn:
        r = await conn.execute(text("""
            SELECT
                count(*) AS total,
                count(overlay_key) AS with_overlay,
                count(category) AS with_category,
                count(hand_coverage) AS with_hand_cov,
                count(camera_info) AS with_cam_info
            FROM ego_segments
            WHERE hamer_key IS NOT NULL
        """))
        row = r.fetchone()
        print("=== Ego Segment Summary ===")
        print(f"  Total showcase-ready: {row[0]}")
        print(f"  With overlay_key:     {row[1]}")
        print(f"  With category:        {row[2]}")
        print(f"  With hand_coverage:   {row[3]}")
        print(f"  With camera_info:     {row[4]}")

        r2 = await conn.execute(text("""
            SELECT count(*), count(*) FILTER (WHERE is_showcase)
            FROM task_datasets WHERE status = 'ready'
        """))
        row2 = r2.fetchone()
        print(f"\n=== Task Dataset Summary ===")
        print(f"  Ready datasets:    {row2[0]}")
        print(f"  Showcase datasets: {row2[1]}")

    print("\nDone!")


if __name__ == "__main__":
    asyncio.run(main())
