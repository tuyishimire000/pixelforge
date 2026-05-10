"""Test proprioception labeling fix: delta-direction vs broken median threshold.

Synthesises a left-arm speed signal that is mostly still with a brief approach
(frames 0-34) and a subtle retract around second 7 (frames 340-370), then
verifies that:

1. The old median-based labeling would mislabel the still phases as "Moving".
2. The new delta-direction labeling correctly identifies still vs moving.
3. PELT with the new tuning parameters detects the subtle retract changepoints.
"""

from __future__ import annotations

import numpy as np
import pytest

from core.ensemble.proprioception import (
    _build_pelt_segments,
    _prepare_arm_signals,
    _run_pelt_on_signal,
    _classify_speed_changepoints,
)
from core.ensemble.schemas import PipelineConfig


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_mostly_still_arm(
    n_frames: int = 500,
    fps: float = 50.0,
    approach_end: int = 35,
    retract_start: int = 340,
    retract_end: int = 370,
    approach_speed: float = 2.0,
    retract_speed: float = 0.4,
    noise_std: float = 0.005,
) -> np.ndarray:
    """Create a synthetic 7-DOF arm signal (6 joints + 1 gripper).

    The arm is still for the entire episode except:
    - A brief approach phase (frames 0 to approach_end) with fast joint motion
    - A subtle retract (frames retract_start to retract_end) with slow motion

    Returns shape (n_frames, 7).
    """
    rng = np.random.default_rng(42)
    states = np.zeros((n_frames, 7))

    # Base position with small noise
    base_joints = rng.normal(0, noise_std, (n_frames, 6))

    # Approach: ramp up joint positions (velocity = approach_speed rad/s)
    for f in range(1, approach_end):
        base_joints[f] = base_joints[f - 1] + (approach_speed / fps) * np.ones(6) / np.sqrt(6)

    # Hold position after approach
    for f in range(approach_end, n_frames):
        base_joints[f] = base_joints[approach_end - 1] + rng.normal(0, noise_std, 6)

    # Subtle retract: small motion around second 7
    for f in range(retract_start, retract_end):
        delta = (retract_speed / fps) * np.ones(6) / np.sqrt(6)
        base_joints[f] = base_joints[f - 1] + delta

    # Hold after retract
    for f in range(retract_end, n_frames):
        base_joints[f] = base_joints[retract_end - 1] + rng.normal(0, noise_std, 6)

    states[:, :6] = base_joints
    states[:, 6] = 0.0  # gripper stays closed
    return states


