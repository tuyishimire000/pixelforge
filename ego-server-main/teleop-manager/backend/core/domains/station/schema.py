"""Station schemas."""
from datetime import datetime

from pydantic import BaseModel, field_validator

from core.schemas.robot_config import StationHardwareConfig


class StationRegister(BaseModel):
    name: str
    public_key_ed25519: str
    hardware_fingerprint: str
    station_type: str = "single_arm"
    minio_endpoint: str | None = None


class StationCreate(BaseModel):
    name: str
    station_type: str = "single_arm"
    description: str | None = None


class StationUpdate(BaseModel):
    name: str | None = None
    station_type: str | None = None
    status: str | None = None
    current_operator_id: str | None = None
    description: str | None = None
    hardware_config: dict | None = None
    facility_id: str | None = None

    @field_validator("hardware_config", mode="before")
    @classmethod
    def validate_hardware_config(cls, v: dict | None) -> dict | None:
        if v is None or not isinstance(v, dict):
            return v
        if v.get("schema_version") != 1:
            return v
        validated = StationHardwareConfig.model_validate(v)
        return validated.model_dump(mode="json")


class StationHardwareConfigUpdate(BaseModel):
    """Payload for station-signed hardware config sync (no Bearer token needed)."""
    hardware_config: dict

    @field_validator("hardware_config", mode="before")
    @classmethod
    def validate_hardware_config(cls, v: dict) -> dict:
        if not isinstance(v, dict):
            return v
        if v.get("schema_version") != 1:
            return v
        validated = StationHardwareConfig.model_validate(v)
        return validated.model_dump(mode="json")


class StationApprovalUpdate(BaseModel):
    approval_status: str  # "approved" or "rejected"


class StationResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    station_type: str
    hardware_config: dict | None = None
    gpu_info: dict | None = None
    status: str
    approval_status: str = "pending"
    last_heartbeat: datetime | None = None
    current_operator_id: str | None = None
    facility_id: str | None = None
    ip_address: str | None = None
    public_key_ed25519: str | None = None
    hardware_fingerprint: str | None = None
    is_archived: bool = False
    registered_at: datetime | None = None
    created_at: datetime | None = None

    # Live operational data from heartbeats
    recording_status: dict | None = None
    upload_queue_depth: int | None = None
    gpu_live_stats: dict | None = None
    connected_hardware: dict | None = None
    current_operator: dict | None = None
    current_task_context: dict | None = None
    app_version: str | None = None
    dora_session: dict | None = None

    model_config = {"from_attributes": True}


class HeartbeatPayload(BaseModel):
    status: str = "active"
    teleop_status: dict | None = None
    recording_status: dict | None = None
    disk_usage: dict | None = None
    upload_queue: dict | None = None
    gpu_status: dict | None = None
    connected_hardware: dict | None = None
    operator: dict | None = None
    current_task_context: dict | None = None
    app_version: str | None = None
    dora_session: dict | None = None


class KeyRotationRequest(BaseModel):
    new_public_key: str


class StationEventCreate(BaseModel):
    event_type: str
    payload: dict | None = None


class StationEventResponse(BaseModel):
    id: str
    station_id: str
    operator_id: str | None = None
    event_type: str
    payload: dict | None = None
    created_at: datetime

    model_config = {"from_attributes": True}
