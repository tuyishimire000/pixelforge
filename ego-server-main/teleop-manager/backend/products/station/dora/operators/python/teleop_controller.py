#!/usr/bin/env python3
"""
Teleop Controller - maps leader arm movements to follower commands.

This DORA node receives joint states from the leader arm and
generates commands for the follower arm with smooth sync. Supports
switching between teleop (leader-arm-driven) and policy (VLA-action-driven)
control modes via the control mux.

Supports single-arm and bimanual modes (set TELEOP_BIMANUAL env var).

Control Modes:
    teleop: Commands sourced from leader arm (default). Standard teleoperation.
    policy: Commands sourced from VLA action chunks via ActionChunkPlayer.
            5Hz inference chunks are expanded to 60Hz via hold-last replay.

Single-arm inputs:
    tick: Timer for control loop
    leader_joints: Leader arm joint state
    leader_gripper: Leader gripper state
    leader_buttons: Leader button state
    follower_joints: Follower arm joint state
    teleop_control: Control commands from control_node (enable/disable, e-stop, set_control_mode)
    vla_estop: E-stop commands from lerobot_inference_node (handled identically to teleop_control)
    policy_actions: Action chunks from VLA inference node (list of joint position arrays)

Single-arm outputs:
    command: Follower arm command
    status: Teleop status (includes control_mode, model_loaded)

Bimanual inputs (TELEOP_BIMANUAL=true):
    tick: Timer for control loop
    leader_joints_left / leader_joints_right
    leader_gripper_left / leader_gripper_right
    leader_buttons_left / leader_buttons_right
    follower_joints_left / follower_joints_right
    teleop_control: Control commands
    vla_estop: E-stop commands from lerobot_inference_node (handled identically to teleop_control)
    policy_actions: Action chunks (combined DOF for both arms)

Bimanual outputs:
    command_left / command_right: Per-arm follower commands
    command_combined: 14-DOF concatenated command (left + right)
    state_combined: 14-DOF concatenated follower state (left + right)
    status: Teleop status (includes control_mode, model_loaded)

Environment variables:
    TELEOP_CONTROL_RATE: Control loop rate in Hz (default: 60)
    TELEOP_ARM_JOINTS: Number of arm joints excluding gripper (default: 6)
    TELEOP_ENABLE_ON_START: Auto-enable teleop on startup (default: true)
    TELEOP_BIMANUAL: Enable bimanual mode (default: false)
    VLA_INFERENCE_HZ: VLA inference rate for action chunk timing (default: 5.0)
    POLICY_MAX_VELOCITY: Max joint velocity in policy mode, rad/s (default: 0, disabled)
    TELEOP_SMOOTHING: Per-joint EMA alpha values, comma-separated (default: "0.2,0.2,0.2,0.2,0.5,0.5").
                      Higher = more smoothing. Set to "0" or "off" to disable.
"""
import collections
import time
import os

import numpy as np
import pyarrow as pa

from dora import Node


# Sync parameters
MAX_SYNC_VELOCITY = 0.8  # rad/s (~46 deg/s)
CONVERGENCE_THRESHOLD = 0.02  # rad (~1 deg)
MAX_SYNC_TIME = 10.0  # seconds

# Connection timeout (consider disconnected if no data for this long)
CONNECTION_TIMEOUT = 0.5  # seconds


class ArmState:
    """Per-arm state for teleop control."""

    def __init__(self):
        self.leader_joints = None
        self.follower_joints = None
        self.leader_gripper = 0.0
        self.leader_buttons = (False, False)
        self.last_leader_time = 0.0
        self.last_follower_time = 0.0
        self.sync_in_progress = False
        self.sync_current_pos = None
        self.sync_start_time = None
        self.gripper_offset = 0.0
        self.last_trigger_pos = 0.0
        self.smoothed_command = None  # EMA-filtered joint positions


