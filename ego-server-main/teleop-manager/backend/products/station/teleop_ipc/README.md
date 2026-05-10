# Teleop IPC Protocol

Single source of truth for all message types exchanged over the Unix socket control channel between the station app (Tauri) and Dora dataflow operators. Built on Pydantic v2 with discriminated unions for strict type safety and automatic JSON Schema generation.

## Tech Stack

- **Schema**: Pydantic v2 (BaseModel, TypeAdapter, discriminated unions)
- **Wire Format**: JSON over Unix socket
- **Schema Output**: JSON Schema (auto-generated, CI-checked for drift)

## Usage

### Python

```python
from teleop_ipc.ipc_protocol import parse_ipc_message, IpcMessage

# Parse incoming message
raw = {"type": "get_status", "ts": 1234567890123, "v": 1}
msg = parse_ipc_message(raw)
# msg is GetStatusRequest instance

# Create outgoing message
from teleop_ipc.ipc_protocol import StartRecordingRequest
req = StartRecordingRequest(
    ts=int(time.time() * 1000),
    id="req-001",
    dataset_path="/data/my_dataset",
    cameras=["wrist", "env1"],
    episode_index=0,
)
payload = req.model_dump_json()
```

### Schema Management

```bash
# Regenerate golden schema file
python -m teleop_ipc.ipc_protocol --update

# Check for schema drift (CI)
python -m teleop_ipc.ipc_protocol --check
```

## Wire Format

- **Client → Server** (outbound): newline-delimited JSON
- **Server → Client** (inbound): length-prefixed (4-byte big-endian u32) + JSON

All messages share a base structure:

```json
{
  "type": "message_type",
  "v": 1,
  "id": "optional-correlation-id",
  "ts": 1707500000000
}
```

| Field | Type | Description |
|-------|------|-------------|
| `type` | string | Discriminator — routes to correct message class |
| `v` | int | Protocol version (currently 1) |
| `id` | string? | Optional request correlation ID |
| `ts` | int | Milliseconds since epoch |

## Message Types

### Requests (Client → Operator)

| Type | Class | Description |
|------|-------|-------------|
| `acquire_lease` | `AcquireLeaseRequest` | Request exclusive hardware control (optional `client_name`) |
| `release_lease` | `ReleaseLeaseRequest` | Release hardware lease |
| `enable_teleop` | `EnableTeleopRequest` | Enable or disable teleoperation (`enable: bool`) |
| `emergency_stop` | `EmergencyStopRequest` | Immediate halt of all robot motion |
| `start_recording` | `StartRecordingRequest` | Begin episode recording (dataset path, cameras, episode index, task) |
| `stop_recording` | `StopRecordingRequest` | Finalize current episode |
| `discard_recording` | `DiscardRecordingRequest` | Abort and discard current episode |
| `get_status` | `GetStatusRequest` | Poll current state |
| `enable_robot_forwarding` | `EnableRobotForwardingRequest` | Enable/disable robot state forwarding |

### Responses (Operator → Client)

| Type | Class | Description |
|------|-------|-------------|
| `lease_granted` | `LeaseGrantedResponse` | Lease acquired (`lease_id`, `ttl_secs`) |
| `lease_denied` | `LeaseDeniedResponse` | Lease denied (`current_holder`, `reason`) |
| `ack` | `AckResponse` | Command acknowledgment (`command`, `success`, `error?`) |
| `error` | `ErrorResponse` | Error with typed code and message |

### Broadcasts (Operator → All Listeners)

| Type | Class | Description |
|------|-------|-------------|
| `status` | `StatusBroadcast` | Periodic state snapshot (recording + teleop info) |
| `lease_changed` | `LeaseChangedBroadcast` | Lease ownership changed |
| `lease_released` | `LeaseReleasedBroadcast` | Lease released (with reason) |
| `camera_frames` | `CameraFramesBroadcast` | Camera preview frames (base64 JPEG) |
| `robot_frame` | `RobotFrameBroadcast` | Robot state/action data |

## Data Structures

### RecordingInfo

```python
state: str = "idle"               # FSM state (idle/recording/finalizing)
is_recording: bool = False
episode_index: int = 0
dataset_path: str = ""
frame_count: int = 0
duration_secs: float = 0.0
memory_mb: float = 0.0            # Buffer usage
encoding_progress: float | None   # 0.0-1.0 during finalization
```

### TeleopInfo

```python
enabled: bool = False
leader_connected: bool = False
follower_connected: bool = False
tracking_error: float = 0.0       # RMS position error
```

### CameraFrameItem

```python
camera: str                       # Camera identifier
image: str                        # "data:image/jpeg;base64,..."
width: int
height: int
fps: int = 30
```

## Error Codes

| Code | Description |
|------|-------------|
| `INVALID_STATE` | FSM violation (e.g., stop recording when not recording) |
| `NOT_CONNECTED` | Robot or leader arm not ready |
| `INVALID_PARAMS` | Missing or malformed parameters |
| `UNKNOWN_TYPE` | Unrecognized message type |
| `LEASE_NOT_HELD` | Command requires lease but caller doesn't hold one |
| `LEASE_HELD` | Cannot acquire lease (already held by another client) |
| `INTERNAL_ERROR` | Unexpected failure |

## Lease System

Commands that control hardware require an active lease. The lease ensures only one client can operate the robot at a time.

**Lease-required commands**: `enable_teleop`, `emergency_stop`, `start_recording`, `stop_recording`, `discard_recording`

**Lease-free commands**: `acquire_lease`, `release_lease`, `get_status`, `enable_robot_forwarding`

## Broadcast Intervals

| Broadcast | Interval | Description |
|-----------|----------|-------------|
| `status` | 200ms | Recording state, teleop state, lease info |
| `camera_frames` | 33ms (30fps) | JPEG-encoded preview frames |
| `robot_frame` | 16ms (60Hz) | Joint positions, velocities, actions (when enabled) |

## File Structure

```
teleop_ipc/
├── __init__.py                    # Package marker
├── ipc_protocol.py                # All 18 message types + CLI tooling
├── ipc_protocol.schema.json       # Golden JSON Schema (auto-generated)
└── pyproject.toml                 # Pydantic v2 dependency
```
