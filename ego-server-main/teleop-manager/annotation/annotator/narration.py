"""LLM-synthesized narration and label assignment per segment.

    Converts boundary candidates into temporal segments and assigns:
    - A shared narration synthesized by a text-only Gemini model
      from all VLM descriptions in the segment
- A segment/arm label choice from the same synthesis context
- Confidence and review flags based on boundary tier quality

Falls back to best-model midpoint selection if LLM synthesis fails.
"""

from __future__ import annotations

import os
import asyncio
import json
import logging
import re
from collections import Counter
from typing import Any

from annotator.schemas import ArmConfig, FrameAnnotation, PipelineConfig, seconds_to_frames

logger = logging.getLogger(__name__)
_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


async def narrate_segments(
    boundaries: list[dict],
    per_vlm_annotations: dict[str, list[FrameAnnotation]],
    vocabulary_labels: list[str],
    total_frames: int,
    episode_fps: float,
    arm_config: ArmConfig | None = None,
    config: PipelineConfig | None = None,
    task_context: dict | None = None,
    return_report: bool = False,
    proprio_events: list | None = None,
    per_arm_motion_phases: dict[str, list] | None = None,
    episode_summaries: dict[str, str] | None = None,
) -> list[dict] | tuple[list[dict], dict[str, Any]]:
    """Convert boundaries to segments and assign narration + labels.

    Parameters
    ----------
    boundaries:
        Sorted list of boundary dicts from ``detect_boundaries_with_confidence``.
        Each has ``frame_index``, ``confidence``, ``tier``, ``cost_reduction``,
        ``voters``, ``voter_count``, ``contradiction``, ``contradicting_vlms``.
    per_vlm_annotations:
        ``{vlm_name: [FrameAnnotation, ...]}`` -- all VLMs describe the same
        common grid frames.
    vocabulary_labels:
        List of valid action labels from the task vocabulary, used by synthesis.
    total_frames:
        Total frame count of the episode.
    episode_fps:
        Frames per second of the episode.

    Returns
    -------
    list[dict] | tuple[list[dict], dict[str, Any]]
        By default returns segments. When ``return_report=True``, also returns
        a synthesis usage/cost report.
    """
    # ------------------------------------------------------------------
    # 0. Scored boundary pruning
    # ------------------------------------------------------------------
    min_seg_frames = seconds_to_frames(
        config.min_segment_seconds if config else 0.5,
        episode_fps,
    )
    boundaries = _prune_weak_boundaries(
        boundaries,
        episode_fps=episode_fps,
        total_frames=total_frames,
        proprio_events=proprio_events or [],
        per_arm_motion_phases=per_arm_motion_phases,
        min_segment_frames=min_seg_frames,
        config=config,
    )

    # ------------------------------------------------------------------
    # 1. Convert boundaries to segments
    # ------------------------------------------------------------------
    segments_ranges = _boundaries_to_segments(boundaries, total_frames)

    # ------------------------------------------------------------------
    # 1b. Semantic short-segment merging
    # ------------------------------------------------------------------
    segments_ranges, boundaries = _merge_short_segments(
        segments_ranges,
        boundaries,
        min_frames=min_seg_frames,
        proprio_events=proprio_events or [],
        per_arm_motion_phases=per_arm_motion_phases,
        config=config,
    )

    # ------------------------------------------------------------------
    # 2. Narrate each segment
    # ------------------------------------------------------------------
    from annotator.cost import GEMINI_FLASH_MODEL_ID

    vm_threshold = config.vocab_mapping_threshold if config else 0.75
    synthesis_model = (
        config.narration_synthesis_model if config else GEMINI_FLASH_MODEL_ID
    )
    synthesis_report: dict[str, Any] = {
        "version": 1,
        "model": synthesis_model,
        "segments_total": len(segments_ranges),
        "attempted_requests": 0,
        "successful_requests": 0,
        "failed_requests": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_usd": 0.0,
    }
    seg_data: list[dict] = []
    synthesis_max_concurrency = max(
        1,
        int(
            config.narration_synthesis_max_concurrency
            if config
            else 4
        ),
    )

    for seg_idx, (start_frame, end_frame) in enumerate(segments_ranges):
        # Determine bounding boundaries
        start_boundary = boundaries[seg_idx - 1] if seg_idx > 0 else None
        end_boundary = boundaries[seg_idx] if seg_idx < len(boundaries) else None

        # Collect per-VLM annotations within this segment
        vlm_annotations_in_seg: dict[str, list[FrameAnnotation]] = {}
        for vlm_name, annotations in per_vlm_annotations.items():
            in_range = [
                a for a in annotations
                if start_frame <= a.frame_index <= end_frame
            ]
            if in_range:
                vlm_annotations_in_seg[vlm_name] = in_range

        per_vlm_labels = _per_vlm_arm_labels(vlm_annotations_in_seg, arm_config)

        # Collect synthesis inputs for this segment
        seg_data.append({
            "seg_idx": seg_idx,
            "start_frame": start_frame,
            "end_frame": end_frame,
            "vlm_annotations_in_seg": vlm_annotations_in_seg,
            "start_boundary": start_boundary,
            "end_boundary": end_boundary,
            "per_vlm_labels": per_vlm_labels,
        })

    # ------------------------------------------------------------------
    # 2b. Precompute temporal context (prior summary + proprio hints)
    # ------------------------------------------------------------------
    for i, sd in enumerate(seg_data):
        if i == 0:
            sd["prior_summary"] = None
        else:
            sd["prior_summary"] = _summarize_prior_segment(
                seg_data[i - 1]["vlm_annotations_in_seg"],
            )
        if i < len(seg_data) - 1:
            sd["next_summary"] = _summarize_next_segment(
                seg_data[i + 1]["vlm_annotations_in_seg"],
            )
        else:
            sd["next_summary"] = None
        sd["proprio_hints"] = _collect_proprio_hints(
            sd["start_frame"], sd["end_frame"], proprio_events or [],
        )
        sd["motion_phase_hints"] = _collect_motion_phase_hints(
            sd["start_frame"], sd["end_frame"], per_arm_motion_phases,
        )

    # ------------------------------------------------------------------
    # 3. Synthesize narrations via LLM (concurrent)
    # ------------------------------------------------------------------
    shared_client: Any | None = None
    api_key = os.getenv("GEMINI_API_KEY")
    if api_key:
        try:
            from google import genai

            shared_client = genai.Client(api_key=api_key)
        except Exception as exc:
            logger.warning(
                "Failed to initialize shared Gemini synthesis client: %s",
                exc,
            )

    synthesis_sem = asyncio.Semaphore(synthesis_max_concurrency)

    total_segments = len(seg_data)

    async def _run_segment_synthesis(sd: dict[str, Any]) -> tuple[dict[str, Any], str, dict[str, Any]]:
        async with synthesis_sem:
            return await _synthesize_narration(
                sd["vlm_annotations_in_seg"],
                sd["start_frame"],
                sd["end_frame"],
                sd["start_boundary"],
                sd["end_boundary"],
                vocabulary_labels=vocabulary_labels,
                arm_config=arm_config,
                task_context=task_context,
                config=config,
                client=shared_client,
                prior_summary=sd.get("prior_summary"),
                next_summary=sd.get("next_summary"),
                proprio_hints=sd.get("proprio_hints"),
                motion_phase_hints=sd.get("motion_phase_hints"),
                episode_summaries=episode_summaries,
                segment_position=(sd["seg_idx"] + 1, total_segments),
            )

    synthesis_tasks = [_run_segment_synthesis(sd) for sd in seg_data]

    narrations = await asyncio.gather(*synthesis_tasks, return_exceptions=True)

    # ------------------------------------------------------------------
    # 4. Assemble final segments
    # ------------------------------------------------------------------
    result: list[dict] = []

    for sd, narration_result in zip(seg_data, narrations):
        start_frame = sd["start_frame"]
        end_frame = sd["end_frame"]
        start_boundary = sd["start_boundary"]
        end_boundary = sd["end_boundary"]

        # Handle synthesis failures gracefully
        if isinstance(narration_result, Exception):
            synthesis_report["attempted_requests"] += 1
            synthesis_report["failed_requests"] += 1
            logger.warning(
                "Narration synthesis failed for segment %d (frames %d-%d): %s. "
                "Falling back to best-model selection.",
                sd["seg_idx"], start_frame, end_frame, narration_result,
            )
            narration, narrator_vlm = _select_best_narration(
                sd["vlm_annotations_in_seg"],
                start_frame, end_frame,
                start_boundary, end_boundary,
            )
            segment_label = "other"
            arm_actions = _default_fallback_arm_actions(arm_config)
        else:
            synthesis_payload, narrator_vlm = narration_result[0], narration_result[1]
            usage = narration_result[2] if len(narration_result) >= 3 else {}
            if isinstance(usage, dict):
                billed = bool(usage.get("billed", False))
                if billed:
                    synthesis_report["attempted_requests"] += 1
                    synthesis_report["successful_requests"] += 1
                    synthesis_report["input_tokens"] += int(usage.get("input_tokens", 0) or 0)
                    synthesis_report["output_tokens"] += int(usage.get("output_tokens", 0) or 0)
                    synthesis_report["cost_usd"] += float(usage.get("cost_usd", 0.0) or 0.0)
                    usage_model = str(usage.get("model_id") or "").strip()
                    if usage_model:
                        synthesis_report["model"] = usage_model

            narration = str(synthesis_payload.get("narration", "") or "").strip()
            if not narration:
                narration, narrator_vlm = _select_best_narration(
                    sd["vlm_annotations_in_seg"],
                    start_frame, end_frame,
                    start_boundary, end_boundary,
                )

            arm_actions = _arm_actions_from_synthesis_payload(
                synthesis_payload=synthesis_payload,
                arm_config=arm_config,
                vocabulary_labels=vocabulary_labels,
                vocab_threshold=vm_threshold,
            )
            # Derive the segment label from synthesized per-arm observations.
            segment_label_raw = _segment_label_from_arm_actions(
                arm_actions,
                arm_config,
            )
            segment_label = _resolve_label_to_vocabulary(
                segment_label_raw,
                vocabulary_labels,
                vm_threshold,
                force=False,
            )

        # Boundary confidence and tier
        start_conf = start_boundary["confidence"] if start_boundary else 1.0
        end_conf = end_boundary["confidence"] if end_boundary else 1.0
        boundary_confidence = min(start_conf, end_conf)

        boundary_tier_start = start_boundary["tier"] if start_boundary else None
        boundary_tier_end = end_boundary["tier"] if end_boundary else None

        # Needs review if either bounding boundary is candidate or weak
        needs_review = False
        if boundary_tier_start in ("candidate", "weak"):
            needs_review = True
        if boundary_tier_end in ("candidate", "weak"):
            needs_review = True
        result.append({
            "start_frame": start_frame,
            "end_frame": end_frame,
            "start_seconds": round(start_frame / episode_fps, 3),
            "end_seconds": round(end_frame / episode_fps, 3),
            "label": segment_label,
            "label_text": segment_label,
            "confidence": round(boundary_confidence, 4),
            "narration": narration,
            "narrator_vlm": narrator_vlm,
            "boundary_confidence": round(boundary_confidence, 4),
            "boundary_tier_start": boundary_tier_start,
            "boundary_tier_end": boundary_tier_end,
            "needs_review": needs_review,
            "per_vlm_labels": sd["per_vlm_labels"],
            "arm_actions": arm_actions,
            # Arm disagreement is not treated as a review signal in bimanual episodes.
            "arm_disagreement": False,
        })

    synthesis_report["cost_usd"] = round(float(synthesis_report["cost_usd"]), 6)
    if return_report:
        return result, synthesis_report
    return result


