"""Dataset aggregation service — incremental sync for LeRobot v2.1 datasets.

One live TaskDataset per task with a stable S3 prefix. A DatasetEpisode ledger
tracks which episodes are included. Syncing computes a diff and only processes
the delta (append-only in the common case).
"""
import asyncio
import hashlib
import io
import json
import logging
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import boto3
import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import get_r2_s3_config, settings
from core.infrastructure.s3_keys import (
    parquet_key as make_parquet_key,
    video_dir_prefix as make_video_dir_prefix,
    video_key as make_video_key,
    episode_video_suffix as make_episode_suffix,
)
from core.infrastructure.database import async_session_factory
from core.repository import (
    DatasetEpisodeRepo,
    EpisodeRepo,
    TaskDatasetRepo,
    TaskRepo,
)

logger = logging.getLogger(__name__)

# Concurrency tuning
_MAX_S3_WORKERS = 12


@dataclass
class EpisodeMapping:
    """Maps a source episode to its position in the merged dataset."""
    episode_id: str
    source_collection_id: str
    source_s3_prefix: str
    source_episode_index: int
    new_episode_index: int
    frame_count: int
    duration_secs: float
    cumulative_frame_offset: int


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", name.lower()).strip("-")
    return slug[:60] if len(slug) > 60 else slug


def _get_s3_client():
    return boto3.client("s3", **get_r2_s3_config())


def _compute_episode_hash(episode_ids: list[str]) -> str:
    """SHA-256 of sorted episode IDs — idempotency check."""
    payload = ",".join(sorted(episode_ids))
    return hashlib.sha256(payload.encode()).hexdigest()


async def _ensure_insights(s3_prefix: str, bucket: str, total_episodes: int) -> None:
    """Compute insights if the JSON doesn't already exist in S3."""
    s3 = _get_s3_client()
    insights_key = f"{s3_prefix}/meta/analytics_insights.json"
    try:
        s3.head_object(Bucket=bucket, Key=insights_key)
        return  # already exists
    except Exception:
        pass  # not found, compute it
    try:
        from core.workflows.dataset_insights import compute_and_upload_insights
        await asyncio.to_thread(compute_and_upload_insights, s3, bucket, s3_prefix, total_episodes)
    except Exception:
        logger.exception("Failed to compute insights for %s", s3_prefix)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

async def run_sync(task_dataset_id: str) -> None:
    """Background coroutine that performs incremental dataset sync."""
    async with async_session_factory() as db:
        try:
            await _do_sync(db, task_dataset_id)
        except Exception as exc:
            logger.exception("Dataset sync failed for task_dataset %s", task_dataset_id)
            try:
                td = await _load_task_dataset(db, task_dataset_id)
                if td:
                    td.status = "failed"
                    td.error_message = str(exc)[:2000]
                    td.completed_at = datetime.now(timezone.utc)
                    await db.commit()
            except Exception:
                logger.exception("Failed to mark task_dataset as failed")


# Keep old name as alias for backward compatibility with any queued tasks
run_aggregation = run_sync


async def _load_task_dataset(db: AsyncSession, td_id: str):
    return await TaskDatasetRepo.get(db, td_id)


