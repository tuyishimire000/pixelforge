"""Per-VLM boundary detection with PELT changepoints and majority voting.

Transforms raw VLM text descriptions into confidence-scored boundary
candidates using:
1. Per-VLM sentence embeddings -> cosine similarity curves
2. PELT changepoint detection (rbf cost, CROPS penalty selection)
3. Temporal proximity grouping across VLMs
4. Composite confidence scoring with tier assignment

All boundary candidates are retained (no voter-count filtering).
"""

from __future__ import annotations

from collections import defaultdict

import numpy as np
import ruptures

from annotator.embedding import (
    compute_similarity_curve,
    embed_against_vocabulary,
    embed_descriptions,
)
from annotator.frame_sampler import select_penalty_crops
from annotator.schemas import ArmConfig, FrameAnnotation, PipelineConfig

logger = __import__("logging").getLogger(__name__)

MIN_VOCAB_LABELS_FOR_ANCHORING = 4  # need enough dimensions for meaningful signal


# ======================================================================
# PELT changepoint detection on similarity curves
# ======================================================================


def detect_changepoints_pelt(
    similarity: np.ndarray,
    config: PipelineConfig | None = None,
) -> tuple[list[dict], dict]:
    """Run PELT changepoint detection on a cosine similarity curve.

    Parameters
    ----------
    similarity:
        Shape ``(N,)`` cosine similarity values between consecutive frames.
    config:
        Pipeline configuration.  Uses defaults if *None*.

    Returns
    -------
    tuple[list[dict], dict]
        ``(changepoints_list, meta)`` where each changepoint dict has
        ``frame_index`` (original +1 offset) and ``cost_reduction``.
        Meta includes ``method`` (``"crops"`` | ``"fixed"`` | ``"skipped"``),
        ``selected_penalty``, and optionally ``reason``.
    """
    if config is None:
        config = PipelineConfig()

    min_size = config.pelt_similarity_min_size

    # Edge case: signal too short for PELT
    if len(similarity) < 2 * min_size:
        return [], {"method": "skipped", "reason": "signal_too_short"}

    signal = similarity.reshape(-1, 1)

    if config.use_crops:
        penalty, raw_cps = select_penalty_crops(
            signal=signal,
            min_pen=config.pelt_similarity_penalty_range[0],
            max_pen=config.pelt_similarity_penalty_range[1],
            min_size=min_size,
            cost_model=config.pelt_cost_model_similarity,
            n_steps=config.crops_n_steps,
            fallback_penalty=config.pelt_similarity_penalty,
        )
        method = "crops"
    else:
        algo = ruptures.Pelt(
            model=config.pelt_cost_model_similarity,
            min_size=min_size,
        ).fit(signal)
        bkps = algo.predict(pen=config.pelt_similarity_penalty)
        raw_cps = [b for b in bkps if b < len(signal)]
        penalty = config.pelt_similarity_penalty
        method = "fixed"

    meta = {"method": method, "selected_penalty": float(penalty)}

    # Build changepoint list with cost_reduction as confidence proxy
    changepoints_list: list[dict] = []
    for cp in raw_cps:
        window = min(min_size, cp, len(similarity) - cp)
        if window > 0:
            mean_before = float(np.mean(similarity[max(0, cp - window) : cp]))
            mean_after = float(np.mean(similarity[cp : min(len(similarity), cp + window)]))
            cost_reduction = abs(mean_before - mean_after)
        else:
            cost_reduction = 0.0

        # +1 offset: similarity[i] is between frame i and i+1,
        # so changepoint is AT frame i+1
        changepoints_list.append(
            {
                "frame_index": int(cp) + 1,
                "cost_reduction": float(cost_reduction),
            }
        )

    return changepoints_list, meta