# ======================================================================
# Internal helpers
# ======================================================================


def _boundaries_to_segments(
    boundaries: list[dict],
    total_frames: int,
) -> list[tuple[int, int]]:
    """Convert boundary frame indices to (start_frame, end_frame) segment ranges.

    Segment 0: [0, boundary[0].frame_index - 1]
    Segment i: [boundary[i-1].frame_index, boundary[i].frame_index - 1]
    Last segment: [final_boundary.frame_index, total_frames - 1]

    If no boundaries, returns a single segment spanning the entire episode.
    """
    if not boundaries:
        return [(0, total_frames - 1)]

    segments: list[tuple[int, int]] = []

    # First segment: frame 0 to first boundary - 1
    segments.append((0, boundaries[0]["frame_index"] - 1))

    # Middle segments
    for i in range(1, len(boundaries)):
        segments.append((
            boundaries[i - 1]["frame_index"],
            boundaries[i]["frame_index"] - 1,
        ))

    # Last segment: final boundary to end
    segments.append((boundaries[-1]["frame_index"], total_frames - 1))

    return segments


# ======================================================================
# Scored boundary pruning
# ======================================================================

def _prune_weak_boundaries(
    boundaries: list[dict],
    *,
    episode_fps: float,
    total_frames: int,
    proprio_events: list,
    per_arm_motion_phases: dict[str, list] | None,
    min_segment_frames: int,
    config: PipelineConfig | None = None,
) -> list[dict]:
    """Remove boundaries with high prune scores (weak + non-distinctive).

    Preserves single-voter boundaries that mark genuine transitions
    (e.g. a gripper event nearby).
    """
    if not boundaries:
        return boundaries

    if config is None:
        config = PipelineConfig()

    kept: list[dict] = []
    window_k = max(min_segment_frames, int(episode_fps * 0.5))
    pw = config.prune_weights

    for bdry in boundaries:
        tier = str(bdry.get("tier") or "weak")
        voter_count = int(bdry.get("voter_count", 0) or 0)
        frame_idx = int(bdry.get("frame_index", 0) or 0)

        # Tier weakness
        tier_weakness = {"weak": 1.0, "candidate": 0.5, "likely": 0.0, "confirmed": 0.0}.get(
            tier, 0.5
        )

        # Voter isolation
        if voter_count <= 1:
            voter_isolation = 1.0
        elif voter_count == 2:
            voter_isolation = 0.3
        else:
            voter_isolation = 0.0

        # Local distinctiveness: compare motion/event profiles around boundary
        local_distinctiveness = _compute_local_distinctiveness(
            frame_idx,
            window_k=window_k,
            total_frames=total_frames,
            proprio_events=proprio_events,
            per_arm_motion_phases=per_arm_motion_phases,
            config=config,
        )

        prune_score = (
            pw["tier_weakness"] * tier_weakness
            + pw["voter_isolation"] * voter_isolation
            + pw["local_distinctiveness"] * local_distinctiveness
        )

        if prune_score < config.prune_score_threshold:
            kept.append(bdry)
        else:
            logger.debug(
                "Pruned boundary at frame %d (tier=%s, voters=%d, prune_score=%.2f)",
                frame_idx, tier, voter_count, prune_score,
            )

    return kept