async def _do_sync(db: AsyncSession, task_dataset_id: str) -> None:
    td = await _load_task_dataset(db, task_dataset_id)
    if td is None:
        logger.error("TaskDataset %s not found", task_dataset_id)
        return

    task = await TaskRepo.get(db, td.task_id)
    if task is None:
        td.status = "failed"
        td.error_message = "Task not found"
        td.completed_at = datetime.now(timezone.utc)
        await db.commit()
        return

    source_collection_ids = td.source_collection_ids
    qc_filter = td.qc_filter_used or "none"

    # 1. Compute DESIRED set
    desired_mappings = await _build_episode_mappings(db, source_collection_ids, qc_filter)
    if not desired_mappings:
        # Determine whether the QC filter is the reason for the empty result
        if qc_filter != "none":
            unfiltered = await _build_episode_mappings(db, source_collection_ids, "none")
            if unfiltered:
                td.status = "failed"
                td.error_message = (
                    f"No episodes match the '{qc_filter}' QC filter "
                    f"({len(unfiltered)} episodes exist without QC filtering)"
                )
                td.completed_at = datetime.now(timezone.utc)
                await db.commit()
                return
        td.status = "failed"
        td.error_message = "No completed episodes with uploads found"
        td.completed_at = datetime.now(timezone.utc)
        await db.commit()
        return

    desired_ids = {m.episode_id for m in desired_mappings}
    desired_by_id = {m.episode_id: m for m in desired_mappings}

    # 2. Compute CURRENT set from ledger
    current_rows = await DatasetEpisodeRepo.list_by_dataset(db, td.id)
    current_ids = {row.episode_id for row in current_rows}

    # 3. Diff
    to_add_ids = desired_ids - current_ids
    to_remove_ids = current_ids - desired_ids

    # 4. Idempotency check — if nothing changed, short-circuit
    new_hash = _compute_episode_hash(list(desired_ids))
    if not to_add_ids and not to_remove_ids and td.episode_hash == new_hash:
        # Even on no-op sync, ensure insights exist (they may have failed previously)
        if td.s3_prefix:
            await _ensure_insights(td.s3_prefix, settings.r2_bucket_name, len(desired_ids))
        td.status = "ready"
        td.last_synced_at = datetime.now(timezone.utc)
        await db.commit()
        logger.info("Dataset %s: no-op sync (hash unchanged)", task_dataset_id)
        return

    bucket = settings.r2_bucket_name
    s3_prefix = td.s3_prefix or f"datasets/{_slugify(task.name)}"

    # Ensure s3_prefix is set on the dataset
    if td.s3_prefix is None:
        td.s3_prefix = s3_prefix
        await db.flush()

    # 5. Handle removals (rare path — triggers full re-index)
    needs_reindex = bool(to_remove_ids)

    if to_remove_ids:
        logger.info(
            "Dataset %s: removing %d episodes, will re-index",
            task_dataset_id, len(to_remove_ids),
        )
        # Delete removed S3 files
        await asyncio.to_thread(
            _delete_removed_episodes_s3, bucket, s3_prefix, current_rows, to_remove_ids,
        )
        # Delete ledger rows
        await DatasetEpisodeRepo.delete_by_episode_ids(db, td.id, list(to_remove_ids))
        # Reassign indices and mark all unsynced
        await DatasetEpisodeRepo.reassign_indices(db, td.id)
        await DatasetEpisodeRepo.mark_all_unsynced(db, td.id)
        await db.flush()

    # 6. Create ledger rows for additions
    if to_add_ids:
        # Determine starting index
        existing_rows = await DatasetEpisodeRepo.list_by_dataset(db, td.id)
        next_index = len(existing_rows)

        for ep_id in sorted(to_add_ids):  # sorted for determinism
            m = desired_by_id[ep_id]
            await DatasetEpisodeRepo.create(
                db,
                dataset_id=td.id,
                episode_id=ep_id,
                dataset_index=next_index,
                source_prefix=m.source_s3_prefix,
                source_ep_index=m.source_episode_index,
                frame_count=m.frame_count,
                duration_secs=m.duration_secs,
                parquet_synced=False,
                videos_synced=False,
            )
            next_index += 1
        await db.flush()

    # 7. Reload full ledger for processing
    all_rows = list(await DatasetEpisodeRepo.list_by_dataset(db, td.id))
    if not all_rows:
        td.status = "failed"
        td.error_message = "No episodes in dataset after sync"
        td.completed_at = datetime.now(timezone.utc)
        await db.commit()
        return

    # Build mappings from ledger
    mappings = _ledger_to_mappings(all_rows)

    # Determine which rows need processing
    if needs_reindex:
        rows_to_process_parquet = all_rows
        rows_to_process_videos = all_rows
    else:
        rows_to_process_parquet = [r for r in all_rows if not r.parquet_synced]
        rows_to_process_videos = [r for r in all_rows if not r.videos_synced]

    # 8. Discover camera names from first source episode
    first_mapping = mappings[0]
    s3 = _get_s3_client()
    first_info = _download_info_json(s3, bucket, first_mapping.source_s3_prefix)
    camera_names = _extract_camera_names(
        s3, bucket, first_mapping.source_s3_prefix, first_mapping.source_episode_index
    )

    # 9. Process parquets and videos
    if rows_to_process_parquet or rows_to_process_videos:
        mapping_by_ep_id = {m.episode_id: m for m in mappings}

        parquet_mappings = [mapping_by_ep_id[r.episode_id] for r in rows_to_process_parquet]
        video_mappings = [mapping_by_ep_id[r.episode_id] for r in rows_to_process_videos]

        # Cache stats for parquet processing
        stats_cache = _cache_episode_stats(s3, bucket, parquet_mappings) if parquet_mappings else {}

        result = await asyncio.to_thread(
            _process_sync_batch,
            bucket,
            s3_prefix,
            parquet_mappings,
            video_mappings,
            camera_names,
            stats_cache,
        )

        # Mark synced
        parquet_row_ids = [r.id for r in rows_to_process_parquet]
        video_row_ids = [r.id for r in rows_to_process_videos]
        if parquet_row_ids:
            await DatasetEpisodeRepo.mark_synced(db, parquet_row_ids, parquet=True)
        if video_row_ids:
            await DatasetEpisodeRepo.mark_synced(db, video_row_ids, videos=True)
    else:
        result = {"total_bytes": 0, "skipped_episodes": 0}

    # 10. Always regenerate metadata (small, full rewrite)
    await asyncio.to_thread(
        _regenerate_metadata, s3, bucket, s3_prefix, mappings, task.name, first_info, camera_names
    )

    # 10b. Compute analytics insights (autocorrelation, variance, PCA)
    try:
        from core.workflows.dataset_insights import compute_and_upload_insights
        await asyncio.to_thread(
            compute_and_upload_insights, s3, bucket, s3_prefix, len(all_rows)
        )
    except Exception:
        logger.exception("Non-fatal: failed to compute dataset insights for %s", task_dataset_id)

    # 11. Update TaskDataset
    td = await _load_task_dataset(db, task_dataset_id)
    if td is None:
        return
    td.status = "ready"
    td.s3_bucket = bucket
    td.s3_prefix = s3_prefix
    td.total_episodes = len(all_rows)
    td.total_frames = sum(r.frame_count for r in all_rows)
    td.total_duration_secs = round(sum(r.duration_secs for r in all_rows), 2)
    td.total_bytes = result.get("total_bytes")
    td.skipped_episodes = result.get("skipped_episodes", 0)
    td.episode_hash = new_hash
    td.version = (td.version or 0) + 1
    td.last_synced_at = datetime.now(timezone.utc)
    td.completed_at = datetime.now(timezone.utc)
    td.progress = 1.0
    await db.commit()

    logger.info(
        "Dataset sync complete: %s — %d episodes, version %d, added=%d removed=%d",
        task_dataset_id, len(all_rows), td.version, len(to_add_ids), len(to_remove_ids),
    )


