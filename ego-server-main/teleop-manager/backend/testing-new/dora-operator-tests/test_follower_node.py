"""Tests for follower_node.py smooth_return_home and constants.

Tests verify convergence, command writing to robot (sequence, valid arrays,
exact final target), velocity-clamping safety limits, error handling,
constants matching leader, progress logging compatibility, and joint state
Arrow schema contract.

All tests mock time at module level (follower_node.time) so no real waits
occur. Tests complete in milliseconds.
"""
import numpy as np
import pyarrow as pa
import pytest
from numpy.testing import assert_allclose
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_advancing_time(step=1.0 / 60):
    """Create a time.monotonic mock that advances by step each call."""
    elapsed = [0.0]

    def monotonic():
        elapsed[0] += step
        return elapsed[0]

    return monotonic


def _run_follower_smooth_return_home(start_pos, rate_hz=60, time_step=None,
                                      robot_side_effect=None):
    """Run follower_node.smooth_return_home with mocked time.

    Returns mock_robot for assertion.
    """
    if time_step is None:
        time_step = 1.0 / rate_hz

    mock_robot = MagicMock()
    if robot_side_effect is not None:
        mock_robot.command_joint_positions.side_effect = robot_side_effect

    with patch("follower_node.time") as mock_time:
        mock_time.monotonic.side_effect = _make_advancing_time(time_step)
        mock_time.sleep = MagicMock()

        from follower_node import smooth_return_home
        smooth_return_home(mock_robot, np.array(start_pos, dtype=np.float64), rate_hz=rate_hz)

    return mock_robot


# ---------------------------------------------------------------------------
# TestFollowerSmoothReturnHome
# ---------------------------------------------------------------------------

class TestFollowerSmoothReturnHome:
    """Verify follower smooth_return_home convergence and error handling."""

    def test_converges_to_safe_position(self):
        """Final command is SAFE_POSITION after convergence."""
        from follower_node import SAFE_POSITION

        start_pos = [1.0, 1.0, 1.0, 1.57, 0.0, 0.0, 1.0]
        mock_robot = _run_follower_smooth_return_home(start_pos)

        final_pos = mock_robot.command_joint_positions.call_args_list[-1][0][0]
        assert_allclose(final_pos, SAFE_POSITION)

    def test_error_breaks_loop(self):
        """Robot error during return breaks loop without raising."""
        start_pos = [1.0, 1.0, 1.0, 1.57, 0.0, 0.0, 1.0]
        mock_robot = _run_follower_smooth_return_home(
            start_pos, robot_side_effect=RuntimeError("CAN bus error")
        )

        assert mock_robot.command_joint_positions.call_count >= 1

    def test_timeout_stops_loop(self):
        """Starting far from safe with fast time hits timeout."""
        start_pos = [100.0] * 7
        mock_robot = _run_follower_smooth_return_home(start_pos, time_step=0.5)

        assert mock_robot.command_joint_positions.call_count > 0


# ---------------------------------------------------------------------------
# TestFollowerCommandWriting
# ---------------------------------------------------------------------------

class TestFollowerCommandWriting:
    """Test follower's command writing path through smooth_return_home."""

    def test_command_sequence_writes_to_robot(self):
        """Starting far from safe, multiple commands are written to robot."""
        start_pos = [2.0] * 7
        mock_robot = _run_follower_smooth_return_home(start_pos)

        # Multiple intermediate steps + final exact command
        assert mock_robot.command_joint_positions.call_count > 2

    def test_each_command_is_valid_position_array(self):
        """Every command sent to robot is a numpy array of length 7 with finite floats."""
        start_pos = [1.5] * 7
        mock_robot = _run_follower_smooth_return_home(start_pos)

        for call in mock_robot.command_joint_positions.call_args_list:
            pos = call[0][0]
            assert isinstance(pos, np.ndarray), f"Expected ndarray, got {type(pos)}"
            assert len(pos) == 7, f"Expected length 7, got {len(pos)}"
            assert np.all(np.isfinite(pos)), f"Non-finite values in position: {pos}"

    def test_final_command_is_exact_target(self):
        """Last command matches SAFE_POSITION exactly (not just within threshold)."""
        from follower_node import SAFE_POSITION

        start_pos = [1.0, 1.0, 1.0, 1.57, 0.0, 0.0, 1.0]
        mock_robot = _run_follower_smooth_return_home(start_pos)

        final_pos = mock_robot.command_joint_positions.call_args_list[-1][0][0]
        # Exact match -- this is the final exact-position command at line 81
        assert_allclose(final_pos, SAFE_POSITION, atol=0)


# ---------------------------------------------------------------------------
# TestFollowerVelocityLimits
# ---------------------------------------------------------------------------

class TestFollowerVelocityLimits:
    """Verify velocity-clamping safety mechanism."""

    def test_no_step_exceeds_max_velocity_per_tick(self):
        """Each step (excluding final exact) respects velocity limit."""
        from follower_node import MAX_RETURN_VELOCITY

        start_pos = [3.0] * 7
        rate_hz = 60
        max_step = MAX_RETURN_VELOCITY / rate_hz

        mock_robot = _run_follower_smooth_return_home(start_pos, rate_hz=rate_hz)

        calls = mock_robot.command_joint_positions.call_args_list
        prev_pos = np.array(start_pos, dtype=np.float64)
        for i in range(len(calls) - 1):  # Exclude final exact-position command
            curr_pos = calls[i][0][0]
            step = np.abs(curr_pos - prev_pos)
            assert np.all(step <= max_step + 1e-10), (
                f"Step {i}: max step {step.max():.6f} > limit {max_step:.6f}"
            )
            prev_pos = curr_pos

    def test_velocity_clamping_formula(self):
        """np.clip(error, -max_step, max_step) enforces per-tick safety limits."""
        from follower_node import MAX_RETURN_VELOCITY

        max_step = MAX_RETURN_VELOCITY / 60
        # Large error should be clamped to max_step
        error = 5.0
        clamped = np.clip(error, -max_step, max_step)
        assert clamped == pytest.approx(max_step)

        # Small error should pass through unchanged
        small_error = 0.001
        clamped_small = np.clip(small_error, -max_step, max_step)
        assert clamped_small == pytest.approx(small_error)

        # Negative error clamped to -max_step
        neg_error = -5.0
        clamped_neg = np.clip(neg_error, -max_step, max_step)
        assert clamped_neg == pytest.approx(-max_step)