def run_arm_control(arm, arm_joints, control_rate, gripper_open, gripper_closed, gripper_speed,
                    smoothing_alphas=None):
    """Run sync/teleop logic for a single arm.

    Returns the command array if a command should be sent, or None.
    Also returns whether sync just completed (for logging).

    Args:
        smoothing_alphas: Per-joint EMA alpha values (0=no smoothing, higher=more smoothing).
                          Applied only in normal teleop mode, not during sync.
    """
    if arm.leader_joints is None or arm.follower_joints is None:
        return None

    command = None

    if arm.sync_in_progress:
        # Smooth sync from follower to leader
        if arm.sync_current_pos is None:
            arm.sync_current_pos = arm.follower_joints.copy()
            # Start sync timer on first valid data (deferred from handle_enable)
            if arm.sync_start_time is None:
                arm.sync_start_time = time.monotonic()

        # Build target from leader
        target = np.zeros(len(arm.sync_current_pos))
        n = min(arm_joints, len(arm.leader_joints))
        target[:n] = arm.leader_joints[:n]

        # Gripper target
        gripper_target = gripper_open + arm.leader_gripper * (gripper_closed - gripper_open)
        if len(target) > arm_joints:
            target[arm_joints] = gripper_target

        # Calculate error
        error = target - arm.sync_current_pos
        max_error = np.max(np.abs(error[:arm_joints]))

        # Check convergence
        if max_error < CONVERGENCE_THRESHOLD:
            arm.sync_in_progress = False
        # Check timeout
        elif arm.sync_start_time is not None and time.monotonic() - arm.sync_start_time > MAX_SYNC_TIME:
            arm.sync_in_progress = False
        else:
            # Velocity-limited step
            max_step = MAX_SYNC_VELOCITY / control_rate
            step = np.clip(error, -max_step, max_step)
            arm.sync_current_pos = arm.sync_current_pos + step
            command = arm.sync_current_pos.copy()

            # Log progress every second
            if arm.sync_start_time is not None:
                elapsed = time.monotonic() - arm.sync_start_time
                if int(elapsed) > int(elapsed - 1.0 / control_rate):
                    print(f"[teleop_controller] Syncing... error: {np.degrees(max_error):.1f} deg")

    else:
        # Normal teleop
        yellow, white = arm.leader_buttons
        trigger_pos = arm.leader_gripper
        gripper_base = gripper_open + trigger_pos * (gripper_closed - gripper_open)

        if abs(trigger_pos - arm.last_trigger_pos) > 0.01:
            arm.gripper_offset = 0.0
        arm.last_trigger_pos = trigger_pos

        if yellow and gripper_base + arm.gripper_offset < gripper_closed:
            arm.gripper_offset += gripper_speed
        if white and gripper_base + arm.gripper_offset > gripper_open:
            arm.gripper_offset -= gripper_speed

        min_offset = gripper_open - gripper_base
        max_offset = gripper_closed - gripper_base
        arm.gripper_offset = np.clip(arm.gripper_offset, min_offset, max_offset)

        # Build command
        command = arm.follower_joints.copy()
        n = min(arm_joints, len(arm.leader_joints))
        command[:n] = arm.leader_joints[:n]

        # Apply per-joint EMA smoothing to reduce jitter (especially on wrist joints)
        if smoothing_alphas is not None:
            if arm.smoothed_command is None:
                arm.smoothed_command = command[:n].copy()
            else:
                alphas = smoothing_alphas[:n]
                arm.smoothed_command[:n] = alphas * arm.smoothed_command[:n] + (1.0 - alphas) * command[:n]
            command[:n] = arm.smoothed_command[:n]

        gripper_cmd = np.clip(gripper_base + arm.gripper_offset, gripper_open, gripper_closed)
        if len(command) > arm_joints:
            command[arm_joints] = gripper_cmd

    return command


def parse_data_input(value):
    """Parse an Arrow input value into a record dict. Returns None on failure."""
    if value is None:
        return None
    data = value.to_pylist()
    if not data:
        return None
    return data[0]


