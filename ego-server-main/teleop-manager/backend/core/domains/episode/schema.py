"""Episode schemas."""
from datetime import datetime

from pydantic import BaseModel


class EpisodeCreate(BaseModel):
    id: str | None = None  # Client-generated UUID; when provided, used as the episode PK
    collection_id: str
    station_id: str | None = None
    session_id: str | None = None
    operator_id: str | None = None
    episode_index: int = 0
    status: str = "recording"
    frame_count: int = 0
    duration_secs: float = 0.0
    task_description: str | None = None
    dataset_path: str | None = None
    camera_config: list | None = None


class EpisodeUpdate(BaseModel):
    status: str | None = None
    frame_count: int | None = None
    duration_secs: float | None = None
    parquet_path: str | None = None
    video_paths: dict | None = None
    quality_score: float | None = None
    review_notes: str | None = None


class EpisodeReassign(BaseModel):
    target_task_id: str


class CameraRenameRequest(BaseModel):
    mappings: dict[str, str]  # { "old_camera_name": "new_camera_name" }


class EpisodeResponse(BaseModel):
    id: str
    collection_id: str
    station_id: str | None = None
    session_id: str | None = None
    operator_id: str | None = None
    episode_index: int
    status: str
    frame_count: int
    duration_secs: float
    task_description: str | None = None
    dataset_path: str | None = None
    video_paths: dict | None = None
    camera_config: list | None = None
    quality_score: float | None = None
    created_at: datetime

    model_config = {"from_attributes": True}
