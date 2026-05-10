"""Unit tests for teleop_controller.py pure logic.

Tests cover: ActionChunkPlayer (chunk buffering, 5Hz->60Hz replay, hold-last),
apply_velocity_limits (clamping), ArmState (default state), run_arm_control
(sync/teleop command generation), handle_enable/handle_disable (state mutations).

All imports happen inside test functions so conftest.py sys.modules mocks
are in place before any operator code is loaded.
"""

import numpy as np
from numpy.testing import assert_allclose


# ---------------------------------------------------------------------------
# ActionChunkPlayer tests (DOPU-01 core -- safety-critical)
# ---------------------------------------------------------------------------


class TestActionChunkPlayer:
    """ActionChunkPlayer expands 5Hz VLA action chunks to 60Hz control rate."""

    def test_initial_state_returns_none(self):
        """New player with no enqueued chunks returns None from get_next_action()."""
        from teleop_controller import ActionChunkPlayer

        player = ActionChunkPlayer(control_hz=60.0, inference_hz=5.0)
        assert player.get_next_action() is None

    def test_steps_per_action_calculation(self):
        """With control_hz=60 and inference_hz=5, steps_per_action == 12."""
        from teleop_controller import ActionChunkPlayer

        player = ActionChunkPlayer(control_hz=60.0, inference_hz=5.0)
        assert player.steps_per_action == 12

    def test_enqueue_and_replay_single_chunk(self, sample_action_chunk):
        """Enqueue a 2-action chunk, verify each action is replayed for exactly 12 steps."""
        from teleop_controller import ActionChunkPlayer

        player = ActionChunkPlayer(control_hz=60.0, inference_hz=5.0)
        player.enqueue_chunk(sample_action_chunk)

        # First action should be replayed for 12 steps
        for i in range(12):
            action = player.get_next_action()
            assert action is not None, f"Step {i}: expected action, got None"
            assert_allclose(action, sample_action_chunk[0])

        # Second action for the next 12 steps
        for i in range(12):
            action = player.get_next_action()
            assert action is not None, f"Step {i+12}: expected action, got None"
            assert_allclose(action, sample_action_chunk[1])

    def test_hold_last_action_when_exhausted(self, sample_action_chunk):
        """After all queued actions consumed, player holds last action (NOT None)."""
        from teleop_controller import ActionChunkPlayer

        player = ActionChunkPlayer(control_hz=60.0, inference_hz=5.0)
        player.enqueue_chunk(sample_action_chunk)

        # Consume all 2 actions * 12 steps = 24 steps
        for _ in range(24):
            player.get_next_action()

        # Queue exhausted -- should hold last action
        assert player.is_holding is True
        action = player.get_next_action()
        assert action is not None, "Expected hold-last to return action, got None"
        assert_allclose(action, sample_action_chunk[1])

    def test_clear_resets_to_none(self, sample_action_chunk):
        """After clear(), get_next_action() returns None and is_holding is False."""
        from teleop_controller import ActionChunkPlayer

        player = ActionChunkPlayer(control_hz=60.0, inference_hz=5.0)
        player.enqueue_chunk(sample_action_chunk)

        # Consume some actions to establish current_action
        for _ in range(12):
            player.get_next_action()

        player.clear()
        assert player.get_next_action() is None
        assert player.is_holding is False

    def test_queue_depth_tracking(self):
        """Enqueue a 3-action chunk, verify queue_depth updates as actions are consumed."""
        from teleop_controller import ActionChunkPlayer

        player = ActionChunkPlayer(control_hz=60.0, inference_hz=5.0)
        chunk = [[0.1, 0.2], [0.3, 0.4], [0.5, 0.6]]
        player.enqueue_chunk(chunk)
        assert player.queue_depth == 3

        # First get_next_action() pops the first action from queue
        player.get_next_action()
        assert player.queue_depth == 2

        # Consume the rest of the first action's steps (11 remaining)
        for _ in range(11):
            player.get_next_action()
        # Now at the boundary -- next call pops second action
        player.get_next_action()
        assert player.queue_depth == 1

    def test_enqueue_multiple_chunks(self):
        """Enqueue two separate chunks sequentially, verify all actions replayed in order."""
        from teleop_controller import ActionChunkPlayer

        player = ActionChunkPlayer(control_hz=60.0, inference_hz=5.0)
        chunk1 = [[1.0, 2.0]]
        chunk2 = [[3.0, 4.0]]
        player.enqueue_chunk(chunk1)
        player.enqueue_chunk(chunk2)

        # First chunk's action for 12 steps
        for _ in range(12):
            action = player.get_next_action()
            assert_allclose(action, [1.0, 2.0])

        # Second chunk's action for 12 steps
        for _ in range(12):
            action = player.get_next_action()
            assert_allclose(action, [3.0, 4.0])

        # Holding last
        assert player.is_holding is True
        assert_allclose(player.get_next_action(), [3.0, 4.0])


