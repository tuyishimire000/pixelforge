#!/usr/bin/env python3
"""
Recorder Operator - Records teleop episodes to LeRobot v2.1 datasets.

This DORA operator receives camera frames, robot state, and control commands,
and records them to a LeRobot v2.1 compatible dataset using the high-performance
Rust teleop_recorder library.

Inputs:
    follower_joints: Robot follower joint state (position, velocity, effort)
    command: Robot command (position)
    camera_*: Camera frames (JPEG encoded) - dynamic based on configuration
    control: Control commands (start_recording, stop_recording, discard, etc.)

Outputs:
    status: Recording status (frame count, duration, memory, encoding progress)
"""
import json
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional

import pyarrow as pa

from dora import Node


def _load_dotenv():
    """Load .env from project root (walk up from this script).

    Sets env vars that aren't already present so explicit overrides
    (e.g. from YAML env sections or shell exports) always win.
    """
    path = Path(__file__).resolve().parent
    for _ in range(10):
        env_file = path / ".env"
        if env_file.is_file():
            with open(env_file) as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    key = key.strip()
                    value = value.strip().strip("'\"")
                    if key not in os.environ:
                        os.environ[key] = value
            return
        parent = path.parent
        if parent == path:
            break
        path = parent


_load_dotenv()

# Try to import the Rust recorder library
try:
    from teleop_recorder import RecordingSession as RustRecordingSession
    from teleop_recorder import RecordingStatus as RustRecordingStatus
    from teleop_recorder import EpisodeMetadata as RustEpisodeMetadata
    RUST_RECORDER_AVAILABLE = True
except ImportError:
    RUST_RECORDER_AVAILABLE = False
    RustRecordingSession = None
    RustRecordingStatus = None
    RustEpisodeMetadata = None
    _MOCK_WARNING = (
        "\n"
        "╔══════════════════════════════════════════════════════════════════╗\n"
        "║  ⚠️  RECORDER: RUST LIBRARY NOT FOUND — USING MOCK            ║\n"
        "║                                                                ║\n"
        "║  Recordings will NOT be saved to disk!                         ║\n"
        "║  Frame counts and metadata will work, but no .parquet or      ║\n"
        "║  .mp4 files will be written.                                   ║\n"
        "║                                                                ║\n"
        "║  To fix, build the Rust recorder:                              ║\n"
        "║    cd dora/operators/rust/teleop_recorder                      ║\n"
        "║    maturin develop --release                                   ║\n"
        "║                                                                ║\n"
        "║  (Make sure you're in the dora venv first)                     ║\n"
        "╚══════════════════════════════════════════════════════════════════╝\n"
    )
    print(_MOCK_WARNING)


class RecorderState(Enum):
    """State machine for the recorder."""
    IDLE = "idle"
    RECORDING = "recording"
    FINALIZING = "finalizing"


@dataclass
class ControlCommand:
    """Parsed control command."""
    type: str  # "start", "stop", "discard", "status"
    dataset_path: str = ""
    task_description: str = ""
    episode_index: int = 0
    camera_names: List[str] = None

    @classmethod
    def from_arrow(cls, data: pa.Array) -> Optional["ControlCommand"]:
        """Parse control command from Arrow array."""
        try:
            if len(data) == 0:
                return None

            # Expect a struct array with command fields
            record = data[0].as_py()
            if isinstance(record, dict):
                return cls(
                    type=record.get("type", ""),
                    dataset_path=record.get("dataset_path", ""),
                    task_description=record.get("task_description", ""),
                    episode_index=record.get("episode_index", 0),
                    camera_names=record.get("camera_names", []),
                )
            return None
        except Exception as e:
            print(f"[recorder_node] Failed to parse command: {e}")
            return None


