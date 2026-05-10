"""Shared types for the ensemble VLM annotation pipeline.

These dataclasses and models define the data contracts used by proprioception
extraction, adaptive frame sampling, per-adapter VLM calls, embedding-based
boundary detection, and consensus voting.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from pydantic import BaseModel


def seconds_to_frames(seconds: float, fps: float, *, floor: int = 1) -> int:
    """Convert a duration in seconds to a frame count, clamped to *floor*."""
    return max(floor, int(seconds * fps))


# ---------------------------------------------------------------------------
# Proprioception types
# ---------------------------------------------------------------------------


@dataclass
class ProprioceptionEvent:
    """A discrete proprioceptive event detected from parquet joint/gripper data."""

    frame_index: int
    seconds: float
    event_type: str  # "gripper_close", "gripper_open", "velocity_zero", "velocity_onset", "return_home"
    arm: str  # "left", "right", or "single"
    details: dict = field(default_factory=dict)


@dataclass
class MotionPhase:
    """A coarse temporal phase of the manipulation episode."""

    name: str  # "approach", "active_manipulation", "retract", "idle"
    start_frame: int
    end_frame: int
    start_seconds: float
    end_seconds: float
    description: str  # human-readable summary
    arm: str = ""  # "left", "right", or "" for global


@dataclass
class ProprioceptionResult:
    """Aggregated proprioception data extracted from an episode parquet file."""

    events: list[ProprioceptionEvent]
    motion_phases: list[MotionPhase]  # global phases (combined arms)
    frame_count: int
    is_bimanual: bool
    fps: float
    joint_positions: np.ndarray | None = None  # (N, D) -- D=6 single, 12 bimanual
    changepoints: list[int] | None = None  # all PELT changepoint frame indices (unified)
    per_arm_motion_phases: dict[str, list[MotionPhase]] | None = None  # {"left": [...], "right": [...]}
    gripper_home_states: dict[str, dict] | None = None  # per-arm gripper home positions


# ---------------------------------------------------------------------------
# Arm topology (lightweight, for the pipeline only)
# ---------------------------------------------------------------------------


@dataclass
class ArmConfig:
    """Arm topology for the ensemble pipeline, derived from proprioception."""

    arms: list[str]  # ["left", "right"] for bimanual, ["single"] for single-arm
    is_bimanual: bool

    @classmethod
    def from_proprioception(cls, proprio: ProprioceptionResult) -> ArmConfig:
        if proprio.is_bimanual:
            return cls(arms=["left", "right"], is_bimanual=True)
        return cls(arms=["single"], is_bimanual=False)


# ---------------------------------------------------------------------------
# Frame annotation types
# ---------------------------------------------------------------------------


@dataclass
class FrameAnnotation:
    """Per-frame annotation produced by a VLM adapter."""

    frame_index: int
    action: str = ""  # legacy field; labels are chosen during narration synthesis
    objects: list[str] = field(default_factory=list)
    description: str = ""  # free text for embedding
    arm_actions: dict[str, str] = field(default_factory=dict)
    arm_descriptions: dict[str, str] = field(default_factory=dict)
    # e.g. {"left": "hold_roll", "right": "tear_towel"}


@dataclass
class AdapterResult:
    """Complete output from a single VLM adapter run."""

    adapter_name: str
    annotations: list[FrameAnnotation]
    input_tokens: int
    output_tokens: int
    cost_usd: float
    model_id: str
    raw_response: dict = field(default_factory=dict)
    episode_summary: str = ""


# ---------------------------------------------------------------------------
# Frame sampling types
# ---------------------------------------------------------------------------


@dataclass
class FrameSample:
    """A single frame selected for VLM description in the common grid."""

    frame_index: int
    seconds: float
    trigger: str  # "transition_zone", "sparse", "gripper_event", "velocity_event"
    arm: str = ""  # "left", "right", "single", or "" for non-event frames


@dataclass
class AdapterFrameAllocation:
    """Per-adapter frame allocation (visual input, not description targets)."""

    adapter_name: str
    frames: list[FrameSample]
    camera_names: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Pipeline configuration
# ---------------------------------------------------------------------------


class PipelineConfig(BaseModel):
    """Configuration for the ensemble VLM pipeline.

    Serializable via Pydantic for storage in DB / JSON config files.
    """

    # CROPS penalty selection (default) vs fixed penalty fallback
    use_crops: bool = True

    # PELT on per-arm speed signal
    pelt_speed_penalty_range: tuple[float, float] = (0.01, 5.0)
    pelt_speed_min_seconds: float = 0.3
    pelt_cost_model_speed: str = "l2"
    speed_smoothing_seconds: float = 0.14  # rolling mean before PELT, 0 to disable

    # PELT on per-arm gripper signal
    pelt_gripper_penalty_range: tuple[float, float] = (0.5, 10.0)
    pelt_gripper_min_seconds: float = 0.2
    pelt_cost_model_gripper: str = "l2"

    # Event classification thresholds (minimum mean-delta to emit event)
    speed_event_min_delta: float = 0.05  # rad/s
    gripper_event_min_delta: float = 0.05  # gripper position units

    # Absolute speed threshold for moving/still labeling (rad/s).
    # Segments with mean speed below this are labeled "still" regardless of
    # relative statistics.  Matches speed_event_min_delta by default since
    # both reflect the servo encoder noise floor.
    still_speed_threshold: float = 0.05

    # PELT on similarity curves (embeddings)
    pelt_similarity_penalty: float = 0.01
    pelt_similarity_penalty_range: tuple[float, float] = (0.001, 1.0)
    pelt_similarity_min_size: int = 2  # 2 grid points = ~1s at 2Hz
    pelt_cost_model_similarity: str = "rbf"

    # CROPS sweep parameters
    crops_n_steps: int = 20

    # Description grid parameters
    transition_zone_seconds: float = 1.0
    dense_grid_hz: float = 1.5
    sparse_grid_hz: float = 0.5
    bookend_offset_seconds: float = 0.13

    # Camera selection controls for VLM adapters
    # mode:
    # - "auto": existing heuristic (prefer third-person/non-wrist)
    # - "preferred_first": prefer configured names, then heuristic fallback
    # - "allowlist_only": only use configured allowlist/preferred names
    camera_selection_mode: Literal["auto", "preferred_first", "allowlist_only"] = "auto"
    camera_allowlist: list[str] = []
    camera_preferred_order: list[str] = []
    camera_strict: bool = False
    adapter_camera_count: dict[str, int] = {
        "gemini": 1,
        "claude": 1,
        "gpt": 1,
    }
    wrist_camera_enabled: bool = True
    wrist_camera_auto_detect: bool = True
    wrist_camera_left_name: str | None = None
    wrist_camera_right_name: str | None = None
    wrist_camera_required_sides: Literal["none", "any", "both"] = "any"

    # Wrist camera injection for VLM adapters (stage 3)
    wrist_camera_inject_in_vlm: bool = True
    wrist_camera_vlm_context_frames: int = 1  # ±frames around gripper events that get wrist views

    # Alignment / boundary voting
    alignment_window: int = 2  # grid points
    min_segment_seconds: float = 0.5

    # Embedding model
    embedding_model: str = "all-mpnet-base-v2"

    # Visual context: extra frames around events for image-based adapters.
    # Applies to all adapters that receive images (Claude, Gemini, GPT).
    # Context frames are sent alongside grid frames but only grid frames
    # are marked for description — context provides visual neighbourhood.
    claude_visual_context_frames: int = 5

    # Per-request limits
    max_descriptions_per_request: int = 300

    max_proprio_events: int = 30  # cap events in VLM prompt

    # Consensus gap merging
    gap_merge_seconds: float = 0.17
    consensus_low_threshold: float = 0.6
    consensus_qc_flag_pct: float = 0.20

    # Boundary consensus scoring
    tight_alignment_window: int = 2
    confidence_weights: dict[str, float] = {
        "agreement": 0.50,
        "tightness": 0.20,
        "signal": 0.30,
    }
    contradiction_penalty: float = 0.15

    # Vocab-anchored boundary detection
    vocab_anchored_boundaries: bool = True  # use when vocabulary_labels available
    vocab_softmax_temperature: float = 0.1  # lower = sharper distributions

    # Semantic consensus (free-text VLM labels + embedding-based agreement)
    semantic_consensus_threshold: float = 0.6
    vocab_mapping_threshold: float = 0.75  # post-hoc soft mapping threshold

    # Tier assignment thresholds
    tier_thresholds: dict[str, float] = {
        "confirmed_min_confidence": 0.70,
        "likely_min_confidence": 0.50,
        "candidate_min_confidence_multi": 0.30,
        "candidate_min_confidence_single": 0.40,
    }

    # Boundary pruning
    prune_score_threshold: float = 0.8
    prune_weights: dict[str, float] = {
        "tier_weakness": 0.35,
        "voter_isolation": 0.30,
        "local_distinctiveness": 0.35,
    }
    prune_distinctiveness_near_event: float = 0.1
    prune_distinctiveness_same_phase: float = 0.9
    prune_distinctiveness_default: float = 0.5

    # Short-segment merge scoring
    merge_uniqueness_threshold: float = 0.3
    merge_weights: dict[str, float] = {
        "boundary_weakness": 0.40,
        "motion_similarity": 0.35,
        "event_similarity": 0.25,
    }

    # Segment confidence scoring
    segment_confidence_weights: dict[str, float] = {
        "boundary": 0.55,
        "agreement": 0.30,
        "stability": 0.15,
    }
    segment_confidence_penalties: dict[str, float] = {
        "weak_boundary_side": 0.06,
        "candidate_boundary_side": 0.04,
    }
    segment_stability_std_scale: float = 0.2

    # Narration synthesis (text-only LLM for merging VLM descriptions)
    narration_synthesis_model: str = "gemini-2.5-flash-lite"
    narration_synthesis_temperature: float = 0.1
    narration_per_segment_max_output_tokens: int = 256
    narration_synthesis_max_concurrency: int = 4
    narration_synthesis_max_output_tokens: int = 512
    narration_synthesis_disable_afc: bool = True
    narration_synthesis_thinking_budget: int = 0
    narration_consistency_enabled: bool = True
    narration_consistency_model: str = "gemini-2.5-pro"
    narration_consistency_disable_afc: bool = True
    narration_consistency_max_segments_per_request: int = 40
    narration_consistency_chunk_overlap: int = 1
    narration_consistency_min_similarity: float = 0.65

    # Layer 3 factual reviewer (runs before consistency harmonization)
    narration_factual_review_enabled: bool = True
    narration_factual_review_model: str = "claude-sonnet-4-5-20250929"
    narration_factual_review_disable_afc: bool = True
    narration_factual_review_rollout: Literal["shadow", "soft", "full"] = "full"
    narration_factual_review_max_segments: int = 20
    narration_factual_review_max_frames_per_segment: int = 5
    narration_factual_review_forced_terminal_seconds: float = 3.0
    narration_factual_review_neighbor_segments: int = 1
    narration_factual_review_anchor_confidence: float = 0.75
    narration_factual_review_boundary_risk_threshold: float = 0.65
    narration_factual_review_narration_apply_min_confidence: float = 0.75
    narration_factual_review_arm_label_apply_min_confidence: float = 0.70
    narration_factual_review_manipulation_upgrade_min_confidence: float = 0.85
    narration_factual_review_use_wrist_cameras: bool = True
    narration_factual_review_wrist_frames_per_segment: int = 3
    narration_factual_review_wrist_frame_size: int = 512
    narration_factual_review_wrist_event_window_seconds: float = 0.4
    narration_factual_review_primary_frames_per_segment: int = 3
    narration_factual_review_primary_frame_size: int = 512

    # Correction synthesis (rewrites inconsistent segments using review feedback)
    narration_correction_synthesis_enabled: bool = True

    # Provider batch APIs (asynchronous, discounted pricing on supported models)
    adapter_batch_mode: dict[str, bool] = {
        "gemini": False,
        "claude": False,
        "gpt": False,
    }
    batch_poll_interval_secs: float = 5.0
    batch_timeout_secs: int = 1800


# ---------------------------------------------------------------------------
# Boundary detection types
# ---------------------------------------------------------------------------


@dataclass
class BoundaryCandidate:
    """A potential segment boundary detected by ensemble voting."""

    frame_index: int
    confidence: float  # 0.0-1.0 composite score
    tier: str  # "confirmed", "likely", "candidate", "weak"
    cost_reduction: float
    frame_spread: float  # max distance between voter positions (0 if single voter)
    voters: list[str] = field(default_factory=list)
    voter_count: int = 0
    contradiction: bool = False
    contradicting_vlms: list[str] = field(default_factory=list)