def _ledger_to_mappings(rows) -> list[EpisodeMapping]:
    """Convert DatasetEpisode ledger rows to EpisodeMapping list."""
    mappings: list[EpisodeMapping] = []
    cumulative = 0
    for row in rows:
        mappings.append(EpisodeMapping(
            episode_id=row.episode_id,
            source_collection_id="",  # Not stored in ledger, not needed for processing
            source_s3_prefix=row.source_prefix,
            source_episode_index=row.source_ep_index,
            new_episode_index=row.dataset_index,
            frame_count=row.frame_count,
            duration_secs=row.duration_secs,
            cumulative_frame_offset=cumulative,
        ))
        cumulative += row.frame_count
    return mappings


# ---------------------------------------------------------------------------
# DB queries
# ---------------------------------------------------------------------------

async def _build_episode_mappings(
    db: AsyncSession,
    collection_ids: list[str],
    qc_filter: str,
) -> list[EpisodeMapping]:
    # When QC filtering is requested, warn about episodes missing QC results
    # (they will be excluded from the dataset since they have no QC verdict).
    if qc_filter != "none":
        from sqlalchemy import select, exists
        from core.domains.upload.model import QcResult
        from core.domains.episode.model import Episode as EpisodeModel

        missing_qc = await db.execute(
            select(EpisodeModel.id).where(
                EpisodeModel.collection_id.in_(collection_ids),
                EpisodeModel.status == "completed",
                ~exists(
                    select(QcResult.id).where(QcResult.episode_id == EpisodeModel.id)
                ),
            )
        )
        episodes_without_qc = missing_qc.scalars().all()
        if episodes_without_qc:
            logger.warning(
                "%d episodes missing QC results (will be excluded from dataset): %s",
                len(episodes_without_qc),
                episodes_without_qc[:5],
            )

    rows = await EpisodeRepo.list_completed_with_uploads(
        db, collection_ids, qc_filter=qc_filter,
    )

    mappings: list[EpisodeMapping] = []
    cumulative_frames = 0

    for i, (episode, upload) in enumerate(rows):
        s3_prefix = upload.s3_prefix or episode.dataset_path or ""
        if not s3_prefix:
            continue

        mappings.append(EpisodeMapping(
            episode_id=episode.id,
            source_collection_id=episode.collection_id,
            source_s3_prefix=s3_prefix,
            source_episode_index=episode.episode_index,
            new_episode_index=i,
            frame_count=episode.frame_count,
            duration_secs=episode.duration_secs,
            cumulative_frame_offset=cumulative_frames,
        ))
        cumulative_frames += episode.frame_count

    return mappings


