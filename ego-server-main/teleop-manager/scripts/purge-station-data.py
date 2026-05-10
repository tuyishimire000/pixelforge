#!/usr/bin/env python3
"""Purge ALL data for a station: database records, R2 objects, and local disk.

Designed for situations where a station's data is unusable (e.g. hardware
defect, bad camera mount) and must be completely removed.

Deletes (in FK-safe order):
  1. qc_assignments → qc_results → dataset_episodes → dataset_uploads → episodes
  2. ego_segments → ego_episodes → ego_datasets
  3. station_events
  4. R2 objects under each upload's s3_prefix
  5. R2 objects under each ego dataset's s3_prefix (+ derived prefixes)
  6. Optionally: local episode directories on the station PC

Does NOT delete the station row itself (archives it instead) or task/collection
rows (they may be shared with other stations).

Uses raw SQL to avoid ORM model drift. Idempotent: safe to run multiple times.

Usage:
  cd backend
  TELEOP_DATABASE_URL="postgresql+asyncpg://..." \\
    PYTHONPATH=. uv run python ../scripts/purge-station-data.py --station-name station-rw-02

  # Preview without modifying anything:
  TELEOP_DATABASE_URL="postgresql+asyncpg://..." \\
    PYTHONPATH=. uv run python ../scripts/purge-station-data.py --station-name station-rw-02 --dry-run

  # Skip R2 deletion (DB only):
  ... --station-name station-rw-02 --skip-r2

  # Also wipe local recordings on the station PC:
  ... --station-name station-rw-02 --local-dir /path/to/episodes

Options:
  --station-name   Station name to match (case-insensitive)
  --station-id     Station UUID (alternative to --station-name)
  --dry-run        Show what would be deleted without modifying anything
  --skip-r2        Skip R2/S3 object deletion (DB cleanup only)
  --local-dir      Local episode directory to wipe (optional)
  --yes            Skip confirmation prompt
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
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


async def resolve_station(db, station_name: str | None, station_id: str | None) -> dict | None:
    """Look up the station by name or ID and return its row as a dict."""
    from sqlalchemy import text

    if station_id:
        row = (await db.execute(
            text("SELECT id, name, station_type FROM stations WHERE id = :sid"),
            {"sid": station_id},
        )).one_or_none()
    elif station_name:
        row = (await db.execute(
            text("SELECT id, name, station_type FROM stations WHERE lower(name) = lower(:name)"),
            {"name": station_name},
        )).one_or_none()
    else:
        return None

    if row is None:
        return None
    return {"id": row.id, "name": row.name, "station_type": row.station_type}


async def survey(db, station_id: str) -> dict:
    """Count all records that would be affected."""
    from sqlalchemy import text

    counts = {}

    # Teleop episodes
    r = (await db.execute(text(
        "SELECT count(*) FROM episodes WHERE station_id = :sid"
    ), {"sid": station_id})).scalar_one()
    counts["episodes"] = r

    # Episodes by status
    rows = (await db.execute(text(
        "SELECT status, count(*) FROM episodes WHERE station_id = :sid GROUP BY status ORDER BY status"
    ), {"sid": station_id})).all()
    counts["episodes_by_status"] = {row[0]: row[1] for row in rows}

    # Episode IDs (needed for dependent lookups)
    ep_ids = [row[0] for row in (await db.execute(text(
        "SELECT id FROM episodes WHERE station_id = :sid"
    ), {"sid": station_id})).all()]
    counts["_episode_ids"] = ep_ids

    if ep_ids:
        # QC results
        counts["qc_results"] = (await db.execute(text(
            "SELECT count(*) FROM qc_results WHERE episode_id = ANY(:ids)"
        ), {"ids": ep_ids})).scalar_one()

        # QC assignments (via qc_results)
        counts["qc_assignments"] = (await db.execute(text("""
            SELECT count(*) FROM qc_assignments
            WHERE qc_result_id IN (SELECT id FROM qc_results WHERE episode_id = ANY(:ids))
        """), {"ids": ep_ids})).scalar_one()

        # Dataset uploads
        counts["dataset_uploads"] = (await db.execute(text(
            "SELECT count(*) FROM dataset_uploads WHERE episode_id = ANY(:ids)"
        ), {"ids": ep_ids})).scalar_one()

        # Dataset episodes (aggregation ledger)
        counts["dataset_episodes"] = (await db.execute(text(
            "SELECT count(*) FROM dataset_episodes WHERE episode_id = ANY(:ids)"
        ), {"ids": ep_ids})).scalar_one()
    else:
        counts["qc_results"] = 0
        counts["qc_assignments"] = 0
        counts["dataset_uploads"] = 0
        counts["dataset_episodes"] = 0

    # Ego datasets for this station
    ego_ds = (await db.execute(text(
        "SELECT id, name, s3_bucket, s3_prefix, episode_count FROM ego_datasets WHERE station_id = :sid"
    ), {"sid": station_id})).all()
    counts["ego_datasets"] = len(ego_ds)
    counts["_ego_dataset_ids"] = [row.id for row in ego_ds]
    counts["_ego_dataset_info"] = [
        {"id": r.id, "name": r.name, "s3_bucket": r.s3_bucket, "s3_prefix": r.s3_prefix, "episode_count": r.episode_count}
        for r in ego_ds
    ]

    if counts["_ego_dataset_ids"]:
        ego_ep_ids = [row[0] for row in (await db.execute(text(
            "SELECT id FROM ego_episodes WHERE dataset_id = ANY(:ids)"
        ), {"ids": counts["_ego_dataset_ids"]})).all()]
        counts["ego_episodes"] = len(ego_ep_ids)
        counts["_ego_episode_ids"] = ego_ep_ids

        if ego_ep_ids:
            counts["ego_segments"] = (await db.execute(text(
                "SELECT count(*) FROM ego_segments WHERE episode_id = ANY(:ids)"
            ), {"ids": ego_ep_ids})).scalar_one()
        else:
            counts["ego_segments"] = 0
    else:
        counts["ego_episodes"] = 0
        counts["ego_segments"] = 0
        counts["_ego_episode_ids"] = []

    # Station events
    counts["station_events"] = (await db.execute(text(
        "SELECT count(*) FROM station_events WHERE station_id = :sid"
    ), {"sid": station_id})).scalar_one()

    # Upload S3 prefixes (for R2 deletion)
    if ep_ids:
        upload_rows = (await db.execute(text(
            "SELECT DISTINCT s3_bucket, s3_prefix, cloud_sync_status FROM dataset_uploads WHERE episode_id = ANY(:ids) AND s3_prefix IS NOT NULL"
        ), {"ids": ep_ids})).all()
        counts["_upload_prefixes"] = [
            {"bucket": r.s3_bucket, "prefix": r.s3_prefix, "sync_status": r.cloud_sync_status}
            for r in upload_rows
        ]
    else:
        counts["_upload_prefixes"] = []

    return counts


def print_survey(station: dict, counts: dict) -> None:
    """Print a human-readable summary of what will be deleted."""
    print(f"\n{'='*60}")
    print(f"  Station: {station['name']}  (type={station['station_type']})")
    print(f"  ID:      {station['id']}")
    print(f"{'='*60}")

    print(f"\n  Teleop data:")
    print(f"    Episodes:          {counts['episodes']}")
    if counts["episodes_by_status"]:
        for status, n in counts["episodes_by_status"].items():
            print(f"      {status}: {n}")
    print(f"    QC results:        {counts['qc_results']}")
    print(f"    QC assignments:    {counts['qc_assignments']}")
    print(f"    Dataset uploads:   {counts['dataset_uploads']}")
    print(f"    Dataset episodes:  {counts['dataset_episodes']}")

    print(f"\n  Ego data:")
    print(f"    Ego datasets:      {counts['ego_datasets']}")
    print(f"    Ego episodes:      {counts['ego_episodes']}")
    print(f"    Ego segments:      {counts['ego_segments']}")

    print(f"\n  Other:")
    print(f"    Station events:    {counts['station_events']}")

    # R2 prefixes (deduplicated)
    upload_prefixes = counts["_upload_prefixes"]
    ego_info = counts["_ego_dataset_info"]
    r2_count = len(upload_prefixes) + len(ego_info)
    print(f"\n  R2 prefixes to purge: {r2_count} (unique)")
    for up in upload_prefixes[:10]:
        print(f"    {up['bucket'] or '(default)'}:{up['prefix']}  [{up['sync_status']}]")
    if len(upload_prefixes) > 10:
        print(f"    ... and {len(upload_prefixes) - 10} more upload prefixes")
    for ed in ego_info[:5]:
        print(f"    {ed['s3_bucket'] or '(default)'}:{ed['s3_prefix'] or '(no prefix)'}  [{ed['episode_count']} eps]")

    total_rows = (
        counts["qc_assignments"] + counts["qc_results"] + counts["dataset_episodes"]
        + counts["dataset_uploads"] + counts["episodes"]
        + counts["ego_segments"]
        + counts["ego_episodes"] + counts["ego_datasets"]
        + counts["station_events"]
    )
    print(f"\n  Total DB rows to delete: {total_rows}")
    print()


async def purge_r2(counts: dict, dry_run: bool) -> None:
    """Delete R2 objects under all upload and ego prefixes."""
    from core.infrastructure.r2 import R2Client, get_ego_r2_bucket_name

    r2 = R2Client()
    total_deleted = 0

    # Deduplicate upload prefixes by (bucket, prefix) — many episodes share
    # the same collection-level prefix
    seen: set[tuple[str, str]] = set()
    non_direct: list[dict] = []
    for up in counts["_upload_prefixes"]:
        prefix = up["prefix"]
        bucket = up["bucket"] or r2.default_bucket
        if up["sync_status"] != "direct":
            non_direct.append(up)
            continue
        key = (bucket, prefix)
        if key in seen:
            continue
        seen.add(key)

        if dry_run:
            keys = await r2.list_object_keys(prefix=prefix, bucket=bucket)
            print(f"  [dry-run] Would delete {len(keys)} objects under {bucket}:{prefix}")
            total_deleted += len(keys)
        else:
            n = await r2.delete_prefix(prefix=prefix, bucket=bucket)
            print(f"  Deleted {n} objects under {bucket}:{prefix}")
            total_deleted += n

    for up in non_direct:
        print(f"  SKIP (non-direct, may be on MinIO): {up['bucket'] or '(default)'}:{up['prefix']}")

    # Ego data — raw recordings + derived prefixes (clean/, previews/, hamer/, rrd/)
    ego_bucket = get_ego_r2_bucket_name()
    ego_station_id = counts.get("_station_id")
    if ego_station_id and counts["ego_episodes"] > 0:
        # Ego episodes are stored per-station under various prefixes
        derived_prefixes = [
            f"clean/{ego_station_id}/",
            f"previews/{ego_station_id}/",
            f"hamer/{ego_station_id}/",
            f"rrd/{ego_station_id}/",
        ]

        # Also get direct s3_keys from ego episodes
        for ego_ds in counts["_ego_dataset_info"]:
            ds_prefix = ego_ds["s3_prefix"]
            if ds_prefix:
                if dry_run:
                    keys = await r2.list_object_keys(prefix=ds_prefix, bucket=ego_bucket)
                    print(f"  [dry-run] Would delete {len(keys)} ego objects under {ego_bucket}:{ds_prefix}")
                    total_deleted += len(keys)
                else:
                    n = await r2.delete_prefix(prefix=ds_prefix, bucket=ego_bucket)
                    print(f"  Deleted {n} ego objects under {ego_bucket}:{ds_prefix}")
                    total_deleted += n

        for dp in derived_prefixes:
            if dry_run:
                keys = await r2.list_object_keys(prefix=dp, bucket=ego_bucket)
                if keys:
                    print(f"  [dry-run] Would delete {len(keys)} derived objects under {ego_bucket}:{dp}")
                    total_deleted += len(keys)
            else:
                n = await r2.delete_prefix(prefix=dp, bucket=ego_bucket)
                if n:
                    print(f"  Deleted {n} derived objects under {ego_bucket}:{dp}")
                    total_deleted += n

    action = "Would delete" if dry_run else "Deleted"
    print(f"\n  {action} {total_deleted} total R2 objects")


async def purge_db(db, station_id: str, counts: dict, dry_run: bool) -> None:
    """Delete all DB records for the station in FK-safe order."""
    from sqlalchemy import text

    ep_ids = counts["_episode_ids"]
    ego_ep_ids = counts["_ego_episode_ids"]
    ego_ds_ids = counts["_ego_dataset_ids"]

    if dry_run:
        print("\n  [dry-run] No database changes made")
        return

    deleted = {}

    # 1. QC assignments (depends on qc_results)
    if ep_ids:
        r = await db.execute(text("""
            DELETE FROM qc_assignments
            WHERE qc_result_id IN (SELECT id FROM qc_results WHERE episode_id = ANY(:ids))
        """), {"ids": ep_ids})
        deleted["qc_assignments"] = r.rowcount

    # 2. QC results (depends on episodes)
    if ep_ids:
        r = await db.execute(text(
            "DELETE FROM qc_results WHERE episode_id = ANY(:ids)"
        ), {"ids": ep_ids})
        deleted["qc_results"] = r.rowcount

    # 3. Dataset episodes (aggregation ledger, depends on episodes)
    if ep_ids:
        r = await db.execute(text(
            "DELETE FROM dataset_episodes WHERE episode_id = ANY(:ids)"
        ), {"ids": ep_ids})
        deleted["dataset_episodes"] = r.rowcount

    # 4. Dataset uploads (depends on episodes)
    if ep_ids:
        r = await db.execute(text(
            "DELETE FROM dataset_uploads WHERE episode_id = ANY(:ids)"
        ), {"ids": ep_ids})
        deleted["dataset_uploads"] = r.rowcount

    # 5. Episodes
    if ep_ids:
        r = await db.execute(text(
            "DELETE FROM episodes WHERE station_id = :sid"
        ), {"sid": station_id})
        deleted["episodes"] = r.rowcount

    # 6. Ego segments (depends on ego_episodes)
    if ego_ep_ids:
        r = await db.execute(text(
            "DELETE FROM ego_segments WHERE episode_id = ANY(:ids)"
        ), {"ids": ego_ep_ids})
        deleted["ego_segments"] = r.rowcount

    # 7. Ego episodes (depends on ego_datasets)
    if ego_ds_ids:
        r = await db.execute(text(
            "DELETE FROM ego_episodes WHERE dataset_id = ANY(:ids)"
        ), {"ids": ego_ds_ids})
        deleted["ego_episodes"] = r.rowcount

    # 9. Ego datasets
    if ego_ds_ids:
        r = await db.execute(text(
            "DELETE FROM ego_datasets WHERE id = ANY(:ids)"
        ), {"ids": ego_ds_ids})
        deleted["ego_datasets"] = r.rowcount

    # 10. Station events
    r = await db.execute(text(
        "DELETE FROM station_events WHERE station_id = :sid"
    ), {"sid": station_id})
    deleted["station_events"] = r.rowcount

    # 11. Archive the station (soft-delete, don't remove the row)
    await db.execute(text(
        "UPDATE stations SET is_archived = true WHERE id = :sid"
    ), {"sid": station_id})
    deleted["station_archived"] = True

    # 12. Resync ALL collection completed_episodes counts that are now wrong
    # (not just assigned — episodes from this station may exist in any collection)
    r = await db.execute(text("""
        UPDATE task_collections tc
        SET completed_episodes = (
            SELECT count(*) FROM episodes e
            WHERE e.collection_id = tc.id AND e.status = 'completed'
        )
        WHERE tc.completed_episodes != (
            SELECT count(*) FROM episodes e
            WHERE e.collection_id = tc.id AND e.status = 'completed'
        )
    """))
    deleted["collections_resynced"] = r.rowcount

    # 13. Resync affected task_datasets
    if counts["dataset_episodes"] > 0:
        affected_datasets = [row[0] for row in (await db.execute(text("""
            SELECT DISTINCT td.id FROM task_datasets td
            JOIN dataset_episodes de ON de.dataset_id = td.id
        """))).all()]
        for ds_id in affected_datasets:
            await db.execute(text("""
                UPDATE task_datasets SET
                    total_episodes = (SELECT count(*) FROM dataset_episodes WHERE dataset_id = :did),
                    total_frames = COALESCE((SELECT sum(frame_count) FROM dataset_episodes WHERE dataset_id = :did), 0),
                    total_duration_secs = COALESCE((SELECT sum(duration_secs) FROM dataset_episodes WHERE dataset_id = :did), 0)
                WHERE id = :did
            """), {"did": ds_id})
        deleted["task_datasets_resynced"] = len(affected_datasets)

    await db.commit()

    print("\n  Database deletions:")
    for table, count in deleted.items():
        if isinstance(count, bool):
            print(f"    {table}: yes")
        elif count > 0:
            print(f"    {table}: {count}")


def purge_local(local_dir: str, station_id: str, dry_run: bool) -> None:
    """Remove local episode directories."""
    base = Path(local_dir)
    if not base.exists():
        print(f"\n  Local directory does not exist: {base}")
        return

    # Count what's there
    dirs = [d for d in base.iterdir() if d.is_dir()]
    files = [f for f in base.iterdir() if f.is_file()]
    total = len(dirs) + len(files)

    if total == 0:
        print(f"\n  Local directory is empty: {base}")
        return

    if dry_run:
        print(f"\n  [dry-run] Would delete {total} items in {base}")
        return

    shutil.rmtree(base)
    print(f"\n  Deleted local directory: {base} ({total} items)")


async def run(args: argparse.Namespace) -> None:
    from sqlalchemy import text
    from core.infrastructure.database import async_session_factory

    # Phase 0: Survey (separate session — closed before R2 phase so it
    # doesn't time out while we spend minutes deleting R2 objects)
    async with async_session_factory() as db:
        station = await resolve_station(db, args.station_name, args.station_id)
        if station is None:
            ident = args.station_name or args.station_id
            print(f"ERROR: Station not found: {ident}")
            sys.exit(1)

        counts = await survey(db, station["id"])
        counts["_station_id"] = station["id"]

    print_survey(station, counts)

    total = (
        counts["episodes"] + counts["qc_results"] + counts["ego_episodes"]
        + counts["dataset_uploads"] + counts["station_events"]
    )
    if total == 0:
        print("Nothing to delete. Station has no data.")
        return

    # Confirm
    if args.dry_run:
        print("--- DRY RUN MODE ---\n")
    elif not args.yes:
        answer = input("Proceed with deletion? Type 'yes' to confirm: ")
        if answer.strip().lower() != "yes":
            print("Aborted.")
            return

    # Phase 1: R2 deletion (no DB session held open)
    if not args.skip_r2:
        print("\nPhase 1: R2 object deletion")
        await purge_r2(counts, dry_run=args.dry_run)
    else:
        print("\nPhase 1: R2 deletion SKIPPED (--skip-r2)")

    # Phase 2: Database deletion (fresh session after R2 is done)
    print("\nPhase 2: Database cleanup")
    async with async_session_factory() as db:
        await purge_db(db, station["id"], counts, dry_run=args.dry_run)

    # Phase 3: Local disk (optional)
    if args.local_dir:
        print("\nPhase 3: Local disk cleanup")
        purge_local(args.local_dir, station["id"], dry_run=args.dry_run)

    if args.dry_run:
        print("\n[dry-run] No changes were made.")
    else:
        print(f"\nPurge complete for station '{station['name']}'.")
        print("NOTE: If episodes were part of aggregated task datasets, re-run")
        print("dataset aggregation to rebuild those datasets without this station's data.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Purge all data for a station (DB + R2 + local disk)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--station-name", help="Station name (case-insensitive)")
    group.add_argument("--station-id", help="Station UUID")
    parser.add_argument("--dry-run", action="store_true", help="Preview without deleting")
    parser.add_argument("--skip-r2", action="store_true", help="Skip R2 object deletion")
    parser.add_argument("--local-dir", help="Local episode directory to wipe")
    parser.add_argument("--yes", action="store_true", help="Skip confirmation prompt")
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
