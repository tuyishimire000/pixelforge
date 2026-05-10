"""Saved robot config schemas."""
from datetime import datetime

from pydantic import BaseModel, field_validator

from core.schemas.robot_config import RobotConfig


def _validate_config(v: dict) -> dict:
    """Validate config blob against RobotConfig schema."""
    if not isinstance(v, dict):
        raise ValueError("config must be a dict")
    validated = RobotConfig.model_validate(v)
    return validated.model_dump(mode="json")


class SavedRobotConfigCreate(BaseModel):
    name: str
    description: str | None = None
    config: dict

    @field_validator("config", mode="before")
    @classmethod
    def validate_config(cls, v: dict) -> dict:
        return _validate_config(v)


class SavedRobotConfigUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    config: dict | None = None

    @field_validator("config", mode="before")
    @classmethod
    def validate_config(cls, v: dict | None) -> dict | None:
        if v is None:
            return v
        return _validate_config(v)


class SavedRobotConfigResponse(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    name: str
    description: str | None
    config: dict
    created_by: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime | None
