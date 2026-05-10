"""Base schema classes for the teleop platform."""
from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class TimestampedResponse(BaseModel):
    created_at: datetime | None = None
    updated_at: datetime | None = None


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total_count: int
    page: int = 1
    limit: int = 50


class ErrorResponse(BaseModel):
    detail: str
    code: str  # Machine-readable: "AUTH_EXPIRED", "VRAM_INSUFFICIENT"
