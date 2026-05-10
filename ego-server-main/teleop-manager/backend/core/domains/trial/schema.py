"""Trial schemas."""
from pydantic import BaseModel


class TrialCreate(BaseModel):
    collection_id: str | None = None
    episode_id: str | None = None
    station_id: str | None = None
    model_id: str | None = None
    trial_index: int = 0
    result: str | None = None
    duration_secs: float | None = None
    metrics: dict | None = None
    notes: str | None = None


class TrialUpdate(BaseModel):
    result: str | None = None
    duration_secs: float | None = None
    metrics: dict | None = None
    progress: float | None = None
    intervention_count: int | None = None
    intervention_events: dict | None = None
    notes: str | None = None
    episode_id: str | None = None


class TrialResponse(BaseModel):
    id: str
    collection_id: str | None = None
    episode_id: str | None = None
    station_id: str | None = None
    operator_id: str | None = None
    model_id: str | None = None
    trial_index: int
    result: str | None = None
    duration_secs: float | None = None
    metrics: dict | None = None
    progress: float | None = None
    intervention_count: int | None = None
    intervention_events: dict | None = None
    notes: str | None = None

    model_config = {"from_attributes": True}