def _old_median_labeling(speed: np.ndarray, boundaries: list[int]) -> list[str]:
    """The OLD broken labeling logic (median threshold) for comparison."""
    median_speed = float(np.median(speed))
    labels = []
    for i in range(len(boundaries) - 1):
        sf = boundaries[i]
        ef = boundaries[i + 1]
        seg_mean = float(np.mean(speed[sf:ef]))
        labels.append("moving" if seg_mean > median_speed else "still")
    return labels


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestBuildPeltSegmentsLabeling:
    """Verify the delta-direction labeling fix."""

    @pytest.fixture()
    def arm_and_speed(self):
        arm_states = _make_mostly_still_arm()
        config = PipelineConfig()
        speed, _gripper = _prepare_arm_signals(
            arm_states, fps=50.0, smoothing_window=config.speed_smoothing_window
        )
        return arm_states, speed

    def test_old_median_labels_broken_for_mostly_still_arm(self, arm_and_speed):
        """Demonstrate the bug: median labeling marks still phases as 'Moving'."""
        _arm_states, speed = arm_and_speed
        config = PipelineConfig()

        speed_cps = _run_pelt_on_signal(
            speed,
            penalty_range=config.pelt_speed_penalty_range,
            min_size=config.pelt_speed_min_size,
            cost_model=config.pelt_cost_model_speed,
            use_crops=config.use_crops,
            crops_n_steps=config.crops_n_steps,
        )

        boundaries = sorted(set([0] + speed_cps + [len(speed)]))
        old_labels = _old_median_labeling(speed, boundaries)

        # With the old median logic, at least one segment that should be
        # "still" gets mislabeled as "moving" because median ≈ 0 for a
        # mostly-still arm.  We assert the bug exists (old logic is wrong).
        #
        # If PELT finds changepoints, the long still segment after the
        # approach should be labeled "still" but median makes it "moving".
        still_count = sum(1 for l in old_labels if l == "still")
        moving_count = sum(1 for l in old_labels if l == "moving")

        # With old logic, most or all segments are labeled "moving"
        # because median speed is near zero.
        assert moving_count >= still_count, (
            f"Expected old median logic to over-label as moving, "
            f"got moving={moving_count} still={still_count}"
        )

    def test_new_delta_labels_correct_for_mostly_still_arm(self, arm_and_speed):
        """New delta-direction labeling correctly identifies still phases."""
        _arm_states, speed = arm_and_speed
        config = PipelineConfig()

        speed_cps = _run_pelt_on_signal(
            speed,
            penalty_range=config.pelt_speed_penalty_range,
            min_size=config.pelt_speed_min_size,
            cost_model=config.pelt_cost_model_speed,
            use_crops=config.use_crops,
            crops_n_steps=config.crops_n_steps,
        )

        segments = _build_pelt_segments(
            speed, speed_cps, fps=50.0, arm_name="left",
            still_threshold=config.still_speed_threshold,
            min_delta=config.speed_event_min_delta,
        )

        # Should have at least one "still" segment (the long idle period)
        still_segments = [s for s in segments if s.name == "still"]
        moving_segments = [s for s in segments if s.name == "moving"]

        assert len(still_segments) >= 1, (
            f"Expected at least 1 still segment, got {len(still_segments)}. "
            f"Segments: {[(s.name, s.start_frame, s.end_frame) for s in segments]}"
        )
        assert len(moving_segments) >= 1, (
            f"Expected at least 1 moving segment (the approach), got {len(moving_segments)}."
        )

        # The longest segment should be "still" (the ~465-frame idle period)
        longest = max(segments, key=lambda s: s.end_frame - s.start_frame)
        assert longest.name == "still", (
            f"Longest segment should be 'still', got '{longest.name}' "
            f"(frames {longest.start_frame}-{longest.end_frame})"
        )


class TestPeltDetectsSubtleRetract:
    """Verify that the new PELT tuning detects subtle movements."""

    def test_pelt_finds_retract_changepoints(self):
        """PELT with new defaults should detect the subtle retract around frame 340."""
        arm_states = _make_mostly_still_arm()
        config = PipelineConfig()
        speed, _gripper = _prepare_arm_signals(
            arm_states, fps=50.0, smoothing_window=config.speed_smoothing_window
        )

        speed_cps = _run_pelt_on_signal(
            speed,
            penalty_range=config.pelt_speed_penalty_range,
            min_size=config.pelt_speed_min_size,
            cost_model=config.pelt_cost_model_speed,
            use_crops=config.use_crops,
            crops_n_steps=config.crops_n_steps,
        )

        # Should find changepoints near the retract region (340-370)
        retract_cps = [cp for cp in speed_cps if 320 <= cp <= 390]
        assert len(retract_cps) >= 1, (
            f"PELT should detect changepoint(s) near the retract (frames 320-390), "
            f"but found none. All changepoints: {speed_cps}"
        )

    def test_pelt_finds_approach_changepoints(self):
        """PELT should always detect the obvious approach."""
        arm_states = _make_mostly_still_arm()
        config = PipelineConfig()
        speed, _gripper = _prepare_arm_signals(
            arm_states, fps=50.0, smoothing_window=config.speed_smoothing_window
        )

        speed_cps = _run_pelt_on_signal(
            speed,
            penalty_range=config.pelt_speed_penalty_range,
            min_size=config.pelt_speed_min_size,
            cost_model=config.pelt_cost_model_speed,
            use_crops=config.use_crops,
            crops_n_steps=config.crops_n_steps,
        )

        approach_cps = [cp for cp in speed_cps if cp <= 50]
        assert len(approach_cps) >= 1, (
            f"PELT should detect the approach (frames 0-35), "
            f"but found no changepoints <= 50. All changepoints: {speed_cps}"
        )

    def test_events_include_velocity_onset_and_zero_for_retract(self):
        """Speed events should include onset/zero around the retract."""
        arm_states = _make_mostly_still_arm()
        config = PipelineConfig()
        speed, _gripper = _prepare_arm_signals(
            arm_states, fps=50.0, smoothing_window=config.speed_smoothing_window
        )

        speed_cps = _run_pelt_on_signal(
            speed,
            penalty_range=config.pelt_speed_penalty_range,
            min_size=config.pelt_speed_min_size,
            cost_model=config.pelt_cost_model_speed,
            use_crops=config.use_crops,
            crops_n_steps=config.crops_n_steps,
        )

        events = _classify_speed_changepoints(
            speed, speed_cps, "left", fps=50.0,
            min_delta=config.speed_event_min_delta,
            min_size=config.pelt_speed_min_size,
        )

        retract_events = [
            e for e in events
            if 300 <= e.frame_index <= 400
        ]
        assert len(retract_events) >= 1, (
            f"Expected velocity events near retract (frames 300-400), "
            f"found none. All events: "
            f"{[(e.event_type, e.frame_index) for e in events]}"
        )


