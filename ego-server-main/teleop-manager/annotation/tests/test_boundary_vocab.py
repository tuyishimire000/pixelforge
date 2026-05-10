"""Tests for vocab-anchored boundary detection."""

from __future__ import annotations

import numpy as np
import pytest

from annotator.boundary import (
    MIN_VOCAB_LABELS_FOR_ANCHORING,
    detect_boundaries_with_debug,
    detect_changepoints_pelt,
    detect_changepoints_pelt_multivariate,
)
from annotator.embedding import embed_against_vocabulary
from annotator.schemas import FrameAnnotation, PipelineConfig


# ── embed_against_vocabulary ────────────────────────────────────────────────


class TestEmbedAgainstVocabulary:
    def test_output_shape(self):
        descriptions = ["approach the cup", "grasp the cup", "lift the cup"]
        vocab = ["approach cup", "grasp cup", "lift cup", "place cup"]
        result = embed_against_vocabulary(descriptions, vocab)
        assert result.shape == (3, 4)

    def test_rows_sum_to_one(self):
        descriptions = ["move toward the object", "pick up the item"]
        vocab = ["approach object", "grasp object", "place object"]
        result = embed_against_vocabulary(descriptions, vocab)
        row_sums = np.sum(result, axis=1)
        np.testing.assert_allclose(row_sums, 1.0, atol=1e-5)

    def test_empty_descriptions(self):
        result = embed_against_vocabulary([], ["label_a", "label_b"])
        assert result.shape == (0, 2)

    def test_empty_vocab(self):
        result = embed_against_vocabulary(["hello"], [])
        assert result.shape == (1, 0)

    def test_dominant_label_is_not_idle(self):
        descriptions = ["reaching toward the cup on the table"]
        vocab = ["approach cup", "grasp cup", "place cup", "idle"]
        result = embed_against_vocabulary(descriptions, vocab)
        # "reaching toward the cup" should NOT match "idle"
        dominant_idx = int(np.argmax(result[0]))
        assert dominant_idx != 3, "Active description should not map to 'idle'"

    def test_temperature_affects_sharpness(self):
        descriptions = ["pick up the cup"]
        vocab = ["approach cup", "grasp cup", "lift cup", "place cup"]

        sharp = embed_against_vocabulary(descriptions, vocab, softmax_temperature=0.01)
        soft = embed_against_vocabulary(descriptions, vocab, softmax_temperature=1.0)

        # Sharper temperature → higher max probability
        assert float(np.max(sharp)) > float(np.max(soft))


# ── detect_changepoints_pelt_multivariate ───────────────────────────────────


class TestPeltMultivariate:
    def test_constant_signal_no_changepoints(self):
        """A constant distribution should produce no changepoints."""
        # 20 frames, all with same distribution
        signal = np.tile([0.8, 0.1, 0.05, 0.05], (20, 1)).astype(np.float32)
        config = PipelineConfig(use_crops=False, pelt_similarity_penalty=1.0)
        cps, meta = detect_changepoints_pelt_multivariate(signal, config)
        assert len(cps) == 0

    def test_clear_shift_detected(self):
        """A sharp distributional shift should produce a changepoint."""
        # 10 frames of "approach" dominant, then 10 frames of "grasp" dominant
        phase_a = np.tile([0.8, 0.1, 0.05, 0.05], (10, 1))
        phase_b = np.tile([0.1, 0.8, 0.05, 0.05], (10, 1))
        signal = np.vstack([phase_a, phase_b]).astype(np.float32)

        config = PipelineConfig(
            use_crops=False,
            pelt_similarity_penalty=0.01,
            pelt_similarity_min_size=2,
        )
        cps, meta = detect_changepoints_pelt_multivariate(signal, config)
        assert len(cps) >= 1
        # The changepoint should be near frame 10
        cp_positions = [cp["frame_index"] for cp in cps]
        assert any(8 <= p <= 12 for p in cp_positions), f"Expected CP near 10, got {cp_positions}"

    def test_too_short_signal(self):
        signal = np.array([[0.5, 0.5]], dtype=np.float32)
        config = PipelineConfig(pelt_similarity_min_size=2)
        cps, meta = detect_changepoints_pelt_multivariate(signal, config)
        assert len(cps) == 0
        assert meta["method"] == "skipped"

    def test_cost_reduction_nonnegative(self):
        """Changepoints should have non-negative cost_reduction."""
        phase_a = np.tile([0.9, 0.05, 0.05], (10, 1))
        phase_b = np.tile([0.05, 0.9, 0.05], (10, 1))
        signal = np.vstack([phase_a, phase_b]).astype(np.float32)

        config = PipelineConfig(
            use_crops=False,
            pelt_similarity_penalty=0.01,
            pelt_similarity_min_size=2,
        )
        cps, _ = detect_changepoints_pelt_multivariate(signal, config)
        assert len(cps) >= 1, "Should detect at least one changepoint"
        for cp in cps:
            assert cp["cost_reduction"] >= 0