def _compute_local_distinctiveness(
    frame_idx: int,
    *,
    window_k: int,
    total_frames: int,
    proprio_events: list,
    per_arm_motion_phases: dict[str, list] | None,
    config: PipelineConfig | None = None,
) -> float:
    """Compute how redundant a boundary is based on local motion/event profiles.

    Returns 0.0 (highly distinctive, keep) to 1.0 (redundant, prune-candidate).
    """
    if config is None:
        config = PipelineConfig()

    left_start = max(0, frame_idx - window_k)
    left_end = frame_idx
    right_start = frame_idx
    right_end = min(total_frames, frame_idx + window_k)

    # Check for gripper or velocity events near the boundary
    half_k = window_k // 2
    nearby_events = [
        e for e in proprio_events
        if hasattr(e, "frame_index")
        and abs(getattr(e, "frame_index", -1) - frame_idx) <= half_k
        and getattr(e, "event_type", "") in (
            "gripper_close", "gripper_open", "velocity_onset", "velocity_zero"
        )
    ]

    if nearby_events:
        # Boundary near a real transition — low distinctiveness score (= keep it)
        return config.prune_distinctiveness_near_event

    # Check if both windows have the same motion phase for all arms
    if per_arm_motion_phases:
        same_phase_count = 0
        total_arms = 0
        for arm_name, phases in per_arm_motion_phases.items():
            total_arms += 1
            left_phase = _dominant_phase_in_range(phases, left_start, left_end)
            right_phase = _dominant_phase_in_range(phases, right_start, right_end)
            if left_phase and right_phase and left_phase == right_phase:
                same_phase_count += 1

        if total_arms > 0 and same_phase_count == total_arms:
            # All arms in same phase on both sides — boundary is redundant
            return config.prune_distinctiveness_same_phase

    # Default: moderate distinctiveness
    return config.prune_distinctiveness_default


def _dominant_phase_in_range(
    phases: list,
    start_frame: int,
    end_frame: int,
) -> str | None:
    """Find the dominant motion phase label in a frame range."""
    if not phases:
        return None

    best_overlap = 0
    best_name = None
    for phase in phases:
        if hasattr(phase, "start_frame"):
            p_start = phase.start_frame
            p_end = phase.end_frame
            p_name = phase.name
        elif isinstance(phase, dict):
            p_start = int(phase.get("start_frame", 0) or 0)
            p_end = int(phase.get("end_frame", 0) or 0)
            p_name = str(phase.get("name") or "")
        else:
            continue

        overlap_start = max(p_start, start_frame)
        overlap_end = min(p_end, end_frame)
        overlap = max(0, overlap_end - overlap_start)
        if overlap > best_overlap:
            best_overlap = overlap
            best_name = p_name

    return best_name


# ======================================================================
# Semantic short-segment merging
# ======================================================================


def _merge_short_segments(
    segment_ranges: list[tuple[int, int]],
    boundaries: list[dict],
    min_frames: int,
    proprio_events: list,
    per_arm_motion_phases: dict[str, list] | None,
    config: PipelineConfig | None = None,
) -> tuple[list[tuple[int, int]], list[dict]]:
    """Merge segments shorter than min_frames into their most-similar neighbor.

    Preserves segments with unique event signatures even if short.
    Returns (merged_ranges, merged_boundaries).
    """
    if len(segment_ranges) <= 1:
        return segment_ranges, boundaries

    if config is None:
        config = PipelineConfig()

    # Build working lists (we'll iterate until stable)
    ranges = list(segment_ranges)
    bdries = list(boundaries)
    changed = True

    while changed:
        changed = False
        i = 0
        while i < len(ranges):
            start, end = ranges[i]
            seg_len = end - start + 1
            if seg_len >= min_frames or len(ranges) <= 1:
                i += 1
                continue

            # Check if segment has a unique event
            seg_events = [
                e for e in proprio_events
                if hasattr(e, "frame_index")
                and start <= getattr(e, "frame_index", -1) <= end
                and getattr(e, "event_type", "") in (
                    "gripper_close", "gripper_open", "velocity_onset", "velocity_zero"
                )
            ]

            # Get neighbor event types for uniqueness check
            prev_events = set()
            next_events = set()
            if i > 0:
                ps, pe = ranges[i - 1]
                prev_events = {
                    getattr(e, "event_type", "")
                    for e in proprio_events
                    if hasattr(e, "frame_index")
                    and ps <= getattr(e, "frame_index", -1) <= pe
                }
            if i < len(ranges) - 1:
                ns, ne = ranges[i + 1]
                next_events = {
                    getattr(e, "event_type", "")
                    for e in proprio_events
                    if hasattr(e, "frame_index")
                    and ns <= getattr(e, "frame_index", -1) <= ne
                }

            seg_event_types = {getattr(e, "event_type", "") for e in seg_events}
            has_unique_event = bool(
                seg_event_types - prev_events - next_events
            )

            # Compute merge scores
            backward_score = 0.0
            forward_score = 0.0

            if i > 0:
                backward_score = _merge_score(
                    ranges[i - 1], ranges[i],
                    bdries[i - 1] if i - 1 < len(bdries) else None,
                    per_arm_motion_phases,
                    prev_events, seg_event_types,
                    config=config,
                )

            if i < len(ranges) - 1:
                forward_score = _merge_score(
                    ranges[i], ranges[i + 1],
                    bdries[i] if i < len(bdries) else None,
                    per_arm_motion_phases,
                    seg_event_types, next_events,
                    config=config,
                )

            # If unique event and both merge scores low, keep the segment
            if has_unique_event and max(backward_score, forward_score) < config.merge_uniqueness_threshold:
                i += 1
                continue

            # Merge into the direction with higher score
            if backward_score >= forward_score and i > 0:
                # Merge into previous
                ps, _ = ranges[i - 1]
                _, ce = ranges[i]
                ranges[i - 1] = (ps, ce)
                ranges.pop(i)
                if i - 1 < len(bdries):
                    bdries.pop(i - 1)
                changed = True
                # Don't increment i — re-check new segment at same position
            elif i < len(ranges) - 1:
                # Merge into next
                cs, _ = ranges[i]
                _, ne = ranges[i + 1]
                ranges[i + 1] = (cs, ne)
                ranges.pop(i)
                if i < len(bdries):
                    bdries.pop(i)
                changed = True
            else:
                i += 1

    return ranges, bdries


def _merge_score(
    seg_a: tuple[int, int],
    seg_b: tuple[int, int],
    boundary: dict | None,
    per_arm_motion_phases: dict[str, list] | None,
    events_a: set[str],
    events_b: set[str],
    config: PipelineConfig | None = None,
) -> float:
    """Score how suitable a merge across the boundary between seg_a and seg_b is.

    Higher score = more suitable for merging.
    """
    if config is None:
        config = PipelineConfig()
    mw = config.merge_weights

    # 1. Boundary weakness (weaker = more mergeable)
    if boundary is not None:
        conf = float(boundary.get("confidence", 0.5) or 0.5)
        boundary_weakness = 1.0 - conf
    else:
        boundary_weakness = 0.5

    # 2. Motion similarity
    motion_similarity = 0.5  # default
    if per_arm_motion_phases:
        same_count = 0
        total_arms = 0
        for arm_name, phases in per_arm_motion_phases.items():
            total_arms += 1
            phase_a = _dominant_phase_in_range(phases, seg_a[0], seg_a[1])
            phase_b = _dominant_phase_in_range(phases, seg_b[0], seg_b[1])
            if phase_a and phase_b and phase_a == phase_b:
                same_count += 1
        if total_arms > 0:
            motion_similarity = same_count / total_arms

    # 3. Event similarity (Jaccard-like)
    if events_a or events_b:
        intersection = len(events_a & events_b)
        union = len(events_a | events_b)
        event_similarity = intersection / union if union > 0 else 0.0
    else:
        event_similarity = 1.0  # both empty = similar

    return (
        mw["boundary_weakness"] * boundary_weakness
        + mw["motion_similarity"] * motion_similarity
        + mw["event_similarity"] * event_similarity
    )


