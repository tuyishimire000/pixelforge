"""Dataset upload schemas."""
from datetime import datetime

from pydantic import BaseModel


class UploadCreate(BaseModel):
    episode_id: str
    station_id: str | None = None
    local_directory: str | None = None
    s3_bucket: str | None = None
    s3_prefix: str | None = None
    total_bytes: int | None = None
    manifest: dict | None = None
    idempotency_key: str | None = None
    cloud_sync_status: str = "direct"


class UploadUpdate(BaseModel):
    status: str | None = None
    transferred_bytes: int | None = None
    transfer_speed_bps: int | None = None
    total_bytes: int | None = None
    manifest: dict | None = None
    attempt_count: int | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    last_progress_at: datetime | None = None


class UploadResponse(BaseModel):
    id: str
    episode_id: str
    station_id: str | None = None
    local_directory: str | None = None
    s3_bucket: str | None = None
    s3_prefix: str | None = None
    status: str
    total_bytes: int | None = None
    transferred_bytes: int | None = None
    transfer_speed_bps: int | None = None
    manifest: dict | None = None
    attempt_count: int
    last_attempt_at: datetime | None = None
    last_progress_at: datetime | None = None
    idempotency_key: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class UploadSummary(BaseModel):
    counts: dict[str, int]
