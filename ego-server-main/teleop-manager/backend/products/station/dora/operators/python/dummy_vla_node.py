#!/usr/bin/env python3
"""
DummyVla operator - generates sinusoidal action chunks for testing control mode mux.

This Dora node simulates a VLA inference model by producing deterministic
sinusoidal joint position action chunks at 5Hz. Used for testing the
teleop_controller mux, action chunk player, and eval pipeline without
requiring a real VLA model or GPU.

Inputs:
    tick: Timer for chunk generation (should be ~200ms for 5Hz)

Outputs:
    action_chunk: Arrow array with action chunk data

Environment variables:
    VLA_NUM_JOINTS: Number of joints per action (default: 7)
    VLA_CHUNK_SIZE: Actions per chunk (default: 10)
    VLA_INFERENCE_HZ: Inference rate in Hz (default: 5.0)
    VLA_AMPLITUDE: Sinusoidal amplitude in radians (default: 0.15)
    VLA_FREQUENCY: Sinusoidal frequency in Hz (default: 0.3)
    VLA_MODEL_NAME: Display name for logging (default: DummyVla)
"""
import math
import os
import time

import pyarrow as pa
from dora import Node


def main():
    """Main entry point for DummyVla node."""
    node = Node()

    # Parse config from environment
    num_joints = int(os.environ.get("VLA_NUM_JOINTS", "7"))
    chunk_size = int(os.environ.get("VLA_CHUNK_SIZE", "10"))
    inference_hz = float(os.environ.get("VLA_INFERENCE_HZ", "5.0"))
    amplitude = float(os.environ.get("VLA_AMPLITUDE", "0.15"))
    frequency = float(os.environ.get("VLA_FREQUENCY", "0.3"))
    model_name = os.environ.get("VLA_MODEL_NAME", "DummyVla")

    print(f"[{model_name}] Init: joints={num_joints}, chunk_size={chunk_size}, "
          f"inference_hz={inference_hz}Hz, amplitude={amplitude}rad, frequency={frequency}Hz")

    start_time = time.monotonic()
    chunk_count = 0

    for event in node:
        event_type = event["type"]

        if event_type == "STOP":
            print(f"[{model_name}] Received STOP ({chunk_count} chunks generated)")
            break

        elif event_type == "INPUT":
            input_id = event["id"]

            if input_id == "tick":
                elapsed = time.monotonic() - start_time
                timestamp_ns = int(time.time() * 1e9)

                # Generate action chunk: list of N joint position arrays
                chunk = []
                for step in range(chunk_size):
                    t = elapsed + step / inference_hz
                    action = []
                    for j in range(num_joints):
                        phase = j * 0.7
                        action.append(
                            float(amplitude * math.sin(2 * math.pi * frequency * t + phase))
                        )
                    chunk.append(action)

                # Send as Arrow array matching teleop_controller expected format
                chunk_data = pa.array([{
                    "timestamp_ns": timestamp_ns,
                    "actions": chunk,
                    "chunk_size": chunk_size,
                    "inference_hz": inference_hz,
                }])
                node.send_output("action_chunk", chunk_data, {})

                chunk_count += 1

                # Periodic logging (every ~10 seconds at 5Hz)
                if chunk_count % 50 == 0:
                    print(f"[{model_name}] {chunk_count} chunks, "
                          f"{elapsed:.1f}s elapsed")

    print(f"[{model_name}] Stopped")


if __name__ == "__main__":
    main()