def detect_changepoints_pelt_multivariate(
    distributions: np.ndarray,
    config: PipelineConfig | None = None,
) -> tuple[list[dict], dict]:
    """Run PELT on multivariate vocab-anchored distributions.

    Parameters
    ----------
    distributions:
        Shape ``(N, V)`` softmax distributions over V vocabulary labels.
    config:
        Pipeline configuration.

    Returns
    -------
    tuple[list[dict], dict]
        ``(changepoints_list, meta)`` — same structure as
        :func:`detect_changepoints_pelt`.
    """
    if config is None:
        config = PipelineConfig()

    min_size = config.pelt_similarity_min_size

    if len(distributions) < 2 * min_size:
        return [], {"method": "skipped", "reason": "signal_too_short"}

    signal = distributions  # (N, V) — ruptures handles multivariate natively

    if config.use_crops:
        penalty, raw_cps = select_penalty_crops(
            signal=signal,
            min_pen=config.pelt_similarity_penalty_range[0],
            max_pen=config.pelt_similarity_penalty_range[1],
            min_size=min_size,
            cost_model=config.pelt_cost_model_similarity,
            n_steps=config.crops_n_steps,
            fallback_penalty=config.pelt_similarity_penalty,
        )
        method = "crops_vocab"
    else:
        algo = ruptures.Pelt(
            model=config.pelt_cost_model_similarity,
            min_size=min_size,
        ).fit(signal)
        bkps = algo.predict(pen=config.pelt_similarity_penalty)
        raw_cps = [b for b in bkps if b < len(signal)]
        penalty = config.pelt_similarity_penalty
        method = "fixed_vocab"

    meta = {"method": method, "selected_penalty": float(penalty)}

    changepoints_list: list[dict] = []
    for cp in raw_cps:
        # Cost reduction = L2 distance between mean distributions
        # before and after the changepoint
        window = min(min_size, cp, len(distributions) - cp)
        if window > 0:
            mean_before = np.mean(distributions[max(0, cp - window) : cp], axis=0)
            mean_after = np.mean(
                distributions[cp : min(len(distributions), cp + window)], axis=0
            )
            cost_reduction = float(np.linalg.norm(mean_before - mean_after))
        else:
            cost_reduction = 0.0

        changepoints_list.append(
            {
                "frame_index": int(cp) + 1,
                "cost_reduction": float(cost_reduction),
            }
        )

    return changepoints_list, meta


# ======================================================================
# Internal helpers
# ======================================================================


def _group_candidates(
    all_candidates: list[dict],
    alignment_window: int,
) -> list[dict]:
    """Group changepoint candidates by temporal proximity.

    Greedy grouping: iterate sorted candidates, each unprocessed candidate
    seeds a group of all candidates within *alignment_window* grid points.
    Each VLM votes at most once per group.

    Returns list of group dicts with ``voters``, ``avg_frame_index``,
    ``max_cost_reduction``, ``frame_spread``, and ``positions``.
    """
    if not all_candidates:
        return []

    # Sort by grid position
    sorted_cands = sorted(all_candidates, key=lambda c: c["grid_pos"])
    processed = [False] * len(sorted_cands)
    groups: list[dict] = []

    for i, cand in enumerate(sorted_cands):
        if processed[i]:
            continue

        # Find all candidates within alignment_window
        group_members: list[dict] = [cand]
        processed[i] = True

        for j in range(i + 1, len(sorted_cands)):
            if processed[j]:
                continue
            if sorted_cands[j]["grid_pos"] - cand["grid_pos"] <= alignment_window:
                group_members.append(sorted_cands[j])
                processed[j] = True
            elif sorted_cands[j]["grid_pos"] - cand["grid_pos"] > alignment_window:
                break

        # Deduplicate: each VLM votes at most once per group (keep highest cost_reduction)
        per_vlm: dict[str, dict] = {}
        for m in group_members:
            vlm = m["vlm_name"]
            if vlm not in per_vlm or m["cost_reduction"] > per_vlm[vlm]["cost_reduction"]:
                per_vlm[vlm] = m

        voters = sorted(per_vlm.keys())
        positions = [per_vlm[v]["grid_pos"] for v in voters]
        cost_reductions = [per_vlm[v]["cost_reduction"] for v in voters]

        groups.append(
            {
                "voters": voters,
                "voter_count": len(voters),
                "avg_grid_pos": float(np.mean(positions)),
                "max_cost_reduction": float(max(cost_reductions)),
                "mean_cost_reduction": float(np.mean(cost_reductions)),
                "frame_spread": float(max(positions) - min(positions)) if len(positions) > 1 else 0.0,
                "positions": positions,
            }
        )

    return groups


