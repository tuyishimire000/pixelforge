#!/usr/bin/env python3
"""Sync episodes and segments from the local-ego Neon DB into the verlet-server local DB.

Reads from local-ego's production Neon DB (psycopg2 schema: episodes + segments)
and writes into verlet-server's ego domain (ego_datasets, ego_episodes, ego_segments).

A single EgoDataset "local-ego" is created (or reused) to hold all synced episodes.

Requires:
  - local-ego repo at ../local-ego (reads its .env for TELEOP_DATABASE_URL)
  - verlet-server backend venv with dependencies installed

Usage (from teleop-manager/backend/):
    PYTHONPATH=. python ../scripts/dev/sync-local-ego.py
    PYTHONPATH=. python ../scripts/dev/sync-local-ego.py --force     # skip confirmation
    PYTHONPATH=. python ../scripts/dev/sync-local-ego.py --db-only   # skip truncate, upsert only
"""
import argparse
import asyncio
import os
import sys
import uuid
from pathlib import Path

import psycopg2
from sqlalchemy import select, text, func
from sqlalchemy.ext.asyncio import AsyncSession

# Load local-ego .env to get its DATABASE_URL
# Try common locations: sibling to verlet-server, or LOCAL_EGO_DIR env var
_candidates = [
    Path(__file__).resolve().parent.parent.parent.parent.parent / "local-ego" / ".env",  # ~/GitHub/local-ego
    Path(__file__).resolve().parent.parent.parent.parent / "local-ego" / ".env",  # verlet-server/local-ego
]
if os.environ.get("LOCAL_EGO_DIR"):
    _candidates.insert(0, Path(os.environ["LOCAL_EGO_DIR"]) / ".env")
LOCAL_EGO_ENV = next((p for p in _candidates if p.exists()), None)

if LOCAL_EGO_ENV is None:
    print("Error: local-ego .env not found. Searched:")
    for p in _candidates:
        print(f"  {p}")
    print("  Set LOCAL_EGO_DIR env var to point to the local-ego repo.")
    sys.exit(1)

# Parse the local-ego .env manually (don't clobber our own env)
_local_ego_vars = {}
for line in LOCAL_EGO_ENV.read_text().splitlines():
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    if "=" in line:
        k, v = line.split("=", 1)
        _local_ego_vars[k.strip()] = v.strip()

SOURCE_DB_URL = _local_ego_vars.get("TELEOP_DATABASE_URL")
if not SOURCE_DB_URL:
    print("Error: TELEOP_DATABASE_URL not found in local-ego .env")
    sys.exit(1)

# Now load verlet-server env and imports
from core.infrastructure.database import async_session_factory, engine
from core.base.model import Base
# Import all models to register them with SQLAlchemy metadata (resolves FK references)
from core.models import *  # noqa: F401,F403
from core.domains.ego_dataset.model import EgoDataset
from core.domains.ego_episode.model import EgoEpisode
from core.domains.ego_segment.model import EgoSegment

DATASET_DEVICE = "ego-pipeline"
# Tag applied to all synced datasets so we can find/clear them
SYNC_TAG = "local-ego-sync"

# Status mapping: local-ego episode statuses → verlet ego_episode statuses
EPISODE_STATUS_MAP = {
    "pending": "uploading",
    "processing": "uploading",
    "mp4_ready": "uploaded",
    "reviewing": "uploaded",
    "reviewed": "uploaded",
    "cropping": "uploaded",
    "cropped": "uploaded",
    "rejected": "archived",
    "error": "failed",
}

# local-ego segment statuses → verlet ego_segment statuses
SEGMENT_STATUS_MAP = {
    "pending": "pending",
    "cropped": "ready",
    "hamer_processing": "pending",
    "hamer_done": "ready",
    "rrd_processing": "ready",
    "rrd_done": "rrd_done",
    "error": "failed",
    "hamer_error": "failed",
    "rrd_error": "failed",
}


