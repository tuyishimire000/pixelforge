#!/usr/bin/env python3
"""Migrate data from local-ego's Neon DB into teleop-manager's ego tables.

Reads episodes + segments from the old schema (psycopg2 direct) and creates
corresponding EgoDataset / EgoEpisode / EgoSegment / EgoProcessingJob rows
in the teleop-manager database (sync SQLAlchemy).

Usage:
    cd teleop-manager/backend
    PYTHONPATH=. python ../scripts/util/migrate-ego-local-data.py --dry-run
    PYTHONPATH=. python ../scripts/util/migrate-ego-local-data.py --commit

Requires:
    LOCAL_EGO_DATABASE_URL — connection string for the old Neon DB (read-only)
    Standard teleop-manager config (.env) for the target DB
"""

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
import psycopg2.extras
from sqlalchemy import select, func

# Ensure backend is importable
backend_dir = Path(__file__).resolve().parents[1] / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

# Import all models so FK references resolve (e.g. ego_datasets -> facilities)
import core.models  # noqa: F401

from core.domains.ego_dataset.model import EgoDataset
from core.domains.ego_episode.model import EgoEpisode
from core.domains.ego_segment.model import EgoSegment
from core.domains.ego_processing.model import EgoProcessingJob
from core.infrastructure.config import settings
from services.ego.workers.base import get_sync_engine, get_sync_session, R2_BUCKET


# ---------------------------------------------------------------------------
# Status mapping: local-ego episode status → teleop-manager fields
# ---------------------------------------------------------------------------

def map_episode_status(old_status: str) -> dict:
    """Map local-ego episode status to teleop-manager episode + qc fields.

    Returns dict with keys: status, qc_status, proxy_status
    """
    mapping = {
        "pending": {
            "status": "uploaded",
            "qc_status": "pending",
            "proxy_status": "pending",
        },
        "processing": {
            "status": "uploaded",
            "qc_status": "pending",
            "proxy_status": "generating",
        },
        "mp4_ready": {
            "status": "uploaded",
            "qc_status": "pending",
            "proxy_status": "ready",
        },
        "reviewing": {
            "status": "uploaded",
            "qc_status": "pending",
            "proxy_status": "ready",
        },
        "reviewed": {
            "status": "uploaded",
            "qc_status": "passed",
            "proxy_status": "ready",
        },
        "cropping": {
            "status": "uploaded",
            "qc_status": "passed",
            "proxy_status": "ready",
        },
        "cropped": {
            "status": "uploaded",
            "qc_status": "passed",
            "proxy_status": "ready",
        },
        "rejected": {
            "status": "uploaded",
            "qc_status": "rejected",
            "proxy_status": "ready",
        },
        "error": {
            "status": "failed",
            "qc_status": "pending",
            "proxy_status": "failed",
        },
    }
    return mapping.get(old_status, mapping["pending"])


def map_segment_status(old_status: str) -> str:
    """Map local-ego segment status to teleop-manager segment status."""
    mapping = {
        "pending": "pending",
        "cropped": "cropped",
        "hamer_processing": "hamer_processing",
        "hamer_done": "hamer_done",
        "rrd_processing": "rrd_processing",
        "rrd_done": "rrd_done",
        "error": "failed",
        "hamer_error": "failed",
        "rrd_error": "failed",
    }
    return mapping.get(old_status, "pending")


# ---------------------------------------------------------------------------
# Dataset grouping: extract station name from r2_key prefix
# ---------------------------------------------------------------------------

def dataset_name_from_r2_key(r2_key: str) -> str:
    """Extract dataset name from R2 key.

    R2 keys look like: station-name/episode_001.egorec
    or: some-prefix/station-name/episode_001.egorec

    We group by the first path component.
    """
    parts = r2_key.strip("/").split("/")
    if len(parts) >= 2:
        return parts[0]
    return "default"


