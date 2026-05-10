#!/usr/bin/env python3
"""Discover .egorec files in the ego R2 bucket and seed missing ones into the DB.

Scans the R2 bucket for raw .egorec files (skipping derived artifacts like
clean/, hamer/, rrd/, previews/), finds any not yet tracked in ego_episodes,
groups them by top-level folder (= dataset), and inserts them.

Existing episodes are left untouched. New datasets are created as needed.

Requires local-ego .env for R2 credentials (same bucket).

Usage (from teleop-manager/backend/):
    PYTHONPATH=. .venv/bin/python ../scripts/dev/seed-ego-from-r2.py
    PYTHONPATH=. .venv/bin/python ../scripts/dev/seed-ego-from-r2.py --dry-run
"""
import argparse
import asyncio
import os
import sys
import uuid
from collections import defaultdict
from pathlib import Path

import boto3
from sqlalchemy import select, text, func

# Load local-ego .env for R2 credentials
_candidates = [
    Path(__file__).resolve().parent.parent.parent.parent.parent / "local-ego" / ".env",
    Path(__file__).resolve().parent.parent.parent.parent / "local-ego" / ".env",
]
if os.environ.get("LOCAL_EGO_DIR"):
    _candidates.insert(0, Path(os.environ["LOCAL_EGO_DIR"]) / ".env")
LOCAL_EGO_ENV = next((p for p in _candidates if p.exists()), None)

if LOCAL_EGO_ENV is None:
    print("Error: local-ego .env not found (needed for R2 credentials).")
    sys.exit(1)

_local_ego_vars = {}
for line in LOCAL_EGO_ENV.read_text().splitlines():
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    if "=" in line:
        k, v = line.split("=", 1)
        _local_ego_vars[k.strip()] = v.strip()

from core.infrastructure.database import async_session_factory
from core.models import *  # noqa: F401,F403
from core.domains.ego_dataset.model import EgoDataset
from core.domains.ego_episode.model import EgoEpisode

SYNC_TAG = "local-ego-sync"
SKIP_PREFIXES = ("clean/", "hamer/", "rrd/", "previews/")


def make_deterministic_uuid(prefix: str, source_id: int | str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"local-ego:{prefix}:{source_id}"))


def list_r2_egorecs() -> dict[str, int]:
    """List all raw .egorec files in R2. Returns {key: size_bytes}."""
    s3 = boto3.client("s3",
        endpoint_url=_local_ego_vars["R2_ENDPOINT"],
        aws_access_key_id=_local_ego_vars["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=_local_ego_vars["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
    )
    bucket = _local_ego_vars.get("TELEOP_R2_EGO_BUCKET_NAME", "ego-data-verlet")
    result = {}
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if not key.endswith(".egorec"):
                continue
            if key.startswith(SKIP_PREFIXES):
                continue
            result[key] = obj["Size"]
    return result


async def seed(dry_run: bool):
    print("\n  Listing R2 bucket for .egorec files...")
    r2_files = list_r2_egorecs()
    print(f"  Found {len(r2_files)} raw .egorec files in R2")

    async with async_session_factory() as db:
        # Get all existing s3_keys
        result = await db.execute(select(EgoEpisode.s3_key).where(EgoEpisode.s3_key.isnot(None)))
        existing_keys = {row[0] for row in result.fetchall()}
        print(f"  {len(existing_keys)} episodes already in DB")

        new_keys = {k: v for k, v in r2_files.items() if k not in existing_keys}
        if not new_keys:
            print("\n  No new files to seed. Everything is already tracked.")
            return

        # Group by dataset (top-level folder)
        by_dataset: dict[str, list[tuple[str, int]]] = defaultdict(list)
        for key, size in new_keys.items():
            ds_name = key.split("/")[0]
            by_dataset[ds_name].append((key, size))

        print(f"\n  {len(new_keys)} new files across {len(by_dataset)} datasets:")
        for ds_name, files in sorted(by_dataset.items()):
            print(f"    {ds_name}: {len(files)} new episodes")

        if dry_run:
            print("\n  Dry run — no changes made.")
            return

        # Load existing datasets
        result = await db.execute(select(EgoDataset))
        dataset_map = {ds.name: ds for ds in result.scalars().all()}

        total_inserted = 0
        for ds_name, files in sorted(by_dataset.items()):
            # Find or create dataset
            dataset = dataset_map.get(ds_name)
            if not dataset:
                dataset = EgoDataset(
                    id=make_deterministic_uuid("dataset", ds_name),
                    name=ds_name,
                    device_id="ego-pipeline",
                    tags=[SYNC_TAG],
                    episode_count=0,
                    total_duration_s=0.0,
                    total_size_bytes=0,
                    status="approved",
                )
                db.add(dataset)
                await db.flush()
                dataset_map[ds_name] = dataset
                print(f"    Created dataset '{ds_name}'")

            for key, size in files:
                ep = EgoEpisode(
                    id=str(uuid.uuid4()),
                    dataset_id=dataset.id,
                    filename=key,
                    session_name=Path(key).stem,
                    status="uploaded",
                    frame_count=0,
                    duration_s=0.0,
                    file_size_bytes=size,
                    s3_key=key,
                    has_depth=True,
                    has_imu=False,
                    proxy_status="pending",
                )
                db.add(ep)
                total_inserted += 1

        await db.flush()

        # Update dataset aggregates
        await db.execute(text("""
            UPDATE ego_datasets d
            SET episode_count = sub.cnt,
                total_size_bytes = sub.total_size,
                total_duration_s = sub.total_dur
            FROM (
                SELECT dataset_id,
                       COUNT(*) as cnt,
                       COALESCE(SUM(file_size_bytes), 0) as total_size,
                       COALESCE(SUM(duration_s), 0) as total_dur
                FROM ego_episodes
                GROUP BY dataset_id
            ) sub
            WHERE d.id = sub.dataset_id
        """))

        await db.commit()

    print(f"\n  Seeded {total_inserted} new episodes across {len(by_dataset)} datasets.")


def main():
    parser = argparse.ArgumentParser(description="Seed ego episodes from R2 bucket")
    parser.add_argument("--dry-run", action="store_true", help="List new files without inserting")
    args = parser.parse_args()
    asyncio.run(seed(args.dry_run))


if __name__ == "__main__":
    main()
