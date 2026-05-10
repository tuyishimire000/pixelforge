"""Layer 3 factual reviewer for segment narration and per-arm labels.

Runs on top of narrated segments with evidence-aware correction constraints.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from io import BytesIO
from copy import deepcopy
from collections import deque
from dataclasses import asdict, is_dataclass
from typing import Any

from annotator.schemas import ArmConfig, FrameAnnotation, PipelineConfig

logger = logging.getLogger(__name__)

NON_MANIP_LABELS = ("return_home", "retract", "idle", "unknown")
_NON_MANIP_SET = set(NON_MANIP_LABELS)
_MANIPULATION_KEYWORDS = (
    "grasp",
    "grab",
    "hold",
    "pull",
    "push",
    "tear",
    "place",
    "transport",
    "move",
    "release",
    "insert",
    "contact",
)
_NON_MANIP_HINTS = (
    "retract",
    "return",
    "home",
    "idle",
    "rest",
    "no-op",
    "no op",
)
_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


async def review_episode_facts(
    segments: list[dict],
    *,
    per_vlm_annotations: dict[str, list[FrameAnnotation]],
    agreement_scores: dict | None,
    vocabulary_labels: list[str],
    task_context: dict | None,
    arm_config: ArmConfig | None,
    config: PipelineConfig | None,
    proprio_events: list[Any] | None = None,
    wrist_video_paths: dict[str, str] | None = None,
    primary_video_path: str | None = None,
    episode_fps: float | None = None,
    wrist_resolution: dict[str, Any] | None = None,
    gripper_home_states: dict[str, dict] | None = None,
    per_arm_motion_phases: dict[str, list] | None = None,
    max_retries: int = 3,
    video_path_to_fps: dict[str, float] | None = None,
) -> tuple[list[dict], dict[str, Any]]:
    """Review factual consistency and optionally apply corrections."""
    report: dict[str, Any] = {
        "version": 1,
        "enabled": True,
        "rollout_mode": _rollout_mode(config),
        "segment_count": len(segments),
        "selected_segment_ids": [],
        "selected_reasons": {},
        "terminal_segment_ids": [],
        "risky_segment_ids": [],
        "reviewed_segment_ids": [],
        "decision_count": 0,
        "decisions": [],
        "corrections_applied": 0,
        "corrected_segment_ids": [],
        "corrections": {
            "narration_applied": 0,
            "arm_labels_applied": 0,
            "manipulation_downgraded": 0,
        },
        "thresholds": {
            "narration_apply_min_confidence": _narration_apply_threshold(config),
            "arm_label_apply_min_confidence": _arm_label_apply_threshold(config),
            "manipulation_upgrade_min_confidence": _manip_upgrade_threshold(config),
        },
        "usage": {
            "model_id": _review_model(config),
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
        },
        "errors": [],
        "skipped_reason": None,
        "wrist": {
            "enabled": _use_wrist_cameras(config),
            "resolution": dict(wrist_resolution or {}),
            "paths": sorted((wrist_video_paths or {}).keys()),
            "frames_requested": 0,
            "segments_with_frames": [],
        },
        "wrist_probe": {
            "enabled": _use_wrist_cameras(config) and _wrist_between_fingers_probe_enabled(config),
            "frames_per_segment": _wrist_between_fingers_probe_frames_per_segment(config),
            "frame_size": _wrist_between_fingers_probe_frame_size(config),
            "frames_requested": 0,
            "segments_with_frames": [],
            "findings_count": 0,
            "usage": {
                "model_id": _review_model(config),
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
            },
            "skipped_reason": None,
        },
        "primary": {
            "enabled": primary_video_path is not None,
            "path": primary_video_path,
            "frames_requested": 0,
            "segments_with_frames": [],
        },
    }
    if report["wrist"]["enabled"] and not (wrist_video_paths or {}):
        report["wrist"]["skipped_reason"] = "no_resolved_wrist_paths"

    if not segments:
        report["skipped_reason"] = "no_segments"
        return segments, report

    if not _factual_review_enabled(config):
        report["enabled"] = False
        report["skipped_reason"] = "disabled"
        return segments, report

    working = deepcopy(segments)
    segment_meta = _index_segments_for_review(
        working,
        agreement_scores=agreement_scores or {},
        config=config,
    )
    # Simplified factual pass: review every segment in timeline order.
    selected_meta = [dict(row) for row in segment_meta]
    if not selected_meta:
        report["skipped_reason"] = "no_targets"
        return working, report

    report["selected_segment_ids"] = [m["segment_id"] for m in selected_meta]
    report["selected_reasons"] = {
        m["segment_id"]: sorted(m["reasons"])
        for m in selected_meta
    }
    report["terminal_segment_ids"] = sorted(
        [m["segment_id"] for m in selected_meta if "terminal_window" in m["reasons"]]
    )
    report["risky_segment_ids"] = sorted(
        [m["segment_id"] for m in selected_meta if "terminal_window" not in m["reasons"]]
    )

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        report["skipped_reason"] = "missing_anthropic_api_key"
        return working, report

    import anthropic

    model_id = _review_model(config)
    client = anthropic.AsyncAnthropic(api_key=api_key)
    wrist_enabled = _use_wrist_cameras(config)
    data_fps_val = float(episode_fps or 30.0)
    wrist_fps = data_fps_val
    wrist_max_frames = _wrist_frames_per_segment(config)
    wrist_event_window = _wrist_event_window_frames(config, data_fps_val)
    wrist_frame_size = _wrist_frame_size(config)
    wrist_probe_enabled = wrist_enabled and _wrist_between_fingers_probe_enabled(config)
    wrist_probe_frames_per_segment = _wrist_between_fingers_probe_frames_per_segment(config)
    wrist_probe_frame_size = _wrist_between_fingers_probe_frame_size(config)
    primary_max_frames = _primary_frames_per_segment(config)
    primary_frame_size = _primary_frame_size(config)
    if not wrist_probe_enabled:
        report["wrist_probe"]["skipped_reason"] = "disabled"
    elif not (wrist_video_paths or {}):
        report["wrist_probe"]["skipped_reason"] = "no_resolved_wrist_paths"
    episode_duration = max(
        (float(seg.get("end_seconds", 0.0) or 0.0) for seg in working),
        default=0.0,
    )
    arm_count = len(wrist_video_paths or {}) if wrist_enabled else 0
    image_chunk_size = _compute_chunk_size(
        arm_count=arm_count,
        wrist_frames_per_segment=wrist_max_frames,
        primary_frames_per_segment=primary_max_frames,
        wrist_enabled=wrist_enabled,
        primary_enabled=bool(primary_video_path),
    )
    chunk_size = min(_max_segments_per_request(config), image_chunk_size)
    pending_chunks = deque(
        _chunk_targets(selected_meta, chunk_size)
    )
    disable_afc = _factual_disable_afc(config)
    segment_by_id = {
        str(seg.get("id") or ""): seg
        for seg in working
        if str(seg.get("id") or "").strip()
    }

    decisions: list[dict[str, Any]] = []
    while pending_chunks:
        chunk = pending_chunks.popleft()
        try:
            payload = _build_chunk_payload(
                chunk,
                segments=working,
                per_vlm_annotations=per_vlm_annotations,
                arm_config=arm_config,
                task_context=task_context or {},
                vocabulary_labels=vocabulary_labels,
                proprio_events=proprio_events or [],
                config=config,
            )
            for target in payload.get("targets") or []:
                seg_id = str(target.get("segment_id") or "").strip()
                if not seg_id:
                    continue
            wrist_media: list[dict[str, Any]] = []
            wrist_probe_media: list[dict[str, Any]] = []
            if wrist_enabled:
                wrist_media = _build_wrist_media_for_chunk(
                    chunk_payload=payload,
                    segment_by_id=segment_by_id,
                    wrist_video_paths=wrist_video_paths or {},
                    fps=wrist_fps,
                    max_frames_per_segment=wrist_max_frames,
                    event_window_frames=wrist_event_window,
                    max_size=wrist_frame_size,
                    path_to_video_fps=video_path_to_fps,
                )
                if wrist_media:
                    report["wrist"]["frames_requested"] = int(
                        report["wrist"].get("frames_requested", 0)
                    ) + len(wrist_media)
                    touched_ids = {
                        str(row.get("segment_id") or "")
                        for row in wrist_media
                        if str(row.get("segment_id") or "").strip()
                    }
                    existing = set(report["wrist"].get("segments_with_frames") or [])
                    report["wrist"]["segments_with_frames"] = sorted(existing | touched_ids)
            if wrist_probe_enabled and wrist_probe_frames_per_segment > 0:
                wrist_probe_media = _build_wrist_probe_media_for_chunk(
                    chunk_payload=payload,
                    segment_by_id=segment_by_id,
                    wrist_video_paths=wrist_video_paths or {},
                    fps=wrist_fps,
                    max_frames_per_segment=wrist_probe_frames_per_segment,
                    event_window_frames=wrist_event_window,
                    max_size=wrist_probe_frame_size,
                    path_to_video_fps=video_path_to_fps,
                )
                if wrist_probe_media:
                    report["wrist_probe"]["frames_requested"] = int(
                        report["wrist_probe"].get("frames_requested", 0)
                    ) + len(wrist_probe_media)
                    touched_ids = {
                        str(row.get("segment_id") or "")
                        for row in wrist_probe_media
                        if str(row.get("segment_id") or "").strip()
                    }
                    existing = set(report["wrist_probe"].get("segments_with_frames") or [])
                    report["wrist_probe"]["segments_with_frames"] = sorted(existing | touched_ids)
            primary_media: list[dict[str, Any]] = []
            if primary_video_path:
                primary_media = _build_primary_media_for_chunk(
                    chunk_payload=payload,
                    segment_by_id=segment_by_id,
                    primary_video_path=primary_video_path,
                    fps=wrist_fps,
                    max_frames_per_segment=primary_max_frames,
                    event_window_frames=wrist_event_window,
                    max_size=primary_frame_size,
                    path_to_video_fps=video_path_to_fps,
                )
                if primary_media:
                    report["primary"]["frames_requested"] = int(
                        report["primary"].get("frames_requested", 0)
                    ) + len(primary_media)
                    touched_ids = {
                        str(row.get("segment_id") or "")
                        for row in primary_media
                        if str(row.get("segment_id") or "").strip()
                    }
                    existing = set(report["primary"].get("segments_with_frames") or [])
                    report["primary"]["segments_with_frames"] = sorted(existing | touched_ids)
            chunk_decisions, chunk_usage = await _review_chunk_with_retry(
                client=client,
                model_id=model_id,
                payload=payload,
                vocabulary_labels=vocabulary_labels,
                arm_names=_arm_names(arm_config),
                disable_afc=disable_afc,
                wrist_media=wrist_media,
                wrist_probe_media=wrist_probe_media,
                primary_media=primary_media,
                episode_duration=episode_duration,
                gripper_home_states=gripper_home_states,
                per_arm_motion_phases=per_arm_motion_phases,
                event_window_frames=wrist_event_window,
                max_retries=max_retries,
            )
            decisions.extend(chunk_decisions)
            report["usage"]["input_tokens"] += int(chunk_usage.get("input_tokens", 0) or 0)
            report["usage"]["output_tokens"] += int(chunk_usage.get("output_tokens", 0) or 0)
            report["usage"]["cost_usd"] += float(chunk_usage.get("cost_usd", 0.0) or 0.0)
            probe_usage = chunk_usage.get("wrist_probe_usage") or {}
            probe_report_usage = report["wrist_probe"]["usage"]
            probe_report_usage["input_tokens"] = int(
                probe_report_usage.get("input_tokens", 0) or 0
            ) + int(probe_usage.get("input_tokens", 0) or 0)
            probe_report_usage["output_tokens"] = int(
                probe_report_usage.get("output_tokens", 0) or 0
            ) + int(probe_usage.get("output_tokens", 0) or 0)
            probe_report_usage["cost_usd"] = float(
                probe_report_usage.get("cost_usd", 0.0) or 0.0
            ) + float(probe_usage.get("cost_usd", 0.0) or 0.0)
            report["wrist_probe"]["findings_count"] = int(
                report["wrist_probe"].get("findings_count", 0) or 0
            ) + int(chunk_usage.get("wrist_probe_findings_count", 0) or 0)
        except Exception as exc:  # pragma: no cover - runtime fallback
            msg = str(exc)
            # Fallback for oversized outputs: split chunk and retry recursively.
            if ("MAX_TOKENS" in msg or "too many images" in msg) and len(chunk) > 1:
                mid = max(1, len(chunk) // 2)
                left = chunk[:mid]
                right = chunk[mid:]
                if right:
                    pending_chunks.appendleft(right)
                if left:
                    pending_chunks.appendleft(left)
                logger.warning(
                    "Factual review chunk too large (size=%d), splitting into %d + %d",
                    len(chunk),
                    len(left),
                    len(right),
                )
                report["errors"].append(
                    f"chunk_split_due_to_max_tokens:size={len(chunk)}->({len(left)}+{len(right)})"
                )
                continue
            logger.warning("Factual review chunk failed: %s", exc)
            report["errors"].append(msg)

    report["usage"]["cost_usd"] = round(float(report["usage"]["cost_usd"]), 6)
    report["wrist_probe"]["usage"]["cost_usd"] = round(
        float(report["wrist_probe"]["usage"]["cost_usd"]),
        6,
    )
    if not decisions:
        report["skipped_reason"] = "no_decisions"
        return working, report

    report["reviewed_segment_ids"] = sorted(
        {str(d.get("segment_id") or "") for d in decisions if str(d.get("segment_id") or "").strip()}
    )
    report["decision_count"] = len(decisions)

    by_id: dict[str, dict] = {
        str(seg.get("id") or ""): seg
        for seg in working
        if str(seg.get("id") or "").strip()
    }

    decision_log: list[dict[str, Any]] = []
    flagged_ids: set[str] = set()
    corrected_ids: list[str] = []
    arm_names = _arm_names(arm_config)
    rollout_mode = str(report.get("rollout_mode") or "full").lower()
    apply_corrections = rollout_mode == "full" and _correction_apply_enabled(config)
    vocab_lookup = {
        str(v).strip().lower(): str(v).strip()
        for v in vocabulary_labels
        if str(v).strip()
    }

    for decision in decisions:
        segment_id = str(decision.get("segment_id") or "").strip()
        if not segment_id or segment_id not in by_id:
            continue
        seg = by_id[segment_id]

        # Derive inconsistency and correction payload.
        error_signals = decision.get("error_signals") or []
        mistake_type = _normalize_mistake_type(
            decision.get("mistake_type"),
            error_signals=error_signals,
        )
        mistake_reason = _normalize_mistake_reason(
            decision.get("mistake_reason"),
            error_signals=error_signals,
        )
        corrected_narration = str(decision.get("corrected_narration") or "").strip()
        corrected_labels = _extract_corrected_labels(
            decision=decision,
            segment=seg,
            arm_names=arm_names,
        )

        is_inconsistent = mistake_type != "none"
        narr_align = (
            str(decision.get("narration_alignment") or "supported").strip()
            if not is_inconsistent
            else "unsupported"
        )
        arm_align = decision.get("arm_label_alignment") or {}
        if not arm_align and arm_names:
            default_align = "unsupported" if is_inconsistent else "supported"
            arm_align = {
                arm: default_align
                for arm in arm_names
            }

        issues = [mistake_type] if is_inconsistent else []
        review_note = _format_review_note(
            {
                **decision,
                "mistake_type": mistake_type,
                "mistake_reason": mistake_reason,
                "corrected_narration": corrected_narration,
                "corrected_arm_labels": corrected_labels,
            }
        )

        narration_changed = False
        labels_changed = False

        seg_log: dict[str, Any] = {
            "segment_id": segment_id,
            "mistake_type": mistake_type,
            "mistake_reason": mistake_reason,
            "corrected_narration": corrected_narration,
            "corrected_arm_labels": corrected_labels,
            "confidence": _safe_confidence(decision.get("confidence"), default=0.0),
            "narration_applied": False,
            "arm_updates": [],
            "issues": issues,
            "review_note": review_note,
            "inconsistent": bool(is_inconsistent),
            "narration_alignment": narr_align,
            "arm_label_alignment": arm_align,
            "frame_observations": decision.get("frame_observations") or [],
            "error_signals": error_signals,
        }

        if is_inconsistent:
            flagged_ids.add(segment_id)
            seg["needs_review"] = True

        if apply_corrections and is_inconsistent:
            if corrected_narration:
                prev_narration = str(seg.get("narration") or "").strip()
                if corrected_narration != prev_narration:
                    if "original_narration" not in seg:
                        seg["original_narration"] = seg.get("narration", "")
                    seg["narration"] = corrected_narration
                    seg["narrator_vlm"] = "claude-factual-review"
                    narration_changed = True

            new_arm_actions = _build_arm_actions_from_corrected_labels(
                corrected_labels=corrected_labels,
                existing_arm_actions=seg.get("arm_actions") or {},
                arm_names=arm_names,
                vocab_lookup=vocab_lookup,
            )
            if new_arm_actions != (seg.get("arm_actions") or {}):
                if "original_arm_actions" not in seg:
                    seg["original_arm_actions"] = deepcopy(seg.get("arm_actions") or {})
                seg["arm_actions"] = new_arm_actions
                seg["label"] = _segment_label_from_arm_actions(seg.get("arm_actions") or {}, arm_names)
                seg["label_text"] = seg["label"]
                labels_changed = True

            if narration_changed:
                report["corrections"]["narration_applied"] = int(
                    report["corrections"].get("narration_applied", 0)
                ) + 1
            if labels_changed:
                report["corrections"]["arm_labels_applied"] = int(
                    report["corrections"].get("arm_labels_applied", 0)
                ) + 1
            if narration_changed or labels_changed:
                corrected_ids.append(segment_id)

        seg_log["narration_applied"] = bool(narration_changed)
        if labels_changed:
            seg_log["arm_updates"] = [
                {"arm": arm, "label": data.get("label")}
                for arm, data in (seg.get("arm_actions") or {}).items()
                if isinstance(data, dict)
            ]

        decision_log.append(seg_log)

    report["decisions"] = decision_log
    report["flagged_segment_ids"] = sorted(flagged_ids)
    report["corrections_applied"] = len(corrected_ids)
    report["corrected_segment_ids"] = sorted(set(corrected_ids))
    return working, report



def _format_review_note(decision: dict[str, Any]) -> str:
    """Render structured frame observations + error signals into a readable string."""
    lines: list[str] = []
    mistake_type = str(decision.get("mistake_type") or "").strip()
    mistake_reason = str(decision.get("mistake_reason") or "").strip()
    corrected_narration = str(decision.get("corrected_narration") or "").strip()
    corrected_labels = decision.get("corrected_arm_labels") or {}

    if mistake_type:
        if mistake_reason:
            lines.append(f"  mistake={mistake_type}: {mistake_reason}")
        else:
            lines.append(f"  mistake={mistake_type}")
    if corrected_narration:
        lines.append(f'  corrected_narration="{corrected_narration}"')
    if isinstance(corrected_labels, dict) and corrected_labels:
        parts = ", ".join(f"{k}={v}" for k, v in sorted(corrected_labels.items()))
        lines.append(f"  corrected_arm_labels={{{parts}}}")

    for fo in decision.get("frame_observations") or []:
        cam = fo.get("camera", "?")
        secs = fo.get("seconds", 0.0)
        gripper = fo.get("gripper_state", "?")
        obj = fo.get("object_visible", "?")
        contact = "contact" if fo.get("contact") else "no contact"
        desc = fo.get("description", "")
        lines.append(f"  {cam} t={secs:.1f}s: gripper={gripper}, object={obj}, {contact}. {desc}")

    for es in decision.get("error_signals") or []:
        sig_type = es.get("type", "?")
        arm = es.get("affected_arm", "?")
        evidence = es.get("evidence", "")
        lines.append(f"  ERROR {sig_type} ({arm}): {evidence}")

    narr = decision.get("narration_alignment", "?")
    arm_align = decision.get("arm_label_alignment") or {}
    arm_parts = ", ".join(f"{k}={v}" for k, v in sorted(arm_align.items()))
    lines.append(f"  narration_alignment={narr} arm_label_alignment={{{arm_parts}}}")

    return "\n".join(lines)


def _normalize_mistake_type(
    raw_type: Any,
    *,
    error_signals: list[dict[str, Any]] | None = None,
) -> str:
    value = str(raw_type or "").strip().lower()
    valid = {
        "none",
        "phantom_grasp",
        "arm_confusion",
        "stale_label",
        "wrong_object",
        "hallucinated_contact",
        "temporal_conflict",
        "spatial_mismatch",
        "other",
    }
    if value in valid:
        return value
    for sig in error_signals or []:
        sig_type = str(sig.get("type") or "").strip().lower()
        if sig_type in valid and sig_type != "none":
            return sig_type
    return "none"


def _normalize_mistake_reason(
    raw_reason: Any,
    *,
    error_signals: list[dict[str, Any]] | None = None,
) -> str:
    reason = str(raw_reason or "").strip()
    if reason:
        return reason
    for sig in error_signals or []:
        evidence = str(sig.get("evidence") or "").strip()
        if evidence:
            return evidence
    return ""


def _extract_corrected_labels(
    *,
    decision: dict[str, Any],
    segment: dict[str, Any],
    arm_names: list[str],
) -> dict[str, str]:
    labels: dict[str, str] = {}
    raw_labels = decision.get("corrected_arm_labels") or {}
    if isinstance(raw_labels, dict):
        for arm in ("left", "right", "single"):
            value = str(raw_labels.get(arm) or "").strip()
            if value:
                labels[arm] = value

    for src_key, dst_key in (
        ("corrected_left_label", "left"),
        ("corrected_right_label", "right"),
        ("corrected_single_label", "single"),
    ):
        value = str(decision.get(src_key) or "").strip()
        if value and dst_key not in labels:
            labels[dst_key] = value

    if not labels:
        arm_actions = segment.get("arm_actions") or {}
        if isinstance(arm_actions, dict):
            for arm in arm_names:
                value = arm_actions.get(arm)
                if isinstance(value, dict):
                    label = str(value.get("label") or "").strip()
                else:
                    label = str(value or "").strip()
                if label:
                    labels[arm] = label

    return labels


def _build_arm_actions_from_corrected_labels(
    *,
    corrected_labels: dict[str, str],
    existing_arm_actions: dict[str, Any],
    arm_names: list[str],
    vocab_lookup: dict[str, str],
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    existing = existing_arm_actions if isinstance(existing_arm_actions, dict) else {}
    for arm in arm_names:
        existing_data = existing.get(arm) if isinstance(existing.get(arm), dict) else {}
        raw_label = str(corrected_labels.get(arm) or "").strip()
        if not raw_label:
            raw_label = str(existing_data.get("label") or "other").strip()
        canonical = _canonical_label(raw_label) or "other"
        mapped = vocab_lookup.get(canonical.lower(), canonical)
        row: dict[str, Any] = {"label": mapped}
        if "confidence" in existing_data:
            row["confidence"] = _safe_confidence(existing_data.get("confidence"), default=0.0)
        out[arm] = row
    return out


def _segment_label_from_arm_actions(
    arm_actions: dict[str, dict[str, Any]],
    arm_names: list[str],
) -> str:
    if "left" in arm_names and "right" in arm_names:
        left = str(((arm_actions.get("left") or {}).get("label")) or "other").strip()
        right = str(((arm_actions.get("right") or {}).get("label")) or "other").strip()
        if left not in {"", "other"} and right not in {"", "other"} and left != right:
            return f"{left} + {right}"
        if left not in {"", "other"}:
            return left
        if right not in {"", "other"}:
            return right
        return "other"

    single_label = str(((arm_actions.get("single") or {}).get("label")) or "").strip()
    if single_label:
        return single_label
    for data in arm_actions.values():
        if isinstance(data, dict):
            label = str(data.get("label") or "").strip()
            if label:
                return label
    return "other"


def _index_segments_for_review(
    segments: list[dict],
    *,
    agreement_scores: dict,
    config: PipelineConfig | None,
) -> list[dict[str, Any]]:
    regions = agreement_scores.get("disagreement_regions") if isinstance(agreement_scores, dict) else []
    if not isinstance(regions, list):
        regions = []
    total_end = max(float(seg.get("end_seconds", 0.0) or 0.0) for seg in segments)
    terminal_start = max(0.0, total_end - _forced_terminal_seconds(config))
    boundary_min = _boundary_risk_threshold(config)

    rows: list[dict[str, Any]] = []
    for idx, seg in enumerate(segments):
        seg_id = str(seg.get("id") or f"segment-{idx + 1}")
        start_f = int(seg.get("start_frame", 0) or 0)
        end_f = int(seg.get("end_frame", 0) or 0)
        start_s = float(seg.get("start_seconds", 0.0) or 0.0)
        end_s = float(seg.get("end_seconds", 0.0) or 0.0)
        reasons: set[str] = set()
        risk_score = 0

        if end_s >= terminal_start:
            reasons.add("terminal_window")
            risk_score += 100
        if _overlaps_disagreement(start_f, end_f, regions):
            reasons.add("disagreement_overlap")
            risk_score += 10
        boundary_conf = _safe_confidence(seg.get("boundary_confidence"), default=1.0)
        if boundary_conf < boundary_min:
            reasons.add("low_boundary_confidence")
            risk_score += 8
        if str(seg.get("boundary_tier_start") or "").lower() in {"candidate", "weak"}:
            reasons.add("weak_start_tier")
            risk_score += 6
        if str(seg.get("boundary_tier_end") or "").lower() in {"candidate", "weak"}:
            reasons.add("weak_end_tier")
            risk_score += 6
        if _has_label_narration_tension(seg):
            reasons.add("label_narration_tension")
            risk_score += 5

        rows.append({
            "segment_id": seg_id,
            "index": idx,
            "start_frame": start_f,
            "end_frame": end_f,
            "start_seconds": start_s,
            "end_seconds": end_s,
            "confidence": _safe_confidence(seg.get("confidence"), default=0.0),
            "reasons": reasons,
            "risk_score": risk_score,
        })
    return rows


def _select_review_targets(
    segment_meta: list[dict[str, Any]],
    *,
    config: PipelineConfig | None,
) -> list[dict[str, Any]]:
    if not segment_meta:
        return []
    by_index = {row["index"]: row for row in segment_meta}
    selected_indices: set[int] = set()
    for row in segment_meta:
        if row["reasons"]:
            selected_indices.add(row["index"])

    # Include neighbors for temporal context.
    neighbor_span = _neighbor_segments(config)
    expanded_indices: set[int] = set(selected_indices)
    for idx in list(selected_indices):
        for offset in range(-neighbor_span, neighbor_span + 1):
            j = idx + offset
            if j in by_index:
                expanded_indices.add(j)

    selected_rows = [by_index[i] for i in sorted(expanded_indices)]
    max_segments = _max_segments_per_request(config)
    if len(selected_rows) <= max_segments:
        return selected_rows

    # Always keep terminal-window rows first.
    terminal_rows = [r for r in selected_rows if "terminal_window" in r["reasons"]]
    non_terminal = [r for r in selected_rows if "terminal_window" not in r["reasons"]]
    non_terminal.sort(key=lambda r: (-int(r.get("risk_score", 0)), int(r["index"])))

    kept: list[dict[str, Any]] = terminal_rows[:]
    seen = {r["index"] for r in kept}
    target_limit = max(max_segments, len(terminal_rows))
    for row in non_terminal:
        if len(kept) >= target_limit:
            break
        if row["index"] in seen:
            continue
        kept.append(row)
        seen.add(row["index"])

    kept.sort(key=lambda r: int(r["index"]))
    return kept[:target_limit]


def _build_chunk_payload(
    selected_meta: list[dict[str, Any]],
    *,
    segments: list[dict],
    per_vlm_annotations: dict[str, list[FrameAnnotation]],
    arm_config: ArmConfig | None,
    task_context: dict[str, Any],
    vocabulary_labels: list[str],
    proprio_events: list[Any],
    config: PipelineConfig | None,
) -> dict[str, Any]:
    segment_by_id = {
        str(seg.get("id") or f"segment-{idx + 1}"): seg
        for idx, seg in enumerate(segments)
    }
    anchors = _build_anchor_lookup(segments, min_confidence=_anchor_confidence(config))
    targets: list[dict[str, Any]] = []

    for row in selected_meta:
        seg_id = row["segment_id"]
        seg = segment_by_id.get(seg_id)
        if seg is None:
            continue
        idx = int(row["index"])
        prev_seg = segments[idx - 1] if idx > 0 else None
        next_seg = segments[idx + 1] if idx + 1 < len(segments) else None
        evidence = _collect_segment_evidence(
            seg,
            per_vlm_annotations=per_vlm_annotations,
            arm_config=arm_config,
            proprio_events=proprio_events,
            max_frames=_max_evidence_frames(config),
        )

        targets.append({
            "segment_id": seg_id,
            "timeline_index": idx + 1,
            "time_range_seconds": [
                float(seg.get("start_seconds", 0.0) or 0.0),
                float(seg.get("end_seconds", 0.0) or 0.0),
            ],
            "reasons": sorted(row.get("reasons") or []),
            "current": _segment_brief(seg),
            "prev_segment": _segment_brief(prev_seg) if prev_seg else None,
            "next_segment": _segment_brief(next_seg) if next_seg else None,
            "prev_anchor": _segment_brief(anchors.get(idx, {}).get("prev")),
            "next_anchor": _segment_brief(anchors.get(idx, {}).get("next")),
            "evidence": evidence,
        })

    return {
        "task_context": {
            "description": str(task_context.get("description") or ""),
            "objects": list(task_context.get("objects") or []),
        },
        "arm_names": _arm_names(arm_config),
        "vocabulary_labels": list(vocabulary_labels),
        "allowed_non_manipulation_labels": list(NON_MANIP_LABELS),
        "targets": targets,
    }


def _build_wrist_media_for_chunk(
    *,
    chunk_payload: dict[str, Any],
    segment_by_id: dict[str, dict],
    wrist_video_paths: dict[str, str],
    fps: float,
    max_frames_per_segment: int,
    event_window_frames: int,
    max_size: int,
    path_to_video_fps: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    if not wrist_video_paths:
        return []

    plans: list[dict[str, Any]] = []
    requested_by_arm: dict[str, set[int]] = {}

    for target in chunk_payload.get("targets") or []:
        seg_id = str(target.get("segment_id") or "").strip()
        if not seg_id:
            continue
        seg = segment_by_id.get(seg_id)
        if not seg:
            continue

        evidence = target.get("evidence") or {}
        proprio_events = evidence.get("proprio_events") or []
        event_frames = [
            int(row.get("frame_index", -1) or -1)
            for row in proprio_events
            if int(row.get("frame_index", -1) or -1) >= 0
        ]
        frame_indices = _pick_wrist_frame_indices(
            start_frame=int(seg.get("start_frame", 0) or 0),
            end_frame=int(seg.get("end_frame", 0) or 0),
            event_frames=event_frames,
            max_frames=max_frames_per_segment,
            event_window_frames=event_window_frames,
        )
        if not frame_indices:
            continue

        for arm, video_path in wrist_video_paths.items():
            if not video_path:
                continue
            requested_by_arm.setdefault(arm, set()).update(frame_indices)
            plans.append(
                {
                    "segment_id": seg_id,
                    "arm": arm,
                    "frame_indices": frame_indices,
                }
            )

    if not plans:
        return []

    extracted_by_arm: dict[str, dict[int, bytes]] = {}
    for arm, indices in requested_by_arm.items():
        video_path = wrist_video_paths.get(arm)
        if not video_path:
            continue
        vfps = (path_to_video_fps or {}).get(video_path)
        extracted_by_arm[arm] = _extract_video_frames_as_jpeg(
            video_path=video_path,
            frame_indices=sorted(indices),
            max_size=max_size,
            data_fps=fps if vfps else None,
            video_fps=vfps,
        )

    media: list[dict[str, Any]] = []
    for plan in plans:
        seg_id = plan["segment_id"]
        arm = plan["arm"]
        frame_map = extracted_by_arm.get(arm) or {}
        for frame_index in plan["frame_indices"]:
            jpeg_bytes = frame_map.get(int(frame_index))
            if jpeg_bytes is None:
                continue
            media.append(
                {
                    "segment_id": seg_id,
                    "arm": arm,
                    "frame_index": int(frame_index),
                    "seconds": round(float(frame_index) / max(1e-6, float(fps)), 3),
                    "jpeg_bytes": jpeg_bytes,
                }
            )
    return media


def _build_wrist_probe_media_for_chunk(
    *,
    chunk_payload: dict[str, Any],
    segment_by_id: dict[str, dict],
    wrist_video_paths: dict[str, str],
    fps: float,
    max_frames_per_segment: int,
    event_window_frames: int,
    max_size: int,
    path_to_video_fps: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Build wrist-only probe media using the standard wrist frame grid.

    Probe mode intentionally keeps the same event-aware frame picker as the
    main factual review path, but with a smaller frame budget.
    """
    if not wrist_video_paths or max_frames_per_segment <= 0:
        return []

    plans: list[dict[str, Any]] = []
    requested_by_arm: dict[str, set[int]] = {}

    for target in chunk_payload.get("targets") or []:
        seg_id = str(target.get("segment_id") or "").strip()
        if not seg_id:
            continue
        seg = segment_by_id.get(seg_id)
        if not seg:
            continue

        evidence = target.get("evidence") or {}
        proprio_events = evidence.get("proprio_events") or []
        event_frames = [
            int(row.get("frame_index", -1) or -1)
            for row in proprio_events
            if int(row.get("frame_index", -1) or -1) >= 0
        ]
        frame_indices = _pick_wrist_frame_indices(
            start_frame=int(seg.get("start_frame", 0) or 0),
            end_frame=int(seg.get("end_frame", 0) or 0),
            event_frames=event_frames,
            max_frames=max_frames_per_segment,
            event_window_frames=event_window_frames,
        )
        if not frame_indices:
            continue

        for arm, video_path in wrist_video_paths.items():
            if not video_path:
                continue
            requested_by_arm.setdefault(arm, set()).update(frame_indices)
            plans.append(
                {
                    "segment_id": seg_id,
                    "arm": arm,
                    "frame_indices": frame_indices,
                }
            )

    if not plans:
        return []

    extracted_by_arm: dict[str, dict[int, bytes]] = {}
    for arm, indices in requested_by_arm.items():
        video_path = wrist_video_paths.get(arm)
        if not video_path:
            continue
        vfps = (path_to_video_fps or {}).get(video_path)
        extracted_by_arm[arm] = _extract_video_frames_as_jpeg(
            video_path=video_path,
            frame_indices=sorted(indices),
            max_size=max_size,
            data_fps=fps if vfps else None,
            video_fps=vfps,
        )

    media: list[dict[str, Any]] = []
    for plan in plans:
        seg_id = plan["segment_id"]
        arm = plan["arm"]
        frame_map = extracted_by_arm.get(arm) or {}
        for frame_index in plan["frame_indices"]:
            jpeg_bytes = frame_map.get(int(frame_index))
            if jpeg_bytes is None:
                continue
            media.append(
                {
                    "segment_id": seg_id,
                    "arm": arm,
                    "frame_index": int(frame_index),
                    "seconds": round(float(frame_index) / max(1e-6, float(fps)), 3),
                    "jpeg_bytes": jpeg_bytes,
                }
            )
    return media


