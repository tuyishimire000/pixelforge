"""Task schemas."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, field_validator, model_validator

from core.schemas.eval_criteria import EvalCriteria
from core.schemas.robot_config import RobotConfig


def _validate_robot_config(v: dict | None) -> dict | None:
    """Validate robot_config against RobotConfig when schema_version == 1."""
    if v is None or not isinstance(v, dict):
        return v
    if v.get("schema_version") != 1:
        return v
    validated = RobotConfig.model_validate(v)
    return validated.model_dump(mode="json")


def _validate_eval_criteria(task_type: str | None, eval_criteria: dict | None) -> dict | None:
    """Validate eval_criteria against EvalCriteria when task_type is model_eval."""
    if eval_criteria is None:
        return eval_criteria
    if task_type == "model_eval":
        # Accept both schema v1 (legacy, pass through) and v2 (validate)
        version = eval_criteria.get("schema_version", 1) if isinstance(eval_criteria, dict) else 1
        if version == 2:
            validated = EvalCriteria.model_validate(eval_criteria)
            return validated.model_dump(mode="json")
    return eval_criteria


class QcConfig(BaseModel):
    source_task_ids: list[str] = []
    source_collection_ids: list[str] = []
    qc_filter: Literal["unreviewed", "flagged_only", "all"] = "unreviewed"


class AssignmentConfig(BaseModel):
    """Task-level configuration for work distribution.

    Covers both QC and annotation phases of a data-collection task.
    """

    strategy: Literal["round_robin"] = "round_robin"

    # QC phase
    qc_auto_distribute: bool = False
    qc_self_review_prevention: bool = True

    # Annotation phase
    auto_distribute: bool = False
    auto_pipeline: bool = False
    self_review_prevention: bool = True
    max_concurrent_per_user: int | None = None


def _validate_qc_config(task_type: str | None, qc_config: dict | None) -> dict | None:
    """Validate qc_config against QcConfig when task_type is qc_review."""
    if qc_config is None:
        return qc_config
    if task_type == "qc_review":
        validated = QcConfig.model_validate(qc_config)
        return validated.model_dump(mode="json")
    return qc_config


class TaskCreate(BaseModel):
    name: str
    description: str | None = None
    task_type: str = "data_collection"
    objects_list: list[str] | None = None
    expected_action_sequence: list[str] | None = None
    setup_notes: str | None = None
    robot_config: dict | None = None
    qc_config: dict | None = None
    eval_criteria: dict | None = None
    model_id: str | None = None

    @field_validator("robot_config", mode="before")
    @classmethod
    def validate_robot_config(cls, v: dict | None) -> dict | None:
        return _validate_robot_config(v)

    @model_validator(mode="after")
    def validate_qc_config(self) -> "TaskCreate":
        self.qc_config = _validate_qc_config(self.task_type, self.qc_config)
        return self

    @model_validator(mode="after")
    def validate_eval_criteria(self) -> "TaskCreate":
        self.eval_criteria = _validate_eval_criteria(self.task_type, self.eval_criteria)
        return self


class TaskUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    task_type: str | None = None
    objects_list: list[str] | None = None
    expected_action_sequence: list[str] | None = None
    setup_notes: str | None = None
    robot_config: dict | None = None
    qc_config: dict | None = None
    eval_criteria: dict | None = None
    model_id: str | None = None
    demo_video_url: str | None = None

    @field_validator("robot_config", mode="before")
    @classmethod
    def validate_robot_config(cls, v: dict | None) -> dict | None:
        return _validate_robot_config(v)

    @model_validator(mode="after")
    def validate_qc_config(self) -> "TaskUpdate":
        self.qc_config = _validate_qc_config(self.task_type, self.qc_config)
        return self

    @model_validator(mode="after")
    def validate_eval_criteria(self) -> "TaskUpdate":
        self.eval_criteria = _validate_eval_criteria(self.task_type, self.eval_criteria)
        return self


class TaskResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    task_type: str
    objects_list: list[str] | None = None
    expected_action_sequence: list[str] | None = None
    setup_notes: str | None = None
    robot_config: dict | None = None
    qc_config: dict | None = None
    eval_criteria: dict | None = None
    model_id: str | None = None
    demo_video_url: str | None = None
    is_archived: bool = False
    created_by: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


# ---- Task stats ----


class CollectionStats(BaseModel):
    total: int = 0
    by_status: dict[str, int] = {}


class EpisodeStats(BaseModel):
    target: int = 0
    completed: int = 0
    discarded: int = 0


class QcStats(BaseModel):
    total: int = 0
    needs_review: int = 0
    approved: int = 0
    flagged: int = 0
    rejected: int = 0
    pending: int = 0
    pass_rate: float = 0.0


class TaskStatsResponse(BaseModel):
    collections: CollectionStats = CollectionStats()
    episodes: EpisodeStats = EpisodeStats()
    qc: QcStats = QcStats()
    operators: int = 0
    stations: int = 0
    total_duration_secs: float = 0.0