# ── Integration: vocab-anchored vs legacy ───────────────────────────────────


def _make_annotations(descriptions: list[str]) -> dict[str, list[FrameAnnotation]]:
    """Build per-VLM annotations from a single set of descriptions."""
    annotations = [
        FrameAnnotation(frame_index=i * 10, description=desc)
        for i, desc in enumerate(descriptions)
    ]
    return {"vlm_a": annotations, "vlm_b": annotations}


class TestVocabAnchoredIntegration:
    def test_fallback_when_no_vocab(self):
        """Without vocab labels, should use consecutive similarity mode."""
        descriptions = [
            "robot arm approaches the cup",
            "robot arm reaches for the cup",
            "robot arm grasps the cup",
            "robot arm lifts the cup",
            "robot arm moves the cup",
            "robot arm places the cup",
        ]
        per_vlm = _make_annotations(descriptions)
        config = PipelineConfig(use_crops=False, pelt_similarity_penalty=0.01)
        _, debug = detect_boundaries_with_debug(per_vlm, config)
        assert debug["mode"] == "consecutive_similarity"

    def test_vocab_mode_engaged(self):
        """With enough vocab labels and config enabled, should use vocab mode."""
        descriptions = [
            "robot arm approaches the cup",
            "robot arm reaches for the cup",
            "robot arm grasps the cup",
            "robot arm lifts the cup",
            "robot arm moves the cup",
            "robot arm places the cup",
        ]
        vocab = ["approach cup", "grasp cup", "lift cup", "place cup", "idle"]
        per_vlm = _make_annotations(descriptions)
        config = PipelineConfig(
            use_crops=False,
            pelt_similarity_penalty=0.01,
            vocab_anchored_boundaries=True,
        )
        _, debug = detect_boundaries_with_debug(
            per_vlm, config, vocabulary_labels=vocab,
        )
        assert debug["mode"] == "vocab_anchored"

    def test_too_few_labels_falls_back(self):
        """Fewer than MIN_VOCAB_LABELS_FOR_ANCHORING → consecutive similarity."""
        descriptions = [
            "approach", "approach", "grasp", "grasp", "lift", "lift",
        ]
        vocab = ["approach", "grasp"]  # only 2, below threshold
        per_vlm = _make_annotations(descriptions)
        config = PipelineConfig(vocab_anchored_boundaries=True)
        _, debug = detect_boundaries_with_debug(
            per_vlm, config, vocabulary_labels=vocab,
        )
        assert debug["mode"] == "consecutive_similarity"

    def test_config_disabled_falls_back(self):
        """Config disabled → consecutive similarity even with vocab labels."""
        descriptions = ["a", "b", "c", "d", "e", "f"]
        vocab = ["label_a", "label_b", "label_c", "label_d", "label_e"]
        per_vlm = _make_annotations(descriptions)
        config = PipelineConfig(vocab_anchored_boundaries=False)
        _, debug = detect_boundaries_with_debug(
            per_vlm, config, vocabulary_labels=vocab,
        )
        assert debug["mode"] == "consecutive_similarity"

    def test_vocab_anchored_fewer_false_boundaries(self):
        """Vocab-anchored should find fewer boundaries for rephrased same-action descriptions."""
        # All describe the same action ("approach cup") with different phrasing
        descriptions = [
            "the robot arm moves toward the cup on the table",
            "the gripper approaches the cup from above",
            "positioning the end effector near the cup handle",
            "the arm extends toward the red cup",
            "reaching for the cup on the counter",
            "the robot moves closer to the target cup",
            "approaching the cup with open gripper",
            "the arm descends toward the cup",
        ]

        vocab = [
            "approach cup",
            "grasp cup",
            "lift cup",
            "place cup",
            "idle",
        ]

        per_vlm = _make_annotations(descriptions)
        config = PipelineConfig(
            use_crops=False,
            pelt_similarity_penalty=0.01,
            pelt_similarity_min_size=2,
        )

        # Legacy mode
        legacy_bounds, _ = detect_boundaries_with_debug(per_vlm, config)

        # Vocab-anchored mode
        vocab_bounds, _ = detect_boundaries_with_debug(
            per_vlm, config, vocabulary_labels=vocab,
        )

        # Vocab-anchored should find fewer or equal boundaries
        assert len(vocab_bounds) <= len(legacy_bounds), (
            f"Vocab-anchored ({len(vocab_bounds)}) should not find more boundaries "
            f"than legacy ({len(legacy_bounds)}) for same-action descriptions"
        )
