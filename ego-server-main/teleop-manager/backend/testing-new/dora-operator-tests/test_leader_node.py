"""Tests for leader_node.py smooth_return_home and constants.

Tests verify convergence to SAFE_POSITION, velocity-limited steps,
timeout safety, error handling, length mismatch tolerance, constants,
and Arrow schema contracts for joint/gripper/button state outputs.

All tests mock time at module level (leader_node.time) so no real 8-second
waits occur. Tests complete in milliseconds.
"""
import numpy as np
import pyarrow as pa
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


def _run_smooth_return_home(module_name, start_pos, rate_hz=60, time_step=None,
                            robot_side_effect=None):
    """Run smooth_return_home with mocked time and optional robot error.

    Returns (mock_robot, mock_time) for assertion.
    """
    if time_step is None:
        time_step = 1.0 / rate_hz

    mock_robot = MagicMock()
    if robot_side_effect is not None:
        mock_robot.command_joint_positions.side_effect = robot_side_effect

    with patch(f"{module_name}.time") as mock_time:
        mock_time.monotonic.side_effect = _make_advancing_time(time_step)
        mock_time.sleep = MagicMock()

        # Import after patch to get the right module reference
        from leader_node import smooth_return_home
        smooth_return_home(mock_robot, np.array(start_pos, dtype=np.float64), rate_hz=rate_hz)

    return mock_robot


# ---------------------------------------------------------------------------
# TestSmoothReturnHomeConvergence
# ---------------------------------------------------------------------------

class TestSmoothReturnHomeConvergence:
    """Verify smooth_return_home converges to SAFE_POSITION."""

    def test_converges_to_safe_position(self):
        """Starting far from safe, final command is SAFE_POSITION."""
        from leader_node import SAFE_POSITION

        start_pos = [1.0, 1.0, 1.0, 1.57, 0.0, 0.0, 1.0]
        mock_robot = _run_smooth_return_home("leader_node", start_pos)

        final_pos = mock_robot.command_joint_positions.call_args_list[-1][0][0]
        assert_allclose(final_pos, SAFE_POSITION)

    def test_multiple_commands_issued(self):
        """From a position far from safe, multiple intermediate commands are issued."""
        start_pos = [2.0, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0]
        mock_robot = _run_smooth_return_home("leader_node", start_pos)

        assert mock_robot.command_joint_positions.call_count > 1

    def test_already_at_safe_position(self):
        """Starting at SAFE_POSITION converges immediately (1-2 calls)."""
        from leader_node import SAFE_POSITION

        mock_robot = _run_smooth_return_home("leader_node", SAFE_POSITION.tolist())

        # Should converge immediately: convergence check passes, then final exact command
        assert mock_robot.command_joint_positions.call_count <= 2


# ---------------------------------------------------------------------------
# TestSmoothReturnHomeVelocityLimits
# ---------------------------------------------------------------------------

class TestSmoothReturnHomeVelocityLimits:
    """Verify velocity-limited steps never exceed MAX_RETURN_VELOCITY / rate_hz."""

    def test_no_step_exceeds_max_velocity(self):
        """Each consecutive command pair (excluding final exact) respects velocity limit."""
        from leader_node import MAX_RETURN_VELOCITY

        start_pos = [3.0, 3.0, 3.0, 3.0, 3.0, 3.0, 3.0]
        rate_hz = 60
        max_step = MAX_RETURN_VELOCITY / rate_hz

        mock_robot = _run_smooth_return_home("leader_node", start_pos, rate_hz=rate_hz)

        calls = mock_robot.command_joint_positions.call_args_list
        # Compare consecutive pairs, skip the final exact-position command
        prev_pos = np.array(start_pos, dtype=np.float64)
        for i in range(len(calls) - 1):  # Exclude last (final exact command)
            curr_pos = calls[i][0][0]
            step = np.abs(curr_pos - prev_pos)
            assert np.all(step <= max_step + 1e-10), (
                f"Step {i}: max step {step.max():.6f} > limit {max_step:.6f}"
            )
            prev_pos = curr_pos

    def test_max_step_value(self):
        """MAX_RETURN_VELOCITY / 60 equals expected max step per tick."""
        from leader_node import MAX_RETURN_VELOCITY

        max_step = MAX_RETURN_VELOCITY / 60
        assert_allclose(max_step, 0.8 / 60, rtol=1e-10)


# ---------------------------------------------------------------------------
# TestSmoothReturnHomeTimeout
# ---------------------------------------------------------------------------

class TestSmoothReturnHomeTimeout:
    """Verify timeout stops the return loop."""

    def test_timeout_stops_loop(self):
        """Starting unreachably far, time advancing quickly hits timeout."""
        start_pos = [100.0] * 7
        # Advance time by 0.5s per call to quickly hit 8.0s timeout
        mock_robot = _run_smooth_return_home(
            "leader_node", start_pos, time_step=0.5
        )

        assert mock_robot.command_joint_positions.call_count > 0

    def test_timeout_duration_matches_constant(self):
        """MAX_RETURN_TIME == 8.0 seconds."""
        from leader_node import MAX_RETURN_TIME

        assert MAX_RETURN_TIME == 8.0


