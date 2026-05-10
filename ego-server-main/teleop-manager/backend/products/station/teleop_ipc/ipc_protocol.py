"""
Pydantic v2 IPC protocol schema — single source of truth for all
message types exchanged over the Unix-socket control channel.

Usage:
    from teleop_ipc.ipc_protocol import parse_ipc_message, IpcMessage

CLI:
    python -m teleop_ipc.ipc_protocol --update   # regenerate golden schema
    python -m teleop_ipc.ipc_protocol --check    # verify schema matches golden
"""
from __future__ import annotations

import enum
import json
import sys
from pathlib import Path
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, Field, TypeAdapter


# ---------------------------------------------------------------------------
# Error codes
# ---------------------------------------------------------------------------

class ErrorCode(str, enum.Enum):
    INVALID_STATE = "INVALID_STATE"
    NOT_CONNECTED = "NOT_CONNECTED"
    INVALID_PARAMS = "INVALID_PARAMS"
    UNKNOWN_TYPE = "UNKNOWN_TYPE"
    LEASE_NOT_HELD = "LEASE_NOT_HELD"
    LEASE_HELD = "LEASE_HELD"
    INTERNAL_ERROR = "INTERNAL_ERROR"


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------

class MessageBase(BaseModel):
    v: int = 1
    id: Optional[str] = None
    ts: int  # milliseconds since epoch


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------

class AcquireLeaseRequest(MessageBase):
    type: Literal["acquire_lease"] = "acquire_lease"
    client_name: Optional[str] = None


class ReleaseLeaseRequest(MessageBase):
    type: Literal["release_lease"] = "release_lease"


class EnableTeleopRequest(MessageBase):
    type: Literal["enable_teleop"] = "enable_teleop"
    enable: bool = True


class EmergencyStopRequest(MessageBase):
    type: Literal["emergency_stop"] = "emergency_stop"


class StartRecordingRequest(MessageBase):
    type: Literal["start_recording"] = "start_recording"
    dataset_path: str = ""
    task: str = ""
    cameras: list[str] = Field(default_factory=list)
    episode_index: int = 0


class StopRecordingRequest(MessageBase):
    type: Literal["stop_recording"] = "stop_recording"


class DiscardRecordingRequest(MessageBase):
    type: Literal["discard_recording"] = "discard_recording"


class GetStatusRequest(MessageBase):
    type: Literal["get_status"] = "get_status"


class EnableRobotForwardingRequest(MessageBase):
    type: Literal["enable_robot_forwarding"] = "enable_robot_forwarding"
    enable: bool = True


class SetControlModeRequest(MessageBase):
    type: Literal["set_control_mode"] = "set_control_mode"
    mode: str  # "teleop" or "policy"


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------

class LeaseGrantedResponse(MessageBase):
    type: Literal["lease_granted"] = "lease_granted"
    lease_id: str
    ttl_secs: int = 60


class LeaseDeniedResponse(MessageBase):
    type: Literal["lease_denied"] = "lease_denied"
    current_holder: Optional[str] = None
    reason: str = ""


class AckResponse(MessageBase):
    type: Literal["ack"] = "ack"
    command: str
    success: bool = True
    error: Optional[str] = None


class ErrorResponse(MessageBase):
    type: Literal["error"] = "error"
    code: ErrorCode
    message: str = ""


# ---------------------------------------------------------------------------
# Broadcasts
# ---------------------------------------------------------------------------

class RecordingInfo(BaseModel):
    state: str = "idle"
    is_recording: bool = False
    episode_index: int = 0
    dataset_path: str = ""
    frame_count: int = 0
    duration_secs: float = 0.0
    memory_mb: float = 0.0
    state_count: int = 0
    action_count: int = 0
    encoding_progress: Optional[float] = None


class TeleopInfo(BaseModel):
    enabled: bool = False
    leader_connected: bool = False
    follower_connected: bool = False
    tracking_error: float = 0.0


class LeaseChangedBroadcast(MessageBase):
    type: Literal["lease_changed"] = "lease_changed"
    lease_id: str
    holder: Optional[str] = None


class LeaseReleasedBroadcast(MessageBase):
    type: Literal["lease_released"] = "lease_released"
    reason: str = ""


class ControlModeChangedBroadcast(MessageBase):
    type: Literal["control_mode_changed"] = "control_mode_changed"
    mode: str  # "teleop" or "policy"
    reason: str = ""  # "user", "trial_start", "trial_end", "estop"


