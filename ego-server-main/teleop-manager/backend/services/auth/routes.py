"""Auth service routes: login, refresh, register, me, password reset, accept invite, session management."""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, get_current_session_id
from core.models import User
from core.domains.user.schema import (
    BootstrapRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    RegisterResponse,
    ResetPasswordRequest,
    SessionResponse,
    TokenResponse,
    UpdateProfileRequest,
    UserResponse,
)
from core.domains.invitation.schema import AcceptInviteRequest
from core.domains.user.auth import hash_password, verify_password
from services.auth.workflows import (
    login as auth_login,
    logout as auth_logout,
    register_user,
    refresh_tokens,
    accept_invitation as auth_accept_invitation,
    request_password_reset,
    reset_password as auth_reset_password,
    bootstrap_admin,
    revoke_session,
    revoke_all_other_sessions,
)
from core.middleware.rate_limit import limiter
from core.repository import SessionRepo, UserRepo

router = APIRouter(tags=["auth"])


def _extract_client_meta(request: Request) -> tuple[str | None, str | None]:
    """Extract IP address and User-Agent from request."""
    ip = request.client.host if request.client else None
    ua = request.headers.get("user-agent")
    return ip, ua


@router.post("/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def register(request: Request, body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    """Self-registration for operators. Creates a pending user awaiting manager approval."""
    user_id, message = await register_user(db, body.email, body.display_name, body.password)
    return RegisterResponse(message=message, user_id=user_id)


@router.post("/bootstrap", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("3/minute")
async def bootstrap(request: Request, body: BootstrapRequest, db: AsyncSession = Depends(get_db)):
    """Create the first admin user. Only works when no users exist in the database."""
    ip, ua = _extract_client_meta(request)
    try:
        tokens = await bootstrap_admin(
            db, body.email, body.display_name, body.password,
            ip_address=ip, user_agent=ua,
        )
    except Exception as e:
        detail = str(e)
        if "already exist" in detail.lower():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
    return TokenResponse(**tokens)


@router.post("/login", response_model=TokenResponse)
@limiter.limit("10/minute")
async def login(request: Request, body: LoginRequest, db: AsyncSession = Depends(get_db)):
    ip, ua = _extract_client_meta(request)
    try:
        tokens = await auth_login(
            db, body.email, body.password,
            ip_address=ip, user_agent=ua,
        )
    except ValueError as e:
        detail = str(e)
        if "pending" in detail.lower():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
        if "rejected" in detail.lower():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
        if "disabled" in detail.lower():
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)
    return TokenResponse(**tokens)


@router.post("/refresh", response_model=TokenResponse)
@limiter.limit("10/minute")
async def refresh(request: Request, body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    ip, ua = _extract_client_meta(request)
    try:
        tokens = await refresh_tokens(
            db, body.refresh_token,
            ip_address=ip, user_agent=ua,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))
    return TokenResponse(**tokens)


@router.get("/me", response_model=UserResponse)
@limiter.limit("200/minute")
async def me(request: Request, user: User = Depends(get_current_user)):
    return user


@router.post("/accept-invite", response_model=TokenResponse)
@limiter.limit("10/minute")
async def accept_invitation(request: Request, body: AcceptInviteRequest, db: AsyncSession = Depends(get_db)):
    """Accept an invitation and create a new user account (public endpoint)."""
    ip, ua = _extract_client_meta(request)
    try:
        tokens = await auth_accept_invitation(
            db, body.token, body.display_name, body.password,
            ip_address=ip, user_agent=ua,
        )
    except ValueError as e:
        detail = str(e)
        if "expired" in detail.lower():
            raise HTTPException(status_code=status.HTTP_410_GONE, detail=detail)
        if "already been accepted" in detail.lower():
            raise HTTPException(status_code=status.HTTP_410_GONE, detail=detail)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
    return TokenResponse(**tokens)


@router.post("/forgot-password")
@limiter.limit("5/minute")
async def forgot_password(request: Request, body: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)):
    """Request password reset (public endpoint). Always returns 200 to prevent email enumeration."""
    await request_password_reset(db, body.email)
    return {"message": "If your email is registered, you will receive password reset instructions."}


@router.post("/reset-password")
@limiter.limit("10/minute")
async def reset_password(request: Request, body: ResetPasswordRequest, db: AsyncSession = Depends(get_db)):
    """Reset password using reset token (public endpoint)."""
    await auth_reset_password(db, body.token, body.password)
    return {"message": "Password has been reset successfully"}


@router.patch("/me", response_model=UserResponse)
@limiter.limit("50/minute")
async def update_profile(
    request: Request,
    body: UpdateProfileRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update user's own profile information."""
    # Validate current password if email or password is being changed
    if body.email is not None or body.password is not None:
        if body.current_password is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is required to change email or password",
            )
        if not verify_password(body.current_password, current_user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is incorrect",
            )

    # Check email uniqueness if email is being changed
    if body.email is not None and body.email != current_user.email:
        existing = await UserRepo.get_by_email(db, body.email)
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email already registered",
            )

    # Build kwargs for repo update
    kwargs = {}
    if body.display_name is not None:
        kwargs["display_name"] = body.display_name
    if body.email is not None:
        kwargs["email"] = body.email
    if body.password is not None:
        kwargs["password_hash"] = hash_password(body.password)

    updated = await UserRepo.update(db, current_user.id, **kwargs)
    await db.commit()

    return updated


# ---------------------------------------------------------------------------
# Session management endpoints
# ---------------------------------------------------------------------------


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    session_id: str | None = Depends(get_current_session_id),
):
    """Logout: delete the current session."""
    if session_id:
        await auth_logout(db, session_id, user.id)
        await db.commit()


@router.get("/sessions", response_model=list[SessionResponse])
async def list_sessions(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    current_session_id: str | None = Depends(get_current_session_id),
):
    """List all active sessions for the current user."""
    sessions = await SessionRepo.list_by_user(db, user.id)
    return [
        SessionResponse(
            id=s.id,
            ip_address=s.ip_address,
            user_agent=s.user_agent,
            created_at=s.created_at,
            last_used_at=s.last_used_at,
            is_current=(s.id == current_session_id),
        )
        for s in sessions
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_single_session(
    session_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Revoke a specific session by ID."""
    deleted = await revoke_session(db, session_id, user.id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")


@router.delete("/sessions")
async def revoke_all_sessions(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    current_session_id: str | None = Depends(get_current_session_id),
):
    """Revoke all other sessions for the current user."""
    count = await revoke_all_other_sessions(db, current_session_id or "", user.id)
    return {"revoked": count}
