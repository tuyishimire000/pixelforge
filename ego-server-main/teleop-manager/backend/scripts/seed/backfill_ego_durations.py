#!/usr/bin/env python3
"""Concurrent backfill of ego episode durations from .egorec headers/footers.

Targets episodes with duration_s=0 or fps=NULL, reads the first 472 bytes
(header) and last 36 bytes (footer) of each .egorec file via R2 range reads,
and updates the DB row. Runs up to CONCURRENCY range-read tasks in parallel.

Usage (from backend/):
    PYTHONPATH=. python scripts/seed/backfill_ego_durations.py [--concurrency 20] [--dry-run]
"""

import argparse
import asyncio
import logging
from pathlib import PurePosixPath

from sqlalchemy import select

from core.infrastructure.config import settings
from core.infrastructure.database import async_session_factory
from core.infrastructure.egorec_header import HEADER_SIZE, FOOTER_SIZE, read_header, read_footer
from core.infrastructure.r2 import R2Client
from core.repository import EgoDatasetRepo, EgoEpisodeRepo

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("backfill_ego_durations")


async def _fetch_and_parse(r2: R2Client, s3_key: str, bucket: str, sem: asyncio.Semaphore) -> dict | None:
    """Fetch header+footer via range reads (bounded by semaphore)."""
    async with sem:
        try:
            head = await r2.head_object(s3_key, bucket=bucket)
            size = head.get("ContentLength", 0)
        except Exception as exc:
            log.debug("head_object failed for %s: %s", s3_key, exc)
            return None

        if size < HEADER_SIZE + FOOTER_SIZE:
            return None

        try:
            header_bytes = await r2.get_object_range(s3_key, f"bytes=0-{HEADER_SIZE - 1}", bucket=bucket)
            header = read_header(header_bytes)

            footer_bytes = await r2.get_object_range(
                s3_key, f"bytes={size - FOOTER_SIZE}-{size - 1}", bucket=bucket,
            )
            footer = read_footer(footer_bytes)

            duration_s = footer.duration_s
            fps = footer.fps if footer.total_duration_us > 0 else None

            return {
                "session_name": header.session_name.strip() or None,
                "frame_count": footer.total_frames,
                "duration_s": duration_s,
                "resolution_w": header.color_width,
                "resolution_h": header.color_height,
                "fps": round(fps, 2) if fps else None,
                "recorded_at": header.recorded_at,
                "camera_serial": header.serial_number.strip() or None,
                "has_imu": header.has_imu,
                "intrinsics": header.to_intrinsics_dict(),
            }
        except Exception as exc:
            log.warning("parse failed for %s: %s", s3_key, exc)
            return None


def _build_updates(ep_data: dict, meta: dict) -> dict:
    """Compare parsed metadata against episode snapshot, return fields to update."""
    updates = {}
    if meta.get("duration_s") and (not ep_data["duration_s"] or ep_data["duration_s"] == 0.0):
        updates["duration_s"] = meta["duration_s"]
    if meta.get("fps") and not ep_data["fps"]:
        updates["fps"] = meta["fps"]
    if meta.get("frame_count") and (not ep_data["frame_count"] or ep_data["frame_count"] == 0):
        updates["frame_count"] = meta["frame_count"]
    if meta.get("resolution_w") and not ep_data["resolution_w"]:
        updates["resolution_w"] = meta["resolution_w"]
    if meta.get("resolution_h") and not ep_data["resolution_h"]:
        updates["resolution_h"] = meta["resolution_h"]
    if meta.get("recorded_at") and not ep_data["recorded_at"]:
        updates["recorded_at"] = meta["recorded_at"]
    if meta.get("camera_serial") and not ep_data["camera_serial"]:
        updates["camera_serial"] = meta["camera_serial"]
    if meta.get("intrinsics") and not ep_data["intrinsics"]:
        updates["intrinsics"] = meta["intrinsics"]
    if meta.get("session_name") and (
        not ep_data["session_name"] or ep_data["session_name"] == PurePosixPath(ep_data["s3_key"]).stem
    ):
        updates["session_name"] = meta["session_name"]
    return updates