# ---------------------------------------------------------------------------
# S3 cleanup for removed episodes
# ---------------------------------------------------------------------------

def _delete_removed_episodes_s3(
    bucket: str,
    s3_prefix: str,
    current_rows,
    to_remove_ids: set[str],
) -> None:
    """Delete parquet and video files for removed episodes from S3."""
    s3 = _get_s3_client()
    keys_to_delete: list[str] = []

    for row in current_rows:
        if row.episode_id not in to_remove_ids:
            continue
        idx = row.dataset_index
        # Parquet
        keys_to_delete.append(make_parquet_key(s3_prefix, idx))
        # Videos — list and delete all matching
        video_prefix = f"{s3_prefix}/videos/chunk-000/"
        try:
            paginator = s3.get_paginator("list_objects_v2")
            ep_pattern = make_episode_suffix(idx)
            for page in paginator.paginate(Bucket=bucket, Prefix=video_prefix):
                for obj in page.get("Contents", []):
                    if obj["Key"].endswith(ep_pattern):
                        keys_to_delete.append(obj["Key"])
        except Exception:
            logger.debug("Failed to list videos for removal at %s", video_prefix)

    if not keys_to_delete:
        return

    def delete_one(key: str) -> bool:
        try:
            s3.delete_object(Bucket=bucket, Key=key)
            return True
        except Exception:
            return False

    with ThreadPoolExecutor(max_workers=_MAX_S3_WORKERS) as pool:
        futures = [pool.submit(delete_one, k) for k in keys_to_delete]
        deleted = sum(1 for f in as_completed(futures) if f.result())

    logger.info("Deleted %d/%d S3 objects for removed episodes", deleted, len(keys_to_delete))


# ---------------------------------------------------------------------------
# Core processing (runs in thread)
# ---------------------------------------------------------------------------

def _process_sync_batch(
    bucket: str,
    s3_prefix: str,
    parquet_mappings: list[EpisodeMapping],
    video_mappings: list[EpisodeMapping],
    camera_names: list[str],
    stats_cache: dict,
) -> dict:
    """Synchronous: process parquets + server-side-copy videos for the delta."""
    import time
    t0 = time.monotonic()

    s3 = _get_s3_client()
    skipped = 0
    total_bytes = 0

    # --- Process parquet files in parallel ---
    if parquet_mappings:
        with tempfile.TemporaryDirectory(prefix="teleop-sync-") as tmpdir:
            tmp = Path(tmpdir)
            (tmp / "data" / "chunk-000").mkdir(parents=True)

            def process_one(mapping: EpisodeMapping) -> tuple[bool, str]:
                try:
                    _process_parquet(s3, bucket, tmp, mapping, camera_names)
                    return (True, "")
                except Exception as exc:
                    return (False, str(exc))

            with ThreadPoolExecutor(max_workers=_MAX_S3_WORKERS) as pool:
                futures = {
                    pool.submit(process_one, m): m for m in parquet_mappings
                }
                for future in as_completed(futures):
                    m = futures[future]
                    success, err = future.result()
                    if not success:
                        logger.warning(
                            "Skipping parquet for episode %s: %s", m.episode_id, err,
                        )
                        skipped += 1

            # Upload processed parquets
            upload_bytes = _parallel_upload_directory(
                s3, bucket, s3_prefix, tmp, exclude_prefix="videos"
            )
            total_bytes += upload_bytes

    # --- Server-side copy videos in parallel ---
    if video_mappings:
        video_bytes = _server_side_copy_videos(
            s3, bucket, s3_prefix, video_mappings, camera_names
        )
        total_bytes += video_bytes

    elapsed = time.monotonic() - t0
    logger.info(
        "Sync batch: %d parquets, %d videos, %.1f MB, %.1fs",
        len(parquet_mappings), len(video_mappings), total_bytes / 1e6, elapsed,
    )

    return {
        "total_bytes": total_bytes,
        "skipped_episodes": skipped,
    }


