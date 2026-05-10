"""Ego segment Pydantic schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel


class EgoSegmentResponse(BaseModel):
    id: str
    episode_id: str
    dataset_id: str
    start_s: float
    end_s: float
    duration_s: float
    s3_key: str | None
    file_size_bytes: int | None
    status: str
    clean_key: str | None = None
    hamer_key: str | None = None
    rrd_key: str | None = None
    overlay_key: str | None = None
    hand_coverage: float | None = None
    mean_hand_confidence: float | None = None
    camera_info: dict[str, Any] | None = None
    category: str | None = None
    subcategory: str | None = None
    egodex_keys: list[str] | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
