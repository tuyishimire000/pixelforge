"""Pydantic schemas for shift scheduling."""
from datetime import date, datetime

from pydantic import BaseModel


class ShiftTemplateEntrySchema(BaseModel):
    day_of_week: int  # 0=Mon, 6=Sun
    shift_type: str  # morning, afternoon, night
    operator_id: str


class ShiftTemplateCreate(BaseModel):
    name: str
    category: str = "teleop"
    is_active: bool = True
    entries: list[ShiftTemplateEntrySchema] = []


class ShiftTemplateUpdate(BaseModel):
    name: str | None = None
    is_active: bool | None = None
    entries: list[ShiftTemplateEntrySchema] | None = None


class ShiftTemplateEntryResponse(BaseModel):
    id: str
    template_id: str
    day_of_week: int
    shift_type: str
    operator_id: str

    model_config = {"from_attributes": True}


class ShiftTemplateResponse(BaseModel):
    id: str
    name: str
    category: str
    is_active: bool
    created_by: str
    created_at: datetime
    updated_at: datetime
    entries: list[ShiftTemplateEntryResponse] = []

    model_config = {"from_attributes": True}


class ShiftAssignmentCreate(BaseModel):
    date: date
    shift_type: str
    operator_id: str
    category: str = "teleop"
    notes: str | None = None


class ShiftCollectionLinkResponse(BaseModel):
    id: str
    shift_assignment_id: str
    collection_id: str
    assigned_by: str
    assigned_at: datetime

    model_config = {"from_attributes": True}


class ShiftAssignmentResponse(BaseModel):
    id: str
    date: date
    shift_type: str
    category: str
    operator_id: str
    operator_name: str | None = None
    operator_role: str | None = None
    source: str
    template_id: str | None = None
    notes: str | None = None
    created_by: str
    created_at: datetime
    collections: list[ShiftCollectionLinkResponse] = []

    model_config = {"from_attributes": True}


class BulkAssignmentCreate(BaseModel):
    assignments: list[ShiftAssignmentCreate]


class ConflictDetail(BaseModel):
    operator_id: str
    operator_name: str | None = None
    date: date
    shift_type: str
    conflicting_category: str


class BulkAssignmentResponse(BaseModel):
    created: list[ShiftAssignmentResponse]
    skipped: int
    conflicts: list[ConflictDetail] = []


class SetShiftOperatorsRequest(BaseModel):
    operator_ids: list[str]


class ApplyTemplateResponse(BaseModel):
    created: list[ShiftAssignmentResponse]
    conflicts: list[ConflictDetail] = []


class ApplyTemplateRequest(BaseModel):
    template_id: str
    week_start: date  # Must be a Monday


class SetCollectionsRequest(BaseModel):
    collection_ids: list[str]


class WeekScheduleResponse(BaseModel):
    week_start: date
    category: str
    assignments: list[ShiftAssignmentResponse]
    cross_category_conflicts: list[ShiftAssignmentResponse] = []


class MyShiftPlanSummary(BaseModel):
    """Lightweight plan summary for the operator schedule view."""
    collection_id: str
    collection_name: str | None = None
    target_episodes: int = 0
    completed_episodes: int = 0

    model_config = {"from_attributes": True}


class MyShiftResponse(BaseModel):
    id: str
    date: date
    shift_type: str
    category: str = "teleop"
    source: str
    notes: str | None = None
    collections: list[ShiftCollectionLinkResponse] = []
    plans: list[MyShiftPlanSummary] = []

    model_config = {"from_attributes": True}


# ---- Shift Plans ----


class ShiftPlanCreate(BaseModel):
    date: date
    shift_type: str
    category: str = "teleop"
    collection_id: str
    target_episodes: int = 0
    notes: str | None = None


class ShiftPlanUpdate(BaseModel):
    target_episodes: int | None = None
    notes: str | None = None


class SetPlanOperatorsRequest(BaseModel):
    operator_ids: list[str]


class ShiftPlanOperatorResponse(BaseModel):
    id: str
    shift_plan_id: str
    operator_id: str
    operator_name: str | None = None
    assigned_by: str
    assigned_at: datetime

    model_config = {"from_attributes": True}


class ShiftPlanResponse(BaseModel):
    id: str
    date: date
    shift_type: str
    collection_id: str
    collection_name: str | None = None
    task_name: str | None = None
    target_episodes: int
    completed_episodes: int = 0
    total_duration_secs: float = 0.0
    notes: str | None = None
    operators: list[ShiftPlanOperatorResponse] = []
    created_by: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ShiftDetailResponse(BaseModel):
    date: date
    shift_type: str
    category: str
    assignments: list[ShiftAssignmentResponse]
    plans: list[ShiftPlanResponse]
    cross_category_conflicts: list[ShiftAssignmentResponse] = []


class ScheduleConfigResponse(BaseModel):
    facility_timezone: str
    shift_windows: dict[str, dict[str, str]]


# ---- Productivity Analytics ----


class OperatorProductivity(BaseModel):
    operator_id: str
    operator_name: str | None = None
    episode_count: int = 0
    total_duration_secs: float = 0.0
    avg_duration_secs: float = 0.0
    qc_approved: int = 0
    qc_rejected: int = 0
    qc_pass_rate: float | None = None


class HourlyBucket(BaseModel):
    hour: int  # 0-23 in facility timezone
    episode_count: int = 0
    total_duration_secs: float = 0.0


class DailyBucket(BaseModel):
    date: date
    episode_count: int = 0
    total_duration_secs: float = 0.0


class OperatorDailyBucket(BaseModel):
    operator_id: str
    operator_name: str | None = None
    date: date
    episode_count: int = 0
    total_duration_secs: float = 0.0


class ProductivityAnalyticsResponse(BaseModel):
    start_date: date
    end_date: date
    operators: list[OperatorProductivity]
    hourly: list[HourlyBucket]
    daily: list[DailyBucket]
    operator_daily: list[OperatorDailyBucket]
    prior_episode_count: int = 0
    prior_total_duration_secs: float = 0.0
