"""Camera module schemas."""
from datetime import datetime

from pydantic import BaseModel


class CameraModuleResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    slug: str
    name: str
    manufacturer: str
    camera_type: str
    default_width: int
    default_height: int
    default_fps: int
    default_jpeg_quality: int
    max_width: int | None
    max_height: int | None
    max_fps: int | None
    description: str | None
    is_active: bool
    created_at: datetime


class CameraModuleCreate(BaseModel):
    slug: str
    name: str
    manufacturer: str
    camera_type: str
    default_width: int
    default_height: int
    default_fps: int
    default_jpeg_quality: int = 85
    max_width: int | None = None
    max_height: int | None = None
    max_fps: int | None = None
    description: str | None = None


class CameraModuleUpdate(BaseModel):
    name: str | None = None
    manufacturer: str | None = None
    camera_type: str | None = None
    default_width: int | None = None
    default_height: int | None = None
    default_fps: int | None = None
    default_jpeg_quality: int | None = None
    max_width: int | None = None
    max_height: int | None = None
    max_fps: int | None = None
    description: str | None = None
    is_active: bool | None = None
