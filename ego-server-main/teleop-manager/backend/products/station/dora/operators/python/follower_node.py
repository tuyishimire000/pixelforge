#!/usr/bin/env python3
"""
Follower arm operator - commands I2RT follower arm.

This DORA node receives joint commands from the teleop controller
and sends them to the follower arm. It also publishes the current
follower arm state.

Includes safe shutdown with smooth return-to-home on stop.
"""
import time
import os
import signal

import numpy as np
import pyarrow as pa

from dora import Node

# Safe position (home) - joint angles in radians
# Gripper: 1.0 = fully open in SDK command space (maps to -5.0 rad motor position)
SAFE_POSITION = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0], dtype=np.float64)

# Return-to-home parameters
MAX_RETURN_VELOCITY = 0.8  # rad/s - max speed during return (~45 deg/s)
CONVERGENCE_THRESHOLD = 0.03  # rad - when to consider arrived
MAX_RETURN_TIME = 8.0  # seconds - safety timeout


def smooth_return_home(robot, current_pos, rate_hz=60):
    """Smoothly move robot to safe position with velocity limiting."""
    print("[follower_node] Returning to safe position...")

    target = SAFE_POSITION.copy()
    # Ensure same length as current position
    if len(target) < len(current_pos):
        target = np.pad(target, (0, len(current_pos) - len(target)))
    elif len(target) > len(current_pos):
        target = target[:len(current_pos)]

    current = current_pos.copy()
    start_time = time.monotonic()
    interval = 1.0 / rate_hz

    while True:
        # Calculate error
        error = target - current
        max_error = np.max(np.abs(error))

        # Check convergence
        if max_error < CONVERGENCE_THRESHOLD:
            print(f"[follower_node] Arrived at safe position (error: {np.degrees(max_error):.1f} deg)")
            break

        # Check timeout
        elapsed = time.monotonic() - start_time
        if elapsed > MAX_RETURN_TIME:
            print(f"[follower_node] Return timeout after {MAX_RETURN_TIME}s (error: {np.degrees(max_error):.1f} deg)")
            break

        # Velocity-limited step
        max_step = MAX_RETURN_VELOCITY / rate_hz
        step = np.clip(error, -max_step, max_step)
        current = current + step

        # Command the robot
        try:
            robot.command_joint_positions(current)
        except Exception as e:
            print(f"[follower_node] Error during return: {e}")
            break

        # Log progress every second
        if int(elapsed) > int(elapsed - interval):
            print(f"[follower_node] Returning... error: {np.degrees(max_error):.1f} deg")

        time.sleep(interval)

    # Final command to exact safe position
    try:
        robot.command_joint_positions(target)
    except:
        pass


