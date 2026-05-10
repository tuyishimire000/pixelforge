"""Pydantic schemas for annotation and annotation assignment CRUD."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AnnotationSegment(BaseModel):
    id: str
    start_frame: int
    end_frame: int
    label: str
    label_text: str
    narration: str | None = None
    confidence: float | None = None
    source: str = "manual"
    group: str | None = None
    boundary_tier_start: str | None = None
    boundary_tier_end: str | None = None
    needs_review: bool = False


class AnnotationCreate(BaseModel):
    episode_id: str
    vocabulary_id: str | None = None
    segments: list[AnnotationSegment] | None = None
    source: str = "manual"
    metadata_: dict | None = Field(default=None, alias="metadata")


class AnnotationUpdate(BaseModel):
    segments: list[AnnotationSegment] | None = None
    status: str | None = None
    metadata_: dict | None = Field(default=None, alias="metadata")
    expected_version: int


class AnnotationResponse(BaseModel):
    id: str
    episode_id: str
    vocabulary_id: str | None = None
    version: int
    status: str
    segments: list[AnnotationSegment] | None = None
    metadata_: dict | None = Field(
        default=None,
        validation_alias="metadata_",
        serialization_alias="metadata",
    )
    source: str
    created_by: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class AnnotationAssignmentCreate(BaseModel):
    episode_id: str
    task_id: str
    annotator_id: str


class AnnotationAssignmentUpdate(BaseModel):
    status: str | None = None
    rejection_notes: str | None = None


class AnnotationAssignmentResponse(BaseModel):
    id: str
    episode_id: str
    task_id: str
    annotator_id: str
    status: str
    rejection_notes: str | None = None
    assigned_at: datetime
    assigned_by: str | None = None
    started_at: datetime | None = None
    submitted_at: datetime | None = None
    verified_at: datetime | None = None
    # Enriched fields from joins (populated by list endpoint)
    episode_index: int | None = None
    task_name: str | None = None
    annotator_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


class DistributeRequest(BaseModel):
    episode_ids: list[str]
    annotator_ids: list[str]


class DistributeAssignment(BaseModel):
    annotator_id: str
    annotator_name: str
    assigned_count: int


class DistributeResponse(BaseModel):
    total_distributed: int
    assignments: list[DistributeAssignment]


class AnnotatorQueueItem(BaseModel):
    id: str
    episode_id: str
    task_id: str
    annotator_id: str
    status: str
    assigned_at: datetime
    started_at: datetime | None = None
    submitted_at: datetime | None = None
    episode_index: int
    task_name: str
    collection_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


class AnnotatorQueueGroup(BaseModel):
    task_id: str
    task_name: str
    total: int
    done: int
    items: list[AnnotatorQueueItem]