def _detect_contradictions(
    groups: list[dict],
    all_vlm_names: list[str],
    alignment_window: int,
) -> None:
    """Detect contradictions: a non-voter VLM that placed a changepoint near
    a *different* boundary (within 2x alignment_window) but not this one.

    Mutates groups in-place, adding ``contradiction`` and ``contradicting_vlms``.
    """
    # Build a map: vlm_name -> set of group indices it voted in
    vlm_to_groups: dict[str, set[int]] = defaultdict(set)
    for gi, g in enumerate(groups):
        for v in g["voters"]:
            vlm_to_groups[v].add(gi)

    for gi, g in enumerate(groups):
        contradicting: list[str] = []
        non_voters = [v for v in all_vlm_names if v not in g["voters"]]

        for vlm in non_voters:
            # Check if this VLM voted in a NEARBY but different group
            for other_gi in vlm_to_groups.get(vlm, set()):
                if other_gi == gi:
                    continue
                other_g = groups[other_gi]
                dist = abs(other_g["avg_grid_pos"] - g["avg_grid_pos"])
                if dist <= alignment_window * 2:
                    contradicting.append(vlm)
                    break

        g["contradiction"] = len(contradicting) > 0
        g["contradicting_vlms"] = contradicting


def compute_boundary_confidence(
    group: dict,
    total_vlms: int,
    max_cost_reduction: float,
    config: PipelineConfig,
) -> float:
    """Compute composite confidence score for a boundary group.

    confidence = clamp(
        weights["agreement"] * (voter_count / total_vlms)
      + weights["tightness"] * tightness_score
      + weights["signal"] * signal_score
      - contradiction_penalty * has_contradiction
    , 0.0, 1.0)
    """
    weights = config.confidence_weights
    alignment_window = config.alignment_window

    # Agreement component
    agreement = group["voter_count"] / total_vlms if total_vlms > 0 else 0.0

    # Tightness component
    if group["voter_count"] > 1:
        tightness = 1.0 - group["frame_spread"] / alignment_window if alignment_window > 0 else 1.0
    else:
        tightness = 0.5

    # Signal strength component
    if max_cost_reduction > 0:
        signal = min(group["max_cost_reduction"] / max_cost_reduction, 1.0)
    else:
        signal = 0.5

    # Contradiction penalty
    contradiction = 1.0 if group["contradiction"] else 0.0

    confidence = (
        weights.get("agreement", 0.50) * agreement
        + weights.get("tightness", 0.20) * tightness
        + weights.get("signal", 0.30) * signal
        - config.contradiction_penalty * contradiction
    )

    return max(0.0, min(1.0, confidence))


def assign_tier(
    confidence: float,
    voter_count: int,
    total_vlms: int,
    config: PipelineConfig,
) -> str:
    """Assign tier based on confidence and voter count.

    - confirmed: confidence >= threshold AND all VLMs voted
    - likely: confidence >= threshold AND >= 2/3 voted
    - candidate: confidence >= multi threshold AND >= 2 voters,
                 OR confidence >= single threshold with 1 voter
    - weak: everything else
    """
    thresholds = config.tier_thresholds

    if (
        confidence >= thresholds.get("confirmed_min_confidence", 0.70)
        and voter_count >= total_vlms
        and total_vlms > 0
    ):
        return "confirmed"

    two_thirds = max(1, int(np.ceil(total_vlms * 2 / 3)))
    if (
        confidence >= thresholds.get("likely_min_confidence", 0.50)
        and voter_count >= two_thirds
    ):
        return "likely"

    if voter_count >= 2 and confidence >= thresholds.get("candidate_min_confidence_multi", 0.30):
        return "candidate"

    if voter_count == 1 and confidence >= thresholds.get("candidate_min_confidence_single", 0.40):
        return "candidate"

    return "weak"


# ======================================================================
# Main boundary detection
# ======================================================================


def detect_boundaries_with_confidence(
    per_vlm_annotations: dict[str, list[FrameAnnotation]],
    config: PipelineConfig | None = None,
    *,
    episode_fps: float = 30.0,
    vocabulary_labels: list[str] | None = None,
) -> list[dict]:
    """Detect segment boundaries from per-VLM annotations.

    Returns all boundary candidates with composite confidence and tier.
    No voter-count filtering is applied.

    Parameters
    ----------
    per_vlm_annotations:
        ``{vlm_name: [FrameAnnotation, ...]}`` -- all VLMs describe
        the same common grid frames.
    config:
        Pipeline configuration.
    episode_fps:
        Recording frame rate (used for deduplication fallback).
    vocabulary_labels:
        Fixed vocabulary label strings for vocab-anchored detection.

    Returns
    -------
    list[dict]
        Sorted by ``frame_index``. Each dict has: ``frame_index``,
        ``confidence``, ``tier``, ``cost_reduction``, ``frame_spread``,
        ``voters``, ``voter_count``, ``contradiction``, ``contradicting_vlms``.
    """
    boundaries, _debug = detect_boundaries_with_debug(
        per_vlm_annotations, config, episode_fps=episode_fps,
        vocabulary_labels=vocabulary_labels,
    )
    return boundaries


