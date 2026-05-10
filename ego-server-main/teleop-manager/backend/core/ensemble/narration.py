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

from core.ensemble.schemas import ArmConfig, FrameAnnotation, PipelineConfig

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
    # 1. Convert boundaries to segments
    # ------------------------------------------------------------------
    segments_ranges = _boundaries_to_segments(boundaries, total_frames)

    # ------------------------------------------------------------------
    # 2. Narrate each segment
    # ------------------------------------------------------------------
    from core.ensemble.cost import GEMINI_FLASH_MODEL_ID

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
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """Synthesize a concise narration using the configured Gemini model.

    Falls back to midpoint selection if no observations are available.
    """
    from core.ensemble.cost import GEMINI_FLASH_MODEL_ID, compute_cost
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
                    temperature=0.2,
                    max_output_tokens=256,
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
    from core.ensemble.embedding import semantic_consensus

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

    from core.ensemble.embedding import map_to_vocabulary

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
