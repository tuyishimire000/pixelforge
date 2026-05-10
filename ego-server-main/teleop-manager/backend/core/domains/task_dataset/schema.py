"""Task dataset schemas."""
from datetime import datetime

from pydantic import BaseModel

from core.domains.qc.schema import QcMetricStats


class AggregateRequest(BaseModel):
    collection_ids: list[str] | None = None
    qc_filter: str = "approved_only"


class TaskDatasetResponse(BaseModel):
    id: str
    task_id: str
    s3_bucket: str | None = None
    s3_prefix: str | None = None
    status: str
    total_episodes: int
    total_frames: int
    total_duration_secs: float
    total_bytes: int | None = None
    source_collection_ids: list[str]
    qc_filter_used: str | None = None
    skipped_episodes: int
    progress: float = 0.0
    error_message: str | None = None
    is_showcase: bool = False
    created_at: datetime
    completed_at: datetime | None = None
    version: int = 1
    last_synced_at: datetime | None = None

    model_config = {"from_attributes": True}


class TaskDatasetListItem(BaseModel):
    """Task with optional dataset for the management listing."""
    task_id: str
    task_name: str
    # Dataset fields — None when no dataset exists for this task
    id: str | None = None
    s3_prefix: str | None = None
    status: str | None = None
    total_episodes: int = 0
    total_frames: int = 0
    total_duration_secs: float = 0.0
    total_bytes: int | None = None
    qc_filter_used: str | None = None
    skipped_episodes: int = 0
    error_message: str | None = None
    is_showcase: bool = False
    version: int = 0
    created_at: datetime | None = None
    last_synced_at: datetime | None = None


# ── Dataset Analytics Schemas ─────────────────────────────────────────────────


class HistogramBin(BaseModel):
    bin_start: float
    bin_end: float
    count: int


class MetricDistribution(BaseModel):
    stats: QcMetricStats
    histogram: list[HistogramBin]


class DatasetOverviewResponse(BaseModel):
    dataset_id: str
    dataset_status: str
    episode_count: int
    episodes_with_qc: int
    qc_status_counts: dict[str, int]
    duration: MetricDistribution | None = None
    hz_variance: MetricDistribution | None = None
    alignment_score: MetricDistribution | None = None
    mean_jerk: MetricDistribution | None = None
    mean_action_norm: MetricDistribution | None = None
    dropped_frames: MetricDistribution | None = None
    frozen_frame_count: MetricDistribution | None = None
    idle_frame_count: MetricDistribution | None = None
    start_states: list[list[float]] | None = None
    end_states: list[list[float]] | None = None


class EpisodeMetricsRow(BaseModel):
    episode_id: str
    episode_index: int
    dataset_index: int
    collection_name: str | None = None
    operator_name: str | None = None
    duration_secs: float
    qc_status: str | None = None
    hz_variance: float | None = None
    alignment_score: float | None = None
    mean_jerk: float | None = None
    mean_action_norm: float | None = None
    frozen_frame_count: int | None = None
    idle_frame_count: int | None = None
    recorded_at: str | None = None


class OperatorAggregate(BaseModel):
    operator_name: str
    episode_count: int
    mean_duration: float
    mean_jerk: float | None = None
    mean_alignment: float | None = None
    approved_count: int = 0
    rejected_count: int = 0


class DatasetEpisodesResponse(BaseModel):
    dataset_id: str
    total_count: int
    episodes: list[EpisodeMetricsRow]
    operators: list[OperatorAggregate]


class AutocorrelationResult(BaseModel):
    dimension_index: int
    lags: list[int]
    values: list[float]


class DimensionVariance(BaseModel):
    dimension_index: int
    mean_variance: float


class PCAPoint(BaseModel):
    episode_index: int
    x: float
    y: float


class DatasetInsightsResponse(BaseModel):
    dataset_id: str
    status: str  # "ready" | "computing" | "not_computed" | "failed"
    computed_at: str | None = None
    action_autocorrelation: list[AutocorrelationResult] | None = None
    state_autocorrelation: list[AutocorrelationResult] | None = None
    state_dimension_variance: list[DimensionVariance] | None = None
    action_dimension_variance: list[DimensionVariance] | None = None
    state_pca: list[PCAPoint] | None = None
    explained_variance: list[float] | None = None
    error_message: str | None = None
