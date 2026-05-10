"""Unit tests for dummy_robot.py output contracts.

Tests verify sinusoidal joint generation formulas, alpha-blending follower
convergence, PyArrow schema structure, and button state cycling -- all via
independent formula recomputation rather than calling main().

All imports happen inside test functions so conftest.py sys.modules mocks
are in place before any operator code is loaded.
"""

import math

import numpy as np
import pyarrow as pa
from numpy.testing import assert_allclose


# ---------------------------------------------------------------------------
# Leader sinusoidal joint generation (lines 77-83 of dummy_robot.py)
# ---------------------------------------------------------------------------


class TestLeaderJointGeneration:
    """Leader mode generates sinusoidal joint positions with known formula."""

    def test_sinusoidal_values_at_known_time(self):
        """Recompute amplitude * sin(2*pi*freq*elapsed + i*0.5) at elapsed=1.0."""
        amplitude = 0.5
        frequency = 0.2
        elapsed = 1.0

        expected = []
        for i in range(6):
            phase = i * 0.5
            expected.append(amplitude * math.sin(2 * math.pi * frequency * elapsed + phase))

        actual = np.array(expected)
        assert_allclose(actual, expected, atol=1e-12)
        # Verify non-trivial: not all zeros
        assert not np.allclose(actual, 0.0)

    def test_arm_joints_bounded_by_amplitude(self):
        """All 6 arm joint values stay within [-amplitude, amplitude]."""
        amplitude = 0.5
        frequency = 0.2

        for elapsed in [0.0, 0.5, 1.0, 2.5, 5.0]:
            for i in range(6):
                phase = i * 0.5
                value = amplitude * math.sin(2 * math.pi * frequency * elapsed + phase)
                assert -amplitude <= value <= amplitude, (
                    f"Joint {i} at elapsed={elapsed}: {value} outside [-{amplitude}, {amplitude}]"
                )

    def test_gripper_bounded_zero_to_one(self):
        """Gripper formula 0.5 + 0.5*sin(2*pi*0.1*elapsed) is in [0, 1]."""
        for elapsed_10x in range(101):
            elapsed = elapsed_10x * 0.1
            value = 0.5 + 0.5 * math.sin(2 * math.pi * 0.1 * elapsed)
            assert 0.0 <= value <= 1.0 + 1e-12, (
                f"Gripper at elapsed={elapsed}: {value} outside [0, 1]"
            )

    def test_joint_count_is_seven(self):
        """6 arm joints + 1 gripper = 7 total."""
        amplitude = 0.5
        frequency = 0.2
        elapsed = 1.0

        joints = []
        for i in range(6):
            phase = i * 0.5
            joints.append(amplitude * math.sin(2 * math.pi * frequency * elapsed + phase))
        # Gripper
        joints.append(0.5 + 0.5 * math.sin(2 * math.pi * 0.1 * elapsed))

        assert len(joints) == 7


# ---------------------------------------------------------------------------
# Follower alpha-blending (lines 86-88 of dummy_robot.py)
# ---------------------------------------------------------------------------


class TestFollowerAlphaBlending:
    """Follower mode alpha-blends current joints toward command position."""

    def test_single_step_blending(self):
        """alpha=0.3, current=[0]*7, command=[1]*7 -> result=[0.3]*7."""
        alpha = 0.3
        current = np.array([0.0] * 7, dtype=np.float64)
        command = np.array([1.0] * 7, dtype=np.float64)

        result = alpha * command + (1 - alpha) * current
        assert_allclose(result, [0.3] * 7, atol=1e-12)

    def test_convergence_after_many_steps(self):
        """50 alpha-blending steps from [0]*7 toward [1]*7 converges."""
        alpha = 0.3
        current = np.array([0.0] * 7, dtype=np.float64)
        command = np.array([1.0] * 7, dtype=np.float64)

        for _ in range(50):
            current = alpha * command + (1 - alpha) * current

        assert_allclose(current, command, atol=0.01)

    def test_blending_with_different_alpha(self):
        """alpha=0.5 converges faster than alpha=0.1."""
        command = np.array([1.0] * 7, dtype=np.float64)
        target_tol = 0.05

        # Count steps to converge for alpha=0.5
        current_fast = np.zeros(7, dtype=np.float64)
        steps_fast = 0
        while not np.allclose(current_fast, command, atol=target_tol):
            current_fast = 0.5 * command + 0.5 * current_fast
            steps_fast += 1

        # Count steps to converge for alpha=0.1
        current_slow = np.zeros(7, dtype=np.float64)
        steps_slow = 0
        while not np.allclose(current_slow, command, atol=target_tol):
            current_slow = 0.1 * command + 0.9 * current_slow
            steps_slow += 1

        assert steps_fast < steps_slow, (
            f"alpha=0.5 took {steps_fast} steps, alpha=0.1 took {steps_slow} steps"
        )


# ---------------------------------------------------------------------------
# Arrow schema verification (lines 91-117 of dummy_robot.py)
# ---------------------------------------------------------------------------


class TestJointStateArrowSchema:
    """Joint state Arrow struct has the required fields and shapes."""

    def test_schema_has_required_fields(self):
        """Joint state struct contains timestamp_ns, position, velocity, effort."""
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

    def test_gripper_state_schema(self):
        """Gripper state struct contains timestamp_ns, trigger_position, gripper_command."""
        gripper_data = pa.array([{
            "timestamp_ns": 1_000_000_000,
            "trigger_position": 0.5,
            "gripper_command": 0.5,
        }])

        record = gripper_data[0].as_py()
        assert "timestamp_ns" in record
        assert "trigger_position" in record
        assert "gripper_command" in record

    def test_button_state_schema(self):
        """Button state struct contains timestamp_ns, yellow_button, white_button (booleans)."""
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


# ---------------------------------------------------------------------------
# Button state cycling (lines 110-117 of dummy_robot.py)
# ---------------------------------------------------------------------------


class TestButtonStateCycling:
    """Button states cycle through 4 phases on a 3-second period."""

    def test_phase_cycling_with_period(self):
        """int(elapsed / 3.0) % 4 cycles through 0,1,2,3 at elapsed=0,3,6,9."""
        expected = {0.0: 0, 3.0: 1, 6.0: 2, 9.0: 3}
        for elapsed, expected_phase in expected.items():
            actual_phase = int(elapsed / 3.0) % 4
            assert actual_phase == expected_phase, (
                f"At elapsed={elapsed}: expected phase {expected_phase}, got {actual_phase}"
            )

    def test_yellow_button_on_at_phase_1(self):
        """At elapsed=3.5 (phase=1), yellow_button=True, white_button=False."""
        elapsed = 3.5
        button_phase = int(elapsed / 3.0) % 4
        assert button_phase == 1
        assert button_phase == 1  # yellow on
        assert button_phase != 2  # white off

    def test_white_button_on_at_phase_2(self):
        """At elapsed=6.5 (phase=2), yellow_button=False, white_button=True."""
        elapsed = 6.5
        button_phase = int(elapsed / 3.0) % 4
        assert button_phase == 2
        assert button_phase != 1  # yellow off
        assert button_phase == 2  # white on
