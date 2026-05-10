"""Standalone local-file orchestration for the ensemble annotation pipeline."""

from __future__ import annotations

import asyncio
import json
import logging
import statistics
import time
import uuid
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from annotator.adapters.registry import MIN_REQUIRED_ADAPTERS, get_enabled_adapters
from annotator.boundary import (
    detect_boundaries_per_arm_with_debug,
    merge_boundaries_across_arms,
)
from annotator.consensus import compute_consensus_scores
from annotator.dataset import EpisodeFiles
from annotator.factual_review import review_episode_facts
from annotator.frame_sampler import (
    build_description_grid,
    format_motion_summary,
    format_proprio_events,
)
from annotator.narration import narrate_segments
from annotator.prompt_builder import _is_third_person, resolve_wrist_cameras
from annotator.proprioception import extract_proprioception
from annotator.schemas import ArmConfig, FrameAnnotation, PipelineConfig

logger = logging.getLogger(__name__)

_REQUIRED_SEGMENT_KEYS = {"start_frame", "end_frame", "label_text", "narration"}


async def run_local_pipeline(
    *,
    episode: EpisodeFiles,
    task_context: dict[str, Any],
    output_dir: str | Path,
    config: PipelineConfig | None = None,
    adapter_allowlist: set[str] | None = None,
    min_required_adapters: int = MIN_REQUIRED_ADAPTERS,
) -> dict[str, Any]:
    """Run end-to-end local annotation using LeRobot parquet/videos."""
    config = config or PipelineConfig()
    out_dir = Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    started_at = datetime.now(timezone.utc)
    _write_json(
        out_dir / "00_context.json",
        {
            "started_at": started_at.isoformat(),
            "dataset_root": str(episode.dataset_root),
            "episode_index": episode.episode_index,
            "chunk_index": episode.chunk_index,
            "parquet_path": str(episode.parquet_path),
            "video_paths": episode.video_paths,
            "fps": episode.fps,
            "video_fps": episode.video_fps,
            "frame_count": episode.frame_count,
            "task_context": task_context,
            "config": config.model_dump(),
        },
    )
    generated_vocab = task_context.get("generated_vocabulary")
    if isinstance(generated_vocab, dict):
        _write_json(out_dir / "00a_generated_vocabulary.json", generated_vocab)

    proprio = extract_proprioception(str(episode.parquet_path), fps=episode.fps, config=config)
    arm_config = ArmConfig.from_proprioception(proprio)
    description_grid = build_description_grid(proprio, config)
    events_text = format_proprio_events(
        proprio.events,
        config=config,
        gripper_home_states=proprio.gripper_home_states,
    )
    summary_text = format_motion_summary(
        proprio.motion_phases,
        per_arm_phases=proprio.per_arm_motion_phases,
    )

    _write_json(out_dir / "01_proprioception.json", _summarize_proprio(proprio))
    _write_json(
        out_dir / "02_description_grid.json",
        {
            "count": len(description_grid),
            "frames": description_grid,
            "events_text": events_text,
            "motion_summary_text": summary_text,
        },
    )

    adapters = get_enabled_adapters()
    if adapter_allowlist:
        adapters = [a for a in adapters if a.name in adapter_allowlist]
    if len(adapters) < min_required_adapters:
        names = ", ".join(sorted(a.name for a in adapters)) or "(none)"
        raise RuntimeError(
            f"Need at least {min_required_adapters} enabled adapters, got {len(adapters)}: {names}"
        )

    async def _run_adapter(adapter) -> tuple[str, dict[str, Any]]:
        t0 = time.perf_counter()
        result = await adapter.annotate_with_retry(
            episode_video_paths=episode.video_paths,
            description_grid=description_grid,
            proprio_events_text=events_text,
            motion_summary_text=summary_text,
            task_context=task_context,
            episode_fps=episode.fps,
            config=config,
            arm_config=arm_config,
            video_fps_map=episode.video_fps or None,
        )
        elapsed = time.perf_counter() - t0
        payload = _serialize_adapter_result(result)
        payload["elapsed_seconds"] = round(elapsed, 3)
        return adapter.name, payload

    adapter_results: dict[str, dict[str, Any]] = {}
    adapter_runs = await asyncio.gather(
        *(_run_adapter(adapter) for adapter in adapters),
        return_exceptions=True,
    )
    for adapter, run_result in zip(adapters, adapter_runs):
        if isinstance(run_result, Exception):
            adapter_results[adapter.name] = {
                "status": "failed",
                "error": str(run_result),
            }
            logger.error("Adapter %s failed: %s", adapter.name, run_result)
        else:
            name, payload = run_result
            adapter_results[name] = payload

    _write_json(out_dir / "03_adapter_results.json", adapter_results)

    per_vlm_annotations = _load_adapter_annotations(adapter_results)
    episode_summaries = _load_episode_summaries(adapter_results)
    if len(per_vlm_annotations) < min_required_adapters:
        completed = sorted(per_vlm_annotations.keys())
        raise RuntimeError(
            "Not enough successful adapters to continue. "
            f"Need {min_required_adapters}, got {len(completed)} ({completed})."
        )

    vocabulary_labels = [
        str(x).strip()
        for x in (task_context.get("vocabulary_labels") or [])
        if str(x).strip()
    ]

    boundaries_by_arm, debug_by_arm = detect_boundaries_per_arm_with_debug(
        per_vlm_annotations,
        arm_config=arm_config,
        config=config,
        episode_fps=episode.fps,
        vocabulary_labels=vocabulary_labels,
    )
    merge_window_frames = _estimate_merge_window_frames(
        per_vlm_annotations,
        tight_alignment_window=max(1, int(config.tight_alignment_window)),
    )
    boundaries = merge_boundaries_across_arms(
        boundaries_by_arm,
        tight_window=merge_window_frames,
    )

    _write_json(
        out_dir / "04_boundaries.json",
        {
            "boundaries": boundaries,
            "boundaries_by_arm": boundaries_by_arm,
            "debug_by_arm": debug_by_arm,
            "merge_window_frames": merge_window_frames,
        },
    )

    agreement = compute_consensus_scores(per_vlm_annotations, config, episode_fps=episode.fps)
    _write_json(out_dir / "05_agreement.json", agreement)

    segments, narration_synthesis_report = await narrate_segments(
        boundaries,
        per_vlm_annotations,
        vocabulary_labels,
        episode.frame_count,
        episode.fps,
        arm_config=arm_config,
        config=config,
        task_context=task_context,
        return_report=True,
        proprio_events=proprio.events,
        per_arm_motion_phases=proprio.per_arm_motion_phases,
        episode_summaries=episode_summaries or None,
    )
    segments = _validate_and_clean_segments(segments)
    _write_json(out_dir / "06_segments_pre_review.json", segments)

    wrist_resolution = _resolve_wrist_camera_context(episode.video_paths, config)
    wrist_video_paths: dict[str, str] = {}
    if bool(wrist_resolution.get("usable", True)):
        wrist_video_paths = {
            side: episode.video_paths[camera_name]
            for side, camera_name in (
                ("left", wrist_resolution.get("left")),
                ("right", wrist_resolution.get("right")),
            )
            if isinstance(camera_name, str) and camera_name in episode.video_paths
        }
    primary_video_path: str | None = None
    for cam_name in sorted(episode.video_paths.keys()):
        if _is_third_person(cam_name):
            primary_video_path = episode.video_paths[cam_name]
            break

    factual_rollout = str(
        getattr(config, "narration_factual_review_rollout", "full") or "full"
    ).lower()
    if factual_rollout not in {"shadow", "soft", "full"}:
        factual_rollout = "full"

    factual_review_report: dict[str, Any] = {
        "version": 1,
        "enabled": bool(getattr(config, "narration_factual_review_enabled", True)),
        "rollout_mode": factual_rollout,
        "segment_count": len(segments),
        "selected_segment_ids": [],
        "reviewed_segment_ids": [],
        "decision_count": 0,
        "corrections_applied": 0,
        "corrected_segment_ids": [],
        "corrections": {
            "narration_applied": 0,
            "arm_labels_applied": 0,
            "manipulation_downgraded": 0,
        },
        "usage": {
            "model_id": None,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
        },
        "skipped_reason": "not_run",
    }
    if bool(getattr(config, "narration_factual_review_enabled", True)):
        try:
            # Build path→video_fps lookup for factual review frame extraction
            _path_to_vfps: dict[str, float] = {}
            if episode.video_fps:
                for cam_name, vfps in episode.video_fps.items():
                    vpath = episode.video_paths.get(cam_name)
                    if vpath:
                        _path_to_vfps[vpath] = vfps

            segments, factual_review_report = await review_episode_facts(
                segments,
                per_vlm_annotations=per_vlm_annotations,
                agreement_scores=agreement,
                vocabulary_labels=vocabulary_labels,
                task_context=task_context,
                arm_config=arm_config,
                config=config,
                proprio_events=proprio.events,
                wrist_video_paths=wrist_video_paths,
                primary_video_path=primary_video_path,
                episode_fps=episode.fps,
                wrist_resolution=wrist_resolution,
                gripper_home_states=proprio.gripper_home_states,
                per_arm_motion_phases=proprio.per_arm_motion_phases,
                video_path_to_fps=_path_to_vfps or None,
            )
            segments = _validate_and_clean_segments(segments)
        except Exception as exc:  # pragma: no cover
            factual_review_report = {
                "version": 1,
                "enabled": True,
                "rollout_mode": factual_rollout,
                "segment_count": len(segments),
                "selected_segment_ids": [],
                "reviewed_segment_ids": [],
                "decision_count": 0,
                "corrections_applied": 0,
                "corrected_segment_ids": [],
                "corrections": {
                    "narration_applied": 0,
                    "arm_labels_applied": 0,
                    "manipulation_downgraded": 0,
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

    _write_json(out_dir / "07_factual_review_report.json", factual_review_report)

    correction_enabled = bool(
        getattr(config, "narration_correction_synthesis_enabled", True)
    )
    correction_report: dict[str, Any] = {
        "version": 2,
        "enabled": correction_enabled and bool(factual_review_report.get("enabled", True)),
        "source": "factual_review",
        "corrections_applied": int(
            factual_review_report.get("corrections_applied", 0) or 0
        ),
        "corrected_segment_ids": list(
            factual_review_report.get("corrected_segment_ids") or []
        ),
        "cost_usd": 0.0,
        "skipped_reason": None if correction_enabled else "disabled",
    }

    segments = _apply_segment_confidence_scores(segments, agreement, config=config)
    _write_json(out_dir / "08_segments_final.json", segments)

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
    correction_cost = float(correction_report.get("cost_usd", 0.0) or 0.0)
    total_cost = round(adapter_cost + narration_cost + factual_cost + correction_cost, 6)

    summary = {
        "status": "completed",
        "started_at": started_at.isoformat(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "dataset_root": str(episode.dataset_root),
        "episode_index": episode.episode_index,
        "chunk_index": episode.chunk_index,
        "frame_count": episode.frame_count,
        "fps": episode.fps,
        "adapters": sorted(per_vlm_annotations.keys()),
        "boundaries": len(boundaries),
        "segments": len(segments),
        "overall_agreement": float(agreement.get("overall_agreement", 0.0) or 0.0),
        "total_cost_usd": total_cost,
        "output_dir": str(out_dir),
        "narration_synthesis": narration_synthesis_report,
        "narration_factual_review": factual_review_report,
        "narration_correction_synthesis": correction_report,
        "segment_summary": _format_segment_summary_lines(segments),
    }
    _write_json(out_dir / "09_summary.json", summary)

    return summary


def _json_default(obj: Any) -> Any:
    if is_dataclass(obj):
        return asdict(obj)
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, set):
        return sorted(obj)
    return str(obj)


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, default=_json_default)


def _serialize_adapter_result(result) -> dict[str, Any]:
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
        "episode_summary": result.episode_summary,
    }