async def main(concurrency: int = 20, dry_run: bool = False) -> None:
    bucket = settings.r2_ego_bucket_name or settings.r2_bucket_name
    log.info("Bucket: %s  |  Concurrency: %d  |  Dry run: %s", bucket, concurrency, dry_run)

    # Phase 1: Query episodes needing backfill, snapshot into plain dicts, close DB
    async with async_session_factory() as db:
        result = await db.execute(
            select(EgoEpisodeRepo.model).where(
                EgoEpisodeRepo.model.s3_key.isnot(None),
                EgoEpisodeRepo.model.s3_key.endswith(".egorec"),
                (EgoEpisodeRepo.model.fps.is_(None)) | (EgoEpisodeRepo.model.duration_s == 0.0),
            )
        )
        episodes_raw = result.scalars().all()
        # Snapshot to plain dicts so we can close the session
        episodes = [
            {
                "id": ep.id,
                "dataset_id": ep.dataset_id,
                "s3_key": ep.s3_key,
                "duration_s": ep.duration_s,
                "fps": ep.fps,
                "frame_count": ep.frame_count,
                "resolution_w": ep.resolution_w,
                "resolution_h": ep.resolution_h,
                "recorded_at": ep.recorded_at,
                "camera_serial": ep.camera_serial,
                "intrinsics": ep.intrinsics,
                "session_name": ep.session_name,
            }
            for ep in episodes_raw
        ]

    if not episodes:
        log.info("No episodes need backfill — all durations already populated.")
        return

    log.info("Found %d episodes with missing duration/fps", len(episodes))

    # Phase 2: Concurrent R2 range reads (no DB connection held)
    r2 = R2Client()
    sem = asyncio.Semaphore(concurrency)
    tasks = {
        ep["id"]: asyncio.create_task(_fetch_and_parse(r2, ep["s3_key"], bucket, sem))
        for ep in episodes
    }
    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
    parsed = dict(zip(tasks.keys(), results))
    log.info("R2 reads complete — parsed %d / %d", sum(1 for v in parsed.values() if v and not isinstance(v, Exception)), len(episodes))

    # Build update plan
    ep_map = {ep["id"]: ep for ep in episodes}
    update_plan: list[tuple[str, dict]] = []  # (ep_id, updates)
    failed = 0

    for ep_id, meta in parsed.items():
        if isinstance(meta, Exception) or meta is None:
            failed += 1
            continue
        updates = _build_updates(ep_map[ep_id], meta)
        if updates:
            update_plan.append((ep_id, updates))

    if dry_run:
        for ep_id, updates in update_plan:
            log.info("[DRY RUN] %s -> %s", ep_map[ep_id]["s3_key"],
                     {k: f"{v:.1f}" if isinstance(v, float) else v for k, v in updates.items() if k in ("duration_s", "fps")})
        log.info("Done — would update: %d  |  failed: %d  |  total: %d", len(update_plan), failed, len(episodes))
        return

    # Phase 3: Fresh DB connection for writes, batched commits
    BATCH_SIZE = 100
    updated = 0
    dataset_ids = set()

    for i in range(0, len(update_plan), BATCH_SIZE):
        batch = update_plan[i : i + BATCH_SIZE]
        async with async_session_factory() as db:
            for ep_id, updates in batch:
                await EgoEpisodeRepo.update(db, ep_id, **updates)
                dataset_ids.add(ep_map[ep_id]["dataset_id"])
                updated += 1
            await db.commit()
        log.info("Committed batch %d-%d (%d/%d)", i, i + len(batch), updated, len(update_plan))

    # Phase 4: Re-aggregate dataset totals
    log.info("Re-aggregating %d datasets...", len(dataset_ids))
    for i in range(0, len(list(dataset_ids)), BATCH_SIZE):
        batch_ds = list(dataset_ids)[i : i + BATCH_SIZE]
        async with async_session_factory() as db:
            for ds_id in batch_ds:
                stats = await EgoEpisodeRepo.get_dataset_episode_stats(db, ds_id)
                await EgoDatasetRepo.update(
                    db, ds_id,
                    total_duration_s=stats["total_duration_s"],
                    total_size_bytes=stats["total_size_bytes"],
                )
            await db.commit()

    log.info("Done — updated: %d  |  failed: %d  |  total: %d", updated, failed, len(episodes))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Backfill ego episode durations concurrently")
    parser.add_argument("--concurrency", type=int, default=20, help="Max concurrent R2 range reads")
    parser.add_argument("--dry-run", action="store_true", help="Print what would change without writing")
    args = parser.parse_args()
    asyncio.run(main(concurrency=args.concurrency, dry_run=args.dry_run))
