#!/usr/bin/env python3
"""Backfill ego_datasets and ego_episodes from existing R2 data.

Scans the ego R2 bucket (ego-data-verlet), lists all .egorec objects,
groups by top-level prefix (e.g. DavidJerga/ -> dataset "DavidJerga"),
parses header+footer via range reads for metadata, and creates
EgoDataset + EgoEpisode rows in PostgreSQL.
Optionally enqueues proxy generation and intervals jobs via Redis/arq.

Idempotent:
  - Episode creation skips already-existing episodes (matched by s3_key)
  - Existing episodes get proxy_status reconciled if a .proxy.mp4 exists in R2
  - Intervals skips episodes with an existing completed intervals job
  - Proxy skips episodes with proxy_status="ready" and existing proxy_video_key

Run from teleop-manager root with backend venv:
  cd backend && PYTHONPATH=. uv run python ../scripts/backfill-ego-from-r2.py [--dry-run] [--prefix PREFIX] [--intervals] [--proxy]

Options:
  --dry-run      List objects and show what would be created, do not write DB
  --prefix       Only process keys under this prefix (e.g. DavidJerga/)
  --intervals    Enqueue intervals jobs (needs Redis + arq worker)
  --proxy        Enqueue proxy generation for episodes without a proxy (needs Redis + arq worker)

Results (where data is saved):
  - Episodes: ego_episodes table (PostgreSQL)
  - Intervals: ego_processing_jobs.output_key (PostgreSQL) + JSON at that key in R2
  - Proxies: ego_episodes.proxy_status, proxy_video_key (PostgreSQL) + MP4 in R2
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "ego-recorder" / "python"))

# Load .env from project root
_env_path = ROOT / ".env"
if _env_path.exists():
    for line in _env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            val = val.strip().strip("'\"")
            os.environ.setdefault(key, val)

from core.infrastructure.egorec_header import (
    FOOTER_SIZE,
    HEADER_SIZE,
    read_footer,
    read_header,
)

# Pipeline output prefixes — these contain derived data (cropped segments,
# HaMeR results, previews, RRD archives), not raw recordings.  They must
# never be ingested as episodes.
PIPELINE_PREFIXES = ("clean/", "hamer/", "previews/", "rrd/")


def _proxy_key_for(s3_key: str) -> str:
    """Derive the expected proxy MP4 key for an .egorec s3_key."""
    if s3_key.endswith(".egorec"):
        base = s3_key[: -len(".egorec")]
    else:
        base = s3_key
    return base + ".proxy.mp4"


async def run(
    dry_run: bool,
    prefix: str,
    run_intervals: bool,
    run_proxy: bool,
) -> None:
    from core.infrastructure.config import settings
    from core.infrastructure.database import async_session_factory
    from core.infrastructure.r2 import get_ego_r2_bucket_name
    from core.repository import (
        EgoDatasetRepo,
        EgoEpisodeRepo,
        EgoProcessingJobRepo,
    )
    from core.infrastructure.r2 import R2Client

    bucket = get_ego_r2_bucket_name()
    if not bucket:
        print("r2_ego_bucket_name not configured; cannot backfill")
        sys.exit(1)

    if not settings.r2_endpoint_url or not settings.r2_access_key_id:
        print(
            "R2 credentials not configured. Add R2_ENDPOINT_URL, R2_ACCESS_KEY_ID, "
            "R2_SECRET_ACCESS_KEY to the root .env (or TELEOP_R2_*)."
        )
        sys.exit(1)

    r2 = R2Client()
    keys = await r2.list_object_keys(prefix=prefix, bucket=bucket)
    egorec_keys = [
        k for k in keys
        if k.endswith(".egorec") and not any(k.startswith(p) for p in PIPELINE_PREFIXES)
    ]
    proxy_keys_in_r2 = {k for k in keys if k.endswith(".proxy.mp4")}
    if not egorec_keys:
        print(f"No .egorec objects found in {bucket} (prefix={prefix or '(all)'})")
        sys.exit(0)

    print(f"Found {len(proxy_keys_in_r2)} existing proxy MP4(s) in R2")

    # Group by top-level prefix: DavidJerga/foo.egorec -> DavidJerga
    datasets: dict[str, list[str]] = {}
    for key in egorec_keys:
        parts = key.split("/")
        if len(parts) >= 1:
            top = parts[0]
            datasets.setdefault(top, []).append(key)

    print(f"Found {len(datasets)} dataset(s), {len(egorec_keys)} episode(s)")
    if dry_run:
        for name, eps in datasets.items():
            print(f"  {name}/: {len(eps)} episodes")
        return

    async with async_session_factory() as db:
        created_ds = 0
        created_ep = 0
        skipped_ep = 0
        updated_ep = 0
        failed_ep = 0
        intervals_enqueued = 0
        proxy_reconciled = 0
        proxy_enqueued = 0
        dataset_ids: list[str] = []

        for top_name, episode_keys in datasets.items():
            s3_prefix = f"{top_name}/"
            existing_ds = await EgoDatasetRepo.list(db, s3_bucket=bucket, s3_prefix=s3_prefix)
            if existing_ds:
                ds = existing_ds[0]
            else:
                ds = await EgoDatasetRepo.create(
                    db,
                    name=top_name,
                    s3_bucket=bucket,
                    s3_prefix=s3_prefix,
                    status="active",
                )
                created_ds += 1
                print(f"Created dataset {ds.id} ({top_name})")
            dataset_ids.append(ds.id)

            for s3_key in episode_keys:
                existing = await EgoEpisodeRepo.list(db, s3_key=s3_key)
                try:
                    head = await r2.head_object(s3_key, bucket=bucket)
                    size = head.get("ContentLength", 0)
                    if size < HEADER_SIZE + FOOTER_SIZE:
                        print(f"Skip (too small): {s3_key}")
                        failed_ep += 1
                        continue

                    header_bytes = await r2.get_object_range(
                        s3_key, f"bytes=0-{HEADER_SIZE - 1}", bucket=bucket
                    )
                    footer_bytes = await r2.get_object_range(
                        s3_key,
                        f"bytes={size - FOOTER_SIZE}-{size - 1}",
                        bucket=bucket,
                    )
                    header = read_header(header_bytes)
                    footer = read_footer(footer_bytes)
                except Exception as e:
                    print(f"Parse failed {s3_key}: {e}")
                    failed_ep += 1
                    continue

                filename = s3_key.split("/")[-1]
                session_name = header.session_name.strip() or None
                duration_s = footer.duration_s
                fps = footer.fps if footer.total_duration_us > 0 else None
                proxy_key = _proxy_key_for(s3_key)
                proxy_exists = proxy_key in proxy_keys_in_r2

                if existing:
                    ep = existing[0]
                    updates: dict = {}
                    # Reconcile proxy status if proxy exists in R2 but DB doesn't reflect it
                    if proxy_exists and ep.proxy_status != "ready":
                        updates["proxy_status"] = "ready"
                        updates["proxy_video_key"] = proxy_key
                        updates["failure_reason"] = None
                        proxy_reconciled += 1
                        print(f"  Reconciled proxy for {s3_key}")
                    # Backfill metadata if episode has zero/missing values
                    if not ep.duration_s or not ep.file_size_bytes:
                        updates["frame_count"] = footer.total_frames
                        updates["duration_s"] = duration_s
                        updates["resolution_w"] = header.color_width
                        updates["resolution_h"] = header.color_height
                        updates["fps"] = round(fps, 2) if fps else None
                        updates["file_size_bytes"] = size
                        updates["recorded_at"] = header.recorded_at
                        updates["camera_serial"] = header.serial_number.strip() or None
                        updates["has_imu"] = header.has_imu
                        updates["intrinsics"] = header.to_intrinsics_dict()
                        updated_ep += 1
                        print(f"  Backfilled metadata for {s3_key}")
                    if updates:
                        await EgoEpisodeRepo.update(db, ep.id, **updates)
                    skipped_ep += 1
                    continue

                await EgoEpisodeRepo.create(
                    db,
                    dataset_id=ds.id,
                    filename=filename,
                    session_name=session_name,
                    status="uploaded",
                    frame_count=footer.total_frames,
                    duration_s=duration_s,
                    resolution_w=header.color_width,
                    resolution_h=header.color_height,
                    fps=round(fps, 2) if fps else None,
                    file_size_bytes=size,
                    s3_key=s3_key,
                    recorded_at=header.recorded_at,
                    camera_serial=header.serial_number.strip() or None,
                    has_depth=True,
                    has_imu=header.has_imu,
                    intrinsics=header.to_intrinsics_dict(),
                    qc_status="pending",
                    proxy_status="ready" if proxy_exists else "pending",
                    proxy_video_key=proxy_key if proxy_exists else None,
                )
                created_ep += 1
                if proxy_exists:
                    proxy_reconciled += 1

            # Update dataset denormalized counts
            stats = await EgoEpisodeRepo.get_dataset_episode_stats(db, ds.id)
            await EgoDatasetRepo.update(
                db,
                ds.id,
                episode_count=stats["episode_count"],
                total_duration_s=stats["total_duration_s"],
                total_size_bytes=stats["total_size_bytes"],
            )

        await db.commit()

        # Phase 2: Proxy generation (idempotent — skips episodes with proxy_status="ready")
        if run_proxy and dataset_ids:
            try:
                from services.ego.processing import create_proxy_job

                for dataset_id in dataset_ids:
                    episodes, _ = await EgoEpisodeRepo.list_by_dataset(
                        db, dataset_id, page=1, page_size=10_000
                    )
                    for ep in episodes:
                        if not ep.s3_key:
                            continue
                        if ep.proxy_status == "ready" and ep.proxy_video_key:
                            continue
                        try:
                            job = await create_proxy_job(db, ep.id)
                            if job:
                                proxy_enqueued += 1
                        except Exception as e:
                            print(f"Proxy enqueue failed {ep.s3_key}: {e}")
            except Exception as e:
                print(f"Proxy enqueue failed (Redis/arq?): {e}")

        # Phase 4: Intervals jobs (idempotent — only approved datasets, skips completed)
        if run_intervals and dataset_ids:
            try:
                from services.ego.processing import create_batch_processing_jobs

                for dataset_id in dataset_ids:
                    ds = await EgoDatasetRepo.get(db, dataset_id)
                    if not ds or ds.status != "approved":
                        continue  # Skip unapproved datasets
                    episodes, _ = await EgoEpisodeRepo.list_by_dataset(
                        db, dataset_id, page=1, page_size=10_000
                    )
                    # Only episodes with s3_key and no completed intervals job
                    candidates = []
                    for ep in episodes:
                        if not ep.s3_key:
                            continue
                        jobs = await EgoProcessingJobRepo.list_by_episode(db, ep.id)
                        has_completed = any(
                            j.pipeline_type == "intervals" and j.status == "completed"
                            for j in jobs
                        )
                        if not has_completed:
                            candidates.append(ep.id)

                    if candidates:
                        jobs = await create_batch_processing_jobs(
                            db,
                            dataset_id,
                            "intervals",
                            episode_ids=candidates,
                        )
                        intervals_enqueued += len(jobs)
            except Exception as e:
                print(f"Intervals enqueue failed (Redis/arq?): {e}")

        print(
            f"Done: {created_ds} datasets, {created_ep} episodes created, "
            f"{updated_ep} metadata backfilled, "
            f"{skipped_ep} skipped (already exist), {failed_ep} failed"
        )
        if proxy_reconciled:
            print(f"  Proxy reconciled: {proxy_reconciled} episodes (detected existing .proxy.mp4 in R2)")
        if run_proxy:
            print(f"  Proxy enqueued: {proxy_enqueued} jobs")
        if run_intervals:
            print(f"  Intervals enqueued: {intervals_enqueued} jobs")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("--dry-run", action="store_true", help="Do not write to DB")
    parser.add_argument("--prefix", default="", help="Only process keys under this prefix")
    parser.add_argument(
        "--intervals",
        action="store_true",
        help="Enqueue intervals jobs (needs Redis + arq worker)",
    )
    parser.add_argument(
        "--proxy",
        action="store_true",
        help="Enqueue proxy generation for episodes without a proxy (needs Redis + arq worker)",
    )
    args = parser.parse_args()

    import asyncio
    asyncio.run(
        run(
            dry_run=args.dry_run,
            prefix=args.prefix,
            run_intervals=args.intervals,
            run_proxy=args.proxy,
        )
    )


if __name__ == "__main__":
    main()
