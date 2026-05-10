"""QC result schemas."""
from datetime import datetime

from pydantic import BaseModel


class QcCreate(BaseModel):
    episode_id: str
    status: str = "pending"
    manifest_verified: bool | None = None
    hz_variance: float | None = None
    dropped_frames: int | None = None
    alignment_score: float | None = None
    frozen_frame_count: int | None = None
    mean_jerk: float | None = None
    max_jerk: float | None = None
    mean_action_norm: float | None = None
    max_action_norm: float | None = None
    idle_frame_count: int | None = None
    start_state: list[float] | None = None
    end_state: list[float] | None = None
    video_frame_aligned: bool | None = None
    video_frame_count: int | None = None
    parquet_frame_count: int | None = None
    proxy_video_key: str | None = None
    notes: str | None = None


class QcUpdate(BaseModel):
    status: str | None = None
    manifest_verified: bool | None = None
    hz_variance: float | None = None
    dropped_frames: int | None = None
    alignment_score: float | None = None
    frozen_frame_count: int | None = None
    mean_jerk: float | None = None
    max_jerk: float | None = None
    mean_action_norm: float | None = None
    max_action_norm: float | None = None
    idle_frame_count: int | None = None
    start_state: list[float] | None = None
    end_state: list[float] | None = None
    video_frame_aligned: bool | None = None
    video_frame_count: int | None = None
    parquet_frame_count: int | None = None
    proxy_video_key: str | None = None
    reviewer_id: str | None = None
    notes: str | None = None
    auto_checked_at: datetime | None = None
    reviewed_at: datetime | None = None


class QcResponse(BaseModel):
    id: str
    episode_id: str
    status: str
    manifest_verified: bool | None = None
    hz_variance: float | None = None
    dropped_frames: int | None = None
    alignment_score: float | None = None
    frozen_frame_count: int | None = None
    mean_jerk: float | None = None
    max_jerk: float | None = None
    mean_action_norm: float | None = None
    max_action_norm: float | None = None
    idle_frame_count: int | None = None
    duration_zscore: float | None = None
    start_state: list[float] | None = None
    end_state: list[float] | None = None
    video_frame_aligned: bool | None = None
    video_frame_count: int | None = None
    parquet_frame_count: int | None = None
    proxy_video_key: str | None = None
    reviewer_id: str | None = None
    notes: str | None = None
    auto_checked_at: datetime | None = None
    reviewed_at: datetime | None = None
    created_at: datetime

    # Context fields (populated by enriched /queue endpoint)
    collection_id: str | None = None
    collection_name: str | None = None
    task_id: str | None = None
    task_name: str | None = None
    episode_index: int | None = None
    duration_secs: float | None = None
    camera_config: list | None = None

    model_config = {"from_attributes": True}


class QcMetricStats(BaseModel):
    """Per-metric aggregate stats for a collection."""
    mean: float | None = None
    std: float | None = None
    min: float | None = None
    max: float | None = None
    p5: float | None = None
    p95: float | None = None
    count: int = 0


class QcCollectionStatsResponse(BaseModel):
    """Aggregate QC stats across all episodes in a collection."""
    collection_id: str
    episode_count: int = 0
    hz_variance: QcMetricStats | None = None
    alignment_score: QcMetricStats | None = None
    dropped_frames: QcMetricStats | None = None
    frozen_frame_count: QcMetricStats | None = None
    mean_jerk: QcMetricStats | None = None
    max_jerk: QcMetricStats | None = None
    mean_action_norm: QcMetricStats | None = None
    max_action_norm: QcMetricStats | None = None
    idle_frame_count: QcMetricStats | None = None
    duration_secs: QcMetricStats | None = None
    mean_start_state: list[float] | None = None
    mean_end_state: list[float] | None = None