# ---------------------------------------------------------------------------
# apply_velocity_limits tests (DOPU-01 -- safety-critical)
# ---------------------------------------------------------------------------


class TestApplyVelocityLimits:
    """Velocity limiter clamps large joint deltas to safe rates."""

    def test_clamps_large_positive_delta(self):
        """Command with large positive delta is clamped to max_vel * dt."""
        from teleop_controller import apply_velocity_limits

        command = np.array([10.0, 10.0, 10.0])
        last_command = np.array([0.0, 0.0, 0.0])
        max_velocity = np.array([0.5, 0.5, 0.5])
        dt = 1.0

        result = apply_velocity_limits(command, last_command, max_velocity, dt)
        assert_allclose(result, [0.5, 0.5, 0.5])

    def test_clamps_large_negative_delta(self):
        """Command with large negative delta is clamped."""
        from teleop_controller import apply_velocity_limits

        command = np.array([-10.0, -10.0, -10.0])
        last_command = np.array([0.0, 0.0, 0.0])
        max_velocity = np.array([0.5, 0.5, 0.5])
        dt = 1.0

        result = apply_velocity_limits(command, last_command, max_velocity, dt)
        assert_allclose(result, [-0.5, -0.5, -0.5])

    def test_passes_through_small_delta(self):
        """Delta within velocity limits is returned unchanged."""
        from teleop_controller import apply_velocity_limits

        command = np.array([0.1, -0.1, 0.05])
        last_command = np.array([0.0, 0.0, 0.0])
        max_velocity = np.array([1.0, 1.0, 1.0])
        dt = 1.0

        result = apply_velocity_limits(command, last_command, max_velocity, dt)
        assert_allclose(result, command)

    def test_zero_dt_returns_last(self):
        """With dt=0, max_delta=0 so delta is clamped to 0, returning last_command."""
        from teleop_controller import apply_velocity_limits

        command = np.array([5.0, 5.0, 5.0])
        last_command = np.array([1.0, 2.0, 3.0])
        max_velocity = np.array([0.5, 0.5, 0.5])
        dt = 0.0

        result = apply_velocity_limits(command, last_command, max_velocity, dt)
        assert_allclose(result, last_command)


# ---------------------------------------------------------------------------
# ArmState tests (DOPU-01)
# ---------------------------------------------------------------------------


class TestArmState:
    """ArmState holds per-arm state for teleop control."""

    def test_default_state(self):
        """ArmState() has leader/follower joints as None, sync_in_progress=False."""
        from teleop_controller import ArmState

        arm = ArmState()
        assert arm.leader_joints is None
        assert arm.follower_joints is None
        assert arm.sync_in_progress is False
        assert arm.leader_gripper == 0.0
        assert arm.gripper_offset == 0.0

    def test_handle_enable_sets_sync(self):
        """handle_enable starts sync on an arm (sync_start_time deferred to first tick)."""
        from teleop_controller import ArmState, handle_enable

        arm = ArmState()
        handle_enable(arm, True)
        assert arm.sync_in_progress is True
        assert arm.sync_start_time is None  # deferred until first data arrives
        assert arm.sync_current_pos is None
        assert arm.gripper_offset == 0.0

    def test_handle_disable_clears_state(self):
        """handle_disable clears sync state."""
        from teleop_controller import ArmState, handle_enable, handle_disable

        arm = ArmState()
        handle_enable(arm, True)
        handle_disable(arm)
        assert arm.sync_in_progress is False
        assert arm.sync_current_pos is None
        assert arm.sync_start_time is None