def _regenerate_metadata(
    s3,
    bucket: str,
    s3_prefix: str,
    mappings: list[EpisodeMapping],
    task_name: str,
    first_info: dict,
    camera_names: list[str],
) -> None:
    """Regenerate and upload all metadata files (always full rewrite)."""
    with tempfile.TemporaryDirectory(prefix="teleop-meta-") as tmpdir:
        tmp = Path(tmpdir)
        (tmp / "meta").mkdir(parents=True)

        # Cache stats from target prefix (already aggregated)
        stats_cache = _cache_episode_stats_from_target(s3, bucket, s3_prefix)

        _write_tasks_jsonl(tmp, task_name)
        _write_episodes_jsonl(tmp, mappings)
        _write_episodes_stats_jsonl(tmp, mappings, stats_cache)
        _write_info_json(tmp, first_info, mappings, task_name, camera_names)

        # Upload meta/ only
        for file_path in tmp.rglob("*"):
            if not file_path.is_file():
                continue
            relative = file_path.relative_to(tmp)
            s3_key = f"{s3_prefix}/{relative}"
            s3.upload_file(str(file_path), bucket, s3_key)


# ---------------------------------------------------------------------------
# S3 helpers
# ---------------------------------------------------------------------------

def _download_info_json(s3, bucket: str, prefix: str) -> dict:
    key = f"{prefix}/meta/info.json"
    try:
        resp = s3.get_object(Bucket=bucket, Key=key)
        return json.loads(resp["Body"].read())
    except Exception:
        logger.warning("Could not read info.json from %s, using defaults", key)
        return {}


def _extract_camera_names(s3, bucket: str, prefix: str, episode_index: int) -> list[str]:
    video_prefix = make_video_dir_prefix(prefix, episode_index)
    cameras: set[str] = set()

    try:
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=video_prefix):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                after = key[len(video_prefix):]
                if "/" in after:
                    cameras.add(after.split("/")[0])
    except Exception:
        logger.warning("Failed to list cameras from %s", video_prefix)

    return sorted(cameras)


# ---------------------------------------------------------------------------
# Optimization: cache episodes_stats.jsonl per collection
# ---------------------------------------------------------------------------

def _cache_episode_stats(
    s3, bucket: str, mappings: list[EpisodeMapping],
) -> dict[tuple[str, int], dict]:
    """Download episodes_stats.jsonl once per unique source prefix, index by (prefix, episode_index)."""
    cache: dict[tuple[str, int], dict] = {}
    seen_prefixes: set[str] = set()

    for m in mappings:
        if m.source_s3_prefix in seen_prefixes:
            continue
        seen_prefixes.add(m.source_s3_prefix)

        key = f"{m.source_s3_prefix}/meta/episodes_stats.jsonl"
        try:
            resp = s3.get_object(Bucket=bucket, Key=key)
            for line in resp["Body"].read().decode().strip().split("\n"):
                if not line.strip():
                    continue
                entry = json.loads(line)
                ep_idx = entry.get("episode_index")
                if ep_idx is not None:
                    cache[(m.source_s3_prefix, ep_idx)] = entry
        except Exception:
            logger.debug("Could not read episode stats from %s", key)

    logger.info("Cached episode stats: %d entries from %d collections", len(cache), len(seen_prefixes))
    return cache


def _cache_episode_stats_from_target(
    s3, bucket: str, s3_prefix: str,
) -> dict[int, dict]:
    """Read existing episodes_stats.jsonl from the target dataset prefix."""
    cache: dict[int, dict] = {}
    key = f"{s3_prefix}/meta/episodes_stats.jsonl"
    try:
        resp = s3.get_object(Bucket=bucket, Key=key)
        for line in resp["Body"].read().decode().strip().split("\n"):
            if not line.strip():
                continue
            entry = json.loads(line)
            ep_idx = entry.get("episode_index")
            if ep_idx is not None:
                cache[ep_idx] = entry
    except Exception:
        logger.debug("Could not read target episode stats from %s", key)
    return cache


