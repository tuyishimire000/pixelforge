"""Ego service workflows: proxy generation, processing orchestration, R2 discovery."""

import asyncio
import logging
import uuid
from collections import defaultdict
from pathlib import PurePosixPath

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import settings
from core.infrastructure.r2 import R2Client
from core.repository import EgoEpisodeRepo, EgoDatasetRepo
from services.ego.storage import get_ego_dataset_r2_bucket

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# R2 discovery — seed episodes from bucket listing
# ---------------------------------------------------------------------------

_SKIP_PREFIXES = ("clean/", "hamer/", "rrd/", "previews/")

# Directory name -> (category, subcategory) mapping for local-ego datasets.
# The top-level folder in R2 is matched against these keys.
CATEGORY_MAP: dict[str, tuple[str, str]] = {
    "Bathroomcfcyi":              ("Household Tasks",      "Bathroom Cleaning"),
    "bathroom-organize":          ("Household Tasks",      "Bathroom Organizing"),
    "WindowWshing":               ("Household Tasks",      "Window Washing"),
    "cupboard-clean":             ("Household Tasks",      "Cupboard Cleaning"),
    "kitchenorg2":                ("Household Tasks",      "Kitchen Organization"),
    "HangingArt":                 ("Household Tasks",      "Hanging Art"),
    "DishesSion":                 ("Kitchen",              "Washing Dishes"),
    "WashingDishesSAMPLE":        ("Kitchen",              "Washing Dishes"),
    "ShadrackCOOKING":            ("Kitchen",              "Cooking"),
    "wash fruits":                ("Kitchen",              "Washing Fruits"),
    "InHouse2":                   ("Kitchen",              "General Kitchen"),
    "inHouse3":                   ("Kitchen",              "General Kitchen"),
    "ClothesFoldinghivodshions":  ("Laundry & Clothing",   "Clothes Folding"),
    "foldingclothes":             ("Laundry & Clothing",   "Clothes Folding"),
    "FoldingSAMPLE":              ("Laundry & Clothing",   "Clothes Folding"),
    "ironingclothes":             ("Laundry & Clothing",   "Ironing"),
    "IroningSAMPLE":              ("Laundry & Clothing",   "Ironing"),
    "LaudryDavid":                ("Laundry & Clothing",   "Laundry"),
    "LaundryDavid":               ("Laundry & Clothing",   "Laundry"),
    "DavidJenga":                 ("Miscellaneous",        "Jenga"),
    "fold-clothes":               ("Laundry & Clothing",   "Clothes Folding"),
    "folding-clothes":            ("Laundry & Clothing",   "Clothes Folding"),
    "Ironing":                    ("Laundry & Clothing",   "Ironing"),
    "Ironing-Clothes":            ("Laundry & Clothing",   "Ironing"),
    "Washing-Dishes":             ("Kitchen",              "Washing Dishes"),
    "washing-dishes-day-2":       ("Kitchen",              "Washing Dishes"),
    "Pouring-water-in-a-cup-day2": ("Kitchen",             "Pouring Water"),
    "Pouring-Water-in-a-cap":     ("Kitchen",              "Pouring Water"),
    "Cleaning-The-Bathroom":      ("Household Tasks",      "Bathroom Cleaning"),
    "Dish-Placement":             ("Kitchen",              "Dish Placement"),
    "Jenga-Tower-Construction":   ("Miscellaneous",        "Jenga"),
    "Bathroom-cleaning":          ("Household Tasks",      "Bathroom Cleaning"),
    "Cleaning-The-Window-Day-3":  ("Household Tasks",      "Window Washing"),
    "clothes-Arrangement":        ("Laundry & Clothing",   "Clothes Arrangement"),
    "Folding":                    ("Laundry & Clothing",   "Clothes Folding"),
    "washing-dishes":             ("Kitchen",              "Washing Dishes"),
    "Cleaning-bathroom":          ("Household Tasks",      "Bathroom Cleaning"),
    "Dish-washing":               ("Kitchen",              "Washing Dishes"),
    "WritingSAMPLE":              ("Miscellaneous",        "Writing"),
    "Dish-Washing":               ("Kitchen",              "Washing Dishes"),
    "Sort-fold-and-Shelve-Laundry": ("Laundry & Clothing", "Laundry"),
    "Making-Sandwiches":          ("Kitchen",              "Making Sandwiches"),
    "park-and-unparking-clothes": ("Laundry & Clothing",   "Clothes Arrangement"),
    "Making-Sandwich":            ("Kitchen",              "Making Sandwiches"),
    "Clothes-Folding-And-Packing": ("Laundry & Clothing",  "Clothes Folding"),
    "Dishes-Arrangement-Day4":    ("Kitchen",              "Dish Placement"),
}