class MockRecordingSession:
    """Mock recording session for when Rust library is not available."""

    def __init__(self, dataset_path: str, camera_names: List[str], fps: int,
                 state_dim: int, action_dim: int, task_description: str, bimanual: bool):
        self.dataset_path = dataset_path
        self.camera_names = camera_names
        self.fps = fps
        self.state_dim = state_dim
        self.action_dim = action_dim
        self.task_description = task_description
        self.bimanual = bimanual
        self._recording = False
        self._frame_count = 0
        self._state_count = 0
        self._action_count = 0
        self._start_time = 0.0

    def start_episode(self, episode_index: int = 0):
        self._recording = True
        self._frame_count = 0
        self._state_count = 0
        self._action_count = 0
        self._start_time = time.time()

    def push_frame(self, camera_name: str, jpeg_data: bytes, timestamp_ns: int):
        if self._recording:
            self._frame_count += 1

    def push_frame_raw(self, camera_name: str, bgr_data: bytes, width: int, height: int, timestamp_ns: int):
        if self._recording:
            self._frame_count += 1

    def push_state(self, position: List[float], velocity: List[float], timestamp_ns: int):
        if self._recording:
            self._state_count += 1

    def push_action(self, position: List[float], timestamp_ns: int):
        if self._recording:
            self._action_count += 1

    def get_status(self):
        return MockRecordingStatus(
            frame_count=self._frame_count,
            duration_secs=time.time() - self._start_time if self._recording else 0.0,
            memory_mb=0.0,
            encoding_progress=None,
            state_count=self._state_count,
            action_count=self._action_count,
        )

    def prepare_finalize(self):
        self._recording = False
        return MockFinalizeTask(self._frame_count, time.time() - self._start_time, self.task_description)

    def discard(self):
        self._recording = False

    def is_recording(self) -> bool:
        return self._recording


class MockFinalizeTask:
    def __init__(self, frame_count, duration_secs, task_description):
        self._frame_count = frame_count
        self._duration_secs = duration_secs
        self._task_description = task_description

    def run(self, episode_index: int):
        return MockEpisodeMetadata(
            episode_index=episode_index,
            frame_count=self._frame_count,
            duration_secs=self._duration_secs,
            task=self._task_description,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )


@dataclass
class MockRecordingStatus:
    frame_count: int
    duration_secs: float
    memory_mb: float
    encoding_progress: Optional[float]
    state_count: int
    action_count: int
    dropped_frames: int = 0
    camera_stats: list = field(default_factory=list)


@dataclass
class MockEpisodeMetadata:
    episode_index: int
    frame_count: int
    duration_secs: float
    task: str
    timestamp: str
    fps: int = 30
    dropped_frames: int = 0


