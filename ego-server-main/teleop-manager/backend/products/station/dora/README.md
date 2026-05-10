# Teleop Manager Dora

Real-time robot control and recording pipeline built on the [Dora](https://dora-rs.ai/) dataflow framework. Provides Python operators for teleoperation (leader-follower control via CAN bus), camera capture, IPC bridging, and a high-performance Rust recorder that outputs LeRobot v2.1 datasets.

## Tech Stack

- **Framework**: Dora 0.4.1+ (distributed dataflow orchestration)
- **Robot SDK**: I2RT (YAM Pro 7-DOF arms, CAN bus)
- **Recording**: Rust `teleop_recorder` via PyO3 (streaming H.264 + Arrow/Parquet)
- **Cameras**: OpenCV (V4L2/MJPEG) + Intel RealSense (pyrealsense2)
- **Build**: maturin (Rust-to-Python), uv (Python deps)

## Quick Start

```bash
# Full setup (system deps, Python env, Rust recorder, hardware)
bash dora/setup.sh

# Software-only setup (no CAN/camera configuration)
bash dora/setup.sh --software

# Verify setup
bash dora/setup.sh --check
```

### Running Dataflows

```bash
# Start the Dora daemon
dora up

# Smoke test (no hardware required)
dora start dora/dataflows/test_full_stack.yaml

# Stop running dataflow
dora stop
```

Or start via the root orchestrator:
```bash
./dev.sh    # Starts all services including Dora with test_full_stack dataflow
```

## Operators

### Robot Control

| Operator | File | Purpose |
|----------|------|---------|
| **leader_node** | `operators/leader_node.py` | Reads teaching arm state via CAN (60Hz) — joint positions, gripper trigger, buttons |
| **follower_node** | `operators/follower_node.py` | Commands robot arm via CAN — position control with safe return-to-home on shutdown |
| **teleop_controller** | `operators/teleop_controller.py` | Maps leader movements to follower commands — single-arm (7-DOF) or bimanual (14-DOF) |
| **robot_interface** | `operators/robot_interface.py` | I2RT SDK wrapper — motor chain setup, health monitoring, custom gripper limits |

### Camera

| Operator | File | Purpose |
|----------|------|---------|
| **camera_node** | `operators/camera_node.py` | USB (V4L2/MJPEG) or RealSense camera capture at 30fps with JPEG encoding |
| **dummy_camera_node** | `operators/dummy_camera_node.py` | Synthetic JPEG frames with color cycling for testing |

### IPC & Recording

| Operator | File | Purpose |
|----------|------|---------|
| **control_node** | `operators/control_node.py` | Unix socket IPC server — lease management, command forwarding, status/camera broadcasts |
| **recorder_node** | `operators/recorder_node.py` | Dataset recording orchestrator — routes camera/state data to Rust recorder |

### Testing

| Operator | File | Purpose |
|----------|------|---------|
| **dummy_robot** | `operators/dummy_robot.py` | Simulates robot arm — sinusoidal motion (leader) or command tracking (follower) |

## Rust Recorder

High-performance recording library at `operators/rust/teleop_recorder/`. Built as a PyO3 cdylib consumed by `recorder_node.py`.

### Architecture

- **Streaming H.264 encoding**: ffmpeg spawned per camera at `start_episode()`, JPEG frames piped to stdin during recording
- **512-frame channel buffer** (~17s at 30fps) between recording thread and ffmpeg
- **Crash-safe MP4**: `-movflags frag_keyframe+empty_moov` for fragmented format
- **Fast finalization**: close ffmpeg stdin pipes, wait for exit — under 2 seconds
- **Arrow/Parquet**: in-memory Apache Arrow arrays, written as Parquet with Snappy compression

### Key Modules

| Module | Purpose |
|--------|---------|
| `lib.rs` | PyO3 bindings — `RecordingSession` Python class |
| `dataset.rs` | LeRobot v2.1 metadata management (info.json, episodes.jsonl, tasks.jsonl, stats) |
| `video_writer.rs` | Streaming video encoder via long-lived ffmpeg process |
| `parquet_writer.rs` | Arrow/Parquet writer for state/action data |

### Python API

```python
from teleop_recorder import RecordingSession

session = RecordingSession(
    dataset_path="/data/my_dataset",
    cameras=["wrist", "env1"],
    fps=30,
    state_dim=7,    # 14 for bimanual
    action_dim=7,
)

session.start_episode(episode_index=0)
session.push_frame("wrist", jpeg_bytes, timestamp_ns)
session.push_state(joint_positions, joint_velocities, timestamp_ns)
session.push_action(command_positions, timestamp_ns)
metadata = session.finalize(episode_index=0)  # Returns EpisodeMetadata

# Or discard
session.discard()
```

### Build

```bash
cd dora/operators/rust/teleop_recorder
maturin develop --release    # Build and install into Python env

# Run Rust tests (not `cargo test` to avoid PyO3 linking issues)
cargo test --lib
```

## Dataflow Configurations

Production dataflows are generated dynamically by the station app based on detected hardware.

| Dataflow | File | Description |
|----------|------|-------------|
| **test_full_stack.yaml** | `dataflows/test_full_stack.yaml` | Smoke test — dummy robots + dummy cameras + recording (no hardware required) |

### CAN Bus Mapping (Bimanual)

| Interface | Arm | Role |
|-----------|-----|------|
| can0 | Left | Follower |
| can1 | Left | Leader |
| can2 | Right | Follower |
| can3 | Right | Leader |

## Recording Pipeline

### Real-Time Path (During Recording)

```
Cameras (30fps JPEG)
  → camera_node publishes frames
  → recorder_node.push_frame()
  → Rust BufferedVideoWriter → crossbeam channel (512 frames)
  → background thread → ffmpeg stdin → MP4 file

Leader/Follower joints (60Hz)
  → teleop_controller publishes command + state
  → recorder_node.push_state() / push_action()
  → Rust ParquetWriter (in-memory Arrow arrays)
```

### Finalization (On Stop)

1. Close ffmpeg stdin pipes (all cameras in parallel)
2. Wait for ffmpeg exit (under 2s per camera)
3. Write Parquet file (`data/chunk-000/episode_NNNNNN.parquet`)
4. Update metadata (`meta/info.json`, `episodes.jsonl`, `tasks.jsonl`, `episodes_stats.jsonl`)
5. Return episode metadata to Python

### LeRobot v2.1 Dataset Format

```
dataset/
├── data/chunk-000/
│   └── episode_000000.parquet        # State, action, timestamps
├── videos/chunk-000/
│   ├── observation.images.wrist/
│   │   └── episode_000000.mp4        # H.264 per camera
│   └── observation.images.env1/
│       └── episode_000000.mp4
└── meta/
    ├── info.json                      # Features schema, fps, total counts
    ├── episodes.jsonl                 # Per-episode length, duration
    ├── tasks.jsonl                    # Task descriptions with indices
    └── episodes_stats.jsonl           # Per-episode mean/std/min/max/count
```

**Parquet columns**: `timestamp`, `frame_index`, `episode_index`, `index` (global), `task_index`, `next.done`, `observation.state` (list\<float32\>), `action` (list\<float32\>)

**Timestamps**: relative (`frame_index / fps`), not absolute epoch.

## Hardware Requirements

### Robot Arms
- I2RT YAM Pro 7-DOF arms
- Motor chain: DM4340 (joints 1-3), DM4310 (joints 4-7)
- Teaching handle with trigger encoder and buttons
- CAN bus at 1 Mbps

### Cameras
- USB cameras with V4L2/MJPEG support (640x480 @ 30fps default)
- Intel RealSense D435/D455 (optional, via pyrealsense2)

### System
- Linux with CAN utilities (`can-utils`, `iproute2`)
- FFmpeg with libx264 support
- For RealSense: `librealsense2` SDK

## Environment Variables

### Dataflow-Level
- `RECORDER_DATASET_ROOT` — base path for datasets (loaded from root `.env`)

### Per-Operator (set in YAML)

| Variable | Default | Description |
|----------|---------|-------------|
| `LEADER_CAN_CHANNEL` | `can1` | CAN interface for teaching arm |
| `FOLLOWER_CAN_CHANNEL` | `can0` | CAN interface for robot arm |
| `LEADER_GRIPPER_TYPE` | `yam_teaching_handle` | Gripper type on leader |
| `FOLLOWER_GRIPPER_TYPE` | `crank_4310` | Gripper type on follower |
| `CAMERA_NAME` | — | Camera identifier in dataset |
| `CAMERA_DEVICE` | `/dev/video0` | V4L2 device path |
| `CAMERA_USE_REALSENSE` | `false` | Use RealSense SDK |
| `CAMERA_FPS` | `30` | Capture frame rate |
| `CAMERA_JPEG_QUALITY` | `85` | JPEG compression quality |
| `CONTROL_SOCKET_PATH` | `/tmp/dora_teleop_control.sock` | Unix socket for IPC |
| `LEASE_TTL_SECS` | `0` | Lease timeout (0 = no timeout) |
| `RECORDER_FPS` | `30` | Recording frame rate |
| `RECORDER_BIMANUAL` | `false` | Enable 14-DOF bimanual recording |
| `TELEOP_ENABLE_ON_START` | `false` | Auto-enable teleop on dataflow start |
| `TELEOP_BIMANUAL` | `false` | Dual-arm control mode |

## Control Node IPC

The control node runs a Unix socket server that bridges the station app (Tauri) to the Dora dataflow.

### Protocol
- **Outbound** (client → server): newline-delimited JSON
- **Inbound** (server → client): length-prefixed (4-byte BE u32) JSON

### Commands
`acquire_lease`, `release_lease`, `enable_teleop`, `emergency_stop`, `start_recording`, `stop_recording`, `discard_recording`, `get_status`, `enable_robot_forwarding`

### Broadcasts
- **Status** (200ms interval): recording state, teleop state, lease info
- **Camera frames** (30fps): JPEG-encoded preview frames
- **Robot data** (60Hz, when enabled): joint positions, velocities, actions

See [`teleop_ipc/README.md`](../teleop_ipc/README.md) for the full message schema.

## File Structure

```
dora/
├── setup.sh                               # 6-step setup (deps, env, hardware)
├── dataflows/
│   └── test_full_stack.yaml               # Smoke test (dummy nodes, no hardware)
├── operators/
│   ├── leader_node.py                     # Teaching arm reader (CAN)
│   ├── follower_node.py                   # Robot arm commander (CAN)
│   ├── teleop_controller.py               # Leader-to-follower mapping
│   ├── control_node.py                    # Unix socket IPC server
│   ├── recorder_node.py                   # Dataset recording orchestrator
│   ├── camera_node.py                     # Real camera capture
│   ├── dummy_camera_node.py               # Synthetic test frames
│   ├── dummy_robot.py                     # Simulated robot arm
│   ├── robot_interface.py                 # I2RT SDK wrapper
│   └── rust/teleop_recorder/              # High-performance Rust recorder
│       ├── Cargo.toml
│       └── src/
│           ├── lib.rs                     # PyO3 bindings
│           ├── dataset.rs                 # LeRobot v2.1 metadata
│           ├── video_writer.rs            # Streaming H.264 encoder
│           └── parquet_writer.rs          # Arrow/Parquet writer
└── pyproject.toml                         # Python dependencies
```