# ---------------------------------------------------------------------------
# Source DB reader
# ---------------------------------------------------------------------------

def _get_episode_columns(conn) -> list[str]:
    """Detect which columns exist on the episodes table (handles schema migrations)."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT column_name FROM information_schema.columns
            WHERE table_name = 'episodes' ORDER BY ordinal_position
        """)
        return [r[0] for r in cur.fetchall()]


def read_source_episodes(source_url: str) -> list[dict]:
    """Read all episodes from the local-ego database."""
    conn = psycopg2.connect(source_url)
    cols = _get_episode_columns(conn)

    # Base columns always present
    select_cols = ["id", "r2_key", "status", "mp4_key", "error", "created_at", "updated_at"]
    # Optional columns added by later migrations
    for opt in ("suggested_intervals", "camera_info"):
        if opt in cols:
            select_cols.append(opt)

    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(f"SELECT {', '.join(select_cols)} FROM episodes ORDER BY id")
        rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def read_source_segments(source_url: str) -> list[dict]:
    """Read all segments from the local-ego database."""
    conn = psycopg2.connect(source_url)
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT id, episode_id, start_sec, end_sec, status,
                   clean_key, hamer_key, rrd_key, error,
                   created_at, updated_at
            FROM segments
            ORDER BY id
        """)
        rows = cur.fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Migration logic
# ---------------------------------------------------------------------------

def migrate(source_url: str, dry_run: bool = True):
    print(f"{'DRY RUN' if dry_run else 'LIVE'} — reading source DB...")
    print()

    # 1. Read source data
    src_episodes = read_source_episodes(source_url)
    src_segments = read_source_segments(source_url)
    print(f"Source: {len(src_episodes)} episodes, {len(src_segments)} segments")

    # Build segment lookup by episode_id
    segments_by_episode: dict[int, list[dict]] = {}
    for seg in src_segments:
        segments_by_episode.setdefault(seg["episode_id"], []).append(seg)

    # 2. Group episodes into datasets by station prefix
    datasets: dict[str, list[dict]] = {}
    for ep in src_episodes:
        ds_name = dataset_name_from_r2_key(ep["r2_key"])
        datasets.setdefault(ds_name, []).append(ep)

    print(f"Datasets to create: {len(datasets)}")
    for ds_name, eps in sorted(datasets.items()):
        seg_count = sum(len(segments_by_episode.get(ep["id"], [])) for ep in eps)
        print(f"  {ds_name}: {len(eps)} episodes, {seg_count} segments")
    print()

    if dry_run:
        # Show status distribution
        ep_statuses: dict[str, int] = {}
        for ep in src_episodes:
            ep_statuses[ep["status"]] = ep_statuses.get(ep["status"], 0) + 1
        print("Episode status distribution:")
        for status, count in sorted(ep_statuses.items()):
            mapped = map_episode_status(status)
            print(f"  {status:15s} -> status={mapped['status']}, qc={mapped['qc_status']}, "
                  f"proxy={mapped['proxy_status']}  ({count})")

        seg_statuses: dict[str, int] = {}
        for seg in src_segments:
            seg_statuses[seg["status"]] = seg_statuses.get(seg["status"], 0) + 1
        print("\nSegment status distribution:")
        for status, count in sorted(seg_statuses.items()):
            mapped = map_segment_status(status)
            print(f"  {status:15s} -> {mapped}  ({count})")

        print(f"\nDRY RUN complete. Run with --commit to apply.")
        return

    # 3. Create records in target DB
    # Map old episode ID → new UUID
    episode_id_map: dict[int, str] = {}
    # Map dataset name → dataset UUID
    dataset_id_map: dict[str, str] = {}

    with get_sync_session() as session:
        # Check for existing migrated data (idempotent)
        existing_count = session.execute(
            select(func.count(EgoEpisode.id))
        ).scalar_one()
        if existing_count > 0:
            print(f"WARNING: Target DB already has {existing_count} ego episodes.")
            resp = input("Continue and skip duplicates? [y/N] ")
            if resp.lower() != "y":
                print("Aborted.")
                return

        # Build set of existing s3_keys to skip duplicates
        existing_keys = set()
        result = session.execute(select(EgoEpisode.s3_key).where(EgoEpisode.s3_key.isnot(None)))
        for row in result:
            existing_keys.add(row[0])

        # 3a. Create datasets
        for ds_name, eps in sorted(datasets.items()):
            # Check if dataset already exists
            existing_ds = session.execute(
                select(EgoDataset).where(EgoDataset.name == ds_name)
            ).scalar_one_or_none()

            if existing_ds:
                dataset_id_map[ds_name] = existing_ds.id
                print(f"  Dataset '{ds_name}': exists (id={existing_ds.id})")
            else:
                ds_id = str(uuid.uuid4())
                ds = EgoDataset(
                    id=ds_id,
                    name=ds_name,
                    description=f"Migrated from local-ego ({len(eps)} episodes)",
                    s3_bucket=R2_BUCKET,
                    status="approved",  # Already processed data
                    episode_count=len(eps),
                )
                session.add(ds)
                dataset_id_map[ds_name] = ds_id
                print(f"  Dataset '{ds_name}': created (id={ds_id})")

        session.flush()

        # 3b. Create episodes
        created_eps = 0
        skipped_eps = 0
        for ep in src_episodes:
            ds_name = dataset_name_from_r2_key(ep["r2_key"])
            dataset_id = dataset_id_map[ds_name]

            # Skip if already migrated
            if ep["r2_key"] in existing_keys:
                # Find the existing episode to populate the ID map
                existing_ep = session.execute(
                    select(EgoEpisode).where(EgoEpisode.s3_key == ep["r2_key"])
                ).scalar_one_or_none()
                if existing_ep:
                    episode_id_map[ep["id"]] = existing_ep.id
                skipped_eps += 1
                continue

            ep_id = str(uuid.uuid4())
            episode_id_map[ep["id"]] = ep_id

            status_map = map_episode_status(ep["status"])
            filename = Path(ep["r2_key"]).name

            new_ep = EgoEpisode(
                id=ep_id,
                dataset_id=dataset_id,
                filename=filename,
                session_name=Path(ep["r2_key"]).stem,
                status=status_map["status"],
                s3_key=ep["r2_key"],
                qc_status=status_map["qc_status"],
                proxy_status=status_map["proxy_status"],
                proxy_video_key=ep.get("mp4_key"),
                failure_reason=ep.get("error"),
                suggested_intervals=ep.get("suggested_intervals"),
                camera_info=ep.get("camera_info"),
                created_at=ep.get("created_at") or datetime.now(timezone.utc),
            )
            session.add(new_ep)
            created_eps += 1

        session.flush()
        print(f"  Episodes: {created_eps} created, {skipped_eps} skipped (already exist)")

        # 3c. Create segments
        created_segs = 0
        skipped_segs = 0
        for seg in src_segments:
            old_ep_id = seg["episode_id"]
            if old_ep_id not in episode_id_map:
                print(f"  WARNING: segment {seg['id']} references unknown episode {old_ep_id}, skipping")
                skipped_segs += 1
                continue

            new_ep_id = episode_id_map[old_ep_id]
            ds_name = dataset_name_from_r2_key(
                next(ep["r2_key"] for ep in src_episodes if ep["id"] == old_ep_id)
            )
            dataset_id = dataset_id_map[ds_name]

            seg_id = str(uuid.uuid4())
            seg_status = map_segment_status(seg["status"])

            new_seg = EgoSegment(
                id=seg_id,
                episode_id=new_ep_id,
                dataset_id=dataset_id,
                start_s=seg["start_sec"],
                end_s=seg["end_sec"],
                duration_s=seg["end_sec"] - seg["start_sec"],
                status=seg_status,
                clean_key=seg.get("clean_key"),
                hamer_key=seg.get("hamer_key"),
                rrd_key=seg.get("rrd_key"),
                created_at=seg.get("created_at") or datetime.now(timezone.utc),
            )
            session.add(new_seg)
            created_segs += 1

            # Create completed processing job records for finished stages
            if seg.get("clean_key"):
                job = EgoProcessingJob(
                    id=str(uuid.uuid4()),
                    episode_id=new_ep_id,
                    pipeline_type="segments",
                    status="completed",
                    output_key=seg["clean_key"],
                    completed_at=seg.get("updated_at") or datetime.now(timezone.utc),
                )
                session.add(job)

            if seg.get("hamer_key") and seg_status in ("hamer_done", "rrd_processing", "rrd_done"):
                job = EgoProcessingJob(
                    id=str(uuid.uuid4()),
                    episode_id=new_ep_id,
                    pipeline_type="hand_tracking",
                    status="completed",
                    output_key=seg["hamer_key"],
                    completed_at=seg.get("updated_at") or datetime.now(timezone.utc),
                )
                session.add(job)

            if seg.get("rrd_key") and seg_status == "rrd_done":
                job = EgoProcessingJob(
                    id=str(uuid.uuid4()),
                    episode_id=new_ep_id,
                    pipeline_type="proxy",  # rrd export
                    status="completed",
                    output_key=seg["rrd_key"],
                    completed_at=seg.get("updated_at") or datetime.now(timezone.utc),
                )
                session.add(job)

        session.flush()
        print(f"  Segments: {created_segs} created, {skipped_segs} skipped")

        # 3d. Update denormalized dataset counts
        for ds_name, ds_id in dataset_id_map.items():
            stats = session.execute(
                select(
                    func.count(EgoEpisode.id),
                    func.coalesce(func.sum(EgoEpisode.duration_s), 0.0),
                    func.coalesce(func.sum(EgoEpisode.file_size_bytes), 0),
                ).where(EgoEpisode.dataset_id == ds_id)
            ).one()
            ds = session.get(EgoDataset, ds_id)
            if ds:
                ds.episode_count = stats[0]
                ds.total_duration_s = float(stats[1])
                ds.total_size_bytes = stats[2] or 0

        session.commit()
        print(f"\nMigration committed successfully.")

    # 4. Verify
    print("\n--- Verification ---")
    with get_sync_session() as session:
        ds_count = session.execute(select(func.count(EgoDataset.id))).scalar_one()
        ep_count = session.execute(select(func.count(EgoEpisode.id))).scalar_one()
        seg_count = session.execute(select(func.count(EgoSegment.id))).scalar_one()
        job_count = session.execute(select(func.count(EgoProcessingJob.id))).scalar_one()
        print(f"  Datasets:       {ds_count}")
        print(f"  Episodes:       {ep_count}")
        print(f"  Segments:       {seg_count}")
        print(f"  Processing jobs: {job_count}")

        if ep_count != len(src_episodes):
            print(f"  WARNING: episode count mismatch (source={len(src_episodes)}, target={ep_count})")
        if seg_count < created_segs:
            print(f"  WARNING: segment count lower than expected")


def main():
    parser = argparse.ArgumentParser(
        description="Migrate local-ego data into teleop-manager ego tables"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true",
                       help="Show what would be migrated without writing")
    group.add_argument("--commit", action="store_true",
                       help="Actually migrate the data")
    parser.add_argument("--source-url", default=None,
                        help="Local-ego DB URL (default: LOCAL_EGO_DATABASE_URL env var)")
    args = parser.parse_args()

    source_url = args.source_url or os.environ.get("LOCAL_EGO_DATABASE_URL")
    if not source_url:
        print("ERROR: Set LOCAL_EGO_DATABASE_URL or pass --source-url")
        sys.exit(1)

    migrate(source_url, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
