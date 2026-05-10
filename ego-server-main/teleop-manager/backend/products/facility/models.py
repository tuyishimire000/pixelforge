"""Pydantic request/response models for the Facility API."""

from datetime import datetime

from pydantic import BaseModel, Field


# ── Discovery ──


class FacilityInfo(BaseModel):
    facility_id: str
    facility_name: str
    version: str = "1.0.0"
    minio_endpoint: str
    bucket: str
    region: str


# ── Enrollment ──


class EnrollRequest(BaseModel):
    enrollment_token: str
    station_name: str
    public_key_ed25519: str = Field(description="Base64-encoded Ed25519 public key")
    hardware_fingerprint: str = Field(description="64-char hex SHA-256 fingerprint")
    station_type: str = Field(default="single_arm", description="single_arm | bimanual | teleop")


class EnrollResponse(BaseModel):
    station_id: str
    minio_endpoint: str
    access_key: str
    secret_key: str
    bucket: str
    region: str
    credential_expires_at: datetime
    facility_id: str
    facility_name: str


# ── Credentials ──


class CredentialRefreshRequest(BaseModel):
    station_id: str


class CredentialRefreshResponse(BaseModel):
    access_key: str
    secret_key: str
    credential_expires_at: datetime


class CredentialStatus(BaseModel):
    station_id: str
    access_key: str
    credential_expires_at: datetime
    days_until_expiry: int
    needs_refresh: bool
    facility_healthy: bool


# ── Heartbeat ──


class HeartbeatRequest(BaseModel):
    station_id: str
    status: str = "idle"
    operator_id: str | None = None
    ip_address: str | None = None


class HeartbeatResponse(BaseModel):
    acknowledged: bool = True
    cloud_synced: bool = False


# ── Sync ──


class SyncPushRequest(BaseModel):
    station_id: str
    op: str = Field(description="Operation type: episode_complete | episode_metadata")
    payload: dict
    idempotency_key: str


class SyncPushResponse(BaseModel):
    queued: bool = True
    cloud_synced: bool = False


# ── Tasks ──


class CachedTask(BaseModel):
    id: str
    data: dict
    cached_at: datetime


# ── Admin ──


class CreateEnrollmentTokenRequest(BaseModel):
    max_uses: int = 10
    expires_in_hours: int = 168  # 7 days


class EnrollmentTokenResponse(BaseModel):
    token: str
    expires_at: datetime
    max_uses: int
    use_count: int
    revoked: bool = False


class EnrolledStationSummary(BaseModel):
    station_id: str
    station_name: str
    station_type: str
    minio_access_key: str
    credential_expires_at: datetime
    cloud_registered: bool
    enrolled_at: datetime
    last_heartbeat_at: datetime | None = None


# ── Health ──


class HealthResponse(BaseModel):
    status: str  # "healthy" | "degraded" | "unhealthy"
    minio: str  # "ok" | "error"
    sqlite: str  # "ok" | "error"
    cloud: str  # "ok" | "unreachable"
    enrolled_stations: int
    facility_id: str
    disk_usage_percent: float = 0.0
    disk_warning: bool = False


# ── Auth dependency models ──


class StationAuth(BaseModel):
    """Resolved after verifying X-Station-Signature."""

    station_id: str
    station_name: str
    public_key: str


# ── Ego ──


class EgoDatasetRegister(BaseModel):
    name: str
    description: str | None = None
    tags: list[str] | None = None
    device_id: str | None = None
    extra_metadata: dict | None = None


class EgoDatasetRegisterResponse(BaseModel):
    dataset_id: str
    s3_prefix: str
    created: bool = True


class EgoEpisodeRegister(BaseModel):
    filename: str
    session_name: str | None = None
    frame_count: int = 0
    duration_s: float = 0.0
    resolution_w: int | None = None
    resolution_h: int | None = None
    fps: float | None = None
    file_size_bytes: int | None = None
    recorded_at: str | None = None
    camera_serial: str | None = None
    has_depth: bool = True
    has_imu: bool = False
    intrinsics: dict | None = None
    rgb_codec: int | None = None
    depth_codec: int | None = None
    video_streamable: bool | None = None
    video_stream_error: str | None = None


class EgoEpisodeRegisterResponse(BaseModel):
    episode_id: str
    s3_key: str


class EgoEpisodeComplete(BaseModel):
    status: str = "uploaded"
    sha256: str | None = None
    file_size_bytes: int | None = None