class TestSegmentLabelingEdgeCases:
    """Edge cases for the new labeling logic."""

    def test_all_still_arm(self):
        """An arm that never moves should be labeled entirely 'still'."""
        rng = np.random.default_rng(99)
        n = 500
        # Tiny noise, no real motion
        speed = np.abs(rng.normal(0, 0.001, n))
        # No changepoints
        segments = _build_pelt_segments(
            speed, [], fps=50.0, arm_name="left",
            still_threshold=0.05, min_delta=0.05,
        )
        assert len(segments) == 1
        assert segments[0].name == "still"

    def test_all_moving_arm(self):
        """An arm moving the entire time should be labeled 'moving'."""
        n = 500
        speed = np.full(n, 2.0)  # constant 2 rad/s
        segments = _build_pelt_segments(
            speed, [], fps=50.0, arm_name="right",
            still_threshold=0.05, min_delta=0.05,
        )
        assert len(segments) == 1
        assert segments[0].name == "moving"

    def test_single_changepoint_moving_to_still(self):
        """A single changepoint where speed drops should produce moving->still."""
        speed = np.concatenate([np.full(100, 1.5), np.full(100, 0.01)])
        segments = _build_pelt_segments(
            speed, [100], fps=50.0, arm_name="left",
            still_threshold=0.05, min_delta=0.05,
        )
        assert len(segments) == 2
        assert segments[0].name == "moving"
        assert segments[1].name == "still"

    def test_single_changepoint_still_to_moving(self):
        """A single changepoint where speed increases should produce still->moving."""
        speed = np.concatenate([np.full(100, 0.01), np.full(100, 1.5)])
        segments = _build_pelt_segments(
            speed, [100], fps=50.0, arm_name="left",
            still_threshold=0.05, min_delta=0.05,
        )
        assert len(segments) == 2
        assert segments[0].name == "still"
        assert segments[1].name == "moving"

    def test_ambiguous_delta_falls_back_to_absolute(self):
        """Sub-threshold delta should fall back to absolute threshold."""
        # Three segments: all around the noise floor, with tiny deltas
        speed = np.concatenate([
            np.full(100, 0.02),   # below threshold -> still
            np.full(100, 0.03),   # delta=0.01 (sub-threshold), still below 0.05 -> still
            np.full(100, 0.08),   # delta=0.05 (at threshold), above 0.05 -> moving
        ])
        segments = _build_pelt_segments(
            speed, [100, 200], fps=50.0, arm_name="left",
            still_threshold=0.05, min_delta=0.05,
        )
        assert len(segments) == 3
        assert segments[0].name == "still"
        assert segments[1].name == "still"  # ambiguous delta, falls back to absolute
        assert segments[2].name == "moving"