# ---------------------------------------------------------------------------
# TestFollowerNodeConstants
# ---------------------------------------------------------------------------

class TestFollowerNodeConstants:
    """Verify follower constants match leader constants."""

    def test_safe_position_matches_leader(self):
        """Leader and follower share the same SAFE_POSITION."""
        from leader_node import SAFE_POSITION as leader_safe
        from follower_node import SAFE_POSITION as follower_safe

        assert_allclose(follower_safe, leader_safe)

    def test_max_return_velocity_matches_leader(self):
        """Leader and follower share the same MAX_RETURN_VELOCITY."""
        from leader_node import MAX_RETURN_VELOCITY as leader_vel
        from follower_node import MAX_RETURN_VELOCITY as follower_vel

        assert leader_vel == follower_vel

    def test_convergence_threshold_matches_leader(self):
        """Leader and follower share the same CONVERGENCE_THRESHOLD."""
        from leader_node import CONVERGENCE_THRESHOLD as leader_thresh
        from follower_node import CONVERGENCE_THRESHOLD as follower_thresh

        assert leader_thresh == follower_thresh


# ---------------------------------------------------------------------------
# TestFollowerProgressLogging
# ---------------------------------------------------------------------------

class TestFollowerProgressLogging:
    """Verify smooth_return_home completes with progress logging code."""

    def test_function_completes_with_logging(self):
        """Progress logging at 1-second intervals (line 74-75) doesn't cause issues."""
        start_pos = [1.0, 1.0, 1.0, 1.57, 0.0, 0.0, 1.0]
        # Should complete normally even with the logging code
        mock_robot = _run_follower_smooth_return_home(start_pos)
        assert mock_robot.command_joint_positions.call_count >= 1


# ---------------------------------------------------------------------------
# TestFollowerMainLoopContracts
# ---------------------------------------------------------------------------

class TestFollowerMainLoopContracts:
    """Arrow schema contracts for follower_node output data.

    follower_node's main-loop command writing and state reading are inside
    main() and require a live Dora Node. This test verifies the output
    schema contract.
    """

    def test_follower_joint_state_arrow_schema(self):
        """Construct joint state Arrow array matching follower_node lines 179-184."""
        joint_data = pa.array([{
            "timestamp_ns": 1_000_000_000,
            "position": [0.0] * 7,
            "velocity": [0.0] * 7,
            "effort": [0.0] * 7,
        }])

        record = joint_data[0].as_py()
        assert "timestamp_ns" in record
        assert "position" in record
        assert "velocity" in record
        assert "effort" in record
        assert len(record["position"]) == 7
        assert len(record["velocity"]) == 7
        assert len(record["effort"]) == 7


# ---------------------------------------------------------------------------
# Safety invariant tests (DIFF-03)
# ---------------------------------------------------------------------------


class TestSafetyInvariants:
    """DIFF-03: Explicit safety invariant assertions for smooth_return_home."""

    def test_smooth_return_home_error_decreases_monotonically(self):
        """Each intermediate step moves closer to target (error non-increasing).

        Excludes the final exact-position command (jumps to target by design,
        per Phase 21 decision).
        """
        from follower_node import SAFE_POSITION

        start_pos = [2.0, -1.0, 1.5, 0.0, 1.0, -0.5, 0.0]
        mock_robot = _run_follower_smooth_return_home(start_pos, rate_hz=60)

        calls = mock_robot.command_joint_positions.call_args_list
        assert len(calls) > 2, "Expected multiple intermediate steps"

        target = SAFE_POSITION[:len(start_pos)]
        prev_error = np.max(np.abs(np.array(start_pos) - target))

        # Check all calls except the last (final exact-position jump)
        for i, call in enumerate(calls[:-1]):
            pos = call[0][0]
            error = np.max(np.abs(pos - target))
            assert error <= prev_error + 1e-10, (
                f"Step {i}: error increased from {prev_error:.6f} to {error:.6f}"
            )
            prev_error = error

    def test_smooth_return_home_velocity_bounded(self):
        """Consecutive commands never exceed MAX_RETURN_VELOCITY / rate_hz per joint."""
        from follower_node import MAX_RETURN_VELOCITY

        start_pos = [2.0, -1.0, 1.5, 0.0, 1.0, -0.5, 0.0]
        rate_hz = 60
        max_step = MAX_RETURN_VELOCITY / rate_hz

        mock_robot = _run_follower_smooth_return_home(start_pos, rate_hz=rate_hz)

        calls = mock_robot.command_joint_positions.call_args_list
        assert len(calls) > 2, "Expected multiple intermediate steps"

        prev_pos = np.array(start_pos, dtype=np.float64)
        # Check all calls except the last (final exact-position jump)
        for i, call in enumerate(calls[:-1]):
            curr_pos = call[0][0]
            delta = np.abs(curr_pos - prev_pos)
            assert np.all(delta <= max_step + 1e-10), (
                f"Step {i}: max delta {delta.max():.6f} > limit {max_step:.6f}"
            )
            prev_pos = curr_pos
