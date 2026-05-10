#!/usr/bin/env python3
"""
CAN bus probe script for arm identification.

Standalone script (NOT a Dora node) that probes a CAN interface to detect
whether a teaching handle (leader arm) is connected, and optionally listens
for trigger squeeze events.

Usage:
    python3 can_probe.py --mode detect --can can0
    python3 can_probe.py --mode listen --can can0 --timeout 10

Called from Rust via Command::new("python3").
"""

import argparse
import json
import sys
import os
import time
import logging

# Add the operators directory to sys.path so we can import robot_interface
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

logging.basicConfig(level=logging.WARNING)


def detect_teaching_handle(can_channel: str) -> dict:
    """
    Probe a CAN interface to detect if a teaching handle is connected.

    Connects in passive mode (zero_gravity_mode via YAM_TEACHING_HANDLE)
    and attempts to read the encoder state. Teaching handles have a
    PassiveEncoderReader on address 0x50E.

    Returns JSON-serializable dict with detection results.
    """
    from robot_interface import RobotInterface, GripperType

    result = {
        "can": can_channel,
        "has_teaching_handle": False,
        "trigger_position": 0.0,
        "error": None,
    }

    robot = None
    try:
        # Connect with YAM_TEACHING_HANDLE gripper type.
        # This sets up the PassiveEncoderReader for the teaching handle
        # and uses zero_gravity_mode=True (passive, no active control).
        robot = RobotInterface(
            can_channel=can_channel,
            gripper_type=GripperType.YAM_TEACHING_HANDLE,
            enable_on_init=True,
        )

        # Try to read the teaching handle encoder
        trigger_pos = robot.get_trigger_position()
        if trigger_pos is not None:
            result["has_teaching_handle"] = True
            result["trigger_position"] = round(trigger_pos, 4)
        else:
            result["has_teaching_handle"] = False

    except Exception as e:
        error_str = str(e)
        # If we get an encoder error but the robot connected, it means
        # motors are present but no teaching handle encoder
        if "encoder" in error_str.lower() or "teaching handle" in error_str.lower():
            result["has_teaching_handle"] = False
            result["error"] = None  # Expected — this is a follower
        else:
            result["error"] = error_str
    finally:
        if robot is not None:
            try:
                robot.disconnect()
            except Exception:
                pass

    return result


def listen_for_trigger(can_channel: str, timeout: float) -> dict:
    """
    Listen for a trigger squeeze on a CAN interface.

    Connects to the teaching handle and polls trigger position. Reports
    when a significant squeeze is detected (trigger position crosses
    threshold from released to squeezed).

    Returns JSON-serializable dict with trigger event results.
    """
    from robot_interface import RobotInterface, GripperType

    result = {
        "can": can_channel,
        "trigger_squeezed": False,
        "timestamp": 0,
        "error": None,
    }

    # Trigger detection thresholds
    # get_trigger_position returns 0.0=open (squeezed), 1.0=closed (released)
    # Actually: squeeze → raw goes up → scaled goes up → inverted goes DOWN
    # So trigger_pos near 0.0 = squeezed, near 1.0 = released
    SQUEEZE_THRESHOLD = 0.4  # Below this = squeezed
    RELEASE_THRESHOLD = 0.6  # Above this = released (must be released first)

    robot = None
    try:
        robot = RobotInterface(
            can_channel=can_channel,
            gripper_type=GripperType.YAM_TEACHING_HANDLE,
            enable_on_init=True,
        )

        start_time = time.time()
        was_released = False

        while (time.time() - start_time) < timeout:
            trigger_pos = robot.get_trigger_position_safe()
            if trigger_pos is None:
                time.sleep(0.02)
                continue

            # Wait for initial release before detecting squeeze
            if not was_released:
                if trigger_pos > RELEASE_THRESHOLD:
                    was_released = True
                time.sleep(0.02)
                continue

            # Detect squeeze
            if trigger_pos < SQUEEZE_THRESHOLD:
                result["trigger_squeezed"] = True
                result["timestamp"] = int(time.time())
                break

            time.sleep(0.02)  # ~50Hz polling

    except Exception as e:
        result["error"] = str(e)
    finally:
        if robot is not None:
            try:
                robot.disconnect()
            except Exception:
                pass

    return result


def main():
    parser = argparse.ArgumentParser(description="CAN bus probe for arm identification")
    parser.add_argument("--mode", required=True, choices=["detect", "listen"],
                        help="Probe mode: detect teaching handle or listen for trigger")
    parser.add_argument("--can", required=True, help="CAN interface name (e.g. can0)")
    parser.add_argument("--timeout", type=float, default=10.0,
                        help="Timeout in seconds for listen mode")

    args = parser.parse_args()

    if args.mode == "detect":
        result = detect_teaching_handle(args.can)
    elif args.mode == "listen":
        result = listen_for_trigger(args.can, args.timeout)
    else:
        result = {"error": f"Unknown mode: {args.mode}"}

    # Output JSON to stdout (Rust reads this)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