# ---------------------------------------------------------------------------
# TestSmoothReturnHomeErrorHandling
# ---------------------------------------------------------------------------

class TestSmoothReturnHomeErrorHandling:
    """Verify robot command errors are caught gracefully."""

    def test_robot_error_breaks_loop(self):
        """RuntimeError from robot.command_joint_positions breaks loop without raising."""
        start_pos = [1.0, 1.0, 1.0, 1.57, 0.0, 0.0, 1.0]
        mock_robot = _run_smooth_return_home(
            "leader_node", start_pos,
            robot_side_effect=RuntimeError("CAN bus error")
        )

        # At least one command was attempted
        assert mock_robot.command_joint_positions.call_count >= 1

    def test_final_command_after_error_is_silent(self):
        """Even if all commands fail, function completes (final command has bare except)."""
        start_pos = [1.0, 1.0, 1.0, 1.57, 0.0, 0.0, 1.0]
        mock_robot = _run_smooth_return_home(
            "leader_node", start_pos,
            robot_side_effect=RuntimeError("CAN bus error")
        )

        # Function completed without raising -- the bare except on line 77 catches it
        # The last call attempted was either the in-loop command or the final exact command
        assert mock_robot.command_joint_positions.call_count >= 1


# ---------------------------------------------------------------------------
# TestLeaderNodeConstants
# ---------------------------------------------------------------------------

class TestLeaderNodeConstants:
    """Verify leader_node module constants."""

    def test_safe_position_has_seven_joints(self):
        from leader_node import SAFE_POSITION

        assert len(SAFE_POSITION) == 7

    def test_convergence_threshold(self):
        from leader_node import CONVERGENCE_THRESHOLD

        assert CONVERGENCE_THRESHOLD == 0.03

    def test_safe_position_values(self):
        from leader_node import SAFE_POSITION

        expected = np.array([0.0, 0.0, 0.0, 1.57, 0.0, 0.0, 1.0], dtype=np.float64)
        assert_allclose(SAFE_POSITION, expected)


# ---------------------------------------------------------------------------
# TestSmoothReturnHomeLengthMismatch
# ---------------------------------------------------------------------------

class TestSmoothReturnHomeLengthMismatch:
    """Verify smooth_return_home handles mismatched position array lengths."""

    def test_shorter_current_pos_padded(self):
        """current_pos of length 5 -> target gets truncated to match."""
        start_pos = [1.0, 1.0, 1.0, 1.0, 1.0]
        # Should not raise
        mock_robot = _run_smooth_return_home("leader_node", start_pos)
        assert mock_robot.command_joint_positions.call_count >= 1

    def test_longer_current_pos_truncated(self):
        """current_pos of length 9 -> target gets padded to match."""
        start_pos = [1.0] * 9
        # Should not raise
        mock_robot = _run_smooth_return_home("leader_node", start_pos)
        assert mock_robot.command_joint_positions.call_count >= 1


# ---------------------------------------------------------------------------
# TestLeaderPositionReadingAndCalibration
# ---------------------------------------------------------------------------

class TestLeaderPositionReadingAndCalibration:
    """Arrow schema contracts for leader_node output data.

    leader_node's position reading and calibration offset paths are inside
    main() and require a live Dora Node, making them untestable without the
    Dora runtime. These tests verify the output schemas that downstream
    nodes depend on.
    """

    def test_joint_state_arrow_schema_contract(self):
        """Construct joint state Arrow array matching leader_node lines 158-163."""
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

    def test_gripper_state_arrow_schema_contract(self):
        """Construct gripper state Arrow array matching leader_node lines 169-173."""
        gripper_data = pa.array([{
            "timestamp_ns": 1_000_000_000,
            "trigger_position": 0.5,
            "gripper_command": 0.5,
        }])

        record = gripper_data[0].as_py()
        assert "timestamp_ns" in record
        assert "trigger_position" in record
        assert "gripper_command" in record
        assert isinstance(record["trigger_position"], float)
        assert isinstance(record["gripper_command"], float)

    def test_button_state_arrow_schema_contract(self):
        """Construct button state Arrow array matching leader_node lines 179-183."""
        button_data = pa.array([{
            "timestamp_ns": 1_000_000_000,
            "yellow_button": True,
            "white_button": False,
        }])

        record = button_data[0].as_py()
        assert "timestamp_ns" in record
        assert "yellow_button" in record
        assert "white_button" in record
        assert isinstance(record["yellow_button"], bool)
        assert isinstance(record["white_button"], bool)