def main():
    """Main entry point for follower node."""
    # Initialize DORA node
    node = Node()

    # Parse config from environment
    can_channel = os.environ.get("FOLLOWER_CAN_CHANNEL", "can0")
    gripper_type_str = os.environ.get("FOLLOWER_GRIPPER_TYPE", "crank_4310")
    rate_hz = float(os.environ.get("FOLLOWER_RATE_HZ", "60"))
    start_delay = float(os.environ.get("ARM_START_DELAY", "0"))

    print(f"[follower_node] Starting: CAN={can_channel}, gripper={gripper_type_str}, rate={rate_hz}Hz")

    # Staggered startup: sleep before connecting to avoid CAN bus contention
    # when multiple arm nodes initialize simultaneously in bimanual mode.
    if start_delay > 0:
        print(f"[follower_node] Waiting {start_delay:.1f}s (staggered startup)...")
        time.sleep(start_delay)

    # Import robot interface
    try:
        from robot_interface import RobotInterface, GripperType
        gripper_type = GripperType.from_string(gripper_type_str)
    except ImportError as e:
        print(f"[follower_node] ERROR: Could not import robot_interface: {e}")
        return

    # Connect to robot with retry logic. CAN bus contention during concurrent
    # startup (especially bimanual) can cause transient failures.
    MAX_RETRIES = 5
    RETRY_BACKOFF = 1.0  # seconds, doubles each retry

    robot = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            robot = RobotInterface(
                can_channel=can_channel,
                gripper_type=gripper_type,
                enable_on_init=True,
            )
            print(f"[follower_node] Connected to follower arm on {can_channel}")
            break
        except Exception as e:
            if attempt < MAX_RETRIES:
                delay = RETRY_BACKOFF * (2 ** (attempt - 1))
                print(f"[follower_node] Connection attempt {attempt}/{MAX_RETRIES} failed: {e}")
                print(f"[follower_node] Retrying in {delay:.1f}s...")
                time.sleep(delay)
            else:
                print(f"[follower_node] ERROR: Failed to connect after {MAX_RETRIES} attempts: {e}")
                return

    # Move to home position on startup
    try:
        state = robot.get_state()
        smooth_return_home(robot, state.joint_positions, rate_hz)
        print("[follower_node] At home position")
    except Exception as e:
        print(f"[follower_node] Warning: could not move to home position: {e}")

    # Reconnection manager for mid-session CAN disconnects
    from arm_reconnect import ArmReconnectionManager
    reconnect_mgr = ArmReconnectionManager(
        node_name="follower_node",
        can_channel=can_channel,
        gripper_type_str=gripper_type_str,
    )

    loop_count = 0
    start_time = time.monotonic()
    latest_command = None
    current_position = None  # Track current position for safe shutdown
    thermal_shutdown = False  # Set on thermal safety violation
    was_recording = False  # Track recording transitions for return-to-home

    # Health check at 1Hz (every 60 ticks at 60Hz)
    HEALTH_CHECK_INTERVAL = 60

    # Handle SIGINT for graceful shutdown
    shutdown_requested = [False]

    def signal_handler(signum, frame):
        shutdown_requested[0] = True

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        # Main event loop
        for event in node:
            # Check for signal-based shutdown
            if shutdown_requested[0]:
                print("[follower_node] Shutdown signal received")
                break

            event_type = event["type"]

            if event_type == "STOP":
                print("[follower_node] Received STOP")
                break

            elif event_type == "INPUT":
                input_id = event["id"]

                if input_id == "recording_status":
                    # Track recording state for dormant-on-disconnect behavior
                    value = event.get("value")
                    if value is not None:
                        try:
                            record = value[0].as_py()
                            if isinstance(record, dict):
                                is_recording = record.get("is_recording", False)
                                reconnect_mgr.set_recording_active(is_recording)
                                # Return home when recording stops (save)
                                if was_recording and not is_recording:
                                    if current_position is not None and robot is not None and robot.is_connected:
                                        print("[follower_node] Recording stopped, returning home")
                                        smooth_return_home(robot, current_position, rate_hz)
                                was_recording = is_recording
                        except Exception:
                            pass
                    continue

                elif input_id == "command":
                    # Parse command
                    try:
                        value = event["value"]
                        data = value.to_pylist()
                        if data and len(data) > 0:
                            positions = data[0].get("position", data[0])
                            if isinstance(positions, (list, np.ndarray)):
                                latest_command = np.array(positions, dtype=np.float64)
                    except Exception as e:
                        print(f"[follower_node] Error parsing command: {e}")

                elif input_id == "tick":
                    # Timer tick - apply command and publish state (DORA timer is the rate limiter)
                    now = time.monotonic()

                    if robot is None or not robot.is_connected:
                        if reconnect_mgr.state == "connected":
                            reconnect_mgr.on_disconnect(
                                "robot is None" if robot is None else "is_connected went False"
                            )
                        if reconnect_mgr.should_attempt_reconnect():
                            new_robot = reconnect_mgr.attempt_reconnect(old_robot=robot)
                            if new_robot is not None:
                                robot = new_robot
                                reconnect_mgr.on_reconnect_success()
                            else:
                                reconnect_mgr.on_reconnect_failure()
                        continue

                    try:
                        # Skip command application during thermal shutdown
                        if not thermal_shutdown:
                            # Apply latest command if available
                            if latest_command is not None:
                                robot.command_joint_positions(latest_command)

                        # Read and publish current state (always, even during shutdown)
                        state = robot.get_state()
                        current_position = state.joint_positions.copy()
                        timestamp_ns = int(time.time() * 1e9)

                        joint_data = pa.array([{
                            "timestamp_ns": timestamp_ns,
                            "position": state.joint_positions.tolist(),
                            "velocity": state.joint_velocities.tolist(),
                            "effort": state.joint_efforts.tolist(),
                        }])
                        node.send_output("joint_state", joint_data, {"timestamp": timestamp_ns})

                        loop_count += 1

                        # Publish motor health + check thermal safety at 1Hz
                        if loop_count % HEALTH_CHECK_INTERVAL == 0:
                            try:
                                health = robot.get_motor_health()
                                is_safe, msg = robot.check_thermal_safety()

                                health_data = pa.array([{
                                    "timestamp_ns": timestamp_ns,
                                    "temp_mos": health.temp_mos,
                                    "temp_rotor": health.temp_rotor,
                                    "error_codes": health.error_codes,
                                    "error_messages": health.error_messages,
                                    "gripper_clogged": health.gripper_clogged,
                                    "max_temp": health.max_temp,
                                    "thermal_shutdown": not is_safe,
                                }])
                                node.send_output("motor_health", health_data, {"timestamp": timestamp_ns})

                                if not is_safe and not thermal_shutdown:
                                    print(f"[follower_node] THERMAL SHUTDOWN: {msg}")
                                    if current_position is not None:
                                        smooth_return_home(robot, current_position, rate_hz)
                                    thermal_shutdown = True
                            except Exception as e:
                                print(f"[follower_node] Error reading motor health: {e}")

                        # Log every 5 seconds (~300 ticks at 60Hz)
                        if loop_count % 300 == 0:
                            elapsed = now - start_time
                            actual_hz = loop_count / elapsed
                            cmd_status = "THERMAL_SHUTDOWN" if thermal_shutdown else ("tracking" if latest_command is not None else "idle")
                            print(f"[follower_node] {loop_count} loops, {actual_hz:.1f} Hz, {cmd_status}")

                    except Exception as e:
                        print(f"[follower_node] Error: {e}")
                        if reconnect_mgr.state == "connected":
                            reconnect_mgr.on_disconnect(str(e))

    except KeyboardInterrupt:
        print("[follower_node] Interrupted")

    # Safe shutdown - return to home position
    if robot is not None and robot.is_connected:
        if current_position is not None:
            smooth_return_home(robot, current_position, rate_hz)
        robot.disconnect()
        print("[follower_node] Disconnected from robot")


if __name__ == "__main__":
    main()