def handle_enable(arm, enable):
    """Start sync on an arm when enabling.

    Sets sync_in_progress but defers sync_start_time until the first tick
    where follower data is available (inside run_arm_control). This prevents
    the 10-second sync timeout from counting down while waiting for data,
    which is critical in bimanual mode where one arm's data may arrive late.
    """
    arm.sync_in_progress = True
    arm.sync_start_time = None  # deferred until first data arrives
    arm.sync_current_pos = None
    arm.gripper_offset = 0.0
    arm.smoothed_command = None  # reset EMA state for clean start


def handle_disable(arm):
    """Reset sync state on an arm when disabling."""
    arm.sync_in_progress = False
    arm.sync_current_pos = None
    arm.sync_start_time = None
    arm.smoothed_command = None


class ActionChunkPlayer:
    """Expands VLA action chunks (5Hz) to robot control rate (60Hz) via hold-last replay.

    Each action from a chunk is held for `steps_per_action` ticks (e.g., 12 at 60Hz/5Hz).
    When the queue empties, the last action is held indefinitely until new chunks arrive
    or the player is cleared.
    """

    def __init__(self, control_hz: float = 60.0, inference_hz: float = 5.0):
        self.control_hz = control_hz
        self.inference_hz = inference_hz
        self.steps_per_action = int(control_hz / inference_hz)  # 12 at 60/5
        self._queue: collections.deque = collections.deque()
        self._current_action: np.ndarray | None = None
        self._steps_remaining: int = 0

    def enqueue_chunk(self, chunk: list[list[float]]):
        """Add an action chunk (list of N joint position arrays) to the queue."""
        for action in chunk:
            self._queue.append(np.array(action, dtype=np.float64))

    def get_next_action(self) -> np.ndarray | None:
        """Get the next action for the current 60Hz tick. Returns None if no actions ever received."""
        if self._steps_remaining <= 0:
            if self._queue:
                self._current_action = self._queue.popleft()
                self._steps_remaining = self.steps_per_action
            # Queue empty: hold last action (steps_remaining stays 0)

        if self._current_action is not None:
            self._steps_remaining = max(0, self._steps_remaining - 1)
            return self._current_action.copy()

        return None

    def clear(self):
        """Clear the queue and reset state. Called on mode switch or e-stop."""
        self._queue.clear()
        self._current_action = None
        self._steps_remaining = 0

    @property
    def queue_depth(self) -> int:
        return len(self._queue)

    @property
    def is_holding(self) -> bool:
        return len(self._queue) == 0 and self._steps_remaining <= 0 and self._current_action is not None


def apply_velocity_limits(
    command: np.ndarray,
    last_command: np.ndarray,
    max_velocity: np.ndarray,
    dt: float,
) -> np.ndarray:
    """Clamp command to not exceed max_velocity from last_command."""
    max_delta = max_velocity * dt
    delta = command - last_command
    clamped_delta = np.clip(delta, -max_delta, max_delta)
    return last_command + clamped_delta


