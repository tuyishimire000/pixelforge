"""Collection schemas."""
from datetime import date, datetime

from pydantic import BaseModel


class CollectionCreate(BaseModel):
    task_id: str
    name: str | None = None
    target_episodes: int = 0
    target_trials: int | None = None
    assigned_operator_id: str | None = None
    assigned_station_id: str | None = None
    dataset_name: str | None = None
    priority: int = 0
    due_date: date | None = None


class CollectionUpdate(BaseModel):
    name: str | None = None
    status: str | None = None
    target_episodes: int | None = None
    target_trials: int | None = None
    assigned_operator_id: str | None = None
    assigned_station_id: str | None = None
    dataset_name: str | None = None
    priority: int | None = None
    due_date: date | None = None


class CollectionResponse(BaseModel):
    id: str
    task_id: str
    name: str | None = None
    status: str
    target_episodes: int
    completed_episodes: int
    target_trials: int | None = None
    completed_trials: int | None = None
    assigned_operator_id: str | None = None
    assigned_operator_ids: list[str] = []
    assigned_station_id: str | None = None
    dataset_name: str | None = None
    priority: int
    is_archived: bool = False
    due_date: date | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class BatchCollectionCreate(BaseModel):
    task_id: str
    target_episodes: int = 0
    target_trials: int | None = None
    operator_ids: list[str]
    priority: int = 0
    due_date: date | None = None


class AssignOperatorsRequest(BaseModel):
    operator_ids: list[str]