def _load_adapter_annotations(
    adapter_results: dict,
) -> dict[str, list[FrameAnnotation]]:
    per_vlm: dict[str, list[FrameAnnotation]] = {}
    for vlm_name, result in adapter_results.items():
        if not isinstance(result, dict) or result.get("status") != "completed":
            continue
        annotations_data = result.get("annotations", [])
        annotations = [
            FrameAnnotation(
                frame_index=int(a["frame_index"]),
                action=str(a.get("action", "") or ""),
                objects=list(a.get("objects", []) or []),
                description=str(a.get("description", "") or ""),
                arm_actions=dict(a.get("arm_actions", {}) or {}),
                arm_descriptions=dict(a.get("arm_descriptions", {}) or {}),
            )
            for a in annotations_data
            if isinstance(a, dict) and "frame_index" in a
        ]
        if annotations:
            per_vlm[vlm_name] = annotations
    return per_vlm


def _load_episode_summaries(adapter_results: dict) -> dict[str, str]:
    """Extract episode summaries from completed adapter results."""
    summaries: dict[str, str] = {}
    for vlm_name, result in adapter_results.items():
        if not isinstance(result, dict) or result.get("status") != "completed":
            continue
        summary = str(result.get("episode_summary", "") or "").strip()
        if summary:
            summaries[vlm_name] = summary
    return summaries


