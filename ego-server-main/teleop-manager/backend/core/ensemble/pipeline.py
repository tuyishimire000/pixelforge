"""Full pipeline orchestrator: adapters -> embed -> boundaries -> consensus -> narrate -> store.

Ties all ensemble pipeline components into an end-to-end flow:
proprioception extraction -> frame sampling -> VLM annotation (concurrent) ->
embedding -> boundary detection -> consensus QC -> narration -> draft
annotation storage.

The pipeline is idempotent: on retry, completed adapter results are skipped.
If any adapter fails after 3 retries, the entire run is marked as failed
(no partial 2/3 results, per locked decision).
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import shutil
import statistics
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import resolve_s3_for_upload
from core.ensemble.schemas import AdapterResult, ArmConfig, FrameAnnotation, PipelineConfig
from core.ensemble.prompt_builder import _is_third_person, resolve_wrist_cameras

logger = logging.getLogger(__name__)


_SEGMENT_CONFIDENCE_WEIGHTS = {
    "boundary": 0.55,
    "agreement": 0.30,
    "stability": 0.15,
}
_SEGMENT_CONFIDENCE_PENALTIES = {
    "weak_boundary_side": 0.06,
    "candidate_boundary_side": 0.04,
}
_SEGMENT_STABILITY_STD_SCALE = 0.2


def _int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name, "") or "").strip()
    if not raw:
        return max(1, default)
    try:
        return max(1, int(raw))
    except ValueError:
        return max(1, default)


_S3_DOWNLOAD_SEMAPHORE = asyncio.Semaphore(
    _int_env("ENSEMBLE_S3_DOWNLOAD_CONCURRENCY", 6)
)


async def run_ensemble_pipeline(
    episode_id: str,
    run_id: str,
    db_session: AsyncSession,
) -> None:
    """Run the full ensemble VLM pipeline for a single episode.

    Parameters
    ----------
    episode_id:
        UUID of the episode to process.
    run_id:
        UUID of the EnsembleRun tracking this execution.
    db_session:
        Async SQLAlchemy session for DB operations.
    """
    from core.models import EnsembleRun

    # ------------------------------------------------------------------
    # 1. Load ensemble run and snapshot config
    # ------------------------------------------------------------------
    run_row = await db_session.execute(
        select(EnsembleRun)
        .where(EnsembleRun.id == run_id)
        .with_for_update()
    )
    run = run_row.scalar_one_or_none()
    if run is None:
        raise ValueError(f"EnsembleRun {run_id} not found")
    if run.status == "completed" and run.completed_at is not None:
        return

    run.status = "running"
    run.started_at = datetime.now(timezone.utc)
    await db_session.commit()

    # Load config from run or use defaults, then persist resolved snapshot.
    config = PipelineConfig(**(run.config or {}))
    run.config = config.model_dump()
    await db_session.commit()

    # ------------------------------------------------------------------
    # 2. Load episode data
    # ------------------------------------------------------------------
    from core.models import Episode

    episode = await db_session.get(Episode, episode_id)
    if episode is None:
        run.status = "failed"
        run.error_message = f"Episode {episode_id} not found"
        await db_session.commit()
        return

    frame_count = episode.frame_count or 0
    duration_secs = episode.duration_secs or 0.0
    episode_fps = frame_count / duration_secs if duration_secs > 0 else 30.0

    # ------------------------------------------------------------------
    # 2a. Resolve enabled adapters and existing adapter states
    # ------------------------------------------------------------------
    from core.ensemble.adapters.registry import MIN_REQUIRED_ADAPTERS, get_enabled_adapters

    adapters = get_enabled_adapters()
    if len(adapters) < MIN_REQUIRED_ADAPTERS:
        run.status = "failed"
        run.error_message = (
            f"Need {MIN_REQUIRED_ADAPTERS} adapters, only {len(adapters)} configured. "
            "Set GEMINI_API_KEY and ANTHROPIC_API_KEY (OPENAI_API_KEY optional)."
        )
        await db_session.commit()
        return

    required_adapter_names = {adapter.name for adapter in adapters}
    adapter_results = run.adapter_results or {}
    completed_adapters = _completed_adapter_names(adapter_results)
    pending_batch_adapters = _pending_batch_adapter_names(adapter_results)
    missing_required = required_adapter_names - completed_adapters

    # No adapter work left: finalize directly from stored adapter outputs.
    if required_adapter_names.issubset(completed_adapters):
        await _finalize_run_from_existing_results(
            run=run,
            run_id=run_id,
            episode=episode,
            episode_fps=episode_fps,
            frame_count=frame_count,
            config=config,
            db_session=db_session,
        )
        return

    # All missing adapters are already provider-submitted batch jobs.
    if missing_required and missing_required.issubset(pending_batch_adapters):
        run.status = "batch_pending"
        run.error_message = None
        await db_session.commit()
        return

    # ------------------------------------------------------------------
    # 2b. Resolve S3 prefix and download episode files from MinIO
    # ------------------------------------------------------------------
    relative_video_paths = episode.video_paths or {}
    parquet_path = episode.parquet_path

    if not parquet_path:
        run.status = "failed"
        run.error_message = "Episode has no parquet_path"
        await db_session.commit()
        return

    from core.models import DatasetUpload

    upload_row = await db_session.execute(
        select(DatasetUpload).where(
            DatasetUpload.episode_id == episode_id,
            DatasetUpload.status.in_(["completed", "verified"]),
        )
    )
    upload = upload_row.scalar_one_or_none()
    if upload is None or not upload.s3_prefix:
        run.status = "failed"
        run.error_message = "No completed upload found for episode (data not in S3)"
        await db_session.commit()
        return

    s3_prefix = upload.s3_prefix  # e.g. "aloha-paper-towel-tear"

    source_config, source_bucket = await resolve_s3_for_upload(db_session, upload)
    key_prefix = ""
    logger.info("Run %s: reading from %s (cloud_sync_status=%s)",
                run_id, "R2" if upload.cloud_sync_status in ("direct", "synced") else "MinIO",
                upload.cloud_sync_status)

    tmp_dir = tempfile.mkdtemp(prefix="ensemble_")
    try:
        s3 = boto3.client("s3", **source_config)

        parquet_key = f"{key_prefix}{s3_prefix}/{parquet_path}"
        local_parquet = Path(tmp_dir) / "episode.parquet"
        logger.info("Run %s: downloading s3://%s/%s", run_id, source_bucket, parquet_key)
        await _download_s3_file(s3, source_bucket, parquet_key, str(local_parquet))

        episode_video_paths: dict[str, str] = {}
        download_tasks = []
        for cam_name, rel_path in (relative_video_paths or {}).items():
            video_key = f"{key_prefix}{s3_prefix}/{rel_path}"
            local_video = Path(tmp_dir) / f"{cam_name}.mp4"
            logger.info("Run %s: downloading s3://%s/%s", run_id, source_bucket, video_key)
            episode_video_paths[cam_name] = str(local_video)
            download_tasks.append(
                _download_s3_file(s3, source_bucket, video_key, str(local_video))
            )
        if download_tasks:
            await asyncio.gather(*download_tasks)

        await _run_pipeline_with_files(
            run=run,
            run_id=run_id,
            episode_id=episode_id,
            episode=episode,
            config=config,
            adapters=adapters,
            completed_adapters=completed_adapters,
            local_parquet=str(local_parquet),
            episode_video_paths=episode_video_paths,
            episode_fps=episode_fps,
            frame_count=frame_count,
            db_session=db_session,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


async def _run_pipeline_with_files(
    *,
    run: "EnsembleRun",
    run_id: str,
    episode_id: str,
    episode: "Episode",
    config: PipelineConfig,
    adapters: list["VLMAdapter"],
    completed_adapters: set[str],
    local_parquet: str,
    episode_video_paths: dict[str, str],
    episode_fps: float,
    frame_count: int,
    db_session: AsyncSession,
) -> None:
    """Run pipeline stages after episode files have been downloaded."""

    # Load task context: episode -> collection -> task -> vocabulary
    task_context, vocabulary_labels, vocabulary_id = await _load_task_context(
        episode, db_session
    )
    wrist_resolution = _resolve_wrist_camera_context(episode_video_paths, config)
    wrist_video_paths: dict[str, str] = {}
    if bool(wrist_resolution.get("usable", True)):
        wrist_video_paths = {
            side: episode_video_paths[camera_name]
            for side, camera_name in (
                ("left", wrist_resolution.get("left")),
                ("right", wrist_resolution.get("right")),
            )
            if isinstance(camera_name, str) and camera_name in episode_video_paths
        }
    primary_video_path: str | None = None
    for cam_name in sorted(episode_video_paths.keys()):
        if _is_third_person(cam_name):
            primary_video_path = episode_video_paths[cam_name]
            break
    logger.info(
        "Run %s: wrist cameras resolved left=%s right=%s usable=%s, primary=%s",
        run_id,
        wrist_resolution.get("left"),
        wrist_resolution.get("right"),
        wrist_resolution.get("usable"),
        primary_video_path is not None,
    )

    # ------------------------------------------------------------------
    # 3. Extract proprioception and build common description grid
    # ------------------------------------------------------------------
    from core.ensemble.frame_sampler import (
        build_description_grid,
        format_motion_summary,
        format_proprio_events,
    )
    from core.ensemble.proprioception import extract_proprioception

    proprio = extract_proprioception(local_parquet, fps=episode_fps, config=config)
    arm_config = ArmConfig.from_proprioception(proprio)

    logger.info(
        "Run %s: Unified PELT detected %d transition regions, %d events",
        run_id,
        len(proprio.changepoints or []),
        len(proprio.events),
    )

    # Build ONE common description grid shared by ALL VLMs
    description_grid = build_description_grid(proprio, config)
    logger.info(
        "Run %s: Common description grid has %d frames "
        "(dense=%.1fHz, sparse=%.1fHz)",
        run_id,
        len(description_grid),
        config.dense_grid_hz,
        config.sparse_grid_hz,
    )

    events_text = format_proprio_events(proprio.events, config=config)
    summary_text = format_motion_summary(
        proprio.motion_phases,
        per_arm_phases=proprio.per_arm_motion_phases,
    )

    # ------------------------------------------------------------------
    # 4. Run adapters (submit for batch adapters, wait for sync adapters)
    # ------------------------------------------------------------------
    pending_batch_adapters = _pending_batch_adapter_names(run.adapter_results or {})
    tasks = []
    for adapter in adapters:
        if adapter.name in completed_adapters:
            continue
        if adapter.name in pending_batch_adapters:
            continue
        tasks.append(
            _run_single_adapter(
                adapter=adapter,
                video_paths=episode_video_paths,
                description_grid=description_grid,
                events_text=events_text,
                summary_text=summary_text,
                task_context=task_context,
                fps=episode_fps,
                run_id=run_id,
                db_session=db_session,
                config=config,
                arm_config=arm_config,
            )
        )

    if tasks:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        failures = [r for r in results if isinstance(r, Exception)]
        if failures:
            run.status = "failed"
            run.error_message = str(failures[0])
            await db_session.commit()
            return

    # Refresh run to get latest adapter_results after concurrent updates.
    await db_session.refresh(run)
    current_results = run.adapter_results or {}
    if _pending_batch_adapter_names(current_results):
        run.status = "batch_pending"
        run.error_message = None
        await db_session.commit()
        logger.info("Run %s: waiting on provider batch completion", run_id)
        return

    await _finalize_run_from_adapter_results(
        run=run,
        run_id=run_id,
        episode_id=episode_id,
        config=config,
        arm_config=arm_config,
        task_context=task_context,
        vocabulary_labels=vocabulary_labels,
        vocabulary_id=vocabulary_id,
        frame_count=frame_count,
        episode_fps=episode_fps,
        proprio_events=proprio.events,
        wrist_video_paths=wrist_video_paths,
        primary_video_path=primary_video_path,
        wrist_resolution=wrist_resolution,
        db_session=db_session,
    )


async def _finalize_run_from_existing_results(
    *,
    run: "EnsembleRun",
    run_id: str,
    episode: "Episode",
    episode_fps: float,
    frame_count: int,
    config: PipelineConfig,
    db_session: AsyncSession,
) -> None:
    """Finalize a run from already-stored adapter results without re-running adapters."""
    if run.status == "completed" and run.completed_at is not None:
        return
    task_context, vocabulary_labels, vocabulary_id = await _load_task_context(
        episode, db_session
    )
    per_vlm_annotations = _load_adapter_annotations(run.adapter_results or {})
    if not per_vlm_annotations:
        run.status = "failed"
        run.error_message = "No adapter results available for finalization"
        await db_session.commit()
        return
    arm_config = _infer_arm_config(per_vlm_annotations)
    wrist_resolution = _resolve_wrist_camera_context(episode.video_paths or {}, config)
    wrist_video_paths: dict[str, str] = {}
    primary_video_path: str | None = None
    review_tmp_dir: tempfile.TemporaryDirectory[str] | None = None
    if _use_wrist_cameras(config):
        if not bool(wrist_resolution.get("usable", True)):
            wrist_resolution["download_skipped"] = "wrist_resolution_not_usable"
        else:
            resolved_names = {
                side: wrist_resolution.get(side)
                for side in ("left", "right")
                if isinstance(wrist_resolution.get(side), str)
            }
            if resolved_names:
                try:
                    from core.models import DatasetUpload

                    upload_row = await db_session.execute(
                        select(DatasetUpload).where(
                            DatasetUpload.episode_id == episode.id,
                            DatasetUpload.status.in_(["completed", "verified"]),
                        )
                    )
                    upload = upload_row.scalar_one_or_none()
                    if upload is None or not upload.s3_prefix:
                        wrist_resolution["download_error"] = "missing_dataset_upload"
                    else:
                        s3_cfg, bucket = await resolve_s3_for_upload(db_session, upload)
                        s3_prefix = upload.s3_prefix
                        s3 = boto3.client("s3", **s3_cfg)
                        review_tmp_dir = tempfile.TemporaryDirectory(prefix="ensemble_review_")
                        local_root = Path(review_tmp_dir.name)
                        for side, camera_name in resolved_names.items():
                            rel_path = (episode.video_paths or {}).get(str(camera_name))
                            if not rel_path:
                                continue
                            video_key = f"{s3_prefix}/{rel_path}"
                            local_path = local_root / f"{side}.mp4"
                            await _download_s3_file(
                                s3,
                                bucket,
                                video_key,
                                str(local_path),
                            )
                            wrist_video_paths[side] = str(local_path)
                        wrist_resolution["downloaded_sides"] = sorted(wrist_video_paths.keys())

                        # Download primary (third-person) camera for spatial context.
                        primary_cam_name: str | None = None
                        for cam_name in sorted((episode.video_paths or {}).keys()):
                            if _is_third_person(cam_name):
                                primary_cam_name = cam_name
                                break
                        if primary_cam_name:
                            rel_path = (episode.video_paths or {}).get(primary_cam_name)
                            if rel_path:
                                video_key = f"{s3_prefix}/{rel_path}"
                                local_path = local_root / "primary.mp4"
                                try:
                                    await _download_s3_file(
                                        s3,
                                        bucket,
                                        video_key,
                                        str(local_path),
                                    )
                                    primary_video_path = str(local_path)
                                except Exception as exc:  # pragma: no cover
                                    logger.warning(
                                        "Run %s: primary video download failed: %s",
                                        run_id,
                                        exc,
                                    )
                except Exception as exc:  # pragma: no cover - defensive runtime fallback
                    wrist_resolution["download_error"] = str(exc)
                    logger.warning(
                        "Run %s: review video download skipped during finalize: %s",
                        run_id,
                        exc,
                    )
    try:
        await _finalize_run_from_adapter_results(
            run=run,
            run_id=run_id,
            episode_id=episode.id,
            config=config,
            arm_config=arm_config,
            task_context=task_context,
            vocabulary_labels=vocabulary_labels,
            vocabulary_id=vocabulary_id,
            frame_count=frame_count,
            episode_fps=episode_fps,
            proprio_events=None,
            wrist_video_paths=wrist_video_paths,
            primary_video_path=primary_video_path,
            wrist_resolution=wrist_resolution,
            db_session=db_session,
        )
    finally:
        if review_tmp_dir is not None:
            review_tmp_dir.cleanup()


async def _finalize_run_from_adapter_results(
    *,
    run: "EnsembleRun",
    run_id: str,
    episode_id: str,
    config: PipelineConfig,
    arm_config: ArmConfig,
    task_context: dict,
    vocabulary_labels: list[str],
    vocabulary_id: str | None,
    frame_count: int,
    episode_fps: float,
    proprio_events: list | None,
    wrist_video_paths: dict[str, str] | None,
    wrist_resolution: dict[str, object] | None,
    primary_video_path: str | None = None,
    db_session: AsyncSession,
) -> None:
    """Run stages 6-11 from stored adapter outputs and mark the run complete."""
    if run.status == "completed" and run.completed_at is not None:
        return
    per_vlm_annotations = _load_adapter_annotations(run.adapter_results or {})
    if not per_vlm_annotations:
        run.status = "failed"
        run.error_message = "No completed adapter results available"
        await db_session.commit()
        return

    from core.ensemble.boundary import (
        detect_boundaries_per_arm_with_debug,
        merge_boundaries_across_arms,
    )
    from core.ensemble.consensus import compute_consensus_scores
    from core.ensemble.narration import narrate_segments
    from core.models import Annotation
    from sqlalchemy import func as sa_func

    boundaries_by_arm, debug_data_by_arm = detect_boundaries_per_arm_with_debug(
        per_vlm_annotations,
        arm_config=arm_config,
        config=config,
    )
    merge_window_frames = _estimate_merge_window_frames(
        per_vlm_annotations,
        tight_alignment_window=max(1, int(config.tight_alignment_window)),
    )
    boundaries = merge_boundaries_across_arms(
        boundaries_by_arm,
        tight_window=merge_window_frames,
    )
    run.boundaries = boundaries
    await db_session.commit()

    tier_counts = Counter(b["tier"] for b in boundaries)
    logger.info(
        "Run %s: %d candidates (%d confirmed, %d likely, %d candidate, %d weak)",
        run_id,
        len(boundaries),
        tier_counts.get("confirmed", 0),
        tier_counts.get("likely", 0),
        tier_counts.get("candidate", 0),
        tier_counts.get("weak", 0),
    )
    for arm_name, debug_data in debug_data_by_arm.items():
        logger.info("  arm=%s", arm_name)
        for vlm_name, cps in debug_data.get("per_vlm_changepoints", {}).items():
            crops_meta = debug_data.get("per_vlm_crops_meta", {}).get(vlm_name, {})
            method = crops_meta.get("method", "unknown")
            sel_pen = crops_meta.get("selected_penalty", "N/A")
            logger.info(
                "    %s: %d raw changepoints (PELT %s, cost_model=%s, penalty=%s)",
                vlm_name,
                len(cps),
                method,
                config.pelt_cost_model_similarity,
                sel_pen,
            )

    agreement = compute_consensus_scores(per_vlm_annotations, config)
    run.agreement_scores = agreement
    await db_session.commit()

    segments, narration_synthesis_report = await narrate_segments(
        boundaries,
        per_vlm_annotations,
        vocabulary_labels,
        frame_count,
        episode_fps,
        arm_config=arm_config,
        config=config,
        task_context=task_context,
        return_report=True,
    )
    segments = _validate_and_clean_segments(segments)

    factual_rollout = str(
        getattr(config, "narration_factual_review_rollout", "full") or "full"
    ).lower()
    if factual_rollout not in {"shadow", "soft", "full"}:
        factual_rollout = "full"

    factual_review_report: dict = {
        "version": 1,
        "enabled": True,
        "rollout_mode": factual_rollout,
        "segment_count": len(segments),
        "selected_segment_ids": [],
        "reviewed_segment_ids": [],
        "decision_count": 0,
        "corrections": {
            "narration_applied": 0,
            "arm_labels_applied": 0,
            "manipulation_downgraded": 0,
            "uncertain_flagged": 0,
        },
        "usage": {
            "model_id": None,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
        },
        "skipped_reason": "not_run",
    }
    try:
        from core.ensemble.factual_review import review_episode_facts

        segments, factual_review_report = await review_episode_facts(
            segments,
            per_vlm_annotations=per_vlm_annotations,
            agreement_scores=agreement,
            vocabulary_labels=vocabulary_labels,
            task_context=task_context,
            arm_config=arm_config,
            config=config,
            proprio_events=proprio_events or [],
            wrist_video_paths=wrist_video_paths or {},
            primary_video_path=primary_video_path,
            episode_fps=episode_fps,
            wrist_resolution=wrist_resolution or {},
        )
        segments = _validate_and_clean_segments(segments)
    except Exception as exc:
        logger.warning("Run %s: factual review pass failed: %s", run_id, exc)
        factual_review_report = {
            "version": 1,
            "enabled": True,
            "rollout_mode": factual_rollout,
            "segment_count": len(segments),
            "selected_segment_ids": [],
            "reviewed_segment_ids": [],
            "decision_count": 0,
            "corrections": {
                "narration_applied": 0,
                "arm_labels_applied": 0,
                "manipulation_downgraded": 0,
                "uncertain_flagged": 0,
            },
            "usage": {
                "model_id": None,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
            },
            "skipped_reason": "failed",
            "errors": [str(exc)],
        }

    segments = _apply_segment_confidence_scores(segments, agreement)
    run.segments = segments
    await db_session.commit()

    for line in _format_segment_summary_lines(segments):
        logger.info("Run %s: %s", run_id, line)

    max_ver_result = await db_session.execute(
        select(sa_func.max(Annotation.version)).where(
            Annotation.episode_id == episode_id
        )
    )
    max_version = max_ver_result.scalar() or 0
    annotation = Annotation(
        episode_id=episode_id,
        vocabulary_id=vocabulary_id,
        version=max_version + 1,
        status="draft",
        segments=segments,
        source="ai_ensemble",
        created_by=run.triggered_by,
    )
    annotation.metadata_ = {
        "ensemble_run_id": run_id,
        "ai_generated": True,
        "fps": episode_fps,
        "boundaries": boundaries,
        "agreement": agreement,
        "narration_synthesis": narration_synthesis_report,
        "narration_factual_review": factual_review_report,
    }
    db_session.add(annotation)

    adapter_results = run.adapter_results or {}
    adapter_cost = sum(
        float(r.get("cost", 0.0) or 0.0)
        for r in adapter_results.values()
        if isinstance(r, dict) and r.get("status") == "completed"
    )
    narration_cost = float(narration_synthesis_report.get("cost_usd", 0.0) or 0.0)
    factual_usage = factual_review_report.get("usage", {})
    factual_cost = float(
        factual_usage.get("cost_usd", 0.0)
        if isinstance(factual_usage, dict)
        else 0.0
    )
    run.total_cost = round(adapter_cost + narration_cost + factual_cost, 6)
    run.status = "completed"
    run.completed_at = datetime.now(timezone.utc)
    run.error_message = None
    await db_session.commit()

    logger.info(
        "Run %s: Pipeline completed. %d segments, %d boundaries, "
        "overall_agreement=%.2f, total_cost=$%.4f",
        run_id,
        len(segments),
        len(boundaries),
        agreement.get("overall_agreement", 0.0),
        run.total_cost or 0.0,
    )


# ======================================================================
# Helpers
# ======================================================================


def _completed_adapter_names(adapter_results: dict) -> set[str]:
    completed: set[str] = set()
    for name, result in (adapter_results or {}).items():
        if isinstance(result, dict) and result.get("status") == "completed":
            completed.add(str(name))
    return completed


def _use_wrist_cameras(config: PipelineConfig) -> bool:
    return bool(
        getattr(config, "wrist_camera_enabled", True)
        and getattr(config, "narration_factual_review_use_wrist_cameras", True)
    )


def _resolve_wrist_camera_context(
    video_paths: dict[str, str],
    config: PipelineConfig,
) -> dict[str, object]:
    available = sorted((video_paths or {}).keys())
    required = str(
        getattr(config, "wrist_camera_required_sides", "any") or "any"
    ).lower()
    resolution = resolve_wrist_cameras(
        available,
        left_name=getattr(config, "wrist_camera_left_name", None),
        right_name=getattr(config, "wrist_camera_right_name", None),
        auto_detect=bool(getattr(config, "wrist_camera_auto_detect", True)),
    )
    resolution["enabled"] = _use_wrist_cameras(config)
    resolution["required_sides"] = required
    left_ok = bool(resolution.get("left"))
    right_ok = bool(resolution.get("right"))
    if required == "both":
        resolution["usable"] = left_ok and right_ok
    elif required == "any":
        resolution["usable"] = left_ok or right_ok
    else:
        resolution["usable"] = True
    if not resolution["usable"]:
        resolution["disabled_reason"] = "required_wrist_sides_missing"
    return resolution


def _pending_batch_adapter_names(adapter_results: dict) -> set[str]:
    pending: set[str] = set()
    for name, result in (adapter_results or {}).items():
        if not isinstance(result, dict):
            continue
        if str(result.get("status", "")) in {"batch_submitted", "batch_processing"}:
            pending.add(str(name))
    return pending


def _serialize_adapter_result(result: AdapterResult) -> dict:
    return {
        "status": "completed",
        "annotations": [
            {
                "frame_index": a.frame_index,
                "action": a.action,
                "objects": a.objects,
                "description": a.description,
                "arm_actions": a.arm_actions,
                "arm_descriptions": a.arm_descriptions,
            }
            for a in result.annotations
        ],
        "cost": result.cost_usd,
        "tokens": {
            "input": result.input_tokens,
            "output": result.output_tokens,
        },
        "model_id": result.model_id,
    }


def _parse_iso_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _compute_next_poll_delay_secs(
    *,
    base_interval_secs: float,
    poll_attempt: int,
) -> float:
    base = max(1.0, float(base_interval_secs))
    exp = min(6, max(0, int(poll_attempt)))
    delay = min(120.0, base * (1.5 ** exp))
    jitter = random.uniform(0.0, max(0.5, 0.25 * delay))
    return delay + jitter


def _infer_arm_config(per_vlm_annotations: dict[str, list[FrameAnnotation]]) -> ArmConfig:
    arms: set[str] = set()
    for annotations in per_vlm_annotations.values():
        for ann in annotations:
            for arm in ann.arm_actions.keys():
                if arm:
                    arms.add(str(arm))
            for arm in ann.arm_descriptions.keys():
                if arm:
                    arms.add(str(arm))
    if "left" in arms or "right" in arms:
        return ArmConfig(arms=["left", "right"], is_bimanual=True)
    return ArmConfig(arms=["single"], is_bimanual=False)


async def _download_s3_file(
    s3_client: object,
    bucket: str,
    key: str,
    destination_path: str,
) -> None:
    async with _S3_DOWNLOAD_SEMAPHORE:
        await asyncio.to_thread(
            s3_client.download_file,
            bucket,
            key,
            destination_path,
        )


def _estimate_merge_window_frames(
    per_vlm_annotations: dict[str, list[FrameAnnotation]],
    tight_alignment_window: int,
) -> int:
    """Convert tight alignment window (grid points) into frame units."""
    for annotations in per_vlm_annotations.values():
        if len(annotations) < 2:
            continue
        frame_indices = sorted(a.frame_index for a in annotations)
        diffs = [
            frame_indices[i + 1] - frame_indices[i]
            for i in range(len(frame_indices) - 1)
            if frame_indices[i + 1] > frame_indices[i]
        ]
        if diffs:
            avg_spacing = sum(diffs) / len(diffs)
            return max(1, int(round(tight_alignment_window * avg_spacing)))
    return max(1, tight_alignment_window * 30)


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _safe_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _boundary_tier_penalty(segment: dict) -> float:
    penalty = 0.0
    for key in ("boundary_tier_start", "boundary_tier_end"):
        tier = str(segment.get(key, "") or "").strip().lower()
        if tier == "weak":
            penalty += _SEGMENT_CONFIDENCE_PENALTIES["weak_boundary_side"]
        elif tier == "candidate":
            penalty += _SEGMENT_CONFIDENCE_PENALTIES["candidate_boundary_side"]
    return penalty


def _segment_agreement_stats(
    *,
    start_frame: int,
    end_frame: int,
    agreement_by_frame: dict[int, float],
    overall_default: float,
) -> tuple[float, float]:
    values = [
        _clamp01(v)
        for frame, v in agreement_by_frame.items()
        if start_frame <= frame <= end_frame
    ]
    if not values:
        return _clamp01(overall_default), 0.0
    if len(values) == 1:
        return values[0], 0.0
    return _clamp01(sum(values) / len(values)), float(statistics.pstdev(values))


def _apply_segment_confidence_scores(
    segments: list[dict],
    agreement_scores: dict,
) -> list[dict]:
    """Apply composite confidence scoring and attach a per-segment breakdown."""
    per_frame = agreement_scores.get("per_frame") if isinstance(agreement_scores, dict) else []
    agreement_by_frame: dict[int, float] = {}
    if isinstance(per_frame, list):
        for row in per_frame:
            if not isinstance(row, dict):
                continue
            frame = row.get("frame_index")
            if frame is None:
                continue
            agreement_by_frame[int(frame)] = _safe_float(row.get("agreement", 0.0), default=0.0)

    overall_agreement = _safe_float(
        agreement_scores.get("overall_agreement", 0.0)
        if isinstance(agreement_scores, dict)
        else 0.0,
        default=0.0,
    )

    for seg in segments:
        start_frame = int(_safe_float(seg.get("start_frame", 0), default=0.0))
        end_frame = int(_safe_float(seg.get("end_frame", 0), default=0.0))
        boundary_score = _clamp01(_safe_float(seg.get("boundary_confidence", 0.0), default=0.0))
        agreement_mean, agreement_std = _segment_agreement_stats(
            start_frame=start_frame,
            end_frame=end_frame,
            agreement_by_frame=agreement_by_frame,
            overall_default=overall_agreement,
        )
        stability_score = _clamp01(1.0 - (agreement_std / _SEGMENT_STABILITY_STD_SCALE))

        penalty_tier = _boundary_tier_penalty(seg)

        score = _clamp01(
            (_SEGMENT_CONFIDENCE_WEIGHTS["boundary"] * boundary_score)
            + (_SEGMENT_CONFIDENCE_WEIGHTS["agreement"] * agreement_mean)
            + (_SEGMENT_CONFIDENCE_WEIGHTS["stability"] * stability_score)
            - penalty_tier
        )

        seg["confidence"] = round(score, 4)
        seg["confidence_breakdown"] = {
            "version": 1,
            "method": "boundary_agreement_stability_v2",
            "weights": _SEGMENT_CONFIDENCE_WEIGHTS,
            "components": {
                "boundary": round(boundary_score, 4),
                "agreement": round(agreement_mean, 4),
                "stability": round(stability_score, 4),
            },
            "penalties": {
                "boundary_tier": round(penalty_tier, 4),
                "total": round(penalty_tier, 4),
            },
            "details": {
                "agreement_std": round(agreement_std, 4),
                "boundary_tier_start": seg.get("boundary_tier_start"),
                "boundary_tier_end": seg.get("boundary_tier_end"),
            },
            "score": round(score, 4),
        }

    return segments


async def _load_task_context(
    episode: "Episode",
    db_session: AsyncSession,
) -> tuple[dict, list[str], str | None]:
    """Load task description, objects, and merged vocabulary labels.

    Returns
    -------
    tuple[dict, list[str], str | None]
        (task_context_dict, vocabulary_labels_list, vocabulary_id)
    """
    from core.models import TaskCollection
    from core.models import Task
    from core.models import TaskVocabulary, Vocabulary

    # Episode -> Collection -> Task
    collection = await db_session.get(TaskCollection, episode.collection_id)
    if collection is None:
        return {"description": "", "objects": [], "vocabulary_labels": []}, [], None

    task = await db_session.get(Task, collection.task_id)
    if task is None:
        return {"description": "", "objects": [], "vocabulary_labels": []}, [], None

    # Single joined query: TaskVocabulary + Vocabulary (eliminates N+1)
    stmt = (
        select(TaskVocabulary, Vocabulary)
        .join(Vocabulary, TaskVocabulary.vocabulary_id == Vocabulary.id)
        .where(TaskVocabulary.task_id == task.id)
    )
    result = await db_session.execute(stmt)
    rows = result.all()

    # Merge vocabulary labels from all task vocabularies
    vocabulary_labels: list[str] = []
    vocabulary_id: str | None = None

    for tv, vocab in rows:
        if vocab.labels:
            if vocabulary_id is None:
                vocabulary_id = vocab.id
            # labels is JSONB -- expected format: list of dicts with "name" key
            for label_entry in vocab.labels:
                if isinstance(label_entry, dict):
                    name = label_entry.get("name", "")
                    if name and name not in vocabulary_labels:
                        vocabulary_labels.append(name)
                elif isinstance(label_entry, str):
                    if label_entry not in vocabulary_labels:
                        vocabulary_labels.append(label_entry)

        # Include extra_labels from task-vocabulary link
        if tv.extra_labels:
            for label_entry in tv.extra_labels:
                if isinstance(label_entry, dict):
                    name = label_entry.get("name", "")
                    if name and name not in vocabulary_labels:
                        vocabulary_labels.append(name)
                elif isinstance(label_entry, str):
                    if label_entry not in vocabulary_labels:
                        vocabulary_labels.append(label_entry)

    task_context = {
        "description": task.description or "",
        "objects": task.objects_list or [],
        "vocabulary_labels": vocabulary_labels,
    }

    return task_context, vocabulary_labels, vocabulary_id


async def _run_single_adapter(
    adapter: "VLMAdapter",
    video_paths: dict[str, str],
    description_grid: list,
    events_text: str,
    summary_text: str,
    task_context: dict,
    fps: float,
    run_id: str,
    db_session: AsyncSession,
    config: PipelineConfig,
    arm_config: ArmConfig | None = None,
) -> AdapterResult | None:
    """Run a single VLM adapter with retry and persist result.

    On success, stores the result in the EnsembleRun's adapter_results JSONB.
    Commits after each adapter completes for idempotent retry.
    """
    _ = db_session
    from core.models import EnsembleRun

    try:
        from core.infrastructure.database import async_session_factory

        use_batch = adapter.supports_batch_mode and adapter._is_batch_mode_enabled(config)
        if use_batch:
            batch_state = await adapter.submit_batch_annotation(
                episode_video_paths=video_paths,
                description_grid=description_grid,
                proprio_events_text=events_text,
                motion_summary_text=summary_text,
                task_context=task_context,
                episode_fps=fps,
                config=config,
                arm_config=arm_config,
            )
            async with async_session_factory() as write_session:
                run_row = await write_session.execute(
                    select(EnsembleRun)
                    .where(EnsembleRun.id == run_id)
                    .with_for_update()
                )
                run = run_row.scalar_one_or_none()
                if run is not None:
                    current_results = dict(run.adapter_results or {})
                    current_results[adapter.name] = {
                        "status": "batch_submitted",
                        "batch": batch_state,
                    }
                    run.adapter_results = current_results
                    await write_session.commit()
            logger.info(
                "Run %s: %s adapter batch submitted (provider_job=%s)",
                run_id,
                adapter.name,
                str((batch_state or {}).get("job_id", "")),
            )
            return None

        result = await adapter.annotate_with_retry(
            episode_video_paths=video_paths,
            description_grid=description_grid,
            proprio_events_text=events_text,
            motion_summary_text=summary_text,
            task_context=task_context,
            episode_fps=fps,
            config=config,
            arm_config=arm_config,
        )

        # Serialize and store result using a dedicated write session.
        async with async_session_factory() as write_session:
            run_row = await write_session.execute(
                select(EnsembleRun)
                .where(EnsembleRun.id == run_id)
                .with_for_update()
            )
            run = run_row.scalar_one_or_none()
            if run is not None:
                current_results = dict(run.adapter_results or {})
                current_results[adapter.name] = _serialize_adapter_result(result)
                run.adapter_results = current_results
                await write_session.commit()

        logger.info(
            "Run %s: %s adapter completed (%d annotations, $%.4f)",
            run_id,
            adapter.name,
            len(result.annotations),
            result.cost_usd,
        )
        return result

    except Exception as e:
        # Store error in adapter_results
        from core.infrastructure.database import async_session_factory

        async with async_session_factory() as write_session:
            run_row = await write_session.execute(
                select(EnsembleRun)
                .where(EnsembleRun.id == run_id)
                .with_for_update()
            )
            run = run_row.scalar_one_or_none()
            if run is not None:
                current_results = dict(run.adapter_results or {})

                current_results[adapter.name] = {
                    "status": "failed",
                    "error": str(e),
                }
                run.adapter_results = current_results
                await write_session.commit()

        logger.error(
            "Run %s: %s adapter failed: %s", run_id, adapter.name, e
        )
        raise


def _next_batch_poll_due(adapter_results: dict) -> datetime | None:
    earliest: datetime | None = None
    for result in (adapter_results or {}).values():
        if not isinstance(result, dict):
            continue
        if str(result.get("status", "")) not in {"batch_submitted", "batch_processing"}:
            continue
        batch = result.get("batch")
        if not isinstance(batch, dict):
            continue
        poll_at = _parse_iso_datetime(batch.get("next_poll_at"))
        if poll_at is None:
            continue
        if earliest is None or poll_at < earliest:
            earliest = poll_at
    return earliest


async def reconcile_batch_run(
    *,
    run_id: str,
    db_session: AsyncSession,
) -> dict:
    """Poll due provider-batch adapters for a run and finalize when ready."""
    from core.ensemble.adapters.registry import MIN_REQUIRED_ADAPTERS, get_enabled_adapters
    from core.models import EnsembleRun
    from core.models import Episode

    run = await db_session.get(EnsembleRun, run_id)
    if run is None:
        return {
            "run_id": run_id,
            "status": "missing",
            "pending_adapters": [],
            "next_poll_at": None,
            "polled_adapters": 0,
        }
    if run.status in {"failed", "completed"}:
        next_due = _next_batch_poll_due(run.adapter_results or {})
        return {
            "run_id": run_id,
            "status": run.status,
            "pending_adapters": sorted(_pending_batch_adapter_names(run.adapter_results or {})),
            "next_poll_at": next_due.isoformat() if next_due else None,
            "polled_adapters": 0,
        }

    config = PipelineConfig(**(run.config or {}))
    enabled_adapters = get_enabled_adapters()
    if len(enabled_adapters) < MIN_REQUIRED_ADAPTERS:
        run.status = "failed"
        run.error_message = (
            f"Need {MIN_REQUIRED_ADAPTERS} adapters, only {len(enabled_adapters)} configured"
        )
        await db_session.commit()
        return {
            "run_id": run_id,
            "status": run.status,
            "pending_adapters": [],
            "next_poll_at": None,
            "polled_adapters": 0,
        }

    adapters_by_name = {adapter.name: adapter for adapter in enabled_adapters}
    required_names = set(adapters_by_name.keys())
    adapter_results = dict(run.adapter_results or {})
    now = datetime.now(timezone.utc)
    polled_adapters = 0

    for adapter_name in sorted(_pending_batch_adapter_names(adapter_results)):
        adapter_info = adapter_results.get(adapter_name)
        if not isinstance(adapter_info, dict):
            continue
        batch_state = dict(adapter_info.get("batch") or {})
        next_poll_at = _parse_iso_datetime(batch_state.get("next_poll_at"))
        if next_poll_at is not None and next_poll_at > now:
            continue

        deadline_at = _parse_iso_datetime(batch_state.get("deadline_at"))
        if deadline_at is not None and now >= deadline_at:
            batch_state["error"] = (
                f"{adapter_name} batch timed out at {deadline_at.isoformat()}"
            )
            adapter_results[adapter_name] = {
                "status": "failed",
                "error": str(batch_state.get("error")),
                "batch": batch_state,
            }
            polled_adapters += 1
            continue

        adapter = adapters_by_name.get(adapter_name)
        if adapter is None or not adapter.supports_batch_mode:
            batch_state["error"] = (
                f"Adapter {adapter_name} unavailable for batch collection"
            )
            adapter_results[adapter_name] = {
                "status": "failed",
                "error": str(batch_state.get("error")),
                "batch": batch_state,
            }
            polled_adapters += 1
            continue

        try:
            state, result, updated_batch = await adapter.collect_batch_annotation(
                batch_state=batch_state,
                config=config,
            )
        except Exception as exc:
            state = "failed"
            result = None
            updated_batch = dict(batch_state)
            updated_batch["error"] = str(exc)

        poll_attempt = int(updated_batch.get("poll_attempt", batch_state.get("poll_attempt", 0)) or 0) + 1
        updated_batch["poll_attempt"] = poll_attempt
        updated_batch["last_polled_at"] = now.isoformat()

        if state == "completed" and result is not None:
            adapter_results[adapter_name] = _serialize_adapter_result(result)
        elif state == "processing":
            delay_secs = _compute_next_poll_delay_secs(
                base_interval_secs=config.batch_poll_interval_secs,
                poll_attempt=poll_attempt,
            )
            updated_batch["next_poll_at"] = (
                now + timedelta(seconds=delay_secs)
            ).isoformat()
            adapter_results[adapter_name] = {
                "status": "batch_processing",
                "batch": updated_batch,
            }
        else:
            adapter_results[adapter_name] = {
                "status": "failed",
                "error": str(updated_batch.get("error") or f"{adapter_name} batch failed"),
                "batch": updated_batch,
            }
        polled_adapters += 1

    run.adapter_results = adapter_results
    failed = [
        f"{name}: {info.get('error', 'adapter failed')}"
        for name, info in adapter_results.items()
        if isinstance(info, dict) and info.get("status") == "failed"
    ]
    if failed:
        run.status = "failed"
        run.error_message = failed[0]
        run.completed_at = datetime.now(timezone.utc)
        await db_session.commit()
        return {
            "run_id": run_id,
            "status": run.status,
            "pending_adapters": [],
            "next_poll_at": None,
            "polled_adapters": polled_adapters,
        }

    completed_names = _completed_adapter_names(adapter_results)
    pending_names = _pending_batch_adapter_names(adapter_results)
    if required_names.issubset(completed_names):
        run.status = "running"
        run.error_message = None
        await db_session.commit()
        episode = await db_session.get(Episode, run.episode_id)
        if episode is None:
            run.status = "failed"
            run.error_message = f"Episode {run.episode_id} not found"
            await db_session.commit()
        else:
            frame_count = episode.frame_count or 0
            duration_secs = episode.duration_secs or 0.0
            episode_fps = frame_count / duration_secs if duration_secs > 0 else 30.0
            await _finalize_run_from_existing_results(
                run=run,
                run_id=run.id,
                episode=episode,
                episode_fps=episode_fps,
                frame_count=frame_count,
                config=config,
                db_session=db_session,
            )
    elif pending_names:
        run.status = "batch_pending"
        run.error_message = None
        await db_session.commit()
    else:
        missing = sorted(required_names - completed_names)
        run.status = "failed"
        run.error_message = (
            "Run missing adapter outputs with no pending batch jobs: "
            + ", ".join(missing)
        )
        await db_session.commit()

    next_due = _next_batch_poll_due(run.adapter_results or {})
    return {
        "run_id": run.id,
        "status": run.status,
        "pending_adapters": sorted(_pending_batch_adapter_names(run.adapter_results or {})),
        "next_poll_at": next_due.isoformat() if next_due else None,
        "polled_adapters": polled_adapters,
    }


def _load_adapter_annotations(
    adapter_results: dict,
) -> dict[str, list[FrameAnnotation]]:
    """Deserialize JSONB adapter_results back to FrameAnnotation objects.

    Parameters
    ----------
    adapter_results:
        ``{vlm_name: {status, annotations: [...], cost, tokens, model_id}}``

    Returns
    -------
    dict[str, list[FrameAnnotation]]
        Only completed adapters are included.
    """
    per_vlm: dict[str, list[FrameAnnotation]] = {}

    for vlm_name, result in adapter_results.items():
        if result.get("status") != "completed":
            continue

        annotations_data = result.get("annotations", [])
        annotations = [
                FrameAnnotation(
                    frame_index=a["frame_index"],
                    action=a.get("action", "other"),
                    objects=a.get("objects", []),
                    description=a.get("description", ""),
                    arm_actions=a.get("arm_actions", {}),
                    arm_descriptions=a.get("arm_descriptions", {}),
                )
            for a in annotations_data
        ]

        if annotations:
            per_vlm[vlm_name] = annotations

    return per_vlm


_REQUIRED_SEGMENT_KEYS = {"start_frame", "end_frame", "label_text", "narration"}


def _validate_and_clean_segments(segments: list[dict]) -> list[dict]:
    """Validate and clean segment dicts before storing as JSONB.

    Ensures each segment has required keys with correct types.
    Drops malformed segments and logs warnings.
    """
    cleaned: list[dict] = []
    for i, seg in enumerate(segments):
        if not isinstance(seg, dict):
            logger.warning("Segment %d is not a dict, skipping: %s", i, type(seg))
            continue

        missing = _REQUIRED_SEGMENT_KEYS - seg.keys()
        if missing:
            logger.warning("Segment %d missing keys %s, skipping", i, missing)
            continue

        # Type coercion for critical fields
        try:
            seg["start_frame"] = int(seg["start_frame"])
            seg["end_frame"] = int(seg["end_frame"])
        except (TypeError, ValueError):
            logger.warning("Segment %d has non-integer frame indices, skipping", i)
            continue

        if seg["end_frame"] < seg["start_frame"]:
            logger.warning(
                "Segment %d has end_frame < start_frame (%d < %d), skipping",
                i, seg["end_frame"], seg["start_frame"],
            )
            continue

        # Ensure string fields
        if not isinstance(seg.get("narration"), str):
            seg["narration"] = str(seg.get("narration") or "")
        if not isinstance(seg.get("label_text"), str):
            seg["label_text"] = str(seg.get("label") or "other")
        if not isinstance(seg.get("label"), str):
            seg["label"] = str(seg.get("label_text") or "other")

        # Add segment ID if missing (needed by timeline editor)
        if "id" not in seg:
            import uuid as _uuid

            seg["id"] = str(_uuid.uuid4())

        cleaned.append(seg)

    if len(cleaned) < len(segments):
        logger.warning(
            "Dropped %d/%d malformed segments during validation",
            len(segments) - len(cleaned),
            len(segments),
        )

    return cleaned


def _format_segment_summary_lines(segments: list[dict]) -> list[str]:
    """Build concise per-segment summary lines for logs/debugging."""
    lines: list[str] = []
    if not segments:
        return ["segments: none"]

    lines.append(f"segments: {len(segments)}")
    for idx, seg in enumerate(segments, start=1):
        start_s = float(seg.get("start_seconds", 0.0) or 0.0)
        end_s = float(seg.get("end_seconds", 0.0) or 0.0)
        duration_s = max(0.0, end_s - start_s)
        start_f = int(seg.get("start_frame", 0) or 0)
        end_f = int(seg.get("end_frame", 0) or 0)
        label = str(seg.get("label_text", seg.get("label", "other")) or "other")
        narration = str(seg.get("narration", "") or "").strip()
        if len(narration) > 120:
            narration = f"{narration[:117]}..."

        arm_actions = seg.get("arm_actions") or {}
        if isinstance(arm_actions, dict) and arm_actions:
            arm_bits: list[str] = []
            for arm_name in sorted(arm_actions.keys()):
                arm_label = str(
                    (arm_actions.get(arm_name) or {}).get("label", "") or "other"
                )
                arm_bits.append(f"{arm_name}={arm_label}")
            arm_summary = ", ".join(arm_bits)
        else:
            arm_summary = "n/a"

        lines.append(
            f"segment {idx}: {start_s:.2f}s->{end_s:.2f}s (dur={duration_s:.2f}s, frames={start_f}-{end_f}) "
            f"label={label} arms=[{arm_summary}] narration=\"{narration}\""
        )

    return lines