# ---------------------------------------------------------------------------
# Parquet processing (parallelized per-episode)
# ---------------------------------------------------------------------------

def _process_parquet(
    s3,
    bucket: str,
    tmp: Path,
    mapping: EpisodeMapping,
    camera_names: list[str],
) -> None:
    """Download and re-index a single episode's parquet file."""
    src_prefix = mapping.source_s3_prefix
    src_idx = mapping.source_episode_index
    new_idx = mapping.new_episode_index

    parquet_key = make_parquet_key(src_prefix, src_idx)
    resp = s3.get_object(Bucket=bucket, Key=parquet_key)
    table = pq.read_table(io.BytesIO(resp["Body"].read()))

    num_rows = len(table)

    # Vectorized column creation
    new_indices = pa.array(
        range(mapping.cumulative_frame_offset, mapping.cumulative_frame_offset + num_rows),
        type=pa.int64(),
    )
    new_episode_indices = pa.array([new_idx] * num_rows, type=pa.int64())
    new_task_indices = pa.array([0] * num_rows, type=pa.int64())

    columns_to_set = {
        "index": new_indices,
        "episode_index": new_episode_indices,
        "task_index": new_task_indices,
    }

    for col_name, new_col in columns_to_set.items():
        if col_name in table.column_names:
            col_idx = table.column_names.index(col_name)
            table = table.set_column(col_idx, col_name, new_col)
        else:
            table = table.append_column(col_name, new_col)

    # Vectorized video path rewriting
    for col_name in table.column_names:
        if col_name.startswith("observation.images."):
            try:
                table = _rewrite_video_struct_paths_vectorized(table, col_name, new_idx)
            except Exception:
                logger.debug("Could not rewrite paths in %s", col_name)

    out_path = tmp / "data" / "chunk-000" / f"episode_{new_idx:06d}.parquet"
    pq.write_table(table, str(out_path))


def _rewrite_video_struct_paths_vectorized(
    table: pa.Table, col_name: str, new_episode_index: int
) -> pa.Table:
    """Vectorized rewrite of video struct 'path' field using PyArrow compute."""
    col_idx = table.column_names.index(col_name)
    column = table.column(col_idx)

    if not pa.types.is_struct(column.type):
        return table

    path_field_idx = column.type.get_field_index("path")
    if path_field_idx < 0:
        return table

    # Flatten to chunked arrays
    combined = column.combine_chunks() if column.num_chunks > 1 else column.chunks[0]
    path_array = combined.field("path")

    # Vectorized regex replacement using PyArrow compute
    import pyarrow.compute as pc

    new_episode_str = f"episode_{new_episode_index:06d}"
    path_array = pc.replace_substring_regex(path_array, r"episode_\d{6}", new_episode_str)
    path_array = pc.replace_substring_regex(path_array, r"chunk-\d{3}", "chunk-000")

    # Rebuild struct
    field_names = [column.type.field(i).name for i in range(column.type.num_fields)]
    field_arrays = []
    for i, name in enumerate(field_names):
        if name == "path":
            field_arrays.append(path_array)
        else:
            field_arrays.append(combined.field(name))

    new_struct = pa.StructArray.from_arrays(field_arrays, names=field_names)
    return table.set_column(col_idx, col_name, new_struct)


# ---------------------------------------------------------------------------
# Server-side S3 copy for videos (no data through the server)
# ---------------------------------------------------------------------------

def _server_side_copy_videos(
    s3,
    bucket: str,
    dst_prefix: str,
    mappings: list[EpisodeMapping],
    camera_names: list[str],
) -> int:
    """Copy video files directly within S3 (server-side). Returns estimated bytes."""
    total_bytes = 0
    copy_tasks: list[tuple[str, str]] = []

    for m in mappings:
        for cam in camera_names:
            src_key = make_video_key(m.source_s3_prefix, m.source_episode_index, cam)
            dst_key = make_video_key(dst_prefix, m.new_episode_index, cam)
            copy_tasks.append((src_key, dst_key))

    def do_copy(src_key: str, dst_key: str) -> int:
        try:
            # Get source size for byte tracking
            head = s3.head_object(Bucket=bucket, Key=src_key)
            size = head["ContentLength"]
            s3.copy_object(
                Bucket=bucket,
                Key=dst_key,
                CopySource={"Bucket": bucket, "Key": src_key},
            )
            return size
        except s3.exceptions.NoSuchKey:
            logger.warning("Video not found for server-side copy: %s", src_key)
            return 0
        except Exception as exc:
            logger.warning("Failed to server-side copy %s: %s", src_key, exc)
            return 0

    with ThreadPoolExecutor(max_workers=_MAX_S3_WORKERS) as pool:
        futures = [pool.submit(do_copy, src, dst) for src, dst in copy_tasks]
        for f in as_completed(futures):
            total_bytes += f.result()

    return total_bytes