def detect_boundaries_per_arm_with_debug(
    per_vlm_annotations: dict[str, list[FrameAnnotation]],
    arm_config: ArmConfig | None,
    config: PipelineConfig | None = None,
    *,
    episode_fps: float = 30.0,
    vocabulary_labels: list[str] | None = None,
) -> tuple[dict[str, list[dict]], dict[str, dict]]:
    """Detect boundaries independently per arm.

    Returns
    -------
    tuple[dict[str, list[dict]], dict[str, dict]]
        ``(boundaries_by_arm, debug_by_arm)`` where arm keys are
        ``"single"`` for single-arm episodes or ``"left"/"right"`` for bimanual.
    """
    if config is None:
        config = PipelineConfig()

    is_bimanual = arm_config is not None and arm_config.is_bimanual
    arms = arm_config.arms if arm_config else ["single"]

    # Single-arm path reuses existing behavior exactly.
    if not is_bimanual:
        boundaries, debug_info = detect_boundaries_with_debug(
            per_vlm_annotations, config, episode_fps=episode_fps,
            vocabulary_labels=vocabulary_labels,
        )
        return {"single": boundaries}, {"single": debug_info}

    boundaries_by_arm: dict[str, list[dict]] = {}
    debug_by_arm: dict[str, dict] = {}

    for arm_name in arms:
        per_vlm_arm_annotations: dict[str, list[FrameAnnotation]] = {}

        for vlm_name, annotations in per_vlm_annotations.items():
            arm_annotations: list[FrameAnnotation] = []
            for ann in annotations:
                arm_desc = (
                    ann.arm_descriptions.get(arm_name, "")
                    if ann.arm_descriptions
                    else ""
                ).strip()
                if not arm_desc:
                    arm_desc = (ann.description or "").strip()
                if not arm_desc:
                    arm_desc = "no visible arm-specific change"

                arm_annotations.append(
                    FrameAnnotation(
                        frame_index=ann.frame_index,
                        action=ann.action,
                        objects=ann.objects,
                        description=arm_desc,
                        arm_actions=ann.arm_actions,
                        arm_descriptions=ann.arm_descriptions,
                    )
                )

            if arm_annotations:
                per_vlm_arm_annotations[vlm_name] = arm_annotations

        arm_boundaries, arm_debug = detect_boundaries_with_debug(
            per_vlm_arm_annotations, config, episode_fps=episode_fps,
            vocabulary_labels=vocabulary_labels,
        )
        for b in arm_boundaries:
            b["arm"] = arm_name
        boundaries_by_arm[arm_name] = arm_boundaries
        debug_by_arm[arm_name] = arm_debug

    return boundaries_by_arm, debug_by_arm