class StatusBroadcast(MessageBase):
    type: Literal["status"] = "status"
    recording: RecordingInfo = Field(default_factory=RecordingInfo)
    teleop: TeleopInfo = Field(default_factory=TeleopInfo)
    timestamp_ns: int = 0
    control_mode: str = "teleop"
    model_loaded: bool = False


class CameraFrameItem(BaseModel):
    camera: str
    image: str  # "data:image/jpeg;base64,..."
    width: int
    height: int
    fps: int = 30


class CameraFramesBroadcast(MessageBase):
    type: Literal["camera_frames"] = "camera_frames"
    frames: list[CameraFrameItem] = Field(default_factory=list)


class RobotStateInfo(BaseModel):
    timestamp_ns: int = 0
    position: list[float] = Field(default_factory=list)
    velocity: list[float] = Field(default_factory=list)
    effort: list[float] = Field(default_factory=list)


class RobotActionInfo(BaseModel):
    timestamp_ns: int = 0
    position: list[float] = Field(default_factory=list)


class RobotFrameBroadcast(MessageBase):
    type: Literal["robot_frame"] = "robot_frame"
    state: Optional[RobotStateInfo] = None
    action: Optional[RobotActionInfo] = None


# ---------------------------------------------------------------------------
# Discriminated union
# ---------------------------------------------------------------------------

IpcMessage = Annotated[
    Union[
        # Requests
        AcquireLeaseRequest,
        ReleaseLeaseRequest,
        EnableTeleopRequest,
        EmergencyStopRequest,
        StartRecordingRequest,
        StopRecordingRequest,
        DiscardRecordingRequest,
        GetStatusRequest,
        EnableRobotForwardingRequest,
        SetControlModeRequest,
        # Responses
        LeaseGrantedResponse,
        LeaseDeniedResponse,
        AckResponse,
        ErrorResponse,
        # Broadcasts
        LeaseChangedBroadcast,
        LeaseReleasedBroadcast,
        ControlModeChangedBroadcast,
        StatusBroadcast,
        CameraFramesBroadcast,
        RobotFrameBroadcast,
    ],
    Field(discriminator="type"),
]

_ipc_adapter: TypeAdapter[IpcMessage] = TypeAdapter(IpcMessage)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ALL_MESSAGE_TYPES: set[str] = {
    "acquire_lease",
    "release_lease",
    "enable_teleop",
    "emergency_stop",
    "start_recording",
    "stop_recording",
    "discard_recording",
    "get_status",
    "enable_robot_forwarding",
    "set_control_mode",
    "lease_granted",
    "lease_denied",
    "ack",
    "error",
    "lease_changed",
    "lease_released",
    "control_mode_changed",
    "status",
    "camera_frames",
    "robot_frame",
}

LEASE_REQUIRED_TYPES: set[str] = {
    "enable_teleop",
    "emergency_stop",
    "start_recording",
    "stop_recording",
    "discard_recording",
    "set_control_mode",
}

# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------


def parse_ipc_message(data: dict) -> MessageBase:
    """Parse a raw dict into a typed IPC message model."""
    return _ipc_adapter.validate_python(data)


def generate_json_schema() -> dict:
    """Return the JSON Schema for the IpcMessage union as a Python dict."""
    return _ipc_adapter.json_schema()


def get_all_message_types() -> set[str]:
    """Return all known message type strings."""
    return ALL_MESSAGE_TYPES.copy()


# ---------------------------------------------------------------------------
# CLI: --update / --check
# ---------------------------------------------------------------------------

_SCHEMA_PATH = Path(__file__).parent / "ipc_protocol.schema.json"


def _main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in ("--update", "--check"):
        print("Usage: python -m teleop_ipc.ipc_protocol [--update|--check]")
        sys.exit(1)

    current = generate_json_schema()

    if sys.argv[1] == "--update":
        _SCHEMA_PATH.write_text(
            json.dumps(current, indent=2, sort_keys=True) + "\n"
        )
        print(f"Schema written to {_SCHEMA_PATH}")
        return

    # --check
    if not _SCHEMA_PATH.exists():
        print(f"ERROR: Golden schema not found at {_SCHEMA_PATH}")
        print("Run: python -m teleop_ipc.ipc_protocol --update")
        sys.exit(1)

    golden = json.loads(_SCHEMA_PATH.read_text())
    if current == golden:
        print("Schema is up to date.")
    else:
        print("ERROR: Schema drift detected!")
        print("Run: python -m teleop_ipc.ipc_protocol --update")
        sys.exit(1)


if __name__ == "__main__":
    _main()
