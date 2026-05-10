"""Inter-model agreement scoring and QC flagging.

Computes per-frame consensus across VLMs by embedding their descriptions
into the same vector space and measuring pairwise cosine similarity.
Flags episodes with high disagreement for human QC review.
"""

from __future__ import annotations

from itertools import combinations

import numpy as np

from core.ensemble.embedding import embed_descriptions
from core.ensemble.schemas import FrameAnnotation, PipelineConfig


# Default thresholds
_CONSENSUS_THRESHOLD = 0.6  # Below this = "low consensus"
_GAP_MERGE_FRAMES = 5  # Adjacent low-consensus frames within this gap are grouped
_QC_FLAG_THRESHOLD = 0.20  # >20% low-consensus frames triggers QC flag


def compute_consensus_scores(
    per_vlm_annotations: dict[str, list[FrameAnnotation]],
    config: PipelineConfig | None = None,
) -> dict:
    """Compute inter-model agreement scores and QC flags.

    For each frame index, collects descriptions from all VLMs and computes
    mean pairwise cosine similarity. Frames below the consensus threshold
    are flagged. Adjacent flagged frames are grouped into disagreement
    regions.

    Parameters
    ----------
    per_vlm_annotations:
        ``{vlm_name: [FrameAnnotation, ...]}`` -- all VLMs describe
        the same common grid frames (same length, same frame indices).
    config:
        Pipeline configuration (unused for now but reserved).

    Returns
    -------
    dict
        Keys: ``per_frame``, ``disagreement_regions``, ``overall_agreement``,
        ``low_consensus_pct``, ``needs_qc_flag``.
    """
    if config is None:
        config = PipelineConfig()

    vlm_names = sorted(per_vlm_annotations.keys())
    n_vlms = len(vlm_names)

    if n_vlms < 2:
        # Cannot compute inter-model agreement with fewer than 2 VLMs
        return {
            "per_frame": [],
            "disagreement_regions": [],
            "overall_agreement": 1.0,
            "low_consensus_pct": 0.0,
            "needs_qc_flag": False,
        }

    # ------------------------------------------------------------------
    # 1. Collect frame indices across all VLMs
    # ------------------------------------------------------------------
    # Build frame_index -> {vlm_name: description}
    frame_desc_map: dict[int, dict[str, str]] = {}

    for vlm_name in vlm_names:
        for ann in per_vlm_annotations[vlm_name]:
            if ann.frame_index not in frame_desc_map:
                frame_desc_map[ann.frame_index] = {}
            frame_desc_map[ann.frame_index][vlm_name] = ann.description

    if not frame_desc_map:
        return {
            "per_frame": [],
            "disagreement_regions": [],
            "overall_agreement": 1.0,
            "low_consensus_pct": 0.0,
            "needs_qc_flag": False,
        }

    # ------------------------------------------------------------------
    # 2. For each frame, embed descriptions and compute pairwise similarity
    # ------------------------------------------------------------------
    all_frame_indices = sorted(frame_desc_map.keys())

    # Batch embed all descriptions at once for efficiency
    # Build a flat list of (frame_index, vlm_name, description)
    flat_entries: list[tuple[int, str, str]] = []
    for fi in all_frame_indices:
        for vlm_name, desc in frame_desc_map[fi].items():
            flat_entries.append((fi, vlm_name, desc))

    if not flat_entries:
        return {
            "per_frame": [],
            "disagreement_regions": [],
            "overall_agreement": 1.0,
            "low_consensus_pct": 0.0,
            "needs_qc_flag": False,
        }

    flat_descriptions = [e[2] for e in flat_entries]
    flat_embeddings = embed_descriptions(flat_descriptions)

    # Map back: (frame_index, vlm_name) -> embedding index
    emb_idx_map: dict[tuple[int, str], int] = {}
    for idx, (fi, vlm_name, _desc) in enumerate(flat_entries):
        emb_idx_map[(fi, vlm_name)] = idx

    # ------------------------------------------------------------------
    # 3. Compute per-frame agreement
    # ------------------------------------------------------------------
    per_frame: list[dict] = []

    for fi in all_frame_indices:
        vlms_at_frame = [v for v in vlm_names if (fi, v) in emb_idx_map]
        vlm_count = len(vlms_at_frame)

        if vlm_count < 2:
            # Single VLM at this frame -- perfect self-agreement
            per_frame.append(
                {"frame_index": fi, "agreement": 1.0, "vlm_count": vlm_count}
            )
            continue

        # Compute mean pairwise cosine similarity
        emb_indices = [emb_idx_map[(fi, v)] for v in vlms_at_frame]
        embeddings = flat_embeddings[emb_indices]  # (K, 768)

        # Pairwise cosine sim (embeddings already L2-normalised)
        sim_matrix = embeddings @ embeddings.T  # (K, K)

        # Extract upper triangle (excluding diagonal)
        pair_sims: list[float] = []
        for i, j in combinations(range(vlm_count), 2):
            pair_sims.append(float(sim_matrix[i, j]))

        agreement = float(np.mean(pair_sims)) if pair_sims else 1.0

        per_frame.append(
            {"frame_index": fi, "agreement": round(agreement, 4), "vlm_count": vlm_count}
        )

    # ------------------------------------------------------------------
    # 4. Identify low-consensus frames
    # ------------------------------------------------------------------
    low_consensus_frames: list[int] = []
    for pf in per_frame:
        if pf["agreement"] < _CONSENSUS_THRESHOLD:
            low_consensus_frames.append(pf["frame_index"])

    total_frames = len(per_frame)
    low_consensus_pct = len(low_consensus_frames) / total_frames if total_frames > 0 else 0.0

    # ------------------------------------------------------------------
    # 5. Group adjacent low-consensus frames into disagreement regions
    # ------------------------------------------------------------------
    disagreement_regions: list[dict] = []
    if low_consensus_frames:
        # Build agreement lookup
        agreement_map = {pf["frame_index"]: pf["agreement"] for pf in per_frame}

        current_region: list[int] = [low_consensus_frames[0]]

        for fi in low_consensus_frames[1:]:
            if fi - current_region[-1] <= _GAP_MERGE_FRAMES:
                current_region.append(fi)
            else:
                # Close current region
                region_agreements = [agreement_map[f] for f in current_region]
                disagreement_regions.append(
                    {
                        "start_frame": current_region[0],
                        "end_frame": current_region[-1],
                        "mean_agreement": round(float(np.mean(region_agreements)), 4),
                    }
                )
                current_region = [fi]

        # Close last region
        region_agreements = [agreement_map[f] for f in current_region]
        disagreement_regions.append(
            {
                "start_frame": current_region[0],
                "end_frame": current_region[-1],
                "mean_agreement": round(float(np.mean(region_agreements)), 4),
            }
        )

    # ------------------------------------------------------------------
    # 6. Overall stats
    # ------------------------------------------------------------------
    all_agreements = [pf["agreement"] for pf in per_frame]
    overall_agreement = float(np.mean(all_agreements)) if all_agreements else 1.0

    return {
        "per_frame": per_frame,
        "disagreement_regions": disagreement_regions,
        "overall_agreement": round(overall_agreement, 4),
        "low_consensus_pct": round(low_consensus_pct, 4),
        "needs_qc_flag": low_consensus_pct > _QC_FLAG_THRESHOLD,
    }