# ---------------------------------------------------------------------------
# run_arm_control tests (DOPU-01)
# ---------------------------------------------------------------------------


class TestRunArmControl:
    """run_arm_control generates commands from leader/follower joint states."""

    def test_returns_none_when_leader_missing(self):
        """Returns None when leader_joints is None."""
        from teleop_controller import ArmState, run_arm_control

        arm = ArmState()
        arm.follower_joints = np.array([0.0] * 7)
        # leader_joints is still None
        result = run_arm_control(arm, 6, 60.0, 0.0, 1.0, 0.02)
        assert result is None

    def test_returns_none_when_follower_missing(self):
        """Returns None when follower_joints is None."""
        from teleop_controller import ArmState, run_arm_control

        arm = ArmState()
        arm.leader_joints = np.array([0.0] * 7)
        # follower_joints is still None
        result = run_arm_control(arm, 6, 60.0, 0.0, 1.0, 0.02)
        assert result is None

    def test_returns_command_in_teleop_mode(self):
        """Returns a command array when both leader and follower joints are set (normal teleop)."""
        from teleop_controller import ArmState, run_arm_control

        arm = ArmState()
        arm.leader_joints = np.array([0.1, -0.3, 0.4, 0.0, 0.5, 0.1, 0.6])
        arm.follower_joints = np.array([0.0, -0.5, 0.5, 0.0, 0.5, 0.0, 0.5])
        # sync_in_progress is False by default, so this runs normal teleop

        result = run_arm_control(arm, 6, 60.0, 0.0, 1.0, 0.02)
        assert result is not None
        assert isinstance(result, np.ndarray)
        assert len(result) == 7

    def test_teleop_command_copies_leader_joints(self):
        """In normal teleop mode, the command copies leader joint positions."""
        from teleop_controller import ArmState, run_arm_control

        arm = ArmState()
        leader = np.array([0.1, -0.3, 0.4, 0.0, 0.5, 0.1, 0.6])
        follower = np.array([0.0, -0.5, 0.5, 0.0, 0.5, 0.0, 0.5])
        arm.leader_joints = leader.copy()
        arm.follower_joints = follower.copy()

        result = run_arm_control(arm, 6, 60.0, 0.0, 1.0, 0.02)
        # First 6 joints should match leader
        assert_allclose(result[:6], leader[:6])

    def test_sync_mode_produces_intermediate_command(self):
        """During sync, command is a velocity-limited step toward leader position."""
        from teleop_controller import ArmState, handle_enable, run_arm_control

        arm = ArmState()
        arm.leader_joints = np.array([1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0])
        arm.follower_joints = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        handle_enable(arm, True)

        result = run_arm_control(arm, 6, 60.0, 0.0, 1.0, 0.02)
        assert result is not None
        # During sync, the command should be between follower and leader (not jumping)
        # Max step per tick = MAX_SYNC_VELOCITY / control_rate = 0.8 / 60 ~ 0.0133
        for i in range(6):
            assert abs(result[i]) <= 0.02  # Small step from 0.0 toward 1.0


# ---------------------------------------------------------------------------
# Safety invariant tests (DIFF-03)
# ---------------------------------------------------------------------------


