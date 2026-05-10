#!/usr/bin/env python3
"""
Dummy camera operator — generates synthetic JPEG frames for testing.

Produces the same PyArrow struct layout as camera_node.py so downstream
nodes (control_node, recorder_node) work identically.

Uses the same tick-driven Dora event loop pattern as camera_node.py.
No CPU spinning — blocks on Dora events between frames.

Outputs:
    frame: Camera frame data (JPEG encoded) — same schema as camera_node.py
"""
import os
import time

import cv2
import numpy as np
import pyarrow as pa

from dora import Node


# Palette of visually distinct background colours (BGR)
_COLOURS = [
    (180, 120, 60),   # steel blue
    (60, 180, 120),   # sea green
    (60, 60, 200),    # brick red
    (200, 180, 60),   # teal
    (120, 60, 200),   # purple
]


def _generate_frame(
    width: int,
    height: int,
    camera_name: str,
    frame_idx: int,
    timestamp_ns: int,
) -> np.ndarray:
    """Create a solid-colour frame with camera name + timestamp overlay."""
    colour = _COLOURS[frame_idx % len(_COLOURS)]
    frame = np.full((height, width, 3), colour, dtype=np.uint8)

    label = f"{camera_name} #{frame_idx}"
    ts_label = f"t={timestamp_ns}"

    cv2.putText(
        frame, label, (10, 30),
        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2,
    )
    cv2.putText(
        frame, ts_label, (10, height - 15),
        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1,
    )
    return frame


def main():
    """Main entry point for dummy camera node."""
    node = Node()

    camera_name = os.environ.get("CAMERA_NAME", "dummy")
    width = int(os.environ.get("CAMERA_WIDTH", "640"))
    height = int(os.environ.get("CAMERA_HEIGHT", "480"))
    fps = int(os.environ.get("CAMERA_FPS", "30"))
    jpeg_quality = int(os.environ.get("CAMERA_JPEG_QUALITY", "85"))

    print(
        f"[dummy_camera:{camera_name}] Starting: "
        f"{width}x{height}@{fps}fps, quality={jpeg_quality}"
    )

    encode_params = [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality]
    frame_idx = 0
    start_time = time.monotonic()
    stats_interval = fps * 5  # Log every ~5 seconds

    # Tick-driven event loop — same pattern as camera_node.py
    for event in node:
        event_type = event["type"]

        if event_type == "STOP":
            print(f"[dummy_camera:{camera_name}] Received STOP signal")
            break

        if event_type != "INPUT":
            continue

        input_id = event["id"]
        if input_id != "tick":
            continue

        # Generate and publish a synthetic frame
        timestamp_ns = int(time.time() * 1e9)
        frame = _generate_frame(width, height, camera_name, frame_idx, timestamp_ns)

        success, jpeg_data = cv2.imencode(".jpg", frame, encode_params)
        if success:
            frame_data = {
                "timestamp_ns": timestamp_ns,
                "width": frame.shape[1],
                "height": frame.shape[0],
                "encoding": "jpeg",
                "data": jpeg_data.tobytes(),
            }
            node.send_output(
                "frame",
                pa.array([frame_data]),
                {"timestamp": timestamp_ns, "camera": camera_name},
            )
            frame_idx += 1

        # Stats every 5 seconds
        if stats_interval > 0 and frame_idx > 0 and frame_idx % stats_interval == 0:
            elapsed = time.monotonic() - start_time
            actual_hz = frame_idx / elapsed if elapsed > 0 else 0
            print(f"[dummy_camera:{camera_name}] {frame_idx} frames, {actual_hz:.1f} fps")

    print(f"[dummy_camera:{camera_name}] Stopped (frames={frame_idx})")


if __name__ == "__main__":
    main()