# ---------------------------------------------------------------------------
# Parallel upload (parquet + metadata only; videos are server-side copied)
# ---------------------------------------------------------------------------

def _parallel_upload_directory(
    s3, bucket: str, prefix: str, root: Path, exclude_prefix: str = "",
) -> int:
    """Walk directory and upload all files in parallel. Returns total bytes."""
    from boto3.s3.transfer import TransferConfig

    multipart_threshold = 10 * 1024 * 1024
    config = TransferConfig(
        multipart_threshold=multipart_threshold,
        multipart_chunksize=multipart_threshold,
    )

    upload_tasks: list[tuple[Path, str]] = []
    for file_path in root.rglob("*"):
        if not file_path.is_file():
            continue
        relative = file_path.relative_to(root)
        # Skip excluded prefix (e.g., "videos" — handled by server-side copy)
        if exclude_prefix and str(relative).startswith(exclude_prefix):
            continue
        s3_key = f"{prefix}/{relative}"
        upload_tasks.append((file_path, s3_key))

    total_bytes = 0

    def do_upload(file_path: Path, s3_key: str) -> int:
        size = file_path.stat().st_size
        s3.upload_file(str(file_path), bucket, s3_key, Config=config)
        return size

    with ThreadPoolExecutor(max_workers=_MAX_S3_WORKERS) as pool:
        futures = [pool.submit(do_upload, fp, key) for fp, key in upload_tasks]
        for f in as_completed(futures):
            try:
                total_bytes += f.result()
            except Exception as exc:
                logger.error("Upload failed: %s", exc)

    return total_bytes


# ---------------------------------------------------------------------------
# Metadata writers
# ---------------------------------------------------------------------------

def _write_tasks_jsonl(tmp: Path, task_name: str) -> None:
    path = tmp / "meta" / "tasks.jsonl"
    path.write_text(json.dumps({"task_index": 0, "task": task_name}) + "\n")


def _write_episodes_jsonl(tmp: Path, mappings: list[EpisodeMapping]) -> None:
    path = tmp / "meta" / "episodes.jsonl"
    lines = []
    for m in mappings:
        lines.append(json.dumps({
            "episode_index": m.new_episode_index,
            "tasks": [0],
            "length": m.frame_count,
            "duration": round(m.duration_secs, 4),
        }))
    path.write_text("\n".join(lines) + "\n")


def _write_episodes_stats_jsonl(
    tmp: Path,
    mappings: list[EpisodeMapping],
    stats_cache: dict,
) -> None:
    path = tmp / "meta" / "episodes_stats.jsonl"
    lines = []
    for m in mappings:
        # Try target-prefix cache (keyed by index) first, then source cache
        stats = stats_cache.get(m.new_episode_index) or stats_cache.get(
            (m.source_s3_prefix, m.source_episode_index)
        )
        if stats is None:
            continue
        stats = dict(stats)  # Don't mutate cached dict
        stats["episode_index"] = m.new_episode_index
        lines.append(json.dumps(stats))
    path.write_text("\n".join(lines) + "\n" if lines else "")


def _write_info_json(
    tmp: Path,
    base_info: dict,
    mappings: list[EpisodeMapping],
    task_name: str,
    camera_names: list[str],
) -> None:
    total_episodes = len(mappings)
    total_frames = sum(m.frame_count for m in mappings)
    total_videos = total_episodes * len(camera_names)

    info = dict(base_info)
    info["total_episodes"] = total_episodes
    info["total_frames"] = total_frames
    info["total_videos"] = total_videos
    info["total_tasks"] = 1
    info["total_chunks"] = 1
    info["chunks_size"] = total_episodes

    if total_episodes > 0:
        info["splits"] = {"train": f"0:{total_episodes}"}

    info["task"] = task_name

    path = tmp / "meta" / "info.json"
    path.write_text(json.dumps(info, indent=2) + "\n")