def main():
    """Main entry point for teleop controller node."""
    # Initialize DORA node
    node = Node()

    # Parse config from environment
    control_rate = float(os.environ.get("TELEOP_CONTROL_RATE", "60"))
    arm_joints = int(os.environ.get("TELEOP_ARM_JOINTS", "6"))
    enable_on_start = os.environ.get("TELEOP_ENABLE_ON_START", "true").lower() == "true"
    bimanual = os.environ.get("TELEOP_BIMANUAL", "false").lower() == "true"

    # Policy mode config
    inference_hz = float(os.environ.get("VLA_INFERENCE_HZ", "5.0"))
    policy_max_velocity = float(os.environ.get("POLICY_MAX_VELOCITY", "0"))  # 0 = disabled

    # Joint smoothing config — per-joint EMA alpha values.
    # Higher alpha = more smoothing = more latency. 0 = disabled.
    # Default: light smoothing on proximal joints, heavier on wrist joints 4-5
    # to reduce jitter from leader arm noise on the smaller DM4310 motors.
    smoothing_default = "0.2,0.2,0.2,0.2,0.5,0.5"
    smoothing_str = os.environ.get("TELEOP_SMOOTHING", smoothing_default)
    if smoothing_str == "0" or smoothing_str.lower() == "off":
        smoothing_alphas = None
    else:
        smoothing_alphas = np.array([float(x) for x in smoothing_str.split(",")], dtype=np.float64)
        smoothing_alphas = np.clip(smoothing_alphas, 0.0, 0.99)
        if len(smoothing_alphas) < arm_joints:
            # Pad with last value if fewer values provided than joints
            smoothing_alphas = np.pad(smoothing_alphas, (0, arm_joints - len(smoothing_alphas)),
                                     mode="edge")
        smoothing_alphas = smoothing_alphas[:arm_joints]

    print(f"[teleop_controller] Init: rate={control_rate}Hz, arm_joints={arm_joints}, "
          f"enable_on_start={enable_on_start}, bimanual={bimanual}, "
          f"inference_hz={inference_hz}, policy_max_vel={policy_max_velocity}, "
          f"smoothing={'off' if smoothing_alphas is None else smoothing_alphas.tolist()}")

    # Gripper params
    gripper_open = 0.0
    gripper_closed = 1.0
    gripper_speed = 0.02

    # State
    enabled = enable_on_start
    synced = False

    # Motor health state (forwarded from arm nodes)
    motor_health = {}  # "leader"/"follower" or "leader_left"/"follower_right" etc.
    thermal_shutdown = False

    # Control mode state
    control_mode = "teleop"  # "teleop" or "policy"
    action_chunk_player = ActionChunkPlayer(control_hz=control_rate, inference_hz=inference_hz)
    model_loaded = False  # Set to True when first policy_actions input received
    last_policy_command = None  # For velocity limiting in policy mode
    estop_time = None  # Timestamp for servo relax delay after E-stop
    SERVO_RELAX_DELAY = 1.5  # Seconds after E-stop before relaxing servos

    # Bimanual sync monitoring
    STALE_THRESHOLD = 0.1  # 100ms — arm data older than this is flagged stale
    last_sync_warn = 0.0   # Rate-limit for arm time skew warnings

    if bimanual:
        arms = {"left": ArmState(), "right": ArmState()}
        if enable_on_start:
            for arm in arms.values():
                handle_enable(arm, True)
    else:
        arm = ArmState()
        if enable_on_start:
            handle_enable(arm, True)

    loop_count = 0
    start_time = time.monotonic()
    last_status_time = 0.0
    status_interval = 0.2  # Send status every 200ms

    # Main event loop
    for event in node:
        event_type = event["type"]

        if event_type == "STOP":
            print("[teleop_controller] Received STOP")
            break

        elif event_type == "INPUT":
            input_id = event["id"]
            value = event.get("value")

            if input_id == "tick":
                # Timer tick - run control loop
                now = time.monotonic()

                # Check connection status
                if bimanual:
                    # Require ALL arms to have reported fresh data.
                    # Previous logic filtered out arms that never reported
                    # (last_*_time == 0), masking dead arm nodes as "connected".
                    leader_connected = all(
                        a.last_leader_time > 0 and (now - a.last_leader_time) < CONNECTION_TIMEOUT
                        for a in arms.values()
                    )
                    follower_connected = all(
                        a.last_follower_time > 0 and (now - a.last_follower_time) < CONNECTION_TIMEOUT
                        for a in arms.values()
                    )
                else:
                    leader_connected = (now - arm.last_leader_time) < CONNECTION_TIMEOUT if arm.last_leader_time > 0 else False
                    follower_connected = (now - arm.last_follower_time) < CONNECTION_TIMEOUT if arm.last_follower_time > 0 else False

                # Send periodic status updates
                if now - last_status_time >= status_interval:
                    tracking_error = 0.0
                    if bimanual:
                        errors = []
                        arm_details = []
                        for side, a in arms.items():
                            arm_leader = (now - a.last_leader_time) < CONNECTION_TIMEOUT if a.last_leader_time > 0 else False
                            arm_follower = (now - a.last_follower_time) < CONNECTION_TIMEOUT if a.last_follower_time > 0 else False
                            arm_error = 0.0
                            if a.leader_joints is not None and a.follower_joints is not None:
                                n = min(arm_joints, len(a.leader_joints), len(a.follower_joints))
                                arm_error = float(np.max(np.abs(a.leader_joints[:n] - a.follower_joints[:n])))
                                errors.append(arm_error)
                            arm_details.append({
                                "name": side,
                                "leader_connected": arm_leader,
                                "follower_connected": arm_follower,
                                "tracking_error": arm_error,
                            })
                        if errors:
                            tracking_error = max(errors)

                        status_data = pa.array([{
                            "enabled": enabled,
                            "leader_connected": leader_connected,
                            "follower_connected": follower_connected,
                            "tracking_error": tracking_error,
                            "bimanual": True,
                            "arms": arm_details,
                            "control_mode": control_mode,
                            "model_loaded": model_loaded,
                            "motor_health": motor_health,
                            "thermal_shutdown": thermal_shutdown,
                        }])
                    else:
                        if arm.leader_joints is not None and arm.follower_joints is not None:
                            n = min(arm_joints, len(arm.leader_joints), len(arm.follower_joints))
                            tracking_error = float(np.max(np.abs(arm.leader_joints[:n] - arm.follower_joints[:n])))

                        status_data = pa.array([{
                            "enabled": enabled,
                            "leader_connected": leader_connected,
                            "follower_connected": follower_connected,
                            "tracking_error": tracking_error,
                            "bimanual": False,
                            "arms": [{
                                "name": "main",
                                "leader_connected": leader_connected,
                                "follower_connected": follower_connected,
                                "tracking_error": tracking_error,
                            }],
                            "control_mode": control_mode,
                            "model_loaded": model_loaded,
                            "motor_health": motor_health,
                            "thermal_shutdown": thermal_shutdown,
                        }])
                    node.send_output("status", status_data, {"timestamp": int(now * 1e9)})
                    last_status_time = now

                if not enabled:
                    # Servo relax after E-stop delay
                    if estop_time is not None:
                        if time.monotonic() - estop_time > SERVO_RELAX_DELAY:
                            estop_time = None  # Stop sending commands, servos relax
                        # During relax delay, still send nothing
                    continue

                timestamp_ns = int(time.time() * 1e9)

                if bimanual:
                    if control_mode == "teleop":
                        # Run control for each arm independently from leader
                        commands = {}
                        for side, a in arms.items():
                            cmd = run_arm_control(a, arm_joints, control_rate,
                                                  gripper_open, gripper_closed, gripper_speed,
                                                  smoothing_alphas=smoothing_alphas)
                            # Debug: log why commands aren't flowing (every 5s)
                            if loop_count % 300 == 0:
                                has_leader = a.leader_joints is not None
                                has_follower = a.follower_joints is not None
                                print(f"[teleop_controller] {side}: cmd={'yes' if cmd is not None else 'None'} "
                                      f"leader={has_leader} follower={has_follower} "
                                      f"sync={a.sync_in_progress} enabled={enabled}")
                            if cmd is not None:
                                commands[side] = cmd
                                command_data = pa.array([{
                                    "timestamp_ns": timestamp_ns,
                                    "position": cmd.tolist(),
                                }])
                                node.send_output(f"command_{side}", command_data, {"timestamp": timestamp_ns})

                        # Combined command output (both arms must have commands)
                        if "left" in commands and "right" in commands:
                            combined_cmd = np.concatenate([commands["left"], commands["right"]])
                            combined_data = pa.array([{
                                "timestamp_ns": timestamp_ns,
                                "position": combined_cmd.tolist(),
                            }])
                            node.send_output("command_combined", combined_data, {"timestamp": timestamp_ns})

                    elif control_mode == "policy":
                        # Source from action chunk player (combined DOF)
                        combined_cmd = action_chunk_player.get_next_action()
                        if combined_cmd is not None:
                            if policy_max_velocity > 0 and last_policy_command is not None:
                                max_vel = np.full(len(combined_cmd), policy_max_velocity)
                                combined_cmd = apply_velocity_limits(
                                    combined_cmd, last_policy_command, max_vel, 1.0 / control_rate)
                            last_policy_command = combined_cmd.copy()

                            # Split into per-arm commands: left gets first (arm_joints+1), right gets rest
                            dof_per_arm = arm_joints + 1  # joints + gripper
                            left_cmd = combined_cmd[:dof_per_arm]
                            right_cmd = combined_cmd[dof_per_arm:]

                            commands = {"left": left_cmd, "right": right_cmd}
                            for side, cmd in commands.items():
                                command_data = pa.array([{
                                    "timestamp_ns": timestamp_ns,
                                    "position": cmd.tolist(),
                                }])
                                node.send_output(f"command_{side}", command_data, {"timestamp": timestamp_ns})

                            combined_data = pa.array([{
                                "timestamp_ns": timestamp_ns,
                                "position": combined_cmd.tolist(),
                            }])
                            node.send_output("command_combined", combined_data, {"timestamp": timestamp_ns})

                    # Combined state output (actual follower sensor positions)
                    # Emits whenever both arms have at least one reading. Stale flags
                    # tell downstream consumers (recorder) which arm data may be old.
                    if arms["left"].follower_joints is not None and arms["right"].follower_joints is not None:
                        left_stale = (
                            (now - arms["left"].last_follower_time) > STALE_THRESHOLD
                            if arms["left"].last_follower_time > 0 else True
                        )
                        right_stale = (
                            (now - arms["right"].last_follower_time) > STALE_THRESHOLD
                            if arms["right"].last_follower_time > 0 else True
                        )

                        # Warn on significant time skew between arms (rate-limited)
                        if arms["left"].last_follower_time > 0 and arms["right"].last_follower_time > 0:
                            time_diff = abs(arms["left"].last_follower_time - arms["right"].last_follower_time)
                            if time_diff > 0.05 and (now - last_sync_warn) > 1.0:
                                print(f"[teleop_controller] WARNING: Arm time skew {time_diff*1000:.0f}ms (L vs R)")
                                last_sync_warn = now

                        combined_state = np.concatenate([
                            arms["left"].follower_joints,
                            arms["right"].follower_joints,
                        ])
                        state_data = pa.array([{
                            "timestamp_ns": timestamp_ns,
                            "position": combined_state.tolist(),
                            "velocity": [0.0] * len(combined_state),
                            "left_stale": left_stale,
                            "right_stale": right_stale,
                        }])
                        node.send_output("state_combined", state_data, {"timestamp": timestamp_ns})

                else:
                    # Single-arm control
                    if control_mode == "teleop":
                        # Existing behavior: source from leader arm
                        command = run_arm_control(arm, arm_joints, control_rate,
                                                 gripper_open, gripper_closed, gripper_speed,
                                                 smoothing_alphas=smoothing_alphas)
                    elif control_mode == "policy":
                        # Source from action chunk player
                        command = action_chunk_player.get_next_action()
                        if command is not None and policy_max_velocity > 0 and last_policy_command is not None:
                            max_vel = np.full(len(command), policy_max_velocity)
                            command = apply_velocity_limits(
                                command, last_policy_command, max_vel, 1.0 / control_rate)
                        if command is not None:
                            last_policy_command = command.copy()
                    else:
                        command = None

                    if command is not None:
                        command_data = pa.array([{
                            "timestamp_ns": timestamp_ns,
                            "position": command.tolist(),
                        }])
                        node.send_output("command", command_data, {"timestamp": timestamp_ns})

                # Update synced state
                if bimanual:
                    synced = all(not a.sync_in_progress for a in arms.values())
                else:
                    synced = not arm.sync_in_progress

                loop_count += 1

                # Log every 5 seconds (~300 ticks at 60Hz)
                if loop_count % 300 == 0:
                    elapsed = now - start_time
                    actual_hz = loop_count / elapsed
                    if bimanual:
                        sync_status = "syncing" if any(a.sync_in_progress for a in arms.values()) else ("synced" if synced else "disabled")
                    else:
                        sync_status = "syncing" if arm.sync_in_progress else ("synced" if synced else "disabled")
                    extra = ""
                    if control_mode == "policy":
                        extra = f", queue={action_chunk_player.queue_depth}, holding={action_chunk_player.is_holding}"
                    print(f"[teleop_controller] {loop_count} loops, {actual_hz:.1f} Hz, {sync_status}, mode={control_mode}{extra}")

            else:
                # Data inputs
                try:
                    record = parse_data_input(value)
                    if record is None:
                        continue

                    if bimanual:
                        # Bimanual input routing: strip _left/_right suffix
                        handled = False
                        for side in ("left", "right"):
                            if input_id == f"leader_joints_{side}":
                                positions = record.get("position", record)
                                if isinstance(positions, (list, np.ndarray)):
                                    arms[side].leader_joints = np.array(positions, dtype=np.float64)
                                    arms[side].last_leader_time = time.monotonic()
                                handled = True
                                break
                            elif input_id == f"leader_gripper_{side}":
                                arms[side].leader_gripper = float(record.get("trigger_position", 0.0))
                                arms[side].last_leader_time = time.monotonic()
                                handled = True
                                break
                            elif input_id == f"leader_buttons_{side}":
                                arms[side].leader_buttons = (
                                    bool(record.get("yellow_button", False)),
                                    bool(record.get("white_button", False)),
                                )
                                arms[side].last_leader_time = time.monotonic()
                                handled = True
                                break
                            elif input_id == f"follower_joints_{side}":
                                positions = record.get("position", record)
                                if isinstance(positions, (list, np.ndarray)):
                                    arms[side].follower_joints = np.array(positions, dtype=np.float64)
                                    arms[side].last_follower_time = time.monotonic()
                                handled = True
                                break

                        if not handled:
                            # Handle motor health inputs from arm nodes
                            for prefix in ("leader_health", "follower_health"):
                                for suffix in ("_left", "_right", ""):
                                    health_id = f"{prefix}{suffix}"
                                    if input_id == health_id:
                                        # Derive key: "leader_left", "follower_right", "leader", "follower"
                                        role = prefix.replace("_health", "") + suffix
                                        motor_health[role] = record
                                        # Check for thermal shutdown from any follower
                                        if "follower" in role and record.get("thermal_shutdown", False):
                                            if not thermal_shutdown:
                                                thermal_shutdown = True
                                                print(f"[teleop_controller] THERMAL SHUTDOWN from {role}")
                                        handled = True
                                        break
                                if handled:
                                    break

                            # Handle non-arm-specific inputs (teleop_control, vla_estop, policy_actions, enable)
                            if not handled and input_id in ("teleop_control", "vla_estop"):
                                cmd_type = record.get("type", "")
                                if cmd_type == "enable":
                                    new_enabled = bool(record.get("enable", True))
                                    if new_enabled and not enabled:
                                        for a in arms.values():
                                            handle_enable(a, True)
                                        print("[teleop_controller] Teleop enabled, starting sync (bimanual)")
                                    elif not new_enabled and enabled:
                                        for a in arms.values():
                                            handle_disable(a)
                                        synced = False
                                        print("[teleop_controller] Teleop disabled (bimanual)")
                                    enabled = new_enabled
                                elif cmd_type == "emergency_stop":
                                    enabled = False
                                    control_mode = "teleop"
                                    action_chunk_player.clear()
                                    last_policy_command = None
                                    estop_time = time.monotonic()
                                    for a in arms.values():
                                        handle_disable(a)
                                    synced = False
                                    print("[teleop_controller] EMERGENCY STOP (resetting to teleop mode)")
                                elif cmd_type == "set_control_mode":
                                    new_mode = record.get("mode", "teleop")
                                    if new_mode != control_mode:
                                        old_mode = control_mode
                                        control_mode = new_mode
                                        action_chunk_player.clear()
                                        last_policy_command = None
                                        print(f"[teleop_controller] Control mode: {old_mode} -> {new_mode}")

                            elif input_id == "policy_actions":
                                try:
                                    actions = record.get("actions", [])
                                    if actions:
                                        action_chunk_player.enqueue_chunk(actions)
                                        if not model_loaded:
                                            model_loaded = True
                                            print("[teleop_controller] VLA model detected (first action chunk received)")
                                except Exception as e:
                                    print(f"[teleop_controller] Error processing policy_actions: {e}")

                            elif input_id == "enable":
                                new_enabled = bool(record.get("enabled", True))
                                if new_enabled and not enabled:
                                    for a in arms.values():
                                        handle_enable(a, True)
                                elif not new_enabled and enabled:
                                    for a in arms.values():
                                        handle_disable(a)
                                    synced = False
                                enabled = new_enabled

                    else:
                        # Single-arm input handling
                        if input_id == "leader_joints":
                            positions = record.get("position", record)
                            if isinstance(positions, (list, np.ndarray)):
                                arm.leader_joints = np.array(positions, dtype=np.float64)
                                arm.last_leader_time = time.monotonic()

                        elif input_id == "leader_gripper":
                            arm.leader_gripper = float(record.get("trigger_position", 0.0))
                            arm.last_leader_time = time.monotonic()

                        elif input_id == "leader_buttons":
                            arm.leader_buttons = (
                                bool(record.get("yellow_button", False)),
                                bool(record.get("white_button", False)),
                            )
                            arm.last_leader_time = time.monotonic()

                        elif input_id == "follower_joints":
                            positions = record.get("position", record)
                            if isinstance(positions, (list, np.ndarray)):
                                arm.follower_joints = np.array(positions, dtype=np.float64)
                                arm.last_follower_time = time.monotonic()

                        elif input_id in ("leader_health", "follower_health"):
                            role = input_id.replace("_health", "")
                            motor_health[role] = record
                            if role == "follower" and record.get("thermal_shutdown", False):
                                if not thermal_shutdown:
                                    thermal_shutdown = True
                                    print(f"[teleop_controller] THERMAL SHUTDOWN from {role}")

                        elif input_id in ("teleop_control", "vla_estop"):
                            cmd_type = record.get("type", "")
                            if cmd_type == "enable":
                                new_enabled = bool(record.get("enable", True))
                                if new_enabled and not enabled:
                                    handle_enable(arm, True)
                                    print("[teleop_controller] Teleop enabled, starting sync")
                                elif not new_enabled and enabled:
                                    handle_disable(arm)
                                    synced = False
                                    print("[teleop_controller] Teleop disabled")
                                enabled = new_enabled
                            elif cmd_type == "emergency_stop":
                                enabled = False
                                control_mode = "teleop"
                                action_chunk_player.clear()
                                last_policy_command = None
                                estop_time = time.monotonic()
                                handle_disable(arm)
                                synced = False
                                print("[teleop_controller] EMERGENCY STOP (resetting to teleop mode)")
                            elif cmd_type == "set_control_mode":
                                new_mode = record.get("mode", "teleop")
                                if new_mode != control_mode:
                                    old_mode = control_mode
                                    control_mode = new_mode
                                    action_chunk_player.clear()
                                    last_policy_command = None
                                    print(f"[teleop_controller] Control mode: {old_mode} -> {new_mode}")

                        elif input_id == "policy_actions":
                            try:
                                actions = record.get("actions", [])
                                if actions:
                                    action_chunk_player.enqueue_chunk(actions)
                                    if not model_loaded:
                                        model_loaded = True
                                        print("[teleop_controller] VLA model detected (first action chunk received)")
                            except Exception as e:
                                print(f"[teleop_controller] Error processing policy_actions: {e}")

                        elif input_id == "enable":
                            new_enabled = bool(record.get("enabled", True))
                            if new_enabled and not enabled:
                                handle_enable(arm, True)
                            elif not new_enabled and enabled:
                                handle_disable(arm)
                                synced = False
                            enabled = new_enabled

                except Exception as e:
                    print(f"[teleop_controller] Error handling input {input_id}: {e}")

    print("[teleop_controller] Stopped")


if __name__ == "__main__":
    main()
