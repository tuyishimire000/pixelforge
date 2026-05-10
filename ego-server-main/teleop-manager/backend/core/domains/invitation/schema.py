"""Invitation request/response schemas."""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, EmailStr


class InviteRequest(BaseModel):
    email: EmailStr
    role: str = Field(..., pattern="^(operator|manager|admin)$")


class BulkInviteRequest(BaseModel):
    emails: list[EmailStr] = Field(..., min_length=1, max_length=50)
    role: str = Field(..., pattern="^(operator|manager|admin)$")


class InvitationResponse(BaseModel):
    id: str
    email: str
    role: str
    invited_by: str
    expires_at: datetime
    accepted_at: Optional[datetime] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class AcceptInviteRequest(BaseModel):
    token: str
    display_name: str = Field(..., min_length=1, max_length=255)
    password: str = Field(..., min_length=8)


class ValidateInviteResponse(BaseModel):
    email: str
    role: str
    expires_at: datetime
