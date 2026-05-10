"""Ego showcase Pydantic schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class ShowcaseAuthRequest(BaseModel):
    code: str


class ShowcaseAuthResponse(BaseModel):
    token: str
    customer_name: str
    expires_in: int


class ShowcaseAccessCreate(BaseModel):
    customer_name: str
    code: str | None = None  # optional custom code; auto-generated if omitted
    expires_at: datetime | None = None
    notes: str | None = None


class ShowcaseAccessResponse(BaseModel):
    id: str
    customer_name: str
    code_prefix: str
    code_plaintext: str | None = None
    is_active: bool
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    notes: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ShowcaseAccessCreated(ShowcaseAccessResponse):
    """Returned only at creation time — includes the plaintext code."""
    code: str


class ShowcaseSegmentResponse(BaseModel):
    id: str
    episode_id: str
    dataset_id: str
    dataset_name: str
    duration_s: float
    category: str | None = None
    subcategory: str | None = None
    hand_coverage: float | None = None
    mean_hand_confidence: float | None = None
    has_overlay: bool
    has_rrd: bool
    has_egodex: bool
    camera_info: dict[str, Any] | None = None
    thumbnail_url: str | None = None


class ShowcaseCatalogResponse(BaseModel):
    segments: list[ShowcaseSegmentResponse]
    total: int
    categories: list[str]


# ---------------------------------------------------------------------------
# Teleop showcase schemas
# ---------------------------------------------------------------------------


class ShowcaseTeleopDataset(BaseModel):
    id: str
    task_name: str
    task_description: str | None = None
    total_episodes: int
    total_frames: int
    total_duration_secs: float
    total_bytes: int | None = None
    created_at: datetime


class ShowcaseTeleopCatalog(BaseModel):
    datasets: list[ShowcaseTeleopDataset]
    total: int


class ShowcaseTeleopEpisode(BaseModel):
    id: str
    episode_index: int
    frame_count: int
    duration_secs: float
    video_paths: dict[str, str] | None = None
    camera_config: list | None = None
    thumbnail_url: str | None = None


class ShowcaseTeleopDatasetDetail(BaseModel):
    dataset: ShowcaseTeleopDataset
    episodes: list[ShowcaseTeleopEpisode]
    camera_names: list[str]
    robot_config: dict | None = None


# ---------------------------------------------------------------------------
# Admin showcase management schemas
# ---------------------------------------------------------------------------


class AdminTeleopDatasetItem(BaseModel):
    id: str
    task_id: str
    task_name: str
    total_episodes: int
    total_frames: int
    total_duration_secs: float
    total_bytes: int | None = None
    is_showcase: bool
    created_at: datetime
    completed_at: datetime | None = None


class AdminEgoCategoryItem(BaseModel):
    name: str
    segment_count: int
    total_duration_s: float
    has_overlay: int
    has_rrd: int


class AdminEgoCatalogSummary(BaseModel):
    total_segments: int
    categories: list[AdminEgoCategoryItem]
