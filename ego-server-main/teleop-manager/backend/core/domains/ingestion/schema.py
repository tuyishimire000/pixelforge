"""Ingestion job response schemas."""

from datetime import datetime

from pydantic import BaseModel


class IngestionResponse(BaseModel):
    id: str
    user_id: str
    source_filename: str
    source_size_bytes: int | None = None
    staging_key: str | None = None

    detected_format: str | None = None
    episode_count: int | None = None
    robot_type: str | None = None
    cameras: list[str] | None = None
    fps: int | None = None

    target_format: str
    conversion_requested: bool = True
    conversion_strategy: str | None = None

    source_validation_passed: bool | None = None
    source_validation_checks: list[dict] | None = None
    conversion_validation_passed: bool | None = None
    conversion_validation_checks: list[dict] | None = None

    output_bucket: str
    output_key: str | None = None
    output_size_bytes: int | None = None
    output_file_count: int | None = None

    status: str
    stage: str | None = None
    error_message: str | None = None
    completed_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class IngestionDownloadResponse(BaseModel):
    download_url: str
    filename: str
    size_bytes: int | None = None