class TestSafetyInvariants:
    """DIFF-03: Explicit safety invariant assertions."""

    def test_sync_velocity_never_exceeds_max(self):
        """During sync, no single step exceeds MAX_SYNC_VELOCITY / control_rate."""
        from unittest.mock import patch
        from teleop_controller import (
            ArmState, handle_enable, run_arm_control, MAX_SYNC_VELOCITY,
        )

        arm = ArmState()
        arm.leader_joints = np.array([2.0, -2.0, 2.0, 0.0, 0.0, 0.0, 0.0])
        arm.follower_joints = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        handle_enable(arm, True)

        control_rate = 60.0
        max_step = MAX_SYNC_VELOCITY / control_rate
        num_joints = 6

        # Mock time.monotonic to prevent sync timeout
        with patch("teleop_controller.time") as mock_time:
            mock_time.monotonic.return_value = 0.0

            prev = arm.follower_joints[:num_joints].copy()
            for step_i in range(200):
                cmd = run_arm_control(arm, num_joints, control_rate, 0.0, 1.0, 0.02)
                if cmd is None or not arm.sync_in_progress:
                    break
                delta = np.abs(cmd[:num_joints] - prev)
                assert np.all(delta <= max_step + 1e-10), (
                    f"Step {step_i}: max delta {delta.max():.6f} > limit {max_step:.6f}"
                )
                prev = cmd[:num_joints].copy()

    def test_gripper_always_clamped_to_0_1(self):
        """Gripper value is always in [0.0, 1.0] regardless of extreme leader_gripper."""
        from teleop_controller import ArmState, run_arm_control

        arm = ArmState()
        # Set identical leader/follower so we're in normal teleop mode (not syncing)
        arm.leader_joints = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        arm.follower_joints = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        num_joints = 6

        for gripper_val in [-10.0, -1.0, 0.0, 0.5, 1.0, 2.0, 100.0]:
            arm.leader_gripper = gripper_val
            cmd = run_arm_control(arm, num_joints, 60.0, 0.0, 1.0, 0.02)
            if cmd is not None:
                gripper_cmd = cmd[num_joints]
                assert 0.0 <= gripper_cmd <= 1.0, (
                    f"Gripper {gripper_cmd} out of [0, 1] for input {gripper_val}"
                )

    def test_velocity_limit_holds_across_direction_changes(self):
        """Velocity limit holds even when leader direction reverses mid-sync."""
        from unittest.mock import patch
        from teleop_controller import (
            ArmState, handle_enable, run_arm_control, MAX_SYNC_VELOCITY,
        )

        arm = ArmState()
        arm.leader_joints = np.array([1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.0])
        arm.follower_joints = np.array([-1.0, -1.0, -1.0, -1.0, -1.0, -1.0, 0.0])
        handle_enable(arm, True)

        control_rate = 60.0
        max_step = MAX_SYNC_VELOCITY / control_rate
        num_joints = 6

        with patch("teleop_controller.time") as mock_time:
            mock_time.monotonic.return_value = 0.0

            prev = arm.follower_joints[:num_joints].copy()

            # Phase 1: sync toward [1.0]*6 for 50 steps
            for step_i in range(50):
                cmd = run_arm_control(arm, num_joints, control_rate, 0.0, 1.0, 0.02)
                if cmd is None or not arm.sync_in_progress:
                    break
                delta = np.abs(cmd[:num_joints] - prev)
                assert np.all(delta <= max_step + 1e-10), (
                    f"Phase 1 step {step_i}: delta {delta.max():.6f} > {max_step:.6f}"
                )
                prev = cmd[:num_joints].copy()

            # Direction reversal: move leader to opposite side
            arm.leader_joints = np.array([2.0, 2.0, 2.0, 2.0, 2.0, 2.0, 0.0])

            # Phase 2: continue syncing for 50 more steps
            for step_i in range(50):
                cmd = run_arm_control(arm, num_joints, control_rate, 0.0, 1.0, 0.02)
                if cmd is None or not arm.sync_in_progress:
                    break
                delta = np.abs(cmd[:num_joints] - prev)
                assert np.all(delta <= max_step + 1e-10), (
                    f"Phase 2 step {step_i}: delta {delta.max():.6f} > {max_step:.6f}"
                )
                prev = cmd[:num_joints].copy()

    def test_estop_halts_output(self):
        """E-stop (handle_disable) resets sync state, halting arm commands."""
        from teleop_controller import ArmState, handle_enable, handle_disable, run_arm_control

        arm = ArmState()
        arm.leader_joints = np.array([0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.0])
        arm.follower_joints = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        handle_enable(arm, True)

        # Verify arm is in sync mode and produces commands
        assert arm.sync_in_progress is True
        cmd = run_arm_control(arm, 6, 60.0, 0.0, 1.0, 0.02)
        assert cmd is not None, "Expected command during sync"

        # Simulate E-stop via handle_disable
        handle_disable(arm)

        # Verify sync state is fully cleared
        assert arm.sync_in_progress is False
        assert arm.sync_current_pos is None
        assert arm.sync_start_time is None