def _select_best_narration(
    vlm_annotations_in_seg: dict[str, list[FrameAnnotation]],
    start_frame: int,
    end_frame: int,
    start_boundary: dict | None,
    end_boundary: dict | None,
) -> tuple[str, str]:
    """Select the best narration via highest-confidence VLM boundary contribution.

    Returns (narration_text, narrator_vlm_name).
    """
    if not vlm_annotations_in_seg:
        return "(no VLM annotations in this segment)", "none"

    midpoint = (start_frame + end_frame) / 2

    # Determine which VLM contributed highest confidence to adjacent boundaries
    boundary_voters: dict[str, float] = {}
    for b in [start_boundary, end_boundary]:
        if b is None:
            continue
        for voter in b.get("voters", []):
            if voter not in boundary_voters:
                boundary_voters[voter] = b["cost_reduction"]
            else:
                boundary_voters[voter] = max(boundary_voters[voter], b["cost_reduction"])

    # Select narrator VLM
    best_vlm: str | None = None

    if boundary_voters:
        # Pick VLM with highest cost_reduction among boundary voters
        # that also has annotations in this segment
        candidates = [
            (vlm, cr)
            for vlm, cr in boundary_voters.items()
            if vlm in vlm_annotations_in_seg
        ]
        if candidates:
            best_vlm = max(candidates, key=lambda x: x[1])[0]

    if best_vlm is None:
        # Fallback: VLM with the most annotations in this segment
        best_vlm = max(
            vlm_annotations_in_seg,
            key=lambda v: len(vlm_annotations_in_seg[v]),
        )

    # Pick description from frame closest to segment midpoint
    annotations = vlm_annotations_in_seg[best_vlm]
    closest = min(annotations, key=lambda a: abs(a.frame_index - midpoint))

    return closest.description, best_vlm


def _default_fallback_arm_actions(
    arm_config: ArmConfig | None,
) -> dict[str, dict[str, object]]:
    """Neutral fallback labels when synthesis fails."""
    arms = arm_config.arms if arm_config else ["single"]
    return {
        arm_name: {"label": "other"}
        for arm_name in arms
    }


_PROPRIO_HINT_EVENT_TYPES = {"gripper_close", "gripper_open", "return_home", "velocity_onset", "velocity_zero"}


def _summarize_prior_segment(
    vlm_annotations_in_seg: dict[str, list[FrameAnnotation]],
) -> str | None:
    """Return a multi-frame summary from the previous segment's latest annotations.

    Collects annotations from all VLMs, deduplicates by ``frame_index``
    (keeping the longest description per frame), takes the last 2-3 unique
    frames sorted by index, and joins with ``" -> "``.  Total is capped at
    ~300 chars, truncating the earliest descriptions first when over budget.
    Returns ``None`` if the segment has no annotations.
    """
    # Dedup by frame_index: keep longest description per frame
    best_per_frame: dict[int, str] = {}
    for annotations in vlm_annotations_in_seg.values():
        for ann in annotations:
            desc = (ann.description or "").strip()
            if not desc:
                continue
            existing = best_per_frame.get(ann.frame_index, "")
            if len(desc) > len(existing):
                best_per_frame[ann.frame_index] = desc

    if not best_per_frame:
        return None

    # Sort by frame_index, take last 3 unique frames
    sorted_frames = sorted(best_per_frame.keys())
    tail_frames = sorted_frames[-3:]
    descs = [best_per_frame[fi] for fi in tail_frames]

    # Cap total at ~300 chars, truncating earliest descriptions first
    max_total = 300
    joined = " -> ".join(descs)
    while len(joined) > max_total and len(descs) > 1:
        # Truncate the earliest description
        descs[0] = descs[0][:max(20, len(descs[0]) - (len(joined) - max_total))] + "..."
        joined = " -> ".join(descs)
        # If still over budget after truncation, drop the earliest
        if len(joined) > max_total:
            descs.pop(0)
            joined = " -> ".join(descs)

    if len(joined) > max_total:
        joined = joined[:max_total - 3] + "..."

    return joined


def _summarize_next_segment(
    vlm_annotations_in_seg: dict[str, list[FrameAnnotation]],
) -> str | None:
    """Return a 1-line summary from the next segment's earliest VLM annotation.

    Picks the annotation with the lowest ``frame_index`` across all VLMs
    (the first observation provides lookahead context for the current segment).
    Deduplicates by ``frame_index``, keeping the longest description.
    Returns ``None`` if the segment has no annotations.
    """
    best_per_frame: dict[int, str] = {}
    for annotations in vlm_annotations_in_seg.values():
        for ann in annotations:
            desc = (ann.description or "").strip()
            if not desc:
                continue
            existing = best_per_frame.get(ann.frame_index, "")
            if len(desc) > len(existing):
                best_per_frame[ann.frame_index] = desc

    if not best_per_frame:
        return None

    # Take the earliest frame
    earliest_frame = min(best_per_frame.keys())
    desc = best_per_frame[earliest_frame]
    if len(desc) > 150:
        desc = desc[:147] + "..."
    return desc


def _collect_proprio_hints(
    start_frame: int,
    end_frame: int,
    proprio_events: list,
) -> str | None:
    """Summarize proprioceptive events within a segment's frame range.

    All event types (gripper, return_home, velocity) are included to
    provide the synthesis model with the full proprioception signal.

    Returns a comma-separated summary like
    ``"return_home (left), gripper_open (right)"`` or ``None`` if empty.
    """
    hits: list[str] = []
    for ev in proprio_events:
        etype = getattr(ev, "event_type", "") or ""
        if etype not in _PROPRIO_HINT_EVENT_TYPES:
            continue
        ev_frame = getattr(ev, "frame_index", -1)
        if ev_frame < start_frame or ev_frame > end_frame:
            continue
        arm = getattr(ev, "arm", "") or ""
        hits.append(f"{etype} ({arm})" if arm else etype)
    return ", ".join(hits) if hits else None


def _collect_motion_phase_hints(
    start_frame: int,
    end_frame: int,
    per_arm_motion_phases: dict[str, list] | None,
) -> str | None:
    """Summarize per-arm motion phases within a segment's frame range.

    Uses ``_dominant_phase_in_range`` to find the dominant phase per arm,
    then returns a summary like ``"left=moving, right=still"`` or ``None``
    if no phase data is available.
    """
    if not per_arm_motion_phases:
        return None
    parts: list[str] = []
    for arm_name in sorted(per_arm_motion_phases):
        phase = _dominant_phase_in_range(
            per_arm_motion_phases[arm_name], start_frame, end_frame,
        )
        if phase:
            parts.append(f"{arm_name}={phase}")
    return ", ".join(parts) if parts else None


