"""Unit tests for Layer 3 factual review helper behavior."""

from __future__ import annotations


from core.ensemble.factual_review import (
    _compute_chunk_size,
    _default_non_manip_label,
    _group_media_by_segment,
    _index_segments_for_review,
    _manipulation_evidence_gate,
    _pick_wrist_frame_indices,
    _primary_frame_size,
    _primary_frames_per_segment,
    _select_review_targets,
    _wrist_frame_size,
    _wrist_frames_per_segment,
)
from core.ensemble.schemas import PipelineConfig


def _segments_fixture() -> list[dict]:
    return [
        {
            "id": "s1",
            "start_frame": 0,
            "end_frame": 99,
            "start_seconds": 0.0,
            "end_seconds": 1.98,
            "narration": "The right arm approaches the towel.",
            "arm_actions": {"right": {"label": "reach", "confidence": 0.8}},
            "boundary_confidence": 0.9,
        },
        {
            "id": "s2",
            "start_frame": 100,
            "end_frame": 199,
            "start_seconds": 2.0,
            "end_seconds": 3.98,
            "narration": "Both arms retract toward home.",
            "arm_actions": {"left": {"label": "hold towel", "confidence": 0.9}},
            "boundary_confidence": 0.6,
            "boundary_tier_start": "candidate",
        },
        {
            "id": "s3",
            "start_frame": 200,
            "end_frame": 299,
            "start_seconds": 4.0,
            "end_seconds": 5.98,
            "narration": "Both arms are idle.",
            "arm_actions": {"left": {"label": "idle", "confidence": 0.8}},
            "boundary_confidence": 0.95,
        },
    ]


def test_terminal_window_segments_are_always_selected() -> None:
    cfg = PipelineConfig(
        narration_factual_review_forced_terminal_seconds=2.5,
        narration_factual_review_max_segments=10,
    )
    meta = _index_segments_for_review(_segments_fixture(), agreement_scores={}, config=cfg)
    selected = _select_review_targets(meta, config=cfg)
    selected_ids = {row["segment_id"] for row in selected}
    assert "s3" in selected_ids  # terminal window


def test_manipulation_gate_requires_text_or_proprio_signal() -> None:
    assert _manipulation_evidence_gate(
        {"textual_manipulation_signals": 2, "proprio_contact_signals": 0}
    )
    assert _manipulation_evidence_gate(
        {"textual_manipulation_signals": 0, "proprio_contact_signals": 1}
    )
    assert not _manipulation_evidence_gate(
        {"textual_manipulation_signals": 1, "proprio_contact_signals": 0}
    )


def test_default_non_manip_label_prefers_retract_hint() -> None:
    seg = {
        "narration": "Both arms retract and return home.",
        "arm_actions": {"left": {"label": "pull towel"}},
    }
    assert _default_non_manip_label(seg, "left") == "return_home"


def test_default_non_manip_label_uses_arm_specific_idle_hints() -> None:
    seg = {
        "narration": "The right arm pulls the towel while the left arm remains idle.",
        "arm_actions": {
            "left": {"label": "hold roll"},
            "right": {"label": "pull towel"},
        },
    }
    assert _default_non_manip_label(seg, "left") == "idle"
    assert _default_non_manip_label(seg, "right") == "unknown"


def test_pick_wrist_frame_indices_prioritizes_events_and_bounds() -> None:
    picked = _pick_wrist_frame_indices(
        start_frame=100,
        end_frame=140,
        event_frames=[110, 135],
        max_frames=4,
        event_window_frames=10,
    )
    assert picked[0] >= 100
    assert picked[-1] <= 140
    assert 110 in picked


def test_default_config_wrist_frames_per_segment() -> None:
    cfg = PipelineConfig()
    assert _wrist_frames_per_segment(cfg) == 3
    assert _wrist_frames_per_segment(None) == 3


def test_default_config_wrist_frame_size() -> None:
    cfg = PipelineConfig()
    assert _wrist_frame_size(cfg) == 512
    assert _wrist_frame_size(None) == 512


def test_default_config_primary_frames_per_segment() -> None:
    cfg = PipelineConfig()
    assert cfg.narration_factual_review_primary_frames_per_segment == 3
    assert _primary_frames_per_segment(cfg) == 3
    assert _primary_frames_per_segment(None) == 3


def test_default_config_primary_frame_size() -> None:
    cfg = PipelineConfig()
    assert _primary_frame_size(cfg) == 512
    assert _primary_frame_size(None) == 512


def test_group_media_by_segment_merges_and_orders() -> None:
    wrist = [
        {"segment_id": "s1", "arm": "right", "frame_index": 115, "seconds": 2.3, "jpeg_bytes": b"wr"},
        {"segment_id": "s1", "arm": "left", "frame_index": 110, "seconds": 2.2, "jpeg_bytes": b"wl"},
        {"segment_id": "s2", "arm": "left", "frame_index": 200, "seconds": 4.0, "jpeg_bytes": b"w2"},
    ]
    primary = [
        {"segment_id": "s1", "frame_index": 112, "seconds": 2.24, "jpeg_bytes": b"p1"},
        {"segment_id": "s2", "frame_index": 205, "seconds": 4.1, "jpeg_bytes": b"p2"},
    ]
    grouped = _group_media_by_segment(wrist, primary)
    assert list(grouped.keys()) == ["s1", "s2"]
    s1_items = grouped["s1"]
    # Wrist items first (sorted by arm then frame), then overhead.
    assert s1_items[0]["kind"] == "wrist"
    assert s1_items[0]["arm"] == "left"
    assert s1_items[1]["kind"] == "wrist"
    assert s1_items[1]["arm"] == "right"
    assert s1_items[2]["kind"] == "overhead"
    assert len(grouped["s2"]) == 2


# -- _compute_chunk_size ---------------------------------------------------

def test_compute_chunk_size_bimanual_with_primary() -> None:
    """Bimanual (2 arms x 3 wrist frames) + 3 primary = 9 imgs/seg -> 11."""
    assert _compute_chunk_size(
        arm_count=2,
        wrist_frames_per_segment=3,
        primary_frames_per_segment=3,
        wrist_enabled=True,
        primary_enabled=True,
    ) == 11


def test_compute_chunk_size_single_arm_with_primary() -> None:
    """Single-arm (1 x 3) + 3 primary = 6 imgs/seg -> 16."""
    assert _compute_chunk_size(
        arm_count=1,
        wrist_frames_per_segment=3,
        primary_frames_per_segment=3,
        wrist_enabled=True,
        primary_enabled=True,
    ) == 16


def test_compute_chunk_size_wrist_only_bimanual() -> None:
    """Bimanual wrist-only (2 x 3) = 6 imgs/seg -> 16."""
    assert _compute_chunk_size(
        arm_count=2,
        wrist_frames_per_segment=3,
        primary_frames_per_segment=3,
        wrist_enabled=True,
        primary_enabled=False,
    ) == 16


def test_compute_chunk_size_no_images() -> None:
    """No cameras enabled -> fallback of 20."""
    assert _compute_chunk_size(
        arm_count=0,
        wrist_frames_per_segment=3,
        primary_frames_per_segment=3,
        wrist_enabled=False,
        primary_enabled=False,
    ) == 20
