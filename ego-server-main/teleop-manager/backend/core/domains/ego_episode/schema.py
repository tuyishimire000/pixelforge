"""Ego episode Pydantic schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class EgoEpisodeCreate(BaseModel):
    dataset_id: str
    filename: str
    session_name: str | None = None
    frame_count: int = 0
    duration_s: float = 0.0
    resolution_w: int | None = None
    resolution_h: int | None = None
    fps: float | None = None
    file_size_bytes: int | None = None
    sha256: str | None = None
    s3_key: str | None = None
    recorded_at: datetime | None = None
    camera_serial: str | None = None
    has_depth: bool = True
    has_imu: bool = False
    intrinsics: dict[str, Any] | None = None


class EgoEpisodeUpdate(BaseModel):
    status: str | None = None
    file_size_bytes: int | None = None
    sha256: str | None = None
    s3_key: str | None = None
    frame_count: int | None = None
    duration_s: float | None = None


class EgoEpisodeResponse(BaseModel):
    id: str
    dataset_id: str
    filename: str
    session_name: str | None = None
    status: str
    frame_count: int
    duration_s: float
    resolution_w: int | None = None
    resolution_h: int | None = None
    fps: float | None = None
    file_size_bytes: int | None = None
    sha256: str | None = None
    s3_key: str | None = None
    recorded_at: datetime | None = None
    camera_serial: str | None = None
    has_depth: bool
    has_imu: bool
    intrinsics: dict[str, Any] | None = None
    qc_status: str
    qc_metrics: dict[str, Any] | None = None
    qc_reviewer_id: str | None = None
    qc_notes: str | None = None
    qc_reviewed_at: datetime | None = None
    qc_claimed_at: datetime | None = None
    proxy_status: str = "pending"
    proxy_video_key: str | None = None
    browse_proxy_status: str = "pending"
    browse_proxy_key: str | None = None
    failure_reason: str | None = None
    category: str | None = None
    subcategory: str | None = None
    suggested_intervals: dict[str, Any] | None = None
    camera_info: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class EgoEpisodeListItem(EgoEpisodeResponse):
    dataset_name: str | None = None
    segment_count: int = 0


class PaginatedEgoEpisodes(BaseModel):
    items: list[EgoEpisodeListItem]
    total: int
    page: int
    page_size: int
