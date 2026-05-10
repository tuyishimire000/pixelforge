"""Ego dataset Pydantic schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class EgoDatasetCreate(BaseModel):
    name: str
    description: str | None = None
    tags: list[str] | None = None
    facility_id: str | None = None
    device_id: str | None = None
    station_id: str | None = None
    target_episodes: int | None = None
    s3_bucket: str | None = None
    s3_prefix: str | None = None
    extra_metadata: dict[str, Any] | None = None


class EgoDatasetUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    status: str | None = None
    station_id: str | None = None
    target_episodes: int | None = None
    extra_metadata: dict[str, Any] | None = None


class EgoDatasetResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    tags: list[str] | None = None
    collector_id: str | None = None
    facility_id: str | None = None
    device_id: str | None = None
    station_id: str | None = None
    target_episodes: int | None = None
    s3_bucket: str | None = None
    s3_prefix: str | None = None
    episode_count: int
    total_duration_s: float
    total_size_bytes: int
    status: str
    extra_metadata: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