def main():
    """Main entry point for recorder node operator."""
    node = Node()

    # Parse config from environment
    dataset_root = os.environ.get("RECORDER_DATASET_ROOT", "./datasets")
    default_task = os.environ.get("RECORDER_DEFAULT_TASK", "teleoperation demonstration")
    bimanual = os.environ.get("RECORDER_BIMANUAL", "false").lower() == "true"
    state_dim = 14 if bimanual else 7
    action_dim = 14 if bimanual else 7
    fps = int(os.environ.get("RECORDER_FPS", "30"))

    # Parse per-camera resolutions: JSON map of camera_name -> [height, width]
    camera_resolutions = None
    raw_resolutions = os.environ.get("RECORDER_CAMERA_RESOLUTIONS")
    if raw_resolutions:
        try:
            camera_resolutions = json.loads(raw_resolutions)
        except json.JSONDecodeError as e:
            print(f"[recorder_node] WARNING: Failed to parse RECORDER_CAMERA_RESOLUTIONS: {e}")

    print(f"[recorder_node] Starting: dataset_root={dataset_root}, bimanual={bimanual}, state_dim={state_dim}")
    print(f"[recorder_node] Rust recorder available: {RUST_RECORDER_AVAILABLE}")

    # Error tracking for rate-limited logging
    error_counts = {"frame": 0, "state": 0, "action": 0}

    # State machine
    state = RecorderState.IDLE
    session = None  # Either RustRecordingSession or MockRecordingSession
    current_dataset_path = ""
    current_episode_index = 0
    camera_names: List[str] = []
    warned_cameras: set = set()  # Rate-limit unknown camera warnings (reset per episode)
    last_status_time = 0.0
    status_interval = 0.5  # Send status updates every 500ms

    # Background finalization state
    finalize_threads: list[threading.Thread] = []
    finalize_queue: queue.Queue = queue.Queue()

    def maybe_send_periodic_status():
        """Send a status update if enough time has elapsed since the last one."""
        nonlocal last_status_time
        if state == RecorderState.RECORDING and session is not None:
            now = time.time()
            if now - last_status_time >= status_interval:
                try:
                    send_status(node, state, session.get_status(), current_episode_index, current_dataset_path, error_counts)
                except Exception as e:
                    # Don't crash the event loop for a status broadcast failure.
                    # get_status() or send_output() can throw on Arrow serialization
                    # errors or Dora pipe failures.
                    print(f"[recorder_node] WARNING: Failed to send periodic status: {e}")
                last_status_time = now

    try:
        while True:
            # Wait for next event
            event = node.next(timeout=0.1)

            # Drain completed finalization results (non-blocking)
            while True:
                try:
                    result = finalize_queue.get_nowait()
                except queue.Empty:
                    break
                if result["error"]:
                    print(f"[recorder_node] Background finalization failed: {result['error']}")
                try:
                    send_status(
                        node, state,
                        result["final_status"],
                        result["episode_index"],
                        result["dataset_path"],
                        result["error_counts"],
                        error=result["error"],
                    )
                except Exception as e:
                    print(f"[recorder_node] WARNING: Failed to send finalization status: {e}")
            # Prune dead threads
            finalize_threads = [t for t in finalize_threads if t.is_alive()]

            if event is None:
                maybe_send_periodic_status()
                continue

            event_type = event.get("type", "")
            input_id = event.get("id", "")

            if event_type == "STOP":
                print("[recorder_node] Received STOP signal")
                break

            if event_type != "INPUT":
                continue

            data = event.get("value")
            if data is None:
                continue

            # Handle control commands
            if input_id == "control":
                cmd = ControlCommand.from_arrow(data)
                if cmd is None:
                    continue

                if cmd.type == "start":
                    if state != RecorderState.IDLE:
                        print(f"[recorder_node] Cannot start: already in state {state.value}")
                        continue

                    # Block recording when Rust library is not available.
                    # Fail loud instead of silently eating data with the mock.
                    if not RUST_RECORDER_AVAILABLE:
                        print("[recorder_node] ERROR: Cannot record — Rust recorder library not installed")
                        print("[recorder_node] Build with: cd dora/operators/rust/teleop_recorder && maturin develop --release")
                        node.send_output("status", pa.array([{
                            "state": "error",
                            "is_recording": False,
                            "episode_index": 0,
                            "dataset_path": "",
                            "frame_count": 0,
                            "duration_secs": 0.0,
                            "memory_mb": 0.0,
                            "state_count": 0,
                            "action_count": 0,
                            "dropped_frames": 0,
                            "encoding_progress": None,
                            "frame_errors": 0,
                            "state_errors": 0,
                            "action_errors": 0,
                            "stale_frames": 0,
                            "recorder_mock": True,
                            "error": "Rust recorder library not installed. Build with: cd dora/operators/rust/teleop_recorder && maturin develop --release",
                        }]), {"timestamp": int(time.time() * 1e9)})
                        continue

                    # Allow starting even if previous finalization is still running
                    # (background thread handles its own session independently)

                    # Resolve dataset path: relative names are joined to dataset_root,
                    # absolute paths are used as-is.
                    dataset_name = cmd.dataset_path or "default_dataset"
                    if os.path.isabs(dataset_name):
                        dataset_path = dataset_name
                    else:
                        dataset_path = os.path.join(dataset_root, dataset_name)

                    task_desc = cmd.task_description or default_task
                    camera_names = [c for c in (cmd.camera_names or []) if c]

                    if not camera_names:
                        print("[recorder_node] ERROR: start command has no camera_names")
                        node.send_output("status", pa.array([{
                            "state": "error",
                            "is_recording": False,
                            "episode_index": cmd.episode_index,
                            "dataset_path": dataset_name,
                            "frame_count": 0,
                            "duration_secs": 0.0,
                            "memory_mb": 0.0,
                            "state_count": 0,
                            "action_count": 0,
                            "dropped_frames": 0,
                            "encoding_progress": None,
                            "frame_errors": 0,
                            "state_errors": 0,
                            "action_errors": 0,
                            "stale_frames": 0,
                            "recorder_mock": not RUST_RECORDER_AVAILABLE,
                            "error": "No cameras provided in start_recording command",
                        }]), {"timestamp": int(time.time() * 1e9)})
                        continue

                    print(f"[recorder_node] Starting recording: {dataset_path} (name={dataset_name})")
                    print(f"[recorder_node] Cameras: {camera_names}, Task: {task_desc}")

                    # RUST_RECORDER_AVAILABLE is guaranteed True here (blocked above)
                    try:
                        session = RustRecordingSession(
                            dataset_path,
                            camera_names,
                            fps=fps,
                            state_dim=state_dim,
                            action_dim=action_dim,
                            task_description=task_desc,
                            bimanual=bimanual,
                            camera_resolutions=camera_resolutions,
                        )

                        current_episode_index = cmd.episode_index
                        session.start_episode(current_episode_index)
                    except BaseException as e:
                        print(f"[recorder_node] ERROR: Failed to start recording: {e}")
                        session = None
                        node.send_output("status", pa.array([{
                            "state": "error",
                            "is_recording": False,
                            "episode_index": cmd.episode_index,
                            "dataset_path": dataset_name,
                            "frame_count": 0,
                            "duration_secs": 0.0,
                            "memory_mb": 0.0,
                            "state_count": 0,
                            "action_count": 0,
                            "dropped_frames": 0,
                            "encoding_progress": None,
                            "frame_errors": 0,
                            "state_errors": 0,
                            "action_errors": 0,
                            "stale_frames": 0,
                            "recorder_mock": False,
                            "error": f"Failed to start recording: {e}",
                        }]), {"timestamp": int(time.time() * 1e9)})
                        continue

                    error_counts = {"frame": 0, "state": 0, "action": 0, "stale": 0}
                    warned_cameras.clear()
                    # Broadcast the logical name (not resolved path) so Tauri
                    # finalizer resolves it against its own recording_path.
                    current_dataset_path = dataset_name
                    state = RecorderState.RECORDING
                    last_status_time = time.time()

                    send_status(node, state, session.get_status(), current_episode_index, current_dataset_path, error_counts)

                elif cmd.type == "stop":
                    if state != RecorderState.RECORDING or session is None:
                        print(f"[recorder_node] Cannot stop: not recording (state={state.value})")
                        continue

                    print(f"[recorder_node] Stopping recording, finalizing episode {current_episode_index}")
                    state = RecorderState.FINALIZING

                    # Capture the final status BEFORE finalization destroys the session state.
                    # After session.prepare_finalize(), the internal state is consumed (taken) so
                    # get_status() would return zeros. We preserve the real values here.
                    final_status = session.get_status()
                    send_status(node, state, final_status, current_episode_index, current_dataset_path, error_counts)

                    # Extract state on main thread (RecordingSession is unsendable),
                    # then run finalization on a background thread via FinalizeTask.
                    _task = session.prepare_finalize()
                    _episode_index = current_episode_index
                    _dataset_path = current_dataset_path
                    _error_counts = error_counts.copy()

                    def _finalize_in_background(
                        bg_task=_task,
                        bg_episode_index=_episode_index,
                        bg_dataset_path=_dataset_path,
                        bg_final_status=final_status,
                        bg_error_counts=_error_counts,
                    ):
                        try:
                            metadata = bg_task.run(bg_episode_index)
                            finalize_queue.put({
                                "metadata": metadata,
                                "error": None,
                                "episode_index": bg_episode_index,
                                "dataset_path": bg_dataset_path,
                                "error_counts": bg_error_counts,
                                "final_status": MockRecordingStatus(
                                    frame_count=metadata.frame_count,
                                    duration_secs=metadata.duration_secs,
                                    memory_mb=bg_final_status.memory_mb,
                                    encoding_progress=None,
                                    state_count=bg_final_status.state_count,
                                    action_count=bg_final_status.action_count,
                                    dropped_frames=getattr(metadata, "dropped_frames", 0),
                                ),
                            })
                            print(f"[recorder_node] Episode {metadata.episode_index} saved: {metadata.frame_count} frames, {metadata.duration_secs:.2f}s")
                        except BaseException as e:
                            # BaseException catches PyO3 PanicException (Rust panics)
                            # which extends BaseException, not Exception.
                            finalize_queue.put({
                                "metadata": None,
                                "error": str(e),
                                "episode_index": bg_episode_index,
                                "dataset_path": bg_dataset_path,
                                "error_counts": bg_error_counts,
                                "final_status": bg_final_status,
                            })
                            print(f"[recorder_node] ERROR finalizing: {e}")

                    t = threading.Thread(target=_finalize_in_background, daemon=True)
                    t.start()
                    finalize_threads.append(t)

                    # Release session reference so new recordings can create fresh sessions
                    session = None
                    state = RecorderState.IDLE

                    # NOTE: Do NOT send idle status here. The background thread has not
                    # written the parquet file yet (all data is in memory buffers).
                    # The finalize_queue drain loop (top of main loop) sends the idle
                    # status after finalization completes, ensuring the parquet file
                    # is fully written before the frontend queues it for upload.

                elif cmd.type == "discard":
                    if state != RecorderState.RECORDING or session is None:
                        print(f"[recorder_node] Cannot discard: not recording (state={state.value})")
                        continue

                    print("[recorder_node] Discarding recording")
                    session.discard()
                    session = None
                    state = RecorderState.IDLE
                    send_status(node, state, None, current_episode_index, current_dataset_path, error_counts)

                elif cmd.type == "status":
                    # Force send status update
                    if session is not None:
                        send_status(node, state, session.get_status(), current_episode_index, current_dataset_path, error_counts)
                    else:
                        send_status(node, state, None, current_episode_index, current_dataset_path, error_counts)

            # Handle camera frames
            elif input_id.startswith("camera_") and state == RecorderState.RECORDING and session is not None:
                # Extract camera name from input_id (e.g., "camera_wrist" -> "wrist")
                camera_name = input_id[7:]  # Remove "camera_" prefix

                # Warn on unknown camera names (mismatch between YAML wiring and start command)
                if camera_name not in camera_names:
                    if camera_name not in warned_cameras:
                        print(f"[recorder_node] WARNING: Frame from unknown camera '{camera_name}' "
                              f"(known: {camera_names}). Check YAML wiring matches start command.")
                        warned_cameras.add(camera_name)
                    continue

                try:
                    record = data[0].as_py()
                    if isinstance(record, dict):
                        jpeg_data = record.get("data", b"")
                        timestamp_ns = record.get("timestamp_ns", int(time.time() * 1e9))

                        if jpeg_data:
                            session.push_frame(camera_name, jpeg_data, timestamp_ns)
                except Exception as e:
                    error_counts["frame"] += 1
                    if error_counts["frame"] <= 5:
                        print(f"[recorder_node] WARNING: Failed to push frame ({camera_name}): {e}")
                    elif error_counts["frame"] == 6:
                        print("[recorder_node] WARNING: Suppressing further frame push errors")

                maybe_send_periodic_status()

            # Handle follower joint state
            elif input_id == "follower_joints" and state == RecorderState.RECORDING and session is not None:
                try:
                    record = data[0].as_py()
                    if isinstance(record, dict):
                        position = record.get("position", [])
                        velocity = record.get("velocity", [])
                        timestamp_ns = record.get("timestamp_ns", int(time.time() * 1e9))

                        # Track stale bimanual frames (set by teleop_controller)
                        if record.get("left_stale") or record.get("right_stale"):
                            error_counts["stale"] = error_counts.get("stale", 0) + 1

                        if position:
                            session.push_state(position, velocity or [0.0] * len(position), timestamp_ns)
                except Exception as e:
                    error_counts["state"] += 1
                    if error_counts["state"] <= 5:
                        print(f"[recorder_node] WARNING: Failed to push state: {e}")
                    elif error_counts["state"] == 6:
                        print("[recorder_node] WARNING: Suppressing further state push errors")

                maybe_send_periodic_status()

            # Handle command (action)
            elif input_id == "command" and state == RecorderState.RECORDING and session is not None:
                try:
                    record = data[0].as_py()
                    if isinstance(record, dict):
                        position = record.get("position", [])
                        timestamp_ns = record.get("timestamp_ns", int(time.time() * 1e9))

                        if position:
                            session.push_action(position, timestamp_ns)
                except Exception as e:
                    error_counts["action"] += 1
                    if error_counts["action"] <= 5:
                        print(f"[recorder_node] WARNING: Failed to push action: {e}")
                    elif error_counts["action"] == 6:
                        print("[recorder_node] WARNING: Suppressing further action push errors")

                maybe_send_periodic_status()

    except KeyboardInterrupt:
        print("[recorder_node] Interrupted")
    finally:
        # Clean up any active recording
        if session is not None:
            print("[recorder_node] Discarding active recording on shutdown")
            session.discard()
        # Wait for all background finalizations to complete
        for t in finalize_threads:
            if t.is_alive():
                print("[recorder_node] Waiting for background finalization to complete...")
                t.join(timeout=60)
                if t.is_alive():
                    print("[recorder_node] WARNING: Background finalization did not complete in time")
        print("[recorder_node] Stopped")