def _summarize_proprio(proprio) -> dict[str, Any]:
    return {
        "frame_count": proprio.frame_count,
        "fps": proprio.fps,
        "is_bimanual": proprio.is_bimanual,
        "event_count": len(proprio.events),
        "events": [asdict(e) for e in proprio.events],
        "motion_phases": [asdict(p) for p in proprio.motion_phases],
        "per_arm_motion_phases": {
            arm: [asdict(p) for p in phases]
            for arm, phases in (proprio.per_arm_motion_phases or {}).items()
        },
        "changepoints": proprio.changepoints or [],
        "gripper_home_states": proprio.gripper_home_states or {},
    }


def _estimate_merge_window_frames(
    per_vlm_annotations: dict[str, list[FrameAnnotation]],
    tight_alignment_window: int,
) -> int:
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


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _safe_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _boundary_tier_penalty(segment: dict, config: PipelineConfig) -> float:
    penalty = 0.0
    penalties = config.segment_confidence_penalties
    for key in ("boundary_tier_start", "boundary_tier_end"):
        tier = str(segment.get(key, "") or "").strip().lower()
        if tier == "weak":
            penalty += penalties["weak_boundary_side"]
        elif tier == "candidate":
            penalty += penalties["candidate_boundary_side"]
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
    config: PipelineConfig | None = None,
) -> list[dict]:
    if config is None:
        config = PipelineConfig()

    weights = config.segment_confidence_weights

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
        stability_score = _clamp01(1.0 - (agreement_std / config.segment_stability_std_scale))

        penalty_tier = _boundary_tier_penalty(seg, config)
        score = _clamp01(
            (weights["boundary"] * boundary_score)
            + (weights["agreement"] * agreement_mean)
            + (weights["stability"] * stability_score)
            - penalty_tier
        )
        seg["confidence"] = round(score, 4)
        seg["confidence_breakdown"] = {
            "version": 1,
            "method": "boundary_agreement_stability_v2",
            "weights": dict(weights),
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


def _validate_and_clean_segments(segments: list[dict]) -> list[dict]:
    cleaned: list[dict] = []
    for i, seg in enumerate(segments):
        if not isinstance(seg, dict):
            logger.warning("Segment %d is not a dict, skipping: %s", i, type(seg))
            continue

        missing = _REQUIRED_SEGMENT_KEYS - seg.keys()
        if missing:
            logger.warning("Segment %d missing keys %s, skipping", i, missing)
            continue

        try:
            seg["start_frame"] = int(seg["start_frame"])
            seg["end_frame"] = int(seg["end_frame"])
        except (TypeError, ValueError):
            logger.warning("Segment %d has non-integer frame indices, skipping", i)
            continue

        if seg["end_frame"] < seg["start_frame"]:
            logger.warning(
                "Segment %d has end_frame < start_frame (%d < %d), skipping",
                i,
                seg["end_frame"],
                seg["start_frame"],
            )
            continue

        if not isinstance(seg.get("narration"), str):
            seg["narration"] = str(seg.get("narration") or "")
        if not isinstance(seg.get("label_text"), str):
            seg["label_text"] = str(seg.get("label") or "other")
        if not isinstance(seg.get("label"), str):
            seg["label"] = str(seg.get("label_text") or "other")

        if "id" not in seg:
            seg["id"] = str(uuid.uuid4())

        cleaned.append(seg)

    if len(cleaned) < len(segments):
        logger.warning(
            "Dropped %d/%d malformed segments during validation",
            len(segments) - len(cleaned),
            len(segments),
        )
    return cleaned


def _format_segment_summary_lines(segments: list[dict]) -> list[str]:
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
            f"segment {idx}: {start_s:.2f}s->{end_s:.2f}s "
            f"(dur={duration_s:.2f}s, frames={start_f}-{end_f}) "
            f"label={label} arms=[{arm_summary}] narration=\"{narration}\""
        )
    return lines