def detect_boundaries_with_debug(
    per_vlm_annotations: dict[str, list[FrameAnnotation]],
    config: PipelineConfig | None = None,
    *,
    episode_fps: float = 30.0,
    vocabulary_labels: list[str] | None = None,
) -> tuple[list[dict], dict]:
    """Detect boundaries with full debug output.

    Same as :func:`detect_boundaries_with_confidence` but also returns
    per-VLM raw data for storage in ensemble_run.

    When *vocabulary_labels* are provided and the config enables
    ``vocab_anchored_boundaries``, uses vocab-anchored distributional
    PELT instead of consecutive-frame cosine similarity.

    Returns
    -------
    tuple[list[dict], dict]
        ``(boundaries, debug_info)`` where debug_info contains
        ``per_vlm_changepoints``, ``per_vlm_similarity``, ``per_vlm_crops_meta``.
    """
    if config is None:
        config = PipelineConfig()

    all_vlm_names = sorted(per_vlm_annotations.keys())
    total_vlms = len(all_vlm_names)

    if total_vlms == 0:
        return [], {"per_vlm_changepoints": {}, "per_vlm_similarity": {}, "per_vlm_crops_meta": {}}

    # Decide detection mode
    vocab_labels: list[str] = []
    use_vocab = False
    if (
        config.vocab_anchored_boundaries
        and vocabulary_labels
        and len(vocabulary_labels) >= MIN_VOCAB_LABELS_FOR_ANCHORING
    ):
        vocab_labels = list(vocabulary_labels)
        use_vocab = True
        logger.info(
            "Using vocab-anchored boundary detection (%d labels)",
            len(vocab_labels),
        )
    elif vocabulary_labels and len(vocabulary_labels) < MIN_VOCAB_LABELS_FOR_ANCHORING:
        logger.info(
            "Too few vocabulary labels (%d < %d) for anchoring, using consecutive similarity",
            len(vocabulary_labels),
            MIN_VOCAB_LABELS_FOR_ANCHORING,
        )

    # ------------------------------------------------------------------
    # Step 1: Per-VLM similarity curves and PELT changepoint detection
    # ------------------------------------------------------------------
    per_vlm_changepoints: dict[str, list[dict]] = {}
    per_vlm_similarity: dict[str, list[float]] = {}
    per_vlm_crops_meta: dict[str, dict] = {}
    per_vlm_frame_indices: dict[str, list[int]] = {}

    for vlm_name in all_vlm_names:
        annotations = per_vlm_annotations[vlm_name]
        if not annotations:
            per_vlm_changepoints[vlm_name] = []
            per_vlm_similarity[vlm_name] = []
            per_vlm_crops_meta[vlm_name] = {"method": "skipped", "reason": "no_annotations"}
            per_vlm_frame_indices[vlm_name] = []
            continue

        descriptions = [a.description for a in annotations]
        frame_indices = [a.frame_index for a in annotations]
        per_vlm_frame_indices[vlm_name] = frame_indices

        if use_vocab:
            # Vocab-anchored: PELT on (N, V) distribution signal
            distributions = embed_against_vocabulary(
                descriptions,
                vocab_labels,
                softmax_temperature=config.vocab_softmax_temperature,
            )
            cps, meta = detect_changepoints_pelt_multivariate(distributions, config)
            per_vlm_similarity[vlm_name] = []  # no 1-D curve in this mode
        else:
            # Legacy: consecutive-frame cosine similarity
            embeddings = embed_descriptions(descriptions)
            similarity = compute_similarity_curve(embeddings)
            per_vlm_similarity[vlm_name] = similarity.tolist()
            cps, meta = detect_changepoints_pelt(similarity, config)

        per_vlm_changepoints[vlm_name] = cps
        per_vlm_crops_meta[vlm_name] = meta

    # ------------------------------------------------------------------
    # Step 2: Map changepoints to original frame indices and collect
    # ------------------------------------------------------------------
    all_candidates: list[dict] = []

    for vlm_name in all_vlm_names:
        frame_indices = per_vlm_frame_indices.get(vlm_name, [])
        cps = per_vlm_changepoints.get(vlm_name, [])

        for cp in cps:
            # cp["frame_index"] is grid_pos + 1 (the +1 offset from detect_changepoints_pelt)
            grid_pos = cp["frame_index"] - 1  # back to 0-based grid index

            # Map to original frame index
            if 0 <= grid_pos < len(frame_indices):
                original_frame = frame_indices[grid_pos]
            elif grid_pos >= len(frame_indices):
                original_frame = frame_indices[-1]
            else:
                original_frame = frame_indices[0]

            all_candidates.append(
                {
                    "vlm_name": vlm_name,
                    "grid_pos": grid_pos,
                    "original_frame": original_frame,
                    "cost_reduction": cp["cost_reduction"],
                }
            )

    # ------------------------------------------------------------------
    # Step 3: Temporal proximity grouping
    # ------------------------------------------------------------------
    groups = _group_candidates(all_candidates, config.alignment_window)

    # ------------------------------------------------------------------
    # Step 4: Detect contradictions
    # ------------------------------------------------------------------
    _detect_contradictions(groups, all_vlm_names, config.alignment_window)

    # ------------------------------------------------------------------
    # Step 5: Compute composite confidence and assign tier
    # ------------------------------------------------------------------
    max_cost_reduction = max(
        (g["max_cost_reduction"] for g in groups), default=0.0
    )

    boundaries: list[dict] = []
    for g in groups:
        confidence = compute_boundary_confidence(g, total_vlms, max_cost_reduction, config)
        tier = assign_tier(confidence, g["voter_count"], total_vlms, config)

        # Map avg_grid_pos back to original frame index
        avg_grid_pos = g["avg_grid_pos"]
        # Use the first VLM's frame indices (all same since common grid)
        ref_vlm = all_vlm_names[0]
        ref_indices = per_vlm_frame_indices.get(ref_vlm, [])
        if ref_indices:
            grid_idx = int(round(avg_grid_pos))
            grid_idx = max(0, min(grid_idx, len(ref_indices) - 1))
            frame_index = ref_indices[grid_idx]
        else:
            frame_index = int(avg_grid_pos)

        boundaries.append(
            {
                "frame_index": frame_index,
                "confidence": round(float(confidence), 4),
                "tier": tier,
                "cost_reduction": round(float(g["max_cost_reduction"]), 4),
                "frame_spread": round(float(g["frame_spread"]), 4),
                "voters": g["voters"],
                "voter_count": g["voter_count"],
                "contradiction": g["contradiction"],
                "contradicting_vlms": g["contradicting_vlms"],
            }
        )

    # ------------------------------------------------------------------
    # Step 6: Deduplicate close boundaries (keep higher confidence)
    # ------------------------------------------------------------------
    boundaries = _deduplicate_boundaries(boundaries, config.tight_alignment_window, per_vlm_frame_indices, all_vlm_names, episode_fps=episode_fps)

    # Sort by frame_index
    boundaries.sort(key=lambda b: b["frame_index"])

    debug_info = {
        "per_vlm_changepoints": per_vlm_changepoints,
        "per_vlm_similarity": per_vlm_similarity,
        "per_vlm_crops_meta": per_vlm_crops_meta,
        "mode": "vocab_anchored" if use_vocab else "consecutive_similarity",
    }

    return boundaries, debug_info


