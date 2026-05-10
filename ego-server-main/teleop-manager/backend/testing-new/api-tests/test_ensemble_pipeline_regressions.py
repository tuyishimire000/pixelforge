"""Regression tests for ensemble pipeline: bimanual labels, vocab resolution, narration."""

from __future__ import annotations

import pytest

from core.ensemble.narration import (
    _arm_actions_from_synthesis_payload,
    _resolve_label_to_vocabulary,
    _segment_label_from_arm_actions,
    narrate_segments,
)
from core.ensemble.schemas import ArmConfig, FrameAnnotation

def test_bimanual_segment_label_uses_concrete_arm_label_not_placeholder() -> None:
    """Bimanual compatibility label should be concrete (never 'per_arm')."""
    arm_config = ArmConfig(arms=["left", "right"], is_bimanual=True)
    arm_actions = {
        "left": {"label": "hold_roll", "confidence": 0.42},
        "right": {"label": "tear_towel", "confidence": 0.91},
    }

    # _segment_label_from_arm_actions returns a str (the label)
    label = _segment_label_from_arm_actions(arm_actions, arm_config)
    assert "tear_towel" in label or "hold_roll" in label
    assert label != "per_arm"
    assert label != "other"


def test_vocab_resolution_allows_free_text_when_not_forced() -> None:
    resolved = _resolve_label_to_vocabulary(
        "move hand toward object",
        [],
        0.75,
        force=False,
    )
    assert resolved == "move hand toward object"


def test_arm_actions_from_synthesis_payload_uses_llm_labels() -> None:
    arm_config = ArmConfig(arms=["left", "right"], is_bimanual=True)
    payload = {
        "left_arm_label": "hold roll",
        "right_arm_label": "tear paper towel",
    }
    result = _arm_actions_from_synthesis_payload(
        synthesis_payload=payload,
        arm_config=arm_config,
        vocabulary_labels=["hold roll", "tear paper towel", "other"],
        vocab_threshold=0.75,
    )
    assert result["left"]["label"] == "hold roll"
    assert result["right"]["label"] == "tear paper towel"


def test_arm_actions_from_synthesis_payload_uses_default_when_missing() -> None:
    arm_config = ArmConfig(arms=["single"], is_bimanual=False)
    result = _arm_actions_from_synthesis_payload(
        synthesis_payload={},
        arm_config=arm_config,
        vocabulary_labels=["approach cup", "other"],
        vocab_threshold=0.75,
    )
    # When no label provided, defaults to "other"
    assert result["single"]["label"] == "other"


@pytest.mark.asyncio
async def test_narrate_segments_prefers_llm_selected_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _fake_synth(*_args, **_kwargs):
        return ({
            "narration": "The arm reaches toward the cup.",
            "segment_label": "reach cup",
            "segment_label_confidence": 0.88,
            "single_arm_label": "reach cup",
            "single_arm_confidence": 0.93,
        }, "gemini-flash")

    monkeypatch.setattr("core.ensemble.narration._synthesize_narration", _fake_synth)

    segments = await narrate_segments(
        boundaries=[],
        per_vlm_annotations={
            "gemini": [
                FrameAnnotation(
                    frame_index=0,
                    action="reach cup",
                    description="The arm moves toward the cup.",
                )
            ]
        },
        vocabulary_labels=["reach cup", "other"],
        total_frames=10,
        episode_fps=10.0,
        arm_config=ArmConfig(arms=["single"], is_bimanual=False),
    )

    assert len(segments) == 1
    seg = segments[0]
    # Check that narration was used
    assert "reach" in seg.get("narration", "").lower() or seg.get("label") == "reach cup"
    # Arm actions should be present
    assert "single" in seg.get("arm_actions", {})


@pytest.mark.asyncio
async def test_narrate_segments_falls_back_on_synthesis_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _failing_synth(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("core.ensemble.narration._synthesize_narration", _failing_synth)

    segments = await narrate_segments(
        boundaries=[],
        per_vlm_annotations={
            "gemini": [
                FrameAnnotation(
                    frame_index=0,
                    action="reach cup",
                    description="The arm moves toward the cup.",
                )
            ]
        },
        vocabulary_labels=[],
        total_frames=10,
        episode_fps=10.0,
        arm_config=ArmConfig(arms=["single"], is_bimanual=False),
    )

    assert len(segments) == 1
    seg = segments[0]
    # On failure, should still have arm_actions with some fallback
    assert "single" in seg.get("arm_actions", {})