async def _parse_egorec_metadata(r2: R2Client, key: str, size: int, bucket: str) -> dict | None:
    """Parse .egorec header+footer via range reads. Returns episode metadata dict or None."""
    from core.infrastructure.egorec_header import HEADER_SIZE, FOOTER_SIZE, read_header, read_footer

    if size < HEADER_SIZE + FOOTER_SIZE:
        return None

    try:
        header_bytes = await r2.get_object_range(key, f"bytes=0-{HEADER_SIZE - 1}", bucket=bucket)
        header = read_header(header_bytes)

        footer_bytes = await r2.get_object_range(
            key, f"bytes={size - FOOTER_SIZE}-{size - 1}", bucket=bucket,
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
        logger.warning("Failed to parse .egorec metadata for %s: %s", key, exc)
        return None


async def run_discover_r2(db: AsyncSession) -> dict:
    """Scan the ego R2 bucket for .egorec files not yet in the DB and seed them.

    Groups files by top-level folder (= dataset), auto-creates datasets,
    populates category/subcategory from CATEGORY_MAP when the folder name matches,
    and parses .egorec headers/footers for duration, fps, resolution, etc.
    """
    r2 = R2Client()
    bucket = settings.r2_ego_bucket_name or settings.r2_bucket_name

    def _list_with_sizes() -> dict[str, int]:
        result: dict[str, int] = {}
        paginator = r2._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if key.endswith(".egorec") and not key.startswith(_SKIP_PREFIXES):
                    result[key] = obj["Size"]
        return result

    r2_files = await asyncio.to_thread(_list_with_sizes)

    # Find which keys are already tracked
    existing_result = await db.execute(
        select(EgoEpisodeRepo.model.s3_key).where(
            EgoEpisodeRepo.model.s3_key.isnot(None)
        )
    )
    existing_keys = {row[0] for row in existing_result.fetchall()}

    new_files = {k: v for k, v in r2_files.items() if k not in existing_keys}
    if not new_files:
        return {"new_episodes": 0, "new_datasets": 0, "datasets": []}

    # Group by top-level folder (= dataset)
    by_dataset: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for key, size in new_files.items():
        ds_name = key.split("/")[0]
        by_dataset[ds_name].append((key, size))

    # Load existing datasets by name
    ds_result = await db.execute(select(EgoDatasetRepo.model))
    dataset_map = {ds.name: ds for ds in ds_result.scalars().all()}

    new_dataset_count = 0
    total_inserted = 0
    dataset_summaries = []

    for ds_name, files in sorted(by_dataset.items()):
        dataset = dataset_map.get(ds_name)
        if not dataset:
            dataset = await EgoDatasetRepo.create(
                db,
                id=str(uuid.uuid4()),
                name=ds_name,
                device_id="ego-pipeline",
                tags=["local-ego-sync"],
                status="approved",
            )
            dataset_map[ds_name] = dataset
            new_dataset_count += 1

        cat_entry = CATEGORY_MAP.get(ds_name)
        for key, size in files:
            meta = await _parse_egorec_metadata(r2, key, size, bucket)

            ep_kwargs: dict = {
                "dataset_id": dataset.id,
                "filename": key,
                "session_name": (meta or {}).get("session_name") or PurePosixPath(key).stem,
                "status": "uploaded",
                "file_size_bytes": size,
                "s3_key": key,
                "has_depth": True,
                "has_imu": (meta or {}).get("has_imu", False),
                "proxy_status": "pending",
                "category": cat_entry[0] if cat_entry else None,
                "subcategory": cat_entry[1] if cat_entry else None,
            }
            if meta:
                ep_kwargs.update({
                    "frame_count": meta.get("frame_count", 0),
                    "duration_s": meta.get("duration_s", 0.0),
                    "resolution_w": meta.get("resolution_w"),
                    "resolution_h": meta.get("resolution_h"),
                    "fps": meta.get("fps"),
                    "recorded_at": meta.get("recorded_at"),
                    "camera_serial": meta.get("camera_serial"),
                    "intrinsics": meta.get("intrinsics"),
                })

            await EgoEpisodeRepo.create(db, **ep_kwargs)
            total_inserted += 1

        # Update dataset aggregates
        ep_agg = await db.execute(
            select(
                func.count(),
                func.coalesce(func.sum(EgoEpisodeRepo.model.file_size_bytes), 0),
                func.coalesce(func.sum(EgoEpisodeRepo.model.duration_s), 0),
            ).where(EgoEpisodeRepo.model.dataset_id == dataset.id)
        )
        cnt, total_size, total_dur = ep_agg.one()
        dataset.episode_count = cnt
        dataset.total_size_bytes = total_size
        dataset.total_duration_s = total_dur

        dataset_summaries.append({"name": ds_name, "new_episodes": len(files)})

    await db.commit()
    return {
        "new_episodes": total_inserted,
        "new_datasets": new_dataset_count,
        "datasets": dataset_summaries,
    }


async def backfill_episode_metadata(db: AsyncSession) -> dict:
    """Backfill metadata for episodes missing duration/fps via .egorec header range reads.

    Targets episodes with s3_key ending in .egorec that have duration_s=0 or fps=NULL.
    """
    r2 = R2Client()
    bucket = settings.r2_ego_bucket_name or settings.r2_bucket_name

    result = await db.execute(
        select(EgoEpisodeRepo.model).where(
            EgoEpisodeRepo.model.s3_key.isnot(None),
            EgoEpisodeRepo.model.s3_key.endswith(".egorec"),
            (EgoEpisodeRepo.model.fps.is_(None)) | (EgoEpisodeRepo.model.duration_s == 0.0),
        )
    )
    episodes = result.scalars().all()
    if not episodes:
        return {"updated": 0, "failed": 0, "total": 0}

    updated = 0
    failed = 0
    for ep in episodes:
        try:
            head = await r2.head_object(ep.s3_key, bucket=bucket)
            size = head.get("ContentLength", 0)
        except Exception:
            failed += 1
            continue

        meta = await _parse_egorec_metadata(r2, ep.s3_key, size, bucket)
        if not meta:
            failed += 1
            continue

        updates = {}
        if meta.get("duration_s") and (not ep.duration_s or ep.duration_s == 0.0):
            updates["duration_s"] = meta["duration_s"]
        if meta.get("fps") and not ep.fps:
            updates["fps"] = meta["fps"]
        if meta.get("frame_count") and (not ep.frame_count or ep.frame_count == 0):
            updates["frame_count"] = meta["frame_count"]
        if meta.get("resolution_w") and not ep.resolution_w:
            updates["resolution_w"] = meta["resolution_w"]
        if meta.get("resolution_h") and not ep.resolution_h:
            updates["resolution_h"] = meta["resolution_h"]
        if meta.get("recorded_at") and not ep.recorded_at:
            updates["recorded_at"] = meta["recorded_at"]
        if meta.get("camera_serial") and not ep.camera_serial:
            updates["camera_serial"] = meta["camera_serial"]
        if meta.get("intrinsics") and not ep.intrinsics:
            updates["intrinsics"] = meta["intrinsics"]
        if meta.get("session_name") and (not ep.session_name or ep.session_name == PurePosixPath(ep.s3_key).stem):
            updates["session_name"] = meta["session_name"]

        if updates:
            await EgoEpisodeRepo.update(db, ep.id, **updates)
            updated += 1

    # Re-aggregate dataset durations
    dataset_ids = list({ep.dataset_id for ep in episodes})
    for ds_id in dataset_ids:
        stats = await EgoEpisodeRepo.get_dataset_episode_stats(db, ds_id)
        await EgoDatasetRepo.update(
            db, ds_id,
            total_duration_s=stats["total_duration_s"],
            total_size_bytes=stats["total_size_bytes"],
        )

    await db.commit()
    return {"updated": updated, "failed": failed, "total": len(episodes)}


async def run_ego_proxy_generation(db: AsyncSession, episode_id: str) -> None:
    """Generate a browser-playable proxy MP4 for an ego episode.

    Downloads the .egorec from R2, re-encodes a lightweight review proxy
    (currently 5 fps at max 480p), uploads the proxy MP4, and sets
    proxy_video_key.
    """
    episode = await EgoEpisodeRepo.get(db, episode_id)
    if not episode:
        logger.error("Episode %s not found for proxy generation", episode_id)
        return

    if episode.proxy_status == "ready" and episode.proxy_video_key:
        logger.info("Episode %s already has proxy_video_key, skipping", episode_id)
        return

    if not episode.s3_key:
        logger.error("Episode %s has no s3_key, cannot generate proxy", episode_id)
        await EgoEpisodeRepo.update(
            db,
            episode_id,
            proxy_status="failed",
            failure_reason="No s3_key — raw .egorec was never uploaded to R2",
        )
        await db.commit()
        return

    await EgoEpisodeRepo.update(db, episode_id, proxy_status="generating")
    await db.commit()

    s3_key = episode.s3_key
    if s3_key.endswith(".egorec"):
        proxy_key = s3_key[: -len(".egorec")] + ".proxy.mp4"
    else:
        proxy_key = s3_key + ".proxy.mp4"

    try:
        from services.ego.proxy import generate_proxy_for_episode

        bucket = await get_ego_dataset_r2_bucket(db, episode.dataset_id)
        proxy_size = await generate_proxy_for_episode(s3_key, proxy_key, bucket=bucket)

        await EgoEpisodeRepo.update(
            db,
            episode_id,
            proxy_video_key=proxy_key,
            proxy_status="ready",
            failure_reason=None,
        )
        await db.commit()
        logger.info(
            "Proxy video ready for episode %s: %s (%.1f MB)",
            episode_id,
            proxy_key,
            proxy_size / 1e6,
        )

    except Exception as exc:
        logger.exception("Proxy generation failed for episode %s", episode_id)
        await EgoEpisodeRepo.update(
            db,
            episode_id,
            proxy_status="failed",
            failure_reason=f"Proxy generation error: {exc}",
        )
        await db.commit()
        raise


