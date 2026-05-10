"""Pydantic schemas for ensemble_run API endpoints."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from core.ensemble.schemas import PipelineConfig


class EnsembleRunCreate(BaseModel):
    """Request body for triggering ensemble pipeline on episodes."""

    episode_ids: list[str]
    config: PipelineConfig | None = None


class EnsembleRunResponse(BaseModel):
    """Full ensemble run response with all fields."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    episode_id: str
    status: str
    adapter_results: dict | None = None
    boundaries: list | None = None
    agreement_scores: dict | None = None
    segments: list | None = None
    total_cost: float | None = None
    config: dict | None = None
    error_message: str | None = None
    retry_count: int = 0
    triggered_by: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime | None = None


class EnsembleRunListResponse(BaseModel):
    """Lightweight ensemble run for list endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    episode_id: str
    status: str
    total_cost: float | None = None
    created_at: datetime | None = None
    completed_at: datetime | None = None


class EnsembleRunBatchResponse(BaseModel):
    """Response for batch ensemble run trigger."""

    run_ids: list[str]
    episode_count: int
    message: str