def send_status(node: Node, state: RecorderState, status,
                episode_index: int, dataset_path: str,
                error_counts: Optional[Dict[str, int]] = None,
                error: Optional[str] = None):
    """Send recording status update."""
    # Per-camera stats (pushed/written/dropped/queue_depth)
    camera_stats_list = []
    if status and hasattr(status, "camera_stats"):
        for cs in status.camera_stats:
            camera_stats_list.append({
                "name": cs.name,
                "frames_pushed": cs.frames_pushed,
                "frames_written": cs.frames_written,
                "frames_dropped": cs.frames_dropped,
                "queue_depth": cs.queue_depth,
            })

    status_data = {
        "state": state.value,
        "is_recording": state == RecorderState.RECORDING,
        "episode_index": episode_index,
        "dataset_path": dataset_path,
        "frame_count": status.frame_count if status else 0,
        "duration_secs": status.duration_secs if status else 0.0,
        "memory_mb": status.memory_mb if status else 0.0,
        "state_count": status.state_count if status else 0,
        "action_count": status.action_count if status else 0,
        "dropped_frames": getattr(status, "dropped_frames", 0) if status else 0,
        "encoding_progress": status.encoding_progress if status else None,
        "frame_errors": error_counts.get("frame", 0) if error_counts else 0,
        "state_errors": error_counts.get("state", 0) if error_counts else 0,
        "action_errors": error_counts.get("action", 0) if error_counts else 0,
        "stale_frames": error_counts.get("stale", 0) if error_counts else 0,
        "camera_stats": camera_stats_list,
        "recorder_mock": not RUST_RECORDER_AVAILABLE,
        "error": error,
    }

    node.send_output(
        "status",
        pa.array([status_data]),
        {"timestamp": int(time.time() * 1e9)}
    )


if __name__ == "__main__":
    main()
