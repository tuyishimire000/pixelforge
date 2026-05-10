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

from core.ensemble.schemas import ArmConfig, FrameAnnotation, PipelineConfig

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
    max_retries: int = 3,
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
        "corrections": {
            "narration_applied": 0,
            "arm_labels_applied": 0,
            "manipulation_downgraded": 0,
            "uncertain_flagged": 0,
        },
        "thresholds": {
            "narration_apply_min_confidence": _narration_apply_threshold(config),
            "arm_label_apply_min_confidence": _arm_label_apply_threshold(config),
            "manipulation_upgrade_min_confidence": _manip_upgrade_threshold(config),
            "uncertain_flag_threshold": _uncertain_flag_threshold(config),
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
    pending_chunks = deque(
        _chunk_targets(selected_meta, _max_segments_per_request(config))
    )
    disable_afc = _factual_disable_afc(config)
    segment_by_id = {
        str(seg.get("id") or ""): seg
        for seg in working
        if str(seg.get("id") or "").strip()
    }
    wrist_enabled = _use_wrist_cameras(config)
    wrist_fps = float(episode_fps or 30.0)
    wrist_max_frames = _wrist_frames_per_segment(config)
    wrist_event_window = _wrist_event_window_frames(config)
    wrist_frame_size = _wrist_frame_size(config)
    primary_max_frames = _primary_frames_per_segment(config)
    primary_frame_size = _primary_frame_size(config)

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
            if wrist_enabled:
                wrist_media = _build_wrist_media_for_chunk(
                    chunk_payload=payload,
                    segment_by_id=segment_by_id,
                    wrist_video_paths=wrist_video_paths or {},
                    fps=wrist_fps,
                    max_frames_per_segment=wrist_max_frames,
                    event_window_frames=wrist_event_window,
                    max_size=wrist_frame_size,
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
                primary_media=primary_media,
                max_retries=max_retries,
            )
            decisions.extend(chunk_decisions)
            report["usage"]["input_tokens"] += int(chunk_usage.get("input_tokens", 0) or 0)
            report["usage"]["output_tokens"] += int(chunk_usage.get("output_tokens", 0) or 0)
            report["usage"]["cost_usd"] += float(chunk_usage.get("cost_usd", 0.0) or 0.0)
        except Exception as exc:  # pragma: no cover - runtime fallback
            msg = str(exc)
            # Fallback for oversized outputs: split chunk and retry recursively.
            if "MAX_TOKENS" in msg and len(chunk) > 1:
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

    uncertain_min = _uncertain_flag_threshold(config)

    decision_log: list[dict[str, Any]] = []
    flagged_ids: set[str] = set()
    for decision in decisions:
        segment_id = str(decision.get("segment_id") or "").strip()
        if not segment_id or segment_id not in by_id:
            continue
        seg = by_id[segment_id]
        seg_log: dict[str, Any] = {
            "segment_id": segment_id,
            "verdict": str(decision.get("verdict") or "").strip().lower() or "unknown",
            "narration_applied": False,
            "arm_updates": [],
            "uncertain_flagged": False,
            "issues": decision.get("issues") or [],
            "review_note": str(decision.get("note") or "").strip(),
            "confidence": _safe_confidence(decision.get("confidence"), default=0.0),
            "inconsistent": False,
        }

        verdict = seg_log["verdict"]
        is_inconsistent = verdict in {"inconsistent", "corrected"} or bool(seg_log["issues"])
        seg_log["inconsistent"] = bool(is_inconsistent)
        if is_inconsistent:
            flagged_ids.add(segment_id)
        if verdict == "uncertain" or seg_log["confidence"] < uncertain_min:
            seg["needs_review"] = True
            seg_log["uncertain_flagged"] = True
            report["corrections"]["uncertain_flagged"] += 1
            flagged_ids.add(segment_id)

        if is_inconsistent:
            seg["needs_review"] = True

        decision_log.append(seg_log)

    report["decisions"] = decision_log
    report["flagged_segment_ids"] = sorted(flagged_ids)
    return working, report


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
        extracted_by_arm[arm] = _extract_video_frames_as_jpeg(
            video_path=video_path,
            frame_indices=sorted(indices),
            max_size=max_size,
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
) -> dict[int, bytes]:
    if not frame_indices:
        return {}
    try:
        import av
        from PIL import Image
    except Exception:  # pragma: no cover - dependency fallback
        return {}

    targets = sorted({int(i) for i in frame_indices if int(i) >= 0})
    if not targets:
        return {}
    target_set = set(targets)
    out: dict[int, bytes] = {}

    try:
        with av.open(video_path) as container:
            stream = container.streams.video[0]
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
                        out[frame_counter] = buf.getvalue()
                    if len(out) >= len(targets):
                        break
                frame_counter += 1
    except Exception:  # pragma: no cover - runtime decode fallback
        return {}
    return out


def _group_media_by_segment(
    wrist_media: list[dict[str, Any]],
    primary_media: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Merge wrist and primary media lists into a segment-keyed dict for grouped rendering.

    Each item gets a ``kind`` field (``"wrist"`` or ``"overhead"``).  Within each
    segment, wrist items come first (sorted by arm then frame), then overhead items
    (sorted by frame).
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

    ordered: dict[str, list[dict[str, Any]]] = OrderedDict()
    for seg_id in sorted(groups.keys()):
        items = groups[seg_id]
        wrist_items = sorted(
            [i for i in items if i["kind"] == "wrist"],
            key=lambda i: (str(i.get("arm") or ""), int(i.get("frame_index", 0) or 0)),
        )
        overhead_items = sorted(
            [i for i in items if i["kind"] == "overhead"],
            key=lambda i: int(i.get("frame_index", 0) or 0),
        )
        ordered[seg_id] = wrist_items + overhead_items
    return ordered


async def _review_chunk_with_retry(
    *,
    client: Any,
    model_id: str,
    payload: dict[str, Any],
    vocabulary_labels: list[str],
    arm_names: list[str],
    disable_afc: bool,
    wrist_media: list[dict[str, Any]],
    primary_media: list[dict[str, Any]] | None = None,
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
                primary_media=primary_media or [],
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
    primary_media: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import base64

    from core.ensemble.cost import compute_cost

    system_prompt = (
        "You are a factual reviewer for robot manipulation segment annotations.\n"
        "\n"
        "## Visual Evidence\n"
        "You are provided with camera images as your primary evidence source.\n"
        "\n"
        "### Wrist Camera Images (PRIMARY -- Gripper Ground Truth)\n"
        "Mounted on the robot's end-effectors. These show definitive evidence of:\n"
        "- Gripper state: open, closed, or partially closed\n"
        "- Object contact: whether the gripper is touching/holding an object\n"
        "- Object identity: which object is in or near the gripper\n"
        "- Grasp quality: firm hold vs barely touching vs no contact\n"
        "\n"
        "For each segment, use wrist images to verify:\n"
        "1. Does the gripper state match what the narration claims?\n"
        "2. Is an object visible in/near the gripper during claimed transport?\n"
        "3. Does a claimed release show the gripper opening?\n"
        "4. For idle/return_home -- is the gripper empty and disengaged?\n"
        "\n"
        "### Overhead Camera Images (SPATIAL CONTEXT)\n"
        "Third-person view of the workspace providing:\n"
        "- Arm positions relative to objects\n"
        "- Which arm is reaching toward which object\n"
        "- Transport direction and placement targets\n"
        "- Scene state changes between segments\n"
        "\n"
        "## Review Protocol\n"
        "1. Check wrist images first -- they are ground truth for gripper state.\n"
        "2. Cross-reference overhead images for spatial context.\n"
        "3. Compare visual evidence against VLM text annotations and proprioceptive data.\n"
        "4. When wrist evidence conflicts with text descriptions, trust the wrist camera.\n"
        "5. If no wrist images are available for a segment, use overhead + text evidence "
        "but set confidence lower.\n"
        "\n"
        "Hard requirements:\n"
        "- One output object per target segment_id.\n"
        "- Verdict: ok, inconsistent, or uncertain.\n"
        "- Issue types: gripper_state_mismatch, no_contact_visible, wrong_object, "
        "label_narration_mismatch, temporal_conflict, weak_evidence, spatial_mismatch.\n"
        "- In your note, reference specific visual evidence "
        '(e.g. "wrist at t=2.3s shows open gripper").\n'
        "- Confidence: 0.9+ when wrist clearly confirms, 0.6-0.8 with some ambiguity, "
        "below 0.5 when visual evidence contradicts or is absent."
    )

    has_images = bool(wrist_media) or bool(primary_media)
    grouped = _group_media_by_segment(wrist_media or [], primary_media or [])

    # Build user content: preamble, per-segment image blocks, JSON payload, output instruction.
    user_content: list[dict[str, Any]] = []

    preamble_lines = []
    if has_images:
        preamble_lines.append(
            "Camera images are grouped by segment below. "
            "Use them as your primary evidence source."
        )
        preamble_lines.append("")
    user_content.append({"type": "text", "text": "\n".join(preamble_lines) if preamble_lines else ""})

    # Per-segment image blocks.
    for seg_id in grouped:
        seg_items = grouped[seg_id]
        # Find segment time range from payload targets.
        time_range = ""
        for target in payload.get("targets") or []:
            if str(target.get("segment_id") or "") == seg_id:
                tr = target.get("time_range_seconds") or []
                if len(tr) >= 2:
                    time_range = f" ({tr[0]:.2f}s – {tr[1]:.2f}s)"
                break
        user_content.append(
            {"type": "text", "text": f"--- Segment {seg_id}{time_range} ---"}
        )
        for item in seg_items:
            kind = item["kind"]
            frame_index = int(item.get("frame_index", 0) or 0)
            seconds = float(item.get("seconds", 0.0) or 0.0)
            if kind == "wrist":
                arm = str(item.get("arm") or "")
                label = f"[WRIST segment={seg_id} arm={arm} frame={frame_index} t={seconds:.2f}s]"
            else:
                label = f"[OVERHEAD segment={seg_id} frame={frame_index} t={seconds:.2f}s]"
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

    # JSON payload (text evidence).
    payload_lines = [
        "Review payload JSON:",
        json.dumps(payload, ensure_ascii=True, separators=(",", ":")),
        "",
        "Output a JSON object with a 'reviews' array containing one entry per target segment.",
    ]
    user_content.append({"type": "text", "text": "\n".join(payload_lines)})

    # Remove empty leading text block if no preamble.
    if user_content and user_content[0].get("text") == "":
        user_content.pop(0)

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
                                "verdict": {"type": "string"},
                                "confidence": {"type": "number"},
                                "issues": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                },
                                "note": {"type": "string"},
                            },
                            "required": [
                                "segment_id",
                                "verdict",
                                "confidence",
                                "issues",
                                "note",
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

    response = await client.messages.create(
        model=model_id,
        max_tokens=_factual_max_output_tokens(payload),
        system=system_prompt,
        messages=[{"role": "user", "content": user_content}],
        output_config=output_config,
    )

    raw_text = _extract_text_from_claude_message(response)
    try:
        parsed = json.loads(raw_text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise RuntimeError(f"Factual review JSON parse error: {exc}") from exc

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
    clean: list[dict[str, Any]] = []
    for item in data:
        seg_id = str(item.get("segment_id") or "").strip()
        if not seg_id or seg_id not in valid_ids:
            continue
        clean.append({
            "segment_id": seg_id,
            "verdict": str(item.get("verdict") or "").strip().lower(),
            "confidence": _safe_confidence(item.get("confidence"), default=0.0),
            "issues": [str(x) for x in (item.get("issues") or []) if str(x).strip()],
            "note": str(item.get("note") or "").strip(),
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
    from core.ensemble.cost import CLAUDE_MODEL_ID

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


def _max_segments_per_request(config: PipelineConfig | None) -> int:
    if config is None:
        return 20
    return max(
        1,
        int(getattr(config, "narration_factual_review_max_segments", 20) or 20),
    )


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


def _wrist_event_window_frames(config: PipelineConfig | None) -> int:
    if config is None:
        return 12
    return max(
        1,
        int(getattr(config, "narration_factual_review_wrist_event_window_frames", 12) or 12),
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


def _resolve_primary_camera(episode_video_paths: dict[str, str]) -> str | None:
    """Return the best third-person camera video path, or None."""
    from core.ensemble.prompt_builder import _is_third_person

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

    extracted = _extract_video_frames_as_jpeg(
        video_path=primary_video_path,
        frame_indices=sorted(all_frame_indices),
        max_size=max_size,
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


def _uncertain_flag_threshold(config: PipelineConfig | None) -> float:
    if config is None:
        return 0.55
    return _safe_confidence(
        getattr(config, "narration_factual_review_uncertain_flag_threshold", 0.55),
        default=0.55,
    )
