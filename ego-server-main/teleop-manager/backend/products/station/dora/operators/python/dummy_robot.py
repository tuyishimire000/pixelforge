#!/usr/bin/env python3
"""
Dummy robot operator - simulates robot arm for testing without hardware.

This operator generates fake joint states and accepts commands,
useful for testing the DORA dataflow without actual robot hardware.
"""
import time
import os
import math

import numpy as np
import pyarrow as pa

from dora import Node


def main():
    """Main entry point for dummy robot node."""
    # Initialize DORA node
    node = Node()

    # Parse config from environment
    robot_name = os.environ.get("DUMMY_ROBOT_NAME", "dummy")
    rate_hz = float(os.environ.get("DUMMY_RATE_HZ", "60"))
    is_leader = os.environ.get("DUMMY_IS_LEADER", "true").lower() == "true"
    motion_amplitude = float(os.environ.get("DUMMY_MOTION_AMPLITUDE", "0.5"))
    motion_frequency = float(os.environ.get("DUMMY_MOTION_FREQUENCY", "0.2"))

    print(f"[dummy_robot:{robot_name}] Init: rate={rate_hz}Hz, is_leader={is_leader}")

    # State
    current_joints = np.array([0.0, -0.5, 0.5, 0.0, 0.5, 0.0, 0.5], dtype=np.float64)
    latest_command = None
    start_time = time.monotonic()
    loop_count = 0
    output_interval = 1.0 / rate_hz
    last_output_time = 0.0

    # Main event loop
    for event in node:
        event_type = event["type"]

        if event_type == "STOP":
            print(f"[dummy_robot:{robot_name}] Received STOP")
            break

        elif event_type == "INPUT":
            input_id = event["id"]

            if input_id == "command":
                # Parse command
                try:
                    value = event["value"]
                    data = value.to_pylist()
                    if data and len(data) > 0:
                        positions = data[0].get("position", data[0])
                        if isinstance(positions, (list, np.ndarray)):
                            latest_command = np.array(positions, dtype=np.float64)
                except Exception as e:
                    print(f"[dummy_robot:{robot_name}] Error parsing command: {e}")

            elif input_id == "tick":
                # Timer tick - generate and send state
                now = time.monotonic()

                # Rate limiting (in case ticks come faster than expected)
                if now - last_output_time < output_interval * 0.5:
                    continue

                last_output_time = now
                elapsed = now - start_time
                timestamp_ns = int(time.time() * 1e9)

                if is_leader:
                    # Leader: generate sinusoidal motion
                    for i in range(6):
                        phase = i * 0.5
                        current_joints[i] = motion_amplitude * math.sin(
                            2 * math.pi * motion_frequency * elapsed + phase
                        )
                    # Gripper
                    current_joints[6] = 0.5 + 0.5 * math.sin(2 * math.pi * 0.1 * elapsed)
                else:
                    # Follower: track commands
                    if latest_command is not None:
                        alpha = 0.3
                        current_joints = alpha * latest_command + (1 - alpha) * current_joints

                # Send joint state
                joint_data = pa.array([{
                    "timestamp_ns": timestamp_ns,
                    "position": current_joints.tolist(),
                    "velocity": [0.0] * 7,
                    "effort": [0.0] * 7,
                }])
                node.send_output("joint_state", joint_data, {"timestamp": timestamp_ns})

                # Leader also sends gripper and button states
                if is_leader:
                    trigger_pos = 0.5 + 0.5 * math.sin(2 * math.pi * 0.15 * elapsed)
                    gripper_data = pa.array([{
                        "timestamp_ns": timestamp_ns,
                        "trigger_position": trigger_pos,
                        "gripper_command": trigger_pos,
                    }])
                    node.send_output("gripper_state", gripper_data, {"timestamp": timestamp_ns})

                    # Button cycling
                    cycle_period = 3.0
                    button_phase = int(elapsed / cycle_period) % 4
                    button_data = pa.array([{
                        "timestamp_ns": timestamp_ns,
                        "yellow_button": button_phase == 1,
                        "white_button": button_phase == 2,
                    }])
                    node.send_output("button_state", button_data, {"timestamp": timestamp_ns})

                loop_count += 1

                # Log every 5 seconds
                if loop_count % int(rate_hz * 5) == 0:
                    actual_hz = loop_count / elapsed
                    print(f"[dummy_robot:{robot_name}] {loop_count} loops, {actual_hz:.1f} Hz")

    print(f"[dummy_robot:{robot_name}] Stopped")


if __name__ == "__main__":
    main()
