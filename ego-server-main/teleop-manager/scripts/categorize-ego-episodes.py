#!/usr/bin/env python3
"""Backfill category/subcategory on ego_episodes from CATEGORY_MAP.

Joins ego_episodes -> ego_datasets on dataset_id, looks up dataset.name
in the CATEGORY_MAP, and bulk-updates episodes that are missing category.

Run from teleop-manager root with backend venv:
  cd backend && PYTHONPATH=. uv run python ../scripts/categorize-ego-episodes.py [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

# Load .env
_env_path = ROOT / ".env"
if _env_path.exists():
    for line in _env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            val = val.strip().strip("'\"")
            os.environ.setdefault(key, val)

from sqlalchemy import select, update
from core.infrastructure.database import engine as async_engine, async_session_factory
from core.domains.ego_episode.model import EgoEpisode
from core.domains.ego_dataset.model import EgoDataset
from services.ego.workflows import CATEGORY_MAP


async def categorize(dry_run: bool = False) -> None:
    async with async_session_factory() as db:
        # Find uncategorized episodes joined with their dataset name
        stmt = (
            select(EgoDataset.name, EgoDataset.id)
            .distinct()
            .join(EgoEpisode, EgoEpisode.dataset_id == EgoDataset.id)
            .where(EgoEpisode.category.is_(None))
        )
        result = await db.execute(stmt)
        rows = result.all()

        total_updated = 0
        for ds_name, ds_id in rows:
            cat_entry = CATEGORY_MAP.get(ds_name)
            if not cat_entry:
                # Count how many uncategorized episodes in this dataset
                count_stmt = (
                    select(EgoEpisode.id)
                    .where(EgoEpisode.dataset_id == ds_id, EgoEpisode.category.is_(None))
                )
                count_result = await db.execute(count_stmt)
                skip_count = len(count_result.all())
                print(f"  SKIP  {ds_name:40s} ({skip_count:4d} episodes) — not in CATEGORY_MAP")
                continue

            category, subcategory = cat_entry
            if dry_run:
                count_stmt = (
                    select(EgoEpisode.id)
                    .where(EgoEpisode.dataset_id == ds_id, EgoEpisode.category.is_(None))
                )
                count_result = await db.execute(count_stmt)
                count = len(count_result.all())
                print(f"  DRY   {ds_name:40s} -> {category} / {subcategory} ({count} episodes)")
                total_updated += count
            else:
                up_stmt = (
                    update(EgoEpisode)
                    .where(EgoEpisode.dataset_id == ds_id, EgoEpisode.category.is_(None))
                    .values(category=category, subcategory=subcategory)
                )
                r = await db.execute(up_stmt)
                print(f"  SET   {ds_name:40s} -> {category} / {subcategory} ({r.rowcount} episodes)")
                total_updated += r.rowcount

        if not dry_run:
            await db.commit()

        print(f"\nTotal updated: {total_updated}")

        # Verification: count remaining uncategorized
        remaining = await db.execute(
            select(EgoEpisode.id).where(EgoEpisode.category.is_(None))
        )
        remaining_count = len(remaining.all())
        print(f"Remaining uncategorized: {remaining_count}")

    await async_engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Categorize ego episodes from CATEGORY_MAP")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be done without writing")
    args = parser.parse_args()
    asyncio.run(categorize(dry_run=args.dry_run))