def _pick_wrist_frame_indices(
    *,
    start_frame: int,
    end_frame: int,
    event_frames: list[int],
    max_frames: int,
    event_window_frames: int,
) -> list[int]:
    if end_frame < start_frame:
        return []
    if max_frames <= 0:
        return []
    mid = start_frame + max(0, (end_frame - start_frame) // 2)
    candidates: list[int] = []

    for frame in sorted(event_frames):
        if frame < start_frame or frame > end_frame:
            continue
        candidates.append(frame)
        after = min(end_frame, frame + max(1, event_window_frames // 2))
        if after != frame:
            candidates.append(after)

    candidates.extend([start_frame, mid, end_frame])

    picked: list[int] = []
    seen: set[int] = set()
    for frame in candidates:
        if frame < start_frame or frame > end_frame:
            continue
        if frame in seen:
            continue
        seen.add(frame)
        picked.append(frame)
        if len(picked) >= max_frames:
            break
    return sorted(picked)


def _extract_video_frames_as_jpeg(
    *,
    video_path: str,
    frame_indices: list[int],
    max_size: int,
    data_fps: float | None = None,
    video_fps: float | None = None,
) -> dict[int, bytes]:
    if not frame_indices:
        return {}
    try:
        import av
        from PIL import Image
    except Exception:  # pragma: no cover - dependency fallback
        return {}

    from annotator.dataset import remap_data_to_video_frames

    targets = sorted({int(i) for i in frame_indices if int(i) >= 0})
    if not targets:
        return {}

    need_remap = (
        data_fps is not None
        and video_fps is not None
        and data_fps > 0
        and video_fps > 0
        and data_fps != video_fps
    )

    try:
        with av.open(video_path) as container:
            stream = container.streams.video[0]

            if need_remap:
                video_frame_count = stream.frames if stream.frames and stream.frames > 0 else None
                remapped = remap_data_to_video_frames(
                    targets, data_fps, video_fps, video_frame_count,
                )
                # Multiple data frames can map to the same video frame
                video_to_data: dict[int, list[int]] = {}
                for data_idx, vid_idx in zip(targets, remapped):
                    video_to_data.setdefault(vid_idx, []).append(data_idx)
                decode_targets = sorted(video_to_data.keys())
            else:
                video_to_data = None
                decode_targets = targets

            target_set = set(decode_targets)
            out: dict[int, bytes] = {}
            frame_counter = 0
            for frame in container.decode(stream):
                if frame_counter in target_set:
                    img = frame.to_image()
                    w, h = img.size
                    longest = max(w, h)
                    if max_size > 0 and longest > max_size:
                        scale = max_size / float(longest)
                        resampling = getattr(Image, "Resampling", Image)
                        img = img.resize(
                            (max(1, int(w * scale)), max(1, int(h * scale))),
                            resampling.LANCZOS,
                        )
                    with BytesIO() as buf:
                        img.save(buf, format="JPEG", quality=85)
                        jpeg = buf.getvalue()
                        if video_to_data is not None:
                            for di in video_to_data[frame_counter]:
                                out[di] = jpeg
                        else:
                            out[frame_counter] = jpeg
                    if len(out) >= len(targets):
                        break
                frame_counter += 1
    except Exception:  # pragma: no cover - runtime decode fallback
        return {}
    return out


def _log_factual_review_prompt(
    system_prompt: str,
    user_content: list[dict[str, Any]],
    payload: dict[str, Any],
) -> None:
    """Emit a human-readable debug log of the factual review prompt.

    Images are replaced with placeholders, and the heavy per-observation
    evidence in the payload is summarized rather than dumped verbatim.
    """
    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("FACTUAL REVIEW PROMPT")
    lines.append("=" * 72)

    # System prompt.
    lines.append("")
    lines.append("--- SYSTEM PROMPT ---")
    lines.append(system_prompt)

    # User content — show text blocks verbatim, summarize images.
    lines.append("")
    lines.append("--- USER CONTENT ---")
    image_count = 0
    for block in user_content:
        if block.get("type") == "image":
            image_count += 1
            lines.append(f"  [image #{image_count}]")
        elif block.get("type") == "text":
            text = block.get("text", "")
            # The payload JSON block is the massive one — summarize it.
            if text.startswith("Review payload JSON:"):
                lines.append("")
                lines.append("--- PAYLOAD SUMMARY ---")
                _append_payload_summary(lines, payload)
                lines.append("--- END PAYLOAD ---")
            else:
                lines.append(text)

    lines.append("")
    lines.append(f"Total: {len(user_content)} content blocks, {image_count} images")
    lines.append("=" * 72)

    logger.debug("\n".join(lines))


def _append_payload_summary(lines: list[str], payload: dict[str, Any]) -> None:
    """Append a concise summary of the factual review payload."""
    ctx = payload.get("task_context") or {}
    lines.append(f"  task: {ctx.get('description', '')[:120]}")
    lines.append(f"  objects: {', '.join(ctx.get('objects') or [])}")
    lines.append(f"  arms: {payload.get('arm_names', [])}")
    lines.append(f"  vocabulary: {payload.get('vocabulary_labels', [])}")
    lines.append(f"  non_manip: {payload.get('allowed_non_manipulation_labels', [])}")
    lines.append("")

    targets = payload.get("targets") or []
    lines.append(f"  targets ({len(targets)}):")
    for t in targets:
        seg_id = t.get("segment_id", "?")
        idx = t.get("timeline_index", "?")
        tr = t.get("time_range_seconds") or [0, 0]
        reasons = t.get("reasons") or []
        current = t.get("current") or {}
        label = current.get("label", "?")
        narration = current.get("narration", "")
        conf = current.get("confidence", 0)
        arm_labels = current.get("arm_labels") or {}

        lines.append(f"    [{idx}] {seg_id}  {tr[0]:.2f}s–{tr[1]:.2f}s")
        lines.append(f"        label={label}  conf={conf:.2f}  reasons={reasons}")
        lines.append(f"        narration: {narration[:150]}")
        if arm_labels:
            arms_str = "  ".join(f"{a}={l}" for a, l in arm_labels.items())
            lines.append(f"        arms: {arms_str}")

        # Summarize evidence (don't dump every observation).
        evidence = t.get("evidence") or {}
        obs = evidence.get("observations") or []
        if obs:
            models = {}
            for o in obs:
                m = o.get("model", "?")
                models[m] = models.get(m, 0) + 1
            obs_summary = ", ".join(f"{m}={n}" for m, n in sorted(models.items()))
            lines.append(f"        observations: {len(obs)} ({obs_summary})")

        proprio = evidence.get("proprio_events") or []
        if proprio:
            event_types = [e.get("event_type", "?") for e in proprio]
            lines.append(f"        proprio: {len(proprio)} events ({', '.join(event_types)})")

        gate = evidence.get("evidence_summary_by_arm") or {}
        if gate:
            for arm, g in gate.items():
                lines.append(
                    f"        gate[{arm}]: text={g.get('textual_manipulation_signals', 0)} "
                    f"proprio={g.get('proprio_contact_signals', 0)} "
                    f"pass={g.get('gate_pass', False)}"
                )

        # Prev/next context — just show IDs.
        prev_seg = t.get("prev_segment")
        next_seg = t.get("next_segment")
        prev_anchor = t.get("prev_anchor")
        next_anchor = t.get("next_anchor")
        ctx_parts = []
        if prev_seg:
            ctx_parts.append(f"prev={prev_seg.get('id', '?')[:8]}…")
        if next_seg:
            ctx_parts.append(f"next={next_seg.get('id', '?')[:8]}…")
        if prev_anchor:
            ctx_parts.append(f"prev_anchor={prev_anchor.get('id', '?')[:8]}…")
        if next_anchor:
            ctx_parts.append(f"next_anchor={next_anchor.get('id', '?')[:8]}…")
        if ctx_parts:
            lines.append(f"        context: {', '.join(ctx_parts)}")
        lines.append("")


def _group_media_by_segment(
    wrist_media: list[dict[str, Any]],
    primary_media: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Merge wrist and primary media lists into a segment-keyed dict for grouped rendering.

    Each item gets a ``kind`` field (``"wrist"`` or ``"overhead"``).  Within each
    segment, images are grouped by timestamp so that wrist and overhead views at
    the same moment appear together.  This helps the VLM cross-reference the
    narrow wrist FOV against the overhead for object identification.

    Sort order: primary key = frame_index (temporal), secondary key = kind
    (``"wrist"`` before ``"overhead"``), tertiary key = arm name.
    """
    from collections import OrderedDict

    groups: dict[str, list[dict[str, Any]]] = {}
    for item in wrist_media:
        seg_id = str(item.get("segment_id") or "").strip()
        if not seg_id:
            continue
        groups.setdefault(seg_id, []).append({**item, "kind": "wrist"})
    for item in primary_media:
        seg_id = str(item.get("segment_id") or "").strip()
        if not seg_id:
            continue
        groups.setdefault(seg_id, []).append({**item, "kind": "overhead"})

    # Sort order for kind: wrist before overhead at same timestamp.
    _kind_order = {"wrist": 0, "overhead": 1}

    ordered: dict[str, list[dict[str, Any]]] = OrderedDict()
    for seg_id in sorted(groups.keys()):
        items = groups[seg_id]
        ordered[seg_id] = sorted(
            items,
            key=lambda i: (
                int(i.get("frame_index", 0) or 0),
                _kind_order.get(i["kind"], 9),
                str(i.get("arm") or ""),
            ),
        )
    return ordered


# -- Inline sensor claim helpers -------------------------------------------

_INLINE_EVENT_TYPES = {"gripper_close", "gripper_open", "return_home"}


def _match_proprio_to_frame(
    frame_index: int,
    events: list[dict],
    window: int,
    arm_filter: str | None = None,
) -> list[dict]:
    """Return proprio events within ±window frames of *frame_index*.

    Only gripper and return_home events are returned — velocity events
    (``velocity_onset``, ``velocity_zero``) are excluded because camera
    images show motion more reliably than encoder velocity thresholds.

    *arm_filter*: when set (wrist frames), only events for that arm are
    returned.  When ``None`` (overhead frames), all arms are included.
    """
    matched: list[dict] = []
    for ev in events:
        etype = ev.get("event_type") or ""
        if etype not in _INLINE_EVENT_TYPES:
            continue
        ev_frame = int(ev.get("frame_index", -99999))
        if abs(ev_frame - frame_index) > window:
            continue
        if arm_filter is not None and ev.get("arm") != arm_filter:
            continue
        matched.append(ev)
    return matched


def _format_sensor_claim(ev: dict) -> str:
    """Format a single proprio event as a human-readable sensor claim line."""
    arm = ev.get("arm", "")
    arm_label = f"{arm} arm " if arm and arm != "single" else ""
    etype = ev.get("event_type", "")
    seconds = float(ev.get("seconds", 0.0))

    if etype == "gripper_close":
        action = "gripper closing"
    elif etype == "gripper_open":
        action = "gripper opening"
    elif etype == "return_home":
        action = "returning to home position"
    else:
        action = etype.replace("_", " ")

    return f"^ Sensor claim near this frame: {arm_label}{action} at t={seconds:.2f}s"


def _format_rest_state_for_system_prompt(
    gripper_home_states: dict[str, dict] | None,
    per_arm_motion_phases: dict[str, list] | None,
) -> str:
    """Build a gripper home-state note for the factual review system prompt."""
    if not gripper_home_states:
        return ""

    notes: list[str] = []
    for arm_name in sorted(gripper_home_states.keys()):
        home = gripper_home_states[arm_name]
        label = home.get("home_label", "unknown")
        if label == "static":
            continue
        conf = home.get("confidence", 0.0)
        if conf < 0.4:
            continue
        arm_label = arm_name.title() if arm_name != "single" else "Single"
        notes.append(
            f"{arm_label} gripper home state is {label}. "
            f"A gripper-{label} after a release may be the trigger snapping back, "
            f"not a new grasp — especially if the gripper never opens again."
        )

    if not notes:
        return ""

    return "## Gripper Home States\n" + "\n".join(notes)


async def _review_chunk_with_retry(
    *,
    client: Any,
    model_id: str,
    payload: dict[str, Any],
    vocabulary_labels: list[str],
    arm_names: list[str],
    disable_afc: bool,
    wrist_media: list[dict[str, Any]],
    wrist_probe_media: list[dict[str, Any]] | None = None,
    primary_media: list[dict[str, Any]] | None = None,
    episode_duration: float = 0.0,
    gripper_home_states: dict[str, dict] | None = None,
    per_arm_motion_phases: dict[str, list] | None = None,
    event_window_frames: int = 12,
    max_retries: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            return await _review_chunk(
                client=client,
                model_id=model_id,
                payload=payload,
                vocabulary_labels=vocabulary_labels,
                arm_names=arm_names,
                disable_afc=disable_afc,
                wrist_media=wrist_media,
                wrist_probe_media=wrist_probe_media or [],
                primary_media=primary_media or [],
                episode_duration=episode_duration,
                gripper_home_states=gripper_home_states,
                per_arm_motion_phases=per_arm_motion_phases,
                event_window_frames=event_window_frames,
            )
        except Exception as exc:
            last_exc = exc
            if attempt >= max_retries:
                break
            backoff = 0.5 * (2 ** (attempt - 1))
            logger.warning(
                "Factual review attempt %d/%d failed: %s (backoff %.1fs)",
                attempt,
                max_retries,
                exc,
                backoff,
            )
            await asyncio.sleep(backoff)
    raise RuntimeError(f"Factual review failed after {max_retries} retries") from last_exc


async def _review_chunk(
    *,
    client: Any,
    model_id: str,
    payload: dict[str, Any],
    vocabulary_labels: list[str],
    arm_names: list[str],
    disable_afc: bool,
    wrist_media: list[dict[str, Any]],
    wrist_probe_media: list[dict[str, Any]] | None = None,
    primary_media: list[dict[str, Any]] | None = None,
    episode_duration: float = 0.0,
    gripper_home_states: dict[str, dict] | None = None,
    per_arm_motion_phases: dict[str, list] | None = None,
    event_window_frames: int = 12,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import base64

    from annotator.cost import compute_cost

    has_left_right = "left" in set(arm_names) or "right" in set(arm_names)
    label_key_note = (
        "Use corrected_arm_labels.left and corrected_arm_labels.right."
        if has_left_right
        else "Use corrected_arm_labels.single."
    )
    task_context = payload.get("task_context") or {}
    task_objects = [
        str(obj).strip()
        for obj in (task_context.get("objects") or [])
        if str(obj).strip()
    ]
    task_objects_text = ", ".join(task_objects) if task_objects else "none provided"
    system_prompt = (
        "You are a factual correction editor for robot manipulation annotations.\n"
        "\n"
        "For each target segment, compare images + sensor claims against the current narration/labels,\n"
        "then return exactly:\n"
        "- mistake_type: one of none, phantom_grasp, arm_confusion, stale_label, wrong_object,\n"
        "  hallucinated_contact, temporal_conflict, spatial_mismatch, other\n"
        "- mistake_reason: one concise evidence-grounded sentence\n"
        "- corrected_narration: one concise sentence describing what is currently visible\n"
        "- corrected_arm_labels: per-arm action labels for this segment\n"
        "- confidence: 0..1 confidence in the correction\n"
        "\n"
        "Rules:\n"
        f"- {label_key_note}\n"
        f"- Task objects: {task_objects_text}.\n"
        "- Prefer these object names when identifying manipulated items.\n"
        "- Do not introduce a new object category unless it is clearly visible in multiple views.\n"
        "- If object identity is uncertain, say unknown object instead of guessing.\n"
        "- Use camera evidence as primary truth; sensor claims are hints only.\n"
        "- Overhead view is ground truth for object identity; wrist is for gripper/contact.\n"
        "- If no mistake, set mistake_type=none, but still return corrected_narration/labels.\n"
        "- Prefer present tense and concise labels.\n"
        "- If motion is away from workspace or post-release, prefer retract/return_home/idle labels.\n"
        "- Do not return frame-by-frame observations or extra analysis text.\n"
    )

    # Append gripper rest-state context if available
    rest_state_section = _format_rest_state_for_system_prompt(
        gripper_home_states, per_arm_motion_phases,
    )
    if rest_state_section:
        system_prompt = system_prompt + "\n\n" + rest_state_section

    # Probe media plumbing exists for the independent wrist probe path.
    # The probe call itself is handled separately; this main reviewer uses
    # the standard wrist + primary media context.
    _ = wrist_probe_media
    has_images = bool(wrist_media) or bool(primary_media)
    grouped = _group_media_by_segment(wrist_media or [], primary_media or [])
    total_dur = max(episode_duration, 0.0)
    dur_suffix = f"/{total_dur:.2f}s" if total_dur > 0 else ""

    # Build user content: preamble, per-segment image blocks, JSON payload, output instruction.
    user_content: list[dict[str, Any]] = []

    preamble_lines = []
    if has_images:
        preamble_lines.append(
            "Camera images are grouped by segment below, ordered by timestamp. "
            "Within each timestamp, wrist views appear first followed by the overhead view. "
            "Use them as your primary evidence source."
        )
        if dur_suffix:
            preamble_lines.append(
                f"Timestamps are shown as t=<seconds>{dur_suffix} (frame time / episode duration)."
            )
        preamble_lines.append("")
    user_content.append({"type": "text", "text": "\n".join(preamble_lines) if preamble_lines else ""})

    # Build per-segment event index for inline sensor claims.
    events_by_segment: dict[str, list[dict]] = {}
    for target in payload.get("targets") or []:
        seg_id_key = str(target.get("segment_id") or "")
        evidence = target.get("evidence") or {}
        events_by_segment[seg_id_key] = evidence.get("proprio_events") or []

    # Per-segment image blocks.
    for seg_id in grouped:
        seg_items = grouped[seg_id]
        seg_events = events_by_segment.get(seg_id, [])
        # Find segment time range from payload targets.
        time_range = ""
        for target in payload.get("targets") or []:
            if str(target.get("segment_id") or "") == seg_id:
                tr = target.get("time_range_seconds") or []
                if len(tr) >= 2:
                    time_range = f" ({tr[0]:.2f}s – {tr[1]:.2f}s)"
                break
        total_items = len(seg_items)
        user_content.append(
            {"type": "text", "text": f"--- Segment {seg_id}{time_range} ---"}
        )
        for idx, item in enumerate(seg_items, 1):
            kind = item["kind"]
            frame_index = int(item.get("frame_index", 0) or 0)
            seconds = float(item.get("seconds", 0.0) or 0.0)
            pos = f"{idx}/{total_items}"
            if kind == "wrist":
                arm = str(item.get("arm") or "")
                label = (
                    f"[WRIST segment={seg_id} arm={arm} "
                    f"frame={frame_index} t={seconds:.2f}s{dur_suffix} "
                    f"({pos} in segment)]"
                )
                arm_filter = arm or None
            else:
                label = (
                    f"[OVERHEAD segment={seg_id} "
                    f"frame={frame_index} t={seconds:.2f}s{dur_suffix} "
                    f"({pos} in segment)]"
                )
                arm_filter = None
            # Append sensor claim annotations for nearby proprio events.
            nearby = _match_proprio_to_frame(
                frame_index, seg_events, event_window_frames, arm_filter=arm_filter,
            )
            if nearby:
                claim_lines = [label] + [_format_sensor_claim(ev) for ev in nearby]
                user_content.append({"type": "text", "text": "\n".join(claim_lines)})
            else:
                user_content.append({"type": "text", "text": label})
            image_bytes = item.get("jpeg_bytes")
            if isinstance(image_bytes, (bytes, bytearray)):
                user_content.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/jpeg",
                            "data": base64.b64encode(bytes(image_bytes)).decode(),
                        },
                    }
                )

    # Strip proprio anchoring fields from the VLM payload — these are now
    # embedded as inline sensor claims next to the frames they correspond to.
    # The full (unstripped) payload is still passed to _log_factual_review_prompt.
    vlm_payload = deepcopy(payload)
    for target in vlm_payload.get("targets") or []:
        evidence = target.get("evidence")
        if isinstance(evidence, dict):
            evidence.pop("proprio_events", None)
            evidence.pop("evidence_summary_by_arm", None)

    # JSON payload (text evidence).
    payload_lines = [
        "Review payload JSON:",
        json.dumps(vlm_payload, ensure_ascii=True, separators=(",", ":")),
        "",
        "Output a JSON object with a 'reviews' array containing one entry per target segment.",
    ]
    user_content.append({"type": "text", "text": "\n".join(payload_lines)})

    # Remove empty leading text block if no preamble.
    if user_content and user_content[0].get("text") == "":
        user_content.pop(0)

    corrected_label_properties = (
        {"left": {"type": "string"}, "right": {"type": "string"}}
        if has_left_right
        else {"single": {"type": "string"}}
    )
    corrected_label_required = ["left", "right"] if has_left_right else ["single"]

    output_config = {
        "format": {
            "type": "json_schema",
            "schema": {
                "type": "object",
                "properties": {
                    "reviews": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "segment_id": {"type": "string"},
                                "mistake_type": {
                                    "type": "string",
                                    "enum": [
                                        "none",
                                        "phantom_grasp",
                                        "arm_confusion",
                                        "stale_label",
                                        "wrong_object",
                                        "hallucinated_contact",
                                        "temporal_conflict",
                                        "spatial_mismatch",
                                        "other",
                                    ],
                                },
                                "mistake_reason": {"type": "string"},
                                "corrected_narration": {"type": "string"},
                                "corrected_arm_labels": {
                                    "type": "object",
                                    "properties": corrected_label_properties,
                                    "required": corrected_label_required,
                                    "additionalProperties": False,
                                },
                                "confidence": {"type": "number"},
                            },
                            "required": [
                                "segment_id",
                                "mistake_type",
                                "mistake_reason",
                                "corrected_narration",
                                "corrected_arm_labels",
                                "confidence",
                            ],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["reviews"],
                "additionalProperties": False,
            },
        }
    }

    if logger.isEnabledFor(logging.DEBUG):
        _log_factual_review_prompt(system_prompt, user_content, payload)

    response = await client.messages.create(
        model=model_id,
        max_tokens=_factual_max_output_tokens(payload),
        temperature=0.0,
        system=system_prompt,
        messages=[{"role": "user", "content": user_content}],
        output_config=output_config,
    )

    raw_text = _extract_text_from_claude_message(response)
    try:
        parsed = json.loads(raw_text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise RuntimeError(f"Factual review JSON parse error: {exc}") from exc

    if logger.isEnabledFor(logging.DEBUG):
        target_ids = [
            str(t.get("segment_id") or "")
            for t in (payload.get("targets") or [])
        ]
        logger.debug(
            "FACTUAL REVIEW RESPONSE [targets=%s]\n%s\n%s\n%s",
            target_ids,
            "=" * 72,
            json.dumps(parsed, indent=2, ensure_ascii=False),
            "=" * 72,
        )

    if isinstance(parsed, dict):
        data = parsed.get("reviews", [])
    elif isinstance(parsed, list):
        data = parsed
    else:
        raise RuntimeError("Factual review returned unexpected JSON type")

    if not isinstance(data, list):
        raise RuntimeError("Factual review returned non-list JSON payload")

    valid_ids = {
        str(t.get("segment_id") or "")
        for t in (payload.get("targets") or [])
        if str(t.get("segment_id") or "").strip()
    }
    current_by_id = {
        str(t.get("segment_id") or ""): (t.get("current") or {})
        for t in (payload.get("targets") or [])
    }
    _VALID_CAMERAS = {"wrist_left", "wrist_right", "overhead"}
    _VALID_GRIPPER = {"open", "closed", "partial", "unclear"}
    _VALID_ERROR_TYPES = {
        "phantom_grasp", "arm_confusion", "stale_label", "wrong_object",
        "hallucinated_contact", "temporal_conflict", "spatial_mismatch",
    }
    _VALID_MISTAKE_TYPES = _VALID_ERROR_TYPES | {"none", "other"}
    _VALID_ALIGNMENT = {"supported", "partial", "unsupported"}
    _VALID_ARMS = {"left", "right", "both"}

    clean: list[dict[str, Any]] = []
    for item in data:
        seg_id = str(item.get("segment_id") or "").strip()
        if not seg_id or seg_id not in valid_ids:
            continue

        # Parse optional legacy frame_observations for backward-compatible logs.
        frame_obs: list[dict[str, Any]] = []
        for fo in item.get("frame_observations") or []:
            camera = str(fo.get("camera") or "").strip()
            gripper = str(fo.get("gripper_state") or "").strip()
            frame_obs.append({
                "seconds": float(fo.get("seconds", 0.0) or 0.0),
                "camera": camera if camera in _VALID_CAMERAS else "overhead",
                "gripper_state": gripper if gripper in _VALID_GRIPPER else "unclear",
                "object_visible": str(fo.get("object_visible") or "unclear").strip(),
                "contact": bool(fo.get("contact")),
                "description": str(fo.get("description") or "").strip(),
            })

        # Parse optional legacy error_signals.
        error_sigs: list[dict[str, Any]] = []
        for es in item.get("error_signals") or []:
            sig_type = str(es.get("type") or "").strip()
            if sig_type not in _VALID_ERROR_TYPES:
                continue
            arm = str(es.get("affected_arm") or "both").strip()
            error_sigs.append({
                "type": sig_type,
                "evidence": str(es.get("evidence") or "").strip(),
                "affected_arm": arm if arm in _VALID_ARMS else "both",
            })

        # Parse optional legacy alignment fields.
        narr_align = str(item.get("narration_alignment") or "supported").strip()
        arm_align_raw = item.get("arm_label_alignment") or {}
        arm_align: dict[str, str] = {}
        for arm_key in ("left", "right"):
            val = str(arm_align_raw.get(arm_key) or "").strip()
            if val in _VALID_ALIGNMENT:
                arm_align[arm_key] = val

        # New compact correction fields.
        mistake_type = str(item.get("mistake_type") or "").strip().lower()
        if not mistake_type:
            if error_sigs:
                mistake_type = str(error_sigs[0].get("type") or "").strip().lower()
            elif narr_align == "supported" and all(v == "supported" for v in arm_align.values()):
                mistake_type = "none"
        if mistake_type not in _VALID_MISTAKE_TYPES:
            mistake_type = "other" if mistake_type else "none"

        mistake_reason = str(item.get("mistake_reason") or "").strip()
        if not mistake_reason and error_sigs:
            mistake_reason = str(error_sigs[0].get("evidence") or "").strip()

        current = current_by_id.get(seg_id) or {}
        corrected_narration = str(item.get("corrected_narration") or "").strip()
        if not corrected_narration:
            corrected_narration = str(current.get("narration") or "").strip()

        corrected_arm_labels: dict[str, str] = {}
        labels_obj = item.get("corrected_arm_labels")
        if isinstance(labels_obj, dict):
            for arm_key in ("left", "right", "single"):
                raw = str(labels_obj.get(arm_key) or "").strip()
                if raw:
                    corrected_arm_labels[arm_key] = raw
        for src_key, dst_key in (
            ("corrected_left_label", "left"),
            ("corrected_right_label", "right"),
            ("corrected_single_label", "single"),
        ):
            raw = str(item.get(src_key) or "").strip()
            if raw and dst_key not in corrected_arm_labels:
                corrected_arm_labels[dst_key] = raw

        if not corrected_arm_labels:
            current_arm_labels = current.get("arm_labels") or {}
            if isinstance(current_arm_labels, dict):
                for arm_key in ("left", "right", "single"):
                    raw = str(current_arm_labels.get(arm_key) or "").strip()
                    if raw:
                        corrected_arm_labels[arm_key] = raw

        confidence = _safe_confidence(item.get("confidence"), default=0.0)

        if mistake_type == "none":
            if narr_align == "unsupported" or any(v == "unsupported" for v in arm_align.values()):
                mistake_type = "other"
            elif error_sigs:
                mistake_type = str(error_sigs[0].get("type") or "other")

        clean.append({
            "segment_id": seg_id,
            "mistake_type": mistake_type,
            "mistake_reason": mistake_reason,
            "corrected_narration": corrected_narration,
            "corrected_arm_labels": corrected_arm_labels,
            "confidence": confidence,
            "frame_observations": frame_obs,
            "error_signals": error_sigs,
            "narration_alignment": narr_align if narr_align in _VALID_ALIGNMENT else "supported",
            "arm_label_alignment": arm_align,
        })

    usage = getattr(response, "usage", None)
    input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
    usage_summary = {
        "model_id": model_id,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": round(compute_cost(model_id, input_tokens, output_tokens), 6),
    }
    return clean, usage_summary


def _extract_text_from_claude_message(message: Any) -> str:
    """Extract concatenated text blocks from a Claude Message object."""
    content = getattr(message, "content", None) or []
    text_parts: list[str] = []
    for block in content:
        if getattr(block, "type", None) == "text":
            text_val = getattr(block, "text", None)
            if text_val:
                text_parts.append(str(text_val))
    text = "\n".join(text_parts).strip()
    if not text:
        raise RuntimeError("Factual review response did not contain text content")
    return text


def _extract_arm_updates(
    decision: dict[str, Any],
    *,
    arm_names: list[str],
    vocabulary_labels: list[str],
) -> list[dict[str, Any]]:
    vocab_lookup = {str(v).strip().lower(): str(v).strip() for v in vocabulary_labels if str(v).strip()}
    updates: list[dict[str, Any]] = []
    for row in decision.get("arm_labels") or []:
        arm = str(row.get("arm") or "").strip()
        if arm not in arm_names:
            continue
        chosen = str(row.get("chosen_label") or "").strip()
        free_text = str(row.get("free_text_label") or "").strip()
        conf = _safe_confidence(row.get("confidence"), default=0.0)

        label = ""
        if chosen:
            label = _canonical_label(chosen)
        elif free_text:
            label = _canonical_label(free_text)

        if not label:
            continue

        # Vocabulary-first mapping; only map when explicit exact match exists.
        if label.lower() in vocab_lookup:
            label = vocab_lookup[label.lower()]

        updates.append({
            "arm": arm,
            "label": label,
            "confidence": conf,
        })
    return updates


def _extract_json_from_text(raw_text: str) -> Any:
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("empty text")
    text = _JSON_FENCE_RE.sub("", text).strip()
    return json.loads(text)


def _response_debug_meta(response: Any) -> dict[str, Any]:
    finish_reasons: list[str] = []
    candidate_count = 0
    for cand in getattr(response, "candidates", None) or []:
        candidate_count += 1
        reason = getattr(cand, "finish_reason", None)
        if reason is not None:
            finish_reasons.append(str(reason))
    return {
        "candidate_count": candidate_count,
        "finish_reasons": finish_reasons,
    }


def _parse_json_list_response(response: Any) -> list[Any]:
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, list):
        return parsed
    if parsed is not None:
        if hasattr(parsed, "model_dump"):
            dumped = parsed.model_dump()
            if isinstance(dumped, list):
                return dumped
        if isinstance(parsed, str):
            val = _extract_json_from_text(parsed)
            if isinstance(val, list):
                return val

    raw_text = (getattr(response, "text", "") or "").strip()
    if raw_text:
        val = _extract_json_from_text(raw_text)
        if isinstance(val, list):
            return val

    part_texts: list[str] = []
    for cand in getattr(response, "candidates", None) or []:
        content = getattr(cand, "content", None)
        for part in (getattr(content, "parts", None) or []):
            text = getattr(part, "text", None)
            if text:
                part_texts.append(str(text))
    joined = "\n".join(part_texts).strip()
    if joined:
        val = _extract_json_from_text(joined)
        if isinstance(val, list):
            return val

    meta = _response_debug_meta(response)
    raise ValueError(
        "Factual review returned empty/non-list content "
        f"(candidates={meta['candidate_count']}, finish_reasons={meta['finish_reasons']})"
    )


def _collect_segment_evidence(
    segment: dict,
    *,
    per_vlm_annotations: dict[str, list[FrameAnnotation]],
    arm_config: ArmConfig | None,
    proprio_events: list[Any],
    max_frames: int,
) -> dict[str, Any]:
    start_frame = int(segment.get("start_frame", 0) or 0)
    end_frame = int(segment.get("end_frame", 0) or 0)
    arm_names = _arm_names(arm_config)

    observations: list[dict[str, Any]] = []
    text_signal_count = {arm: 0 for arm in arm_names}

    for model_name, annotations in per_vlm_annotations.items():
        in_range = [a for a in annotations if start_frame <= a.frame_index <= end_frame]
        if not in_range:
            continue
        sampled = _sample_annotations(in_range, max_frames=max_frames)
        for ann in sampled:
            ann_row = {
                "model": model_name,
                "frame_index": int(ann.frame_index),
                "description": str(ann.description or "").strip(),
                "arm_actions": dict(ann.arm_actions or {}),
                "arm_descriptions": dict(ann.arm_descriptions or {}),
            }
            observations.append(ann_row)

            for arm in arm_names:
                arm_text_parts = [
                    str((ann.arm_actions or {}).get(arm, "") or ""),
                    str((ann.arm_descriptions or {}).get(arm, "") or ""),
                ]
                if arm == "single":
                    arm_text_parts.append(str(ann.description or ""))
                arm_text = " ".join(arm_text_parts).lower()
                text_signal_count[arm] += _count_keyword_hits(arm_text, _MANIPULATION_KEYWORDS)

    proprio_hits = {arm: 0 for arm in arm_names}
    relevant_events: list[dict[str, Any]] = []
    for event in proprio_events:
        event_row = _to_event_dict(event)
        frame_index = int(event_row.get("frame_index", -1) or -1)
        if frame_index < start_frame or frame_index > end_frame:
            continue
        arm = str(event_row.get("arm") or "").strip()
        event_type = str(event_row.get("event_type") or "").strip().lower()
        relevant_events.append(event_row)
        if arm in proprio_hits and event_type in {"gripper_open", "gripper_close", "velocity_onset"}:
            proprio_hits[arm] += 1

    evidence_summary = {}
    for arm in arm_names:
        evidence_summary[arm] = {
            "textual_manipulation_signals": int(text_signal_count.get(arm, 0)),
            "proprio_contact_signals": int(proprio_hits.get(arm, 0)),
            "gate_pass": _manipulation_evidence_gate({
                "textual_manipulation_signals": int(text_signal_count.get(arm, 0)),
                "proprio_contact_signals": int(proprio_hits.get(arm, 0)),
            }),
        }

    return {
        "observations": observations,
        "proprio_events": relevant_events,
        "evidence_summary_by_arm": evidence_summary,
    }


def _build_anchor_lookup(
    segments: list[dict],
    *,
    min_confidence: float,
) -> dict[int, dict[str, dict | None]]:
    rows = []
    for idx, seg in enumerate(segments):
        score = _safe_confidence(seg.get("confidence"), default=0.0)
        rows.append((idx, seg, score))

    high_idxs = [idx for idx, _seg, score in rows if score >= min_confidence]
    lookup: dict[int, dict[str, dict | None]] = {}
    for idx, _seg, _score in rows:
        prev_seg = None
        next_seg = None
        for j in reversed(high_idxs):
            if j < idx:
                prev_seg = segments[j]
                break
        for j in high_idxs:
            if j > idx:
                next_seg = segments[j]
                break
        lookup[idx] = {"prev": prev_seg, "next": next_seg}
    return lookup


def _segment_brief(seg: dict | None) -> dict | None:
    if seg is None:
        return None
    arm_actions = seg.get("arm_actions") or {}
    arm_labels: dict[str, str] = {}
    if isinstance(arm_actions, dict):
        for arm, data in arm_actions.items():
            if isinstance(data, dict):
                arm_labels[str(arm)] = str(data.get("label") or "")
            else:
                arm_labels[str(arm)] = str(data or "")
    return {
        "id": seg.get("id"),
        "start_seconds": seg.get("start_seconds"),
        "end_seconds": seg.get("end_seconds"),
        "label": seg.get("label_text") or seg.get("label"),
        "confidence": seg.get("confidence"),
        "narration": str(seg.get("narration") or "").strip(),
        "arm_labels": arm_labels,
    }


def _sample_annotations(
    annotations: list[FrameAnnotation],
    *,
    max_frames: int,
) -> list[FrameAnnotation]:
    if len(annotations) <= max_frames:
        return annotations
    if max_frames <= 1:
        return [annotations[len(annotations) // 2]]
    idxs = []
    for i in range(max_frames):
        pos = round((len(annotations) - 1) * (i / (max_frames - 1)))
        idxs.append(int(pos))
    seen = set()
    sampled = []
    for idx in idxs:
        if idx in seen:
            continue
        seen.add(idx)
        sampled.append(annotations[idx])
    return sampled


def _to_event_dict(event: Any) -> dict[str, Any]:
    if isinstance(event, dict):
        return dict(event)
    if is_dataclass(event):
        return asdict(event)
    row = {}
    for key in ("frame_index", "seconds", "event_type", "arm", "details"):
        row[key] = getattr(event, key, None)
    return row


def _count_keyword_hits(text: str, keywords: tuple[str, ...]) -> int:
    t = str(text or "").lower()
    if not t:
        return 0
    return sum(1 for kw in keywords if kw in t)


def _overlaps_disagreement(start_f: int, end_f: int, regions: list[dict]) -> bool:
    for region in regions:
        r_start = int(region.get("start_frame", -1) or -1)
        r_end = int(region.get("end_frame", -1) or -1)
        if r_end < start_f or r_start > end_f:
            continue
        return True
    return False


def _has_label_narration_tension(seg: dict) -> bool:
    narration = str(seg.get("narration") or "").lower()
    if not narration:
        return False
    arm_actions = seg.get("arm_actions") or {}
    labels = []
    if isinstance(arm_actions, dict):
        for data in arm_actions.values():
            if isinstance(data, dict):
                labels.append(str(data.get("label") or "").lower())
    joined = " ".join(labels)
    narr_non_manip = _count_keyword_hits(narration, _NON_MANIP_HINTS) > 0
    label_manip = _count_keyword_hits(joined, _MANIPULATION_KEYWORDS) > 0
    return narr_non_manip and label_manip


def _manipulation_evidence_gate(evidence_summary: dict[str, Any]) -> bool:
    text_signals = int(evidence_summary.get("textual_manipulation_signals", 0) or 0)
    proprio_signals = int(evidence_summary.get("proprio_contact_signals", 0) or 0)
    return text_signals >= 2 or proprio_signals >= 1


def _default_non_manip_label(segment: dict, arm_name: str) -> str:
    arm_actions = segment.get("arm_actions") or {}
    current_label = ""
    if isinstance(arm_actions, dict):
        data = arm_actions.get(arm_name)
        if isinstance(data, dict):
            current_label = str(data.get("label") or "").strip()
    current = _canonical_label(current_label)
    if current in _NON_MANIP_SET:
        return current

    narration = str(segment.get("narration") or "").lower()
    if _arm_has_hint(narration, arm_name, ("return", "home"), require_all=True):
        return "return_home"
    if _arm_has_hint(narration, arm_name, ("retract",)):
        return "retract"
    idle_hints = ("idle", "stationary", "still", "at rest", "no-op", "no op")
    if _arm_has_hint(narration, arm_name, idle_hints):
        return "idle"
    return "unknown"


def _arm_has_hint(
    narration: str,
    arm_name: str,
    hints: tuple[str, ...],
    *,
    require_all: bool = False,
) -> bool:
    text = str(narration or "").lower()
    if not text:
        return False
    matcher = all if require_all else any
    if "both arms" in text and matcher(h in text for h in hints):
        return True

    clauses = re.split(r"[.;]|\bwhile\b|\band\b", text)
    arm_token = f"{arm_name} arm"
    for clause in clauses:
        c = clause.strip()
        if not c or arm_token not in c:
            continue
        if matcher(h in c for h in hints):
            return True
    return False


def _canonical_label(label: str) -> str:
    raw = str(label or "").strip()
    if not raw:
        return ""
    low = raw.lower()
    if low in {"no-op", "no op", "noop", "no_op"}:
        return "idle"
    if low in {"return-home", "return home"}:
        return "return_home"
    return raw


def _is_manipulation_label(label: str) -> bool:
    low = str(label or "").strip().lower()
    if not low:
        return False
    if low in _NON_MANIP_SET:
        return False
    return _count_keyword_hits(low, _MANIPULATION_KEYWORDS) > 0


def _normalize_sentence(text: str) -> str:
    compact = " ".join(str(text or "").strip().split())
    if not compact:
        return ""
    if compact[-1] not in ".!?":
        return f"{compact}."
    return compact


def _safe_confidence(value: Any, *, default: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return round(float(default), 4)
    return round(max(0.0, min(1.0, parsed)), 4)


def _arm_names(arm_config: ArmConfig | None) -> list[str]:
    if arm_config is None:
        return ["single"]
    return list(arm_config.arms or ["single"])


def _chunk_targets(rows: list[dict[str, Any]], size: int) -> list[list[dict[str, Any]]]:
    if size <= 0:
        return [rows]
    return [rows[i:i + size] for i in range(0, len(rows), size)]


def _factual_review_enabled(config: PipelineConfig | None) -> bool:
    if config is None:
        return True
    return bool(getattr(config, "narration_factual_review_enabled", True))


def _review_model(config: PipelineConfig | None) -> str:
    from annotator.cost import CLAUDE_MODEL_ID

    if config is None:
        return CLAUDE_MODEL_ID
    model = str(getattr(config, "narration_factual_review_model", "") or "").strip()
    return model or CLAUDE_MODEL_ID


def _rollout_mode(config: PipelineConfig | None) -> str:
    if config is None:
        return "full"
    mode = str(getattr(config, "narration_factual_review_rollout", "full") or "full").lower()
    if mode in {"shadow", "soft", "full"}:
        return mode
    return "full"


def _factual_disable_afc(config: PipelineConfig | None) -> bool:
    if config is None:
        return True
    return bool(getattr(config, "narration_factual_review_disable_afc", True))


def _correction_apply_enabled(config: PipelineConfig | None) -> bool:
    if config is None:
        return True
    return bool(getattr(config, "narration_correction_synthesis_enabled", True))


def _max_segments_per_request(config: PipelineConfig | None) -> int:
    if config is None:
        return 20
    return max(
        1,
        int(getattr(config, "narration_factual_review_max_segments", 20) or 20),
    )


_MAX_IMAGES_PER_REQUEST = 100


def _compute_chunk_size(
    *,
    arm_count: int,
    wrist_frames_per_segment: int,
    primary_frames_per_segment: int,
    wrist_enabled: bool,
    primary_enabled: bool,
    max_images: int = _MAX_IMAGES_PER_REQUEST,
) -> int:
    """Max segments per request to stay under the API image limit."""
    images_per_segment = 0
    if wrist_enabled:
        images_per_segment += arm_count * wrist_frames_per_segment
    if primary_enabled:
        images_per_segment += primary_frames_per_segment
    if images_per_segment <= 0:
        return 20
    return max(1, max_images // images_per_segment)


def _max_evidence_frames(config: PipelineConfig | None) -> int:
    if config is None:
        return 5
    return max(
        1,
        int(getattr(config, "narration_factual_review_max_frames_per_segment", 5) or 5),
    )


def _factual_max_output_tokens(payload: dict[str, Any]) -> int:
    # Keep this high enough for multi-segment JSON responses.
    target_count = len(payload.get("targets") or [])
    # Scale modestly with target count to avoid repeated MAX_TOKENS retries.
    return max(2048, min(8192, 768 * max(1, target_count)))


def _use_wrist_cameras(config: PipelineConfig | None) -> bool:
    if config is None:
        return True
    return bool(
        getattr(config, "wrist_camera_enabled", True)
        and getattr(config, "narration_factual_review_use_wrist_cameras", True)
    )


def _wrist_frames_per_segment(config: PipelineConfig | None) -> int:
    if config is None:
        return 3
    return max(
        0,
        int(getattr(config, "narration_factual_review_wrist_frames_per_segment", 3) or 3),
    )


def _wrist_frame_size(config: PipelineConfig | None) -> int:
    if config is None:
        return 512
    return max(
        128,
        int(getattr(config, "narration_factual_review_wrist_frame_size", 512) or 512),
    )


def _wrist_event_window_frames(config: PipelineConfig | None, episode_fps: float = 30.0) -> int:
    from annotator.schemas import seconds_to_frames

    seconds = 0.4
    if config is not None:
        seconds = float(
            getattr(config, "narration_factual_review_wrist_event_window_seconds", 0.4) or 0.4
        )
    return seconds_to_frames(seconds, episode_fps)


def _wrist_between_fingers_probe_enabled(config: PipelineConfig | None) -> bool:
    if config is None:
        return False
    return bool(
        getattr(config, "narration_factual_review_wrist_between_fingers_probe_enabled", False)
    )


def _wrist_between_fingers_probe_frames_per_segment(config: PipelineConfig | None) -> int:
    if config is None:
        return 2
    return max(
        0,
        int(
            getattr(
                config,
                "narration_factual_review_wrist_between_fingers_probe_frames_per_segment",
                2,
            ) or 2
        ),
    )


def _wrist_between_fingers_probe_frame_size(config: PipelineConfig | None) -> int:
    if config is None:
        return 384
    return max(
        128,
        int(
            getattr(
                config,
                "narration_factual_review_wrist_between_fingers_probe_frame_size",
                384,
            ) or 384
        ),
    )


def _primary_frames_per_segment(config: PipelineConfig | None) -> int:
    if config is None:
        return 3
    return max(
        0,
        int(getattr(config, "narration_factual_review_primary_frames_per_segment", 3) or 3),
    )


def _primary_frame_size(config: PipelineConfig | None) -> int:
    if config is None:
        return 512
    return max(
        128,
        int(getattr(config, "narration_factual_review_primary_frame_size", 512) or 512),
    )


def _resolve_primary_camera(episode_video_paths: dict[str, str]) -> str | None:
    """Return the best third-person camera video path, or None."""
    from annotator.prompt_builder import _is_third_person

    candidates = sorted(
        name for name in episode_video_paths if _is_third_person(name)
    )
    if not candidates:
        return None
    return episode_video_paths[candidates[0]]


def _build_primary_media_for_chunk(
    *,
    chunk_payload: dict[str, Any],
    segment_by_id: dict[str, dict],
    primary_video_path: str,
    fps: float,
    max_frames_per_segment: int,
    event_window_frames: int,
    max_size: int,
    path_to_video_fps: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Build overhead/primary camera media items for a chunk, mirroring wrist media."""
    if not primary_video_path:
        return []

    all_frame_indices: set[int] = set()
    plans: list[dict[str, Any]] = []

    for target in chunk_payload.get("targets") or []:
        seg_id = str(target.get("segment_id") or "").strip()
        if not seg_id:
            continue
        seg = segment_by_id.get(seg_id)
        if not seg:
            continue

        evidence = target.get("evidence") or {}
        proprio_events = evidence.get("proprio_events") or []
        event_frames = [
            int(row.get("frame_index", -1) or -1)
            for row in proprio_events
            if int(row.get("frame_index", -1) or -1) >= 0
        ]
        frame_indices = _pick_wrist_frame_indices(
            start_frame=int(seg.get("start_frame", 0) or 0),
            end_frame=int(seg.get("end_frame", 0) or 0),
            event_frames=event_frames,
            max_frames=max_frames_per_segment,
            event_window_frames=event_window_frames,
        )
        if not frame_indices:
            continue

        all_frame_indices.update(frame_indices)
        plans.append({"segment_id": seg_id, "frame_indices": frame_indices})

    if not plans:
        return []

    vfps = (path_to_video_fps or {}).get(primary_video_path)
    extracted = _extract_video_frames_as_jpeg(
        video_path=primary_video_path,
        frame_indices=sorted(all_frame_indices),
        max_size=max_size,
        data_fps=fps if vfps else None,
        video_fps=vfps,
    )

    media: list[dict[str, Any]] = []
    for plan in plans:
        seg_id = plan["segment_id"]
        for frame_index in plan["frame_indices"]:
            jpeg_bytes = extracted.get(int(frame_index))
            if jpeg_bytes is None:
                continue
            media.append(
                {
                    "segment_id": seg_id,
                    "frame_index": int(frame_index),
                    "seconds": round(float(frame_index) / max(1e-6, float(fps)), 3),
                    "jpeg_bytes": jpeg_bytes,
                }
            )
    return media


def _forced_terminal_seconds(config: PipelineConfig | None) -> float:
    if config is None:
        return 3.0
    return max(
        0.0,
        float(getattr(config, "narration_factual_review_forced_terminal_seconds", 3.0) or 3.0),
    )


def _neighbor_segments(config: PipelineConfig | None) -> int:
    if config is None:
        return 1
    return max(
        0,
        int(getattr(config, "narration_factual_review_neighbor_segments", 1) or 1),
    )


def _anchor_confidence(config: PipelineConfig | None) -> float:
    if config is None:
        return 0.75
    return _safe_confidence(
        getattr(config, "narration_factual_review_anchor_confidence", 0.75),
        default=0.75,
    )


def _boundary_risk_threshold(config: PipelineConfig | None) -> float:
    if config is None:
        return 0.65
    return _safe_confidence(
        getattr(config, "narration_factual_review_boundary_risk_threshold", 0.65),
        default=0.65,
    )


def _narration_apply_threshold(config: PipelineConfig | None) -> float:
    if config is None:
        return 0.75
    return _safe_confidence(
        getattr(config, "narration_factual_review_narration_apply_min_confidence", 0.75),
        default=0.75,
    )


def _arm_label_apply_threshold(config: PipelineConfig | None) -> float:
    if config is None:
        return 0.70
    return _safe_confidence(
        getattr(config, "narration_factual_review_arm_label_apply_min_confidence", 0.70),
        default=0.70,
    )


def _manip_upgrade_threshold(config: PipelineConfig | None) -> float:
    if config is None:
        return 0.85
    return _safe_confidence(
        getattr(config, "narration_factual_review_manipulation_upgrade_min_confidence", 0.85),
        default=0.85,
    )