def fetch_r2_sizes() -> dict[str, int]:
    """List all .egorec files in R2 and return {key: size_bytes}."""
    import boto3
    s3 = boto3.client("s3",
        endpoint_url=_local_ego_vars["R2_ENDPOINT"],
        aws_access_key_id=_local_ego_vars["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=_local_ego_vars["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
    )
    bucket = _local_ego_vars.get("TELEOP_R2_EGO_BUCKET_NAME", "ego-data-verlet")
    size_map = {}
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith(".egorec"):
                size_map[obj["Key"]] = obj["Size"]
    return size_map


def fetch_source_data() -> tuple[list[dict], list[dict]]:
    """Fetch all episodes and segments from local-ego Neon DB."""
    conn = psycopg2.connect(SOURCE_DB_URL)
    episodes = []
    segments = []

    with conn.cursor() as cur:
        cur.execute("""
            SELECT id, r2_key, status, mp4_key, error, created_at, updated_at,
                   suggested_intervals, category, subcategory, camera_info
            FROM episodes ORDER BY id
        """)
        cols = [d[0] for d in cur.description]
        for row in cur.fetchall():
            episodes.append(dict(zip(cols, row)))

        cur.execute("""
            SELECT id, episode_id, start_sec, end_sec, status, clean_key,
                   hamer_key, rrd_key, error, created_at, updated_at,
                   hand_coverage, mean_hand_confidence
            FROM segments ORDER BY id
        """)
        cols = [d[0] for d in cur.description]
        for row in cur.fetchall():
            segments.append(dict(zip(cols, row)))

    conn.close()
    return episodes, segments


def make_deterministic_uuid(prefix: str, source_id: int | str) -> str:
    """Generate a deterministic UUID from a source table + ID."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"local-ego:{prefix}:{source_id}"))


def dataset_name_from_r2_key(r2_key: str) -> str:
    """Extract dataset name from r2_key — the top-level folder."""
    return r2_key.split("/")[0]


async def sync(force: bool):
    print(f"\n  Connecting to local-ego Neon DB...")
    episodes, segments = fetch_source_data()
    print(f"  Fetched {len(episodes)} episodes, {len(segments)} segments")

    print("  Listing R2 objects for file sizes...")
    r2_sizes = fetch_r2_sizes()
    print(f"  Found {len(r2_sizes)} .egorec files in R2")

    # Group episodes by dataset (top-level folder in r2_key)
    from collections import defaultdict
    episodes_by_dataset: dict[str, list[dict]] = defaultdict(list)
    for ep in episodes:
        ds_name = dataset_name_from_r2_key(ep["r2_key"])
        episodes_by_dataset[ds_name].append(ep)

    print(f"  Found {len(episodes_by_dataset)} datasets")

    # Build episode ID map (source int → deterministic UUID)
    ep_id_map = {ep["id"]: make_deterministic_uuid("episode", ep["id"]) for ep in episodes}

    # Build segment → source episode lookup
    seg_by_episode: dict[int, list[dict]] = defaultdict(list)
    for seg in segments:
        seg_by_episode[seg["episode_id"]].append(seg)

    async with async_session_factory() as db:
        # Find existing synced datasets
        result = await db.execute(
            select(EgoDataset).where(EgoDataset.tags.contains([SYNC_TAG]))
        )
        existing_datasets = {ds.name: ds for ds in result.scalars().all()}

        if existing_datasets and not force:
            total_eps = sum(ds.episode_count for ds in existing_datasets.values())
            answer = input(f"\n  Found {len(existing_datasets)} synced datasets ({total_eps} episodes). Delete and re-sync? [y/N] ")
            if answer.lower() != "y":
                print("  Aborted.")
                return

        # Clear all previously synced data
        if existing_datasets:
            print(f"  Clearing {len(existing_datasets)} existing synced datasets...")
            synced_ids = [ds.id for ds in existing_datasets.values()]
            for did in synced_ids:
                await db.execute(text("DELETE FROM ego_segments WHERE dataset_id = :did"), {"did": did})
                await db.execute(text("DELETE FROM ego_episodes WHERE dataset_id = :did"), {"did": did})
                await db.execute(text("DELETE FROM ego_datasets WHERE id = :did"), {"did": did})
            await db.flush()

        # Create datasets and insert episodes + segments
        total_eps = 0
        total_segs = 0

        for ds_name, ds_episodes in sorted(episodes_by_dataset.items()):
            dataset_id = make_deterministic_uuid("dataset", ds_name)
            non_rejected = [e for e in ds_episodes if e["status"] != "rejected"]

            dataset = EgoDataset(
                id=dataset_id,
                name=ds_name,
                device_id=DATASET_DEVICE,
                tags=[SYNC_TAG],
                episode_count=len(non_rejected),
                total_duration_s=0.0,
                total_size_bytes=0,
                status="approved",
            )
            db.add(dataset)

            for ep in ds_episodes:
                ego_ep = EgoEpisode(
                    id=ep_id_map[ep["id"]],
                    dataset_id=dataset_id,
                    filename=ep["r2_key"],
                    session_name=Path(ep["r2_key"]).stem if ep["r2_key"] else None,
                    status=EPISODE_STATUS_MAP.get(ep["status"], "uploaded"),
                    frame_count=0,
                    duration_s=0.0,
                    file_size_bytes=r2_sizes.get(ep["r2_key"]),
                    s3_key=ep["r2_key"],
                    has_depth=True,
                    has_imu=False,
                    proxy_status="ready" if ep["mp4_key"] else "pending",
                    proxy_video_key=ep["mp4_key"],
                    failure_reason=ep["error"],
                    category=ep.get("category"),
                    subcategory=ep.get("subcategory"),
                    suggested_intervals=ep.get("suggested_intervals"),
                    camera_info=ep.get("camera_info"),
                    created_at=ep["created_at"],
                    updated_at=ep["updated_at"],
                )
                db.add(ego_ep)
                total_eps += 1

                # Segments for this episode
                for seg in seg_by_episode.get(ep["id"], []):
                    ego_seg = EgoSegment(
                        id=make_deterministic_uuid("segment", seg["id"]),
                        episode_id=ep_id_map[ep["id"]],
                        dataset_id=dataset_id,
                        start_s=seg["start_sec"],
                        end_s=seg["end_sec"],
                        duration_s=seg["end_sec"] - seg["start_sec"],
                        status=SEGMENT_STATUS_MAP.get(seg["status"], "pending"),
                        clean_key=seg.get("clean_key"),
                        hamer_key=seg.get("hamer_key"),
                        rrd_key=seg.get("rrd_key"),
                        hand_coverage=seg.get("hand_coverage"),
                        mean_hand_confidence=seg.get("mean_hand_confidence"),
                        created_at=seg["created_at"],
                        updated_at=seg["updated_at"],
                    )
                    db.add(ego_seg)
                    total_segs += 1

            print(f"    {ds_name}: {len(ds_episodes)} episodes, {sum(len(seg_by_episode.get(e['id'], [])) for e in ds_episodes)} segments")

        await db.flush()

        # Backfill episode durations from segment end times
        r = await db.execute(text("""
            UPDATE ego_episodes e
            SET duration_s = sub.max_end
            FROM (
                SELECT episode_id, MAX(end_s) as max_end
                FROM ego_segments
                GROUP BY episode_id
            ) sub
            WHERE e.id = sub.episode_id AND e.duration_s = 0
        """))
        print(f"\n  Backfilled duration for {r.rowcount} episodes from segments")

        # Update dataset aggregates (duration + size)
        await db.execute(text("""
            UPDATE ego_datasets d
            SET total_duration_s = sub.total_dur,
                total_size_bytes = sub.total_size
            FROM (
                SELECT dataset_id,
                       SUM(duration_s) as total_dur,
                       COALESCE(SUM(file_size_bytes), 0) as total_size
                FROM ego_episodes
                GROUP BY dataset_id
            ) sub
            WHERE d.id = sub.dataset_id
        """))

        await db.commit()

    print(f"\n  Sync complete!")
    print(f"  {len(episodes_by_dataset)} datasets, {total_eps} episodes, {total_segs} segments")


def main():
    parser = argparse.ArgumentParser(description="Sync local-ego Neon DB into verlet-server local DB")
    parser.add_argument("--force", action="store_true", help="Skip confirmation prompt")
    args = parser.parse_args()
    asyncio.run(sync(args.force))


if __name__ == "__main__":
    main()