def _build_observation_matrix(
    vlm_annotations_in_seg: dict[str, list[FrameAnnotation]],
) -> list[dict[str, Any]]:
    """Build a frame-aligned, side-by-side observation matrix for synthesis."""
    if not vlm_annotations_in_seg:
        return []

    model_names = sorted(vlm_annotations_in_seg.keys())
    by_frame: dict[int, dict[str, dict[str, str]]] = {}

    for vlm_name, annotations in vlm_annotations_in_seg.items():
        for ann in annotations:
            desc = str(ann.description or "").strip()
            arm_descs = ann.arm_descriptions or {}
            left_desc = str(arm_descs.get("left", "") or "").strip()
            right_desc = str(arm_descs.get("right", "") or "").strip()
            single_desc = str(arm_descs.get("single", "") or "").strip()

            if not (desc or left_desc or right_desc or single_desc):
                continue

            frame_bucket = by_frame.setdefault(ann.frame_index, {})
            frame_bucket[vlm_name] = {
                "description": desc,
                "left_arm_description": left_desc,
                "right_arm_description": right_desc,
                "single_arm_description": single_desc,
            }

    matrix: list[dict[str, Any]] = []
    for frame_index in sorted(by_frame.keys()):
        row_models: dict[str, dict[str, Any]] = {}
        for model_name in model_names:
            model_obs = by_frame[frame_index].get(model_name)
            if model_obs is None:
                row_models[model_name] = {
                    "present": False,
                    "description": "",
                    "left_arm_description": "",
                    "right_arm_description": "",
                    "single_arm_description": "",
                }
            else:
                row_models[model_name] = {
                    "present": True,
                    **model_obs,
                }
        matrix.append({
            "frame_index": frame_index,
            "models": row_models,
        })

    return matrix


async def _synthesize_narration(
    vlm_annotations_in_seg: dict[str, list[FrameAnnotation]],
    start_frame: int,
    end_frame: int,
    start_boundary: dict | None,
    end_boundary: dict | None,
    *,
    vocabulary_labels: list[str],
    arm_config: ArmConfig | None,
    task_context: dict | None = None,
    config: PipelineConfig | None = None,
    client: Any | None = None,
    max_retries: int = 3,
    prior_summary: str | None = None,
    next_summary: str | None = None,
    proprio_hints: str | None = None,
    motion_phase_hints: str | None = None,
    episode_summaries: dict[str, str] | None = None,
    segment_position: tuple[int, int] | None = None,
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """Synthesize a concise narration using the configured Gemini model.

    Falls back to midpoint selection if no observations are available.
    """
    from annotator.cost import GEMINI_FLASH_MODEL_ID, compute_cost
    from google.genai import types

    model_id = config.narration_synthesis_model if config else GEMINI_FLASH_MODEL_ID

    def _unbilled_usage() -> dict[str, Any]:
        return {
            "model_id": model_id,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "billed": False,
        }

    if not vlm_annotations_in_seg:
        return {
            "narration": "(no VLM annotations in this segment)",
        }, "none", _unbilled_usage()

    observation_matrix = _build_observation_matrix(vlm_annotations_in_seg)
    if not observation_matrix:
        narration, narrator_vlm = _select_best_narration(
            vlm_annotations_in_seg,
            start_frame,
            end_frame,
            start_boundary,
            end_boundary,
        )
        return {
            "narration": narration,
        }, narrator_vlm, _unbilled_usage()

    is_bimanual = arm_config is not None and arm_config.is_bimanual
    prompt_lines = [
        "Given these VLM observations of a robot segment,",
        "produce one concise narration sentence and choose per-arm action labels.",
        "",
        "Style target:",
        "- Keep tense consistent in simple present (or present progressive when motion is ongoing).",
        "- Describe only what is happening in this segment; avoid outcome language like 'successfully completed' unless directly observable now.",
        "- Keep one concise sentence with clear left/right-arm roles when relevant.",
        "",
        "Decision policy:",
        "- Compare all model observations frame-by-frame and choose labels from the strongest repeated evidence across the segment.",
        "",
        "Labeling target:",
        "- Choose per-arm labels from visible actions in this segment.",
        "- Keep labels concise, action-oriented, and stable with the narration wording.",
        "- Prefer vocabulary suggestions when they match; otherwise use concise free-text.",
    ]

    if is_bimanual:
        prompt_lines.append("- For bimanual episodes, set both left_arm_label and right_arm_label.")
    else:
        prompt_lines.append("- For single-arm episodes, set single_arm_label.")

    if vocabulary_labels:
        vocab_text = ", ".join(str(v).strip() for v in vocabulary_labels if str(v).strip())
        if vocab_text:
            prompt_lines.append("")
            prompt_lines.append(f"Vocabulary suggestions: {vocab_text}")

    if task_context:
        task_bits: list[str] = []
        description = (task_context.get("description") or "").strip()
        if description:
            task_bits.append(f"Task description: {description}")
        objects = task_context.get("objects") or []
        if objects:
            task_bits.append(f"Objects: {', '.join(str(o) for o in objects)}")
        if task_bits:
            prompt_lines.append("Task context:")
            prompt_lines.extend(task_bits)

    has_temporal = (
        prior_summary is not None
        or next_summary is not None
        or proprio_hints is not None
        or motion_phase_hints is not None
    )
    if has_temporal:
        prompt_lines.append("")
        prompt_lines.append("Temporal context:")
        if prior_summary is not None:
            prompt_lines.append(f'Previous segment: "{prior_summary}"')
        if next_summary is not None:
            prompt_lines.append(f'Next segment begins with: "{next_summary}"')
        if proprio_hints is not None:
            prompt_lines.append(
                f"Sensor-observed events in this segment: {proprio_hints}"
            )
        if motion_phase_hints is not None:
            prompt_lines.append(
                f"Arm motion state: {motion_phase_hints}"
            )
        prompt_lines.append(
            "Use temporal context alongside visual observations to build a complete picture. "
            "Treat VLM descriptions and sensor data as independent evidence streams with equal weight. "
            "When they agree, state the action with confidence. "
            "When they conflict, note the most likely action considering both sources "
            "without automatically privileging either."
        )
        prompt_lines.append(
            "Action phases follow a natural order: approach -> grasp -> transport -> place -> release -> retract. "
            "Skipping phases requires explicit visual evidence."
        )

    if episode_summaries:
        prompt_lines.append("")
        prompt_lines.append("Episode overviews from VLM ensemble:")
        if segment_position:
            prompt_lines.append(
                f"This is segment {segment_position[0]} of {segment_position[1]}."
            )
        for vlm_name, summary in sorted(episode_summaries.items()):
            if summary.strip():
                prompt_lines.append(f'  {vlm_name}: "{summary}"')
        prompt_lines.append(
            "These overviews describe the full task arc. Use them to frame this segment's "
            "role — name what the action achieves toward the task goal "
            "(e.g. 'positions the cup for pouring' not just 'moves arm forward'). "
            "The observation matrix below is ground truth for this segment; "
            "do not narrate actions that only appear in the overviews but not in the observations."
        )

    prompt_lines.append("Observation matrix (frame-aligned across VLMs):")
    prompt_lines.append(
        "Each row is one frame; compare model observations side-by-side before deciding labels."
    )
    prompt_lines.append(json.dumps(observation_matrix, ensure_ascii=True, separators=(",", ":")))
    prompt_lines.append("")
    prompt_lines.append("Before finalizing, check for consistency and no contradictions.")
    prompt = "\n".join(prompt_lines)

    if client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY not set for narration synthesis")
        from google import genai

        client = genai.Client(api_key=api_key)
    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            response = await client.aio.models.generate_content(
                model=model_id,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema={
                        "type": "OBJECT",
                        "properties": {
                            "narration": {"type": "STRING"},
                            "single_arm_label": {"type": "STRING"},
                            "left_arm_label": {"type": "STRING"},
                            "right_arm_label": {"type": "STRING"},
                        },
                        "required": (
                            ["narration", "left_arm_label", "right_arm_label"]
                            if is_bimanual
                            else ["narration", "single_arm_label"]
                        ),
                    },
                    temperature=config.narration_synthesis_temperature if config else 0.2,
                    max_output_tokens=config.narration_per_segment_max_output_tokens if config else 256,
                ),
            )
            data = _parse_synthesis_response(response)
            narration = str(data.get("narration", "") or "").strip()
            if not narration:
                raise RuntimeError("Gemini synthesis returned empty narration")
            usage = getattr(response, "usage_metadata", None)
            input_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
            output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
            return data, "gemini-flash", {
                "model_id": model_id,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost_usd": round(compute_cost(model_id, input_tokens, output_tokens), 6),
                "billed": True,
            }
        except Exception as exc:
            last_exc = exc
            if attempt >= max_retries:
                break
            backoff = 0.5 * (2 ** (attempt - 1))
            logger.warning(
                "Narration synthesis attempt %d/%d failed: %s (backoff %.1fs)",
                attempt,
                max_retries,
                exc,
                backoff,
            )
            await asyncio.sleep(backoff)

    raise RuntimeError(f"Narration synthesis failed after {max_retries} retries") from last_exc


