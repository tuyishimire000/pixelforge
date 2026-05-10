"""Pydantic schemas for vocabulary CRUD."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


# Tableau 10 extended to 16 colors for auto-assigning label colors
LABEL_COLOR_PALETTE: list[str] = [
    "#4e79a7",  # steel blue
    "#f28e2b",  # orange
    "#e15759",  # red
    "#76b7b2",  # teal
    "#59a14f",  # green
    "#edc948",  # yellow
    "#b07aa1",  # purple
    "#ff9da7",  # pink
    "#9c755f",  # brown
    "#bab0ac",  # grey
    "#6b6ecf",  # indigo
    "#b5cf6b",  # lime
    "#d6616b",  # rose
    "#ce6dbd",  # magenta
    "#de9ed6",  # lavender
    "#7f7f7f",  # dark grey
]


def assign_label_color(label_index: int) -> str:
    """Auto-assign a color to a label by index, cycling through the palette."""
    return LABEL_COLOR_PALETTE[label_index % len(LABEL_COLOR_PALETTE)]


class VocabularyLabelSchema(BaseModel):
    id: str
    name: str
    group: str | None = None
    color: str | None = None
    description: str | None = None
    order: int = 0


class VocabularyGroupSchema(BaseModel):
    id: str
    name: str
    order: int = 0


class VocabularyCreate(BaseModel):
    name: str
    description: str | None = None
    labels: list[VocabularyLabelSchema] | None = None
    groups: list[VocabularyGroupSchema] | None = None


class VocabularyUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    labels: list[VocabularyLabelSchema] | None = None
    groups: list[VocabularyGroupSchema] | None = None


class VocabularyResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    version: int
    labels: list[VocabularyLabelSchema] | None = None
    groups: list[VocabularyGroupSchema] | None = None
    created_by: str | None = None
    is_archived: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class VocabularyGenerateRequest(BaseModel):
    max_extra_primitives: int | None = Field(default=3, ge=0, le=10)
    max_labels: int | None = Field(default=16, ge=1, le=50)


class TaskVocabularyCreate(BaseModel):
    task_id: str
    vocabulary_id: str
    extra_labels: list[VocabularyLabelSchema] | None = None


class TaskVocabularyResponse(BaseModel):
    id: str
    task_id: str
    vocabulary_id: str
    extra_labels: list[VocabularyLabelSchema] | None = None
    created_at: datetime
    vocabulary: VocabularyResponse | None = None

    model_config = ConfigDict(from_attributes=True)
