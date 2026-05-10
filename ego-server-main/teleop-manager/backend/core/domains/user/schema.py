"""User request/response schemas including approval workflow."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, EmailStr


class UserCreate(BaseModel):
    email: str
    display_name: str
    password: str = Field(min_length=8)
    role: Literal["manager", "operator", "admin"] = "operator"


class UserUpdate(BaseModel):
    display_name: str | None = None
    role: Literal["manager", "operator", "admin"] | None = None
    is_active: bool | None = None
    approval_status: Literal["pending", "approved", "rejected"] | None = None


class UserListResponse(BaseModel):
    id: str
    email: str
    display_name: str
    role: str
    is_active: bool
    approval_status: str
    created_at: datetime

    model_config = {"from_attributes": True}


"""Auth request/response schemas."""


class LoginRequest(BaseModel):
    email: str
    password: str


class RegisterRequest(BaseModel):
    email: str
    display_name: str
    password: str = Field(min_length=8)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class RegisterResponse(BaseModel):
    message: str
    user_id: str


class UserResponse(BaseModel):
    id: str
    email: str
    display_name: str
    role: str
    is_active: bool
    approval_status: str = "approved"

    model_config = {"from_attributes": True}


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    password: str = Field(..., min_length=8)


class UpdateProfileRequest(BaseModel):
    display_name: Optional[str] = Field(None, min_length=1, max_length=255)
    email: Optional[EmailStr] = None
    password: Optional[str] = Field(None, min_length=8)
    current_password: Optional[str] = None


class BootstrapRequest(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=8)


class SessionResponse(BaseModel):
    id: str
    ip_address: str | None
    user_agent: str | None
    created_at: datetime
    last_used_at: datetime
    is_current: bool = False

    model_config = {"from_attributes": True}