def _extract_json_object_from_text(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object from raw model text.

    Handles plain JSON and fenced JSON markdown.
    """
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("empty text")
    text = _JSON_FENCE_RE.sub("", text).strip()
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError(f"expected object JSON, got {type(parsed).__name__}")
    return parsed


def _response_debug_meta(response: Any) -> dict[str, Any]:
    """Collect lightweight diagnostics for failed Gemini synthesis parsing."""
    finish_reasons: list[str] = []
    candidate_count = 0
    candidates = getattr(response, "candidates", None) or []
    for cand in candidates:
        candidate_count += 1
        reason = getattr(cand, "finish_reason", None)
        if reason is not None:
            finish_reasons.append(str(reason))
    return {
        "candidate_count": candidate_count,
        "finish_reasons": finish_reasons,
    }


def _parse_synthesis_response(response: Any) -> dict[str, Any]:
    """Parse Gemini synthesis response into a dict payload.

    Prefers structured ``response.parsed`` when available, then falls back to
    raw response text and candidate-part text extraction.
    """
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, dict):
        return parsed
    if parsed is not None:
        if hasattr(parsed, "model_dump"):
            model_dump = parsed.model_dump()
            if isinstance(model_dump, dict):
                return model_dump
        if isinstance(parsed, str):
            try:
                return _extract_json_object_from_text(parsed)
            except Exception:
                pass

    raw_text = (getattr(response, "text", "") or "").strip()
    if raw_text:
        return _extract_json_object_from_text(raw_text)

    # Some responses keep text in candidate parts while ``response.text`` is empty.
    part_texts: list[str] = []
    for cand in getattr(response, "candidates", None) or []:
        content = getattr(cand, "content", None)
        for part in (getattr(content, "parts", None) or []):
            text = getattr(part, "text", None)
            if text:
                part_texts.append(str(text))
    joined = "\n".join(part_texts).strip()
    if joined:
        return _extract_json_object_from_text(joined)

    meta = _response_debug_meta(response)
    raise ValueError(
        "Gemini synthesis returned empty content "
        f"(candidates={meta['candidate_count']}, finish_reasons={meta['finish_reasons']})"
    )


def _arm_actions_from_synthesis_payload(
    synthesis_payload: dict[str, Any],
    arm_config: ArmConfig | None,
    vocabulary_labels: list[str],
    vocab_threshold: float,
) -> dict[str, dict[str, object]]:
    """Build persisted arm_actions from synthesis JSON."""
    is_bimanual = arm_config is not None and arm_config.is_bimanual
    result: dict[str, dict[str, object]] = {}

    if is_bimanual:
        for arm_name in ("left", "right"):
            label_raw = str(synthesis_payload.get(f"{arm_name}_arm_label", "") or "").strip()
            if not label_raw:
                label_raw = "other"
            result[arm_name] = {
                "label": _resolve_label_to_vocabulary(
                    label_raw,
                    vocabulary_labels,
                    vocab_threshold,
                    force=False,
                ),
            }
        return result

    label_raw = str(synthesis_payload.get("single_arm_label", "") or "").strip()
    if not label_raw:
        label_raw = "other"
    result["single"] = {
        "label": _resolve_label_to_vocabulary(
            label_raw,
            vocabulary_labels,
            vocab_threshold,
            force=False,
        ),
    }
    return result


def _per_vlm_arm_labels(
    vlm_annotations_in_seg: dict[str, list[FrameAnnotation]],
    arm_config: ArmConfig | None,
) -> dict[str, str]:
    """Build per-VLM dominant arm-action labels for diagnostics/UI."""
    if not vlm_annotations_in_seg:
        return {}

    is_bimanual = arm_config is not None and arm_config.is_bimanual
    result: dict[str, str] = {}

    for vlm_name, annotations in vlm_annotations_in_seg.items():
        if not annotations:
            continue

        if is_bimanual:
            left_counts: Counter[str] = Counter()
            right_counts: Counter[str] = Counter()
            for ann in annotations:
                left_phrase = (ann.arm_actions.get("left", "") if ann.arm_actions else "").strip()
                right_phrase = (ann.arm_actions.get("right", "") if ann.arm_actions else "").strip()
                if left_phrase:
                    left_counts[left_phrase] += 1
                if right_phrase:
                    right_counts[right_phrase] += 1

            has_left_obs = any(
                str((ann.arm_descriptions or {}).get("left", "") or "").strip()
                for ann in annotations
            )
            has_right_obs = any(
                str((ann.arm_descriptions or {}).get("right", "") or "").strip()
                for ann in annotations
            )
            left_label = (
                left_counts.most_common(1)[0][0]
                if left_counts
                else ("observation_only" if has_left_obs else "other")
            )
            right_label = (
                right_counts.most_common(1)[0][0]
                if right_counts
                else ("observation_only" if has_right_obs else "other")
            )
            result[vlm_name] = f"left={left_label}; right={right_label}"
        else:
            action_counts: Counter[str] = Counter()
            for ann in annotations:
                phrase = (ann.action or "").strip()
                if phrase:
                    action_counts[phrase] += 1
            has_obs = any((ann.description or "").strip() for ann in annotations)
            result[vlm_name] = (
                action_counts.most_common(1)[0][0]
                if action_counts
                else ("observation_only" if has_obs else "other")
            )

    return result


def _per_arm_semantic_consensus(
    vlm_annotations_in_seg: dict[str, list[FrameAnnotation]],
    vocabulary_labels: list[str],
    arm_config: ArmConfig | None,
    threshold: float = 0.6,
    vocab_threshold: float = 0.75,
) -> dict[str, dict[str, object]]:
    """Per-arm semantic consensus across VLMs within a segment.

    Returns ``{arm_name: {"label": str, "confidence": float}}``.
    """
    from annotator.embedding import semantic_consensus

    if not vlm_annotations_in_seg:
        return {}

    arms = arm_config.arms if arm_config else ["single"]
    is_bimanual = arm_config is not None and arm_config.is_bimanual

    result: dict[str, dict[str, object]] = {}

    for arm_name in arms:
        # Collect per-VLM dominant phrase for this arm
        per_vlm_phrases: list[str] = []

        for _vlm_name, annotations in vlm_annotations_in_seg.items():
            arm_action_counts: Counter[str] = Counter()

            for a in annotations:
                if is_bimanual and a.arm_actions:
                    phrase = (a.arm_actions.get(arm_name, "") or "").strip()
                    if phrase:
                        arm_action_counts[phrase] += 1
                elif not is_bimanual:
                    phrase = (a.action or "").strip()
                    if phrase:
                        arm_action_counts[phrase] += 1

            if arm_action_counts:
                per_vlm_phrases.append(arm_action_counts.most_common(1)[0][0])

        if not per_vlm_phrases:
            result[arm_name] = {"label": "other", "confidence": 0.0}
            continue

        winner, confidence, _is_disagreement = semantic_consensus(
            per_vlm_phrases, threshold
        )

        result[arm_name] = {
            "label": _resolve_label_to_vocabulary(
                winner,
                vocabulary_labels,
                vocab_threshold,
                force=False,
            ),
            "confidence": round(confidence, 4),
        }

    return result


def _segment_label_from_arm_actions(
    arm_actions: dict[str, dict[str, object]],
    arm_config: ArmConfig | None,
) -> str:
    """Segment label derived from per-arm labels only.

    The segment's primary labels are in ``arm_actions``.
    - single-arm: mirrors the arm label
    - bimanual: combines ``left + right`` when both concrete and different,
      otherwise chooses the sole concrete label
    """
    if arm_config is not None and arm_config.is_bimanual:
        left = arm_actions.get("left", {}) if arm_actions else {}
        right = arm_actions.get("right", {}) if arm_actions else {}
        left_label = str(left.get("label", "") or "other")
        right_label = str(right.get("label", "") or "other")

        if (
            left_label not in ("", "other")
            and right_label not in ("", "other")
            and left_label != right_label
        ):
            return f"{left_label} + {right_label}"

        # Prefer a concrete arm label over synthetic placeholders.
        if left_label not in ("", "other"):
            return left_label
        if right_label not in ("", "other"):
            return right_label

        return "other"

    single = arm_actions.get("single", {}) if arm_actions else {}
    label = str(single.get("label", "") or "other")
    return label if label else "other"


def _resolve_label_to_vocabulary(
    label: str,
    vocabulary_labels: list[str],
    threshold: float,
    *,
    force: bool,
) -> str:
    """Map an action label to task vocabulary when available.

    When ``force=True``, always return one of ``vocabulary_labels`` if possible.
    This prevents pipeline-produced free-text labels from becoming unsavable in
    the editor, which requires vocabulary-backed labels.
    """
    cleaned = (label or "").strip()
    if not vocabulary_labels:
        return cleaned or "other"

    by_lower: dict[str, str] = {str(v).strip().lower(): str(v).strip() for v in vocabulary_labels if str(v).strip()}

    if cleaned and cleaned.lower() in by_lower:
        return by_lower[cleaned.lower()]

    from annotator.embedding import map_to_vocabulary

    mapped = map_to_vocabulary(cleaned, vocabulary_labels, threshold)
    if mapped:
        return mapped

    if not force:
        return cleaned or "other"

    # Force mode: pick the closest vocab label so downstream editing/saving is valid.
    mapped_loose = map_to_vocabulary(cleaned, vocabulary_labels, 0.0)
    if mapped_loose:
        return mapped_loose

    if "other" in by_lower:
        return by_lower["other"]
    return vocabulary_labels[0]


# ======================================================================
# Correction synthesis pass
# ======================================================================


async def synthesize_corrections(
    segments: list[dict],
    *,
    factual_decisions: list[dict],
    per_vlm_annotations: dict[str, list[FrameAnnotation]],
    vocabulary_labels: list[str],
    arm_config: ArmConfig | None,
    task_context: dict | None = None,
    config: PipelineConfig | None = None,
) -> tuple[list[dict], dict[str, Any]]:
    """Rewrite inconsistent segments using factual review feedback.

    Only segments flagged as ``inconsistent=True`` with sufficient confidence
    are corrected.  Each qualifying segment is re-synthesized via a Gemini
    Flash call that includes the reviewer's feedback as extra context.

    Returns ``(segments_with_corrections, correction_report)``.
    """
    from annotator.cost import GEMINI_FLASH_MODEL_ID

    enabled = (
        config.narration_correction_synthesis_enabled
        if config
        else True
    )
    synthesis_model = (
        config.narration_synthesis_model if config else GEMINI_FLASH_MODEL_ID
    )
    synthesis_max_concurrency = max(
        1,
        int(config.narration_synthesis_max_concurrency if config else 4),
    )

    report: dict[str, Any] = {
        "version": 1,
        "enabled": enabled,
        "model": synthesis_model,
        "corrections_applied": 0,
        "corrected_segment_ids": [],
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_usd": 0.0,
    }

    if not enabled:
        report["skipped_reason"] = "disabled"
        return segments, report

    if not factual_decisions:
        report["skipped_reason"] = "no_decisions"
        return segments, report

    # Build lookup: segment_id -> decision
    decision_by_id: dict[str, dict] = {}
    for d in factual_decisions:
        sid = str(d.get("segment_id") or "").strip()
        if sid and d.get("inconsistent"):
            decision_by_id[sid] = d

    if not decision_by_id:
        report["skipped_reason"] = "no_inconsistent"
        return segments, report

    # Build segment id -> index mapping
    seg_by_id: dict[str, int] = {}
    for idx, seg in enumerate(segments):
        sid = str(seg.get("id") or "").strip()
        if sid:
            seg_by_id[sid] = idx

    # Shared Gemini client
    shared_client: Any | None = None
    api_key = os.getenv("GEMINI_API_KEY")
    if api_key:
        try:
            from google import genai

            shared_client = genai.Client(api_key=api_key)
        except Exception as exc:
            logger.warning(
                "Failed to initialize shared Gemini correction client: %s",
                exc,
            )

    vm_threshold = config.vocab_mapping_threshold if config else 0.75
    sem = asyncio.Semaphore(synthesis_max_concurrency)

    async def _run_one(
        seg: dict, decision: dict,
    ) -> tuple[str, dict[str, Any] | None, dict[str, Any]]:
        """Returns (segment_id, synthesis_payload_or_None, usage)."""
        sid = str(seg.get("id") or "")

        async with sem:
            payload, narrator, usage = await _synthesize_correction(
                original_narration=str(seg.get("narration") or ""),
                original_arm_actions=seg.get("arm_actions") or {},
                review_decision=decision,
                vocabulary_labels=vocabulary_labels,
                arm_config=arm_config,
                task_context=task_context,
                config=config,
                client=shared_client,
            )
        return sid, payload, usage

    # Collect qualifying (segment, decision) pairs
    tasks: list[tuple[dict, dict]] = []
    for sid, decision in decision_by_id.items():
        if sid in seg_by_id:
            tasks.append((segments[seg_by_id[sid]], decision))

    if not tasks:
        report["skipped_reason"] = "no_matching_segments"
        return segments, report

    results = await asyncio.gather(
        *[_run_one(seg, dec) for seg, dec in tasks],
        return_exceptions=True,
    )

    for res in results:
        if isinstance(res, Exception):
            logger.warning("Correction synthesis for a segment failed: %s", res)
            continue
        sid, payload, usage = res
        if payload is None:
            continue
        if isinstance(usage, dict) and usage.get("billed"):
            report["input_tokens"] += int(usage.get("input_tokens", 0) or 0)
            report["output_tokens"] += int(usage.get("output_tokens", 0) or 0)
            report["cost_usd"] += float(usage.get("cost_usd", 0.0) or 0.0)

        idx = seg_by_id.get(sid)
        if idx is None:
            continue
        seg = segments[idx]

        narration = str(payload.get("narration") or "").strip()
        if not narration:
            continue

        # Preserve originals
        seg["original_narration"] = seg.get("narration", "")
        seg["original_arm_actions"] = seg.get("arm_actions", {})

        # Apply corrected narration
        seg["narration"] = narration
        seg["narrator_vlm"] = "gemini-flash-correction"

        # Apply corrected arm labels
        arm_actions = _arm_actions_from_synthesis_payload(
            synthesis_payload=payload,
            arm_config=arm_config,
            vocabulary_labels=vocabulary_labels,
            vocab_threshold=vm_threshold,
        )
        seg["arm_actions"] = arm_actions

        segment_label_raw = _segment_label_from_arm_actions(arm_actions, arm_config)
        seg["label"] = _resolve_label_to_vocabulary(
            segment_label_raw, vocabulary_labels, vm_threshold, force=False,
        )
        seg["label_text"] = seg["label"]

        report["corrections_applied"] += 1
        report["corrected_segment_ids"].append(sid)

    report["cost_usd"] = round(float(report["cost_usd"]), 6)
    return segments, report


async def _synthesize_correction(
    original_narration: str,
    original_arm_actions: dict,
    review_decision: dict,
    *,
    vocabulary_labels: list[str],
    arm_config: ArmConfig | None,
    task_context: dict | None = None,
    config: PipelineConfig | None = None,
    client: Any | None = None,
    max_retries: int = 3,
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """Synthesize a corrected narration for a single segment.

    Uses only the factual reviewer's camera-verified frame observations and
    error signals — no upstream VLM observation matrix, which would re-introduce
    the same conflicting annotations the reviewer already corrected.
    """
    from annotator.cost import GEMINI_FLASH_MODEL_ID, compute_cost
    from google.genai import types

    model_id = config.narration_synthesis_model if config else GEMINI_FLASH_MODEL_ID

    def _unbilled_usage() -> dict[str, Any]:
        return {
            "model_id": model_id,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "billed": False,
        }

    is_bimanual = arm_config is not None and arm_config.is_bimanual
    prompt_lines = [
        "Given these VLM observations of a robot segment,",
        "produce one concise narration sentence and choose per-arm action labels.",
        "",
        "Style target:",
        "- Keep tense consistent in simple present (or present progressive when motion is ongoing).",
        "- Describe only what is happening in this segment; avoid outcome language like 'successfully completed' unless directly observable now.",
        "- Keep one concise sentence with clear left/right-arm roles when relevant.",
        "",
        "Decision policy:",
        "- Compare all model observations frame-by-frame and choose labels from the strongest repeated evidence across the segment.",
        "",
        "Labeling target:",
        "- Choose per-arm labels from visible actions in this segment.",
        "- Keep labels concise, action-oriented, and stable with the narration wording.",
        "- Prefer vocabulary suggestions when they match; otherwise use concise free-text.",
    ]

    if is_bimanual:
        prompt_lines.append("- For bimanual episodes, set both left_arm_label and right_arm_label.")
    else:
        prompt_lines.append("- For single-arm episodes, set single_arm_label.")

    if vocabulary_labels:
        vocab_text = ", ".join(str(v).strip() for v in vocabulary_labels if str(v).strip())
        if vocab_text:
            prompt_lines.append("")
            prompt_lines.append(f"Vocabulary suggestions: {vocab_text}")

    if task_context:
        task_bits: list[str] = []
        description = (task_context.get("description") or "").strip()
        if description:
            task_bits.append(f"Task description: {description}")
        objects = task_context.get("objects") or []
        if objects:
            task_bits.append(f"Objects: {', '.join(str(o) for o in objects)}")
        if task_bits:
            prompt_lines.append("Task context:")
            prompt_lines.extend(task_bits)

    # Correction context — structured evidence from factual reviewer
    prompt_lines.extend([
        "",
        "Correction context:",
        "A factual reviewer examined camera images for this segment.",
        "",
        f'Previous narration: "{original_narration}"',
        f"Previous arm labels: {json.dumps(original_arm_actions, ensure_ascii=True)}",
    ])

    # Frame observations
    frame_obs = review_decision.get("frame_observations") or []
    if frame_obs:
        prompt_lines.append("")
        prompt_lines.append("Frame observations:")
        for fo in frame_obs:
            cam = fo.get("camera", "?")
            secs = fo.get("seconds", 0.0)
            gripper = fo.get("gripper_state", "?")
            obj = fo.get("object_visible", "none")
            contact = "contact=true" if fo.get("contact") else "contact=false"
            desc = fo.get("description", "")
            prompt_lines.append(
                f"- {cam} at t={secs:.1f}s: gripper={gripper}, object={obj}, {contact}. \"{desc}\""
            )

    # Error signals
    error_sigs = review_decision.get("error_signals") or []
    if error_sigs:
        prompt_lines.append("")
        prompt_lines.append("Error signals detected:")
        for es in error_sigs:
            sig_type = es.get("type", "?")
            arm = es.get("affected_arm", "?")
            evidence = es.get("evidence", "")
            prompt_lines.append(f"- {sig_type} ({arm}): \"{evidence}\"")

    # Alignment assessments
    narr_align = review_decision.get("narration_alignment", "?")
    arm_align = review_decision.get("arm_label_alignment") or {}
    arm_parts = ", ".join(f"{k}={v}" for k, v in sorted(arm_align.items()))
    prompt_lines.extend([
        "",
        f"Narration alignment: {narr_align}",
        f"Arm label alignment: {arm_parts}" if arm_parts else "Arm label alignment: n/a",
        "",
        "Rewrite the narration and arm labels to match what the frame observations describe.",
        "The frame observations are from direct camera review and override any prior annotations.",
        "If an error signal says phantom_grasp, the arm label must NOT be a grasp/hold/pull action.",
        "If an error signal says wrong_object, fix the object reference to match frame observations.",
        "If an error signal says stale_label, the label should reflect what is currently visible, not a past action.",
    ])
    prompt = "\n".join(prompt_lines)

    # Log the full correction prompt for debugging / --dump-prompts.
    seg_id = str(review_decision.get("segment_id") or "?")
    logger.debug(
        "CORRECTION SYNTHESIS PROMPT [segment=%s]\n%s\n%s\n%s",
        seg_id,
        "=" * 72,
        prompt,
        "=" * 72,
    )

    if client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY not set for correction synthesis")
        from google import genai

        client = genai.Client(api_key=api_key)

    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            response = await client.aio.models.generate_content(
                model=model_id,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema={
                        "type": "OBJECT",
                        "properties": {
                            "narration": {"type": "STRING"},
                            "single_arm_label": {"type": "STRING"},
                            "left_arm_label": {"type": "STRING"},
                            "right_arm_label": {"type": "STRING"},
                        },
                        "required": (
                            ["narration", "left_arm_label", "right_arm_label"]
                            if is_bimanual
                            else ["narration", "single_arm_label"]
                        ),
                    },
                    temperature=config.narration_synthesis_temperature if config else 0.2,
                    max_output_tokens=config.narration_per_segment_max_output_tokens if config else 256,
                ),
            )
            data = _parse_synthesis_response(response)
            narration = str(data.get("narration", "") or "").strip()
            if not narration:
                raise RuntimeError("Correction synthesis returned empty narration")
            logger.debug(
                "CORRECTION SYNTHESIS RESPONSE [segment=%s]\n%s",
                seg_id,
                json.dumps(data, indent=2, ensure_ascii=False),
            )
            usage = getattr(response, "usage_metadata", None)
            input_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
            output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
            return data, "gemini-flash-correction", {
                "model_id": model_id,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost_usd": round(compute_cost(model_id, input_tokens, output_tokens), 6),
                "billed": True,
            }
        except Exception as exc:
            last_exc = exc
            if attempt >= max_retries:
                break
            backoff = 0.5 * (2 ** (attempt - 1))
            logger.warning(
                "Correction synthesis attempt %d/%d failed: %s (backoff %.1fs)",
                attempt,
                max_retries,
                exc,
                backoff,
            )
            await asyncio.sleep(backoff)

    raise RuntimeError(f"Correction synthesis failed after {max_retries} retries") from last_exc