def merge_boundaries_across_arms(
    boundaries_by_arm: dict[str, list[dict]],
    tight_window: int,
) -> list[dict]:
    """Merge per-arm boundaries into one shared timeline boundary list.

    A boundary from either arm creates a split point. Boundaries close in time
    (within *tight_window* frames) are merged into one entry.
    """
    flat: list[dict] = []
    for arm_name, boundaries in boundaries_by_arm.items():
        for b in boundaries:
            merged = dict(b)
            merged["source_arms"] = [arm_name]
            flat.append(merged)

    if not flat:
        return []

    flat.sort(key=lambda b: int(b.get("frame_index", 0)))
    merged_bounds: list[dict] = []

    for boundary in flat:
        if not merged_bounds:
            merged_bounds.append(boundary)
            continue

        prev = merged_bounds[-1]
        if abs(int(boundary["frame_index"]) - int(prev["frame_index"])) <= tight_window:
            union_arms = sorted(
                set(prev.get("source_arms", [])) | set(boundary.get("source_arms", []))
            )
            prev["source_arms"] = union_arms
            if float(boundary.get("confidence", 0.0)) > float(prev.get("confidence", 0.0)):
                prev.update(boundary)
                prev["source_arms"] = union_arms
            continue

        merged_bounds.append(boundary)

    merged_bounds.sort(key=lambda b: int(b.get("frame_index", 0)))
    return merged_bounds


def _deduplicate_boundaries(
    boundaries: list[dict],
    tight_window: int,
    per_vlm_frame_indices: dict[str, list[int]],
    all_vlm_names: list[str],
    *,
    episode_fps: float = 30.0,
) -> list[dict]:
    """Merge boundaries whose frame_index is within tight_alignment_window.

    Keeps the boundary with higher confidence.
    """
    if len(boundaries) <= 1:
        return boundaries

    # Sort by frame_index for proximity check
    sorted_bounds = sorted(boundaries, key=lambda b: b["frame_index"])

    # Compute grid spacing from frame indices to determine tight window
    ref_vlm = all_vlm_names[0] if all_vlm_names else None
    ref_indices = per_vlm_frame_indices.get(ref_vlm, []) if ref_vlm else []

    if len(ref_indices) >= 2:
        avg_spacing = np.mean(np.diff(ref_indices))
        frame_threshold = tight_window * avg_spacing
    else:
        frame_threshold = tight_window * episode_fps

    result: list[dict] = []
    used = [False] * len(sorted_bounds)

    for i in range(len(sorted_bounds)):
        if used[i]:
            continue

        best = sorted_bounds[i]
        used[i] = True

        for j in range(i + 1, len(sorted_bounds)):
            if used[j]:
                continue
            if sorted_bounds[j]["frame_index"] - best["frame_index"] <= frame_threshold:
                # Merge: keep higher confidence
                if sorted_bounds[j]["confidence"] > best["confidence"]:
                    best = sorted_bounds[j]
                used[j] = True
            else:
                break

        result.append(best)

    return result
