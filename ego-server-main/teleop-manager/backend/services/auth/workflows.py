"""Auth workflow orchestrators: login, register, refresh, password reset.

Multi-domain, DB-aware functions split from core/domains/user/features.py.
"""
import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.user.auth import (
    create_access_token,
    create_refresh_token,
    hash_password,
    verify_password,
)
from core.exceptions import ConflictError, NotFoundError
from core.infrastructure.config import settings
from core.repository import (
    InvitationRepo,
    PasswordResetRepo,
    SessionRepo,
    UserRepo,
)

logger = logging.getLogger(__name__)


async def _enforce_session_cap(db: AsyncSession, user_id: str) -> None:
    """Delete oldest sessions if user exceeds max_sessions_per_user."""
    count = await SessionRepo.count_by_user(db, user_id)
    if count > settings.max_sessions_per_user:
        await SessionRepo.delete_oldest_for_user(
            db, user_id, keep_count=settings.max_sessions_per_user
        )


async def register_user(
    db: AsyncSession, email: str, display_name: str, password: str
) -> tuple[str, str]:
    """Register a new operator account (pending manager approval).

    Raises:
        ConflictError: If email is already registered.
    """
    existing = await UserRepo.get_by_email(db, email)
    if existing is not None:
        raise ConflictError("Email already registered")

    user = await UserRepo.create(
        db,
        email=email,
        display_name=display_name,
        password_hash=hash_password(password),
        role="operator",
        is_active=False,
        approval_status="pending",
    )
    await db.commit()
    return (user.id, "Registration submitted. Awaiting manager approval.")


async def login(
    db: AsyncSession,
    email: str,
    password: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict:
    """Authenticate a user and return access + refresh tokens.

    Raises:
        ValueError: On invalid credentials, pending/rejected/disabled account.
    """
    user = await UserRepo.get_by_email(db, email)
    if user is None or not verify_password(password, user.password_hash):
        raise ValueError("Invalid credentials")

    if not user.is_active:
        if hasattr(user, "approval_status") and user.approval_status == "pending":
            raise ValueError("Account pending approval")
        if hasattr(user, "approval_status") and user.approval_status == "rejected":
            raise ValueError("Account registration was rejected")
        raise ValueError("Account disabled")

    refresh_token, expires = create_refresh_token()

    session = await SessionRepo.create(
        db,
        user_id=user.id,
        refresh_token=refresh_token,
        expires_at=expires,
        ip_address=ip_address,
        user_agent=user_agent[:512] if user_agent else None,
    )

    await _enforce_session_cap(db, user.id)

    access_token = create_access_token(user.id, user.role, session_id=session.id)
    await db.commit()

    return {"access_token": access_token, "refresh_token": refresh_token}


async def refresh_tokens(
    db: AsyncSession,
    refresh_token: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict:
    """Rotate a refresh token and issue new access + refresh tokens.

    Raises:
        ValueError: On invalid/expired token or inactive user.
    """
    session = await SessionRepo.get_by_refresh_token(db, refresh_token)
    if session is None:
        raise ValueError("Invalid refresh token")

    if session.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        await db.delete(session)
        await db.commit()
        raise ValueError("Refresh token expired")

    user = await UserRepo.get(db, session.user_id)
    if user is None or not user.is_active:
        raise ValueError("User not found or inactive")

    # Carry over metadata from old session
    old_ip = session.ip_address
    old_ua = session.user_agent

    # Rotate: delete old session, create new tokens + session
    await db.delete(session)
    new_refresh, new_expires = create_refresh_token()
    new_session = await SessionRepo.create(
        db,
        user_id=user.id,
        refresh_token=new_refresh,
        expires_at=new_expires,
        ip_address=ip_address or old_ip,
        user_agent=(user_agent[:512] if user_agent else None) or old_ua,
    )
    new_session.last_used_at = datetime.now(timezone.utc)

    new_access = create_access_token(user.id, user.role, session_id=new_session.id)
    await db.commit()

    return {"access_token": new_access, "refresh_token": new_refresh}


async def accept_invitation(
    db: AsyncSession,
    token: str,
    display_name: str,
    password: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict:
    """Accept an invitation, create a user account, and return tokens.

    Raises:
        NotFoundError: If invitation token is invalid.
        ValueError: If invitation is expired or already accepted.
        ConflictError: If email is already registered.
    """
    invitation = await InvitationRepo.get_by_token(db, token)
    if invitation is None:
        raise NotFoundError("Invitation")

    if invitation.expires_at < datetime.now(timezone.utc):
        raise ValueError("Invitation has expired")

    if invitation.accepted_at is not None:
        raise ValueError("Invitation has already been accepted")

    # Safety: ensure email not already registered
    existing_user = await UserRepo.get_by_email(db, invitation.email)
    if existing_user is not None:
        raise ConflictError("Email already registered")

    # Create user account
    user = await UserRepo.create(
        db,
        email=invitation.email,
        display_name=display_name,
        password_hash=hash_password(password),
        role=invitation.role,
        is_active=True,
        approval_status="approved",
    )

    # Mark invitation as accepted
    invitation.accepted_at = datetime.now(timezone.utc)
    await db.commit()

    # Auto-login: create session tokens
    refresh_tok, expires = create_refresh_token()
    session = await SessionRepo.create(
        db,
        user_id=user.id,
        refresh_token=refresh_tok,
        expires_at=expires,
        ip_address=ip_address,
        user_agent=user_agent[:512] if user_agent else None,
    )
    access_token = create_access_token(user.id, user.role, session_id=session.id)
    await db.commit()

    return {"access_token": access_token, "refresh_token": refresh_tok}


async def bootstrap_admin(
    db: AsyncSession,
    email: str,
    display_name: str,
    password: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict:
    """Create the first admin user when no users exist.

    Raises:
        ConflictError: If any users already exist in the database.
    """
    user_count = await UserRepo.count_all(db)
    if user_count > 0:
        raise ConflictError("Bootstrap unavailable: users already exist")

    user = await UserRepo.create(
        db,
        email=email,
        display_name=display_name,
        password_hash=hash_password(password),
        role="admin",
        is_active=True,
        approval_status="approved",
    )

    refresh_tok, expires = create_refresh_token()
    session = await SessionRepo.create(
        db,
        user_id=user.id,
        refresh_token=refresh_tok,
        expires_at=expires,
        ip_address=ip_address,
        user_agent=user_agent[:512] if user_agent else None,
    )
    access_token = create_access_token(user.id, user.role, session_id=session.id)
    await db.commit()

    logger.info("Bootstrap: admin user created (%s)", email)
    return {"access_token": access_token, "refresh_token": refresh_tok}


async def logout(db: AsyncSession, session_id: str, user_id: str) -> bool:
    """Delete the session matching session_id + user_id."""
    return await SessionRepo.delete_by_id_and_user(db, session_id, user_id)


async def revoke_session(db: AsyncSession, session_id: str, user_id: str) -> bool:
    """Revoke any session by ID for the given user."""
    deleted = await SessionRepo.delete_by_id_and_user(db, session_id, user_id)
    if deleted:
        await db.commit()
    return deleted


async def revoke_all_other_sessions(
    db: AsyncSession, current_session_id: str, user_id: str
) -> int:
    """Delete all sessions for user except the current one."""
    count = await SessionRepo.delete_all_for_user(db, user_id, except_id=current_session_id)
    if count > 0:
        await db.commit()
    return count


async def request_password_reset(db: AsyncSession, email: str) -> None:
    """Create a password reset token and send email.

    Always returns None -- never reveals whether the email exists
    (prevents enumeration).
    """
    from core.integrations.email import email_service

    user = await UserRepo.get_by_email(db, email)
    if user is not None and user.is_active:
        password_reset = await PasswordResetRepo.create(db, user_id=user.id)
        await db.commit()

        try:
            await email_service.send_password_reset_email(
                user.email, password_reset.token
            )
        except Exception as e:
            logger.error(
                f"Failed to send password reset email to {user.email}: {e}"
            )


async def reset_password(
    db: AsyncSession, token: str, new_password: str
) -> None:
    """Reset a user's password using a valid reset token.

    Raises:
        NotFoundError: If token is invalid/expired or user not found/inactive.
    """
    password_reset = await PasswordResetRepo.get_valid_by_token(db, token)
    if password_reset is None:
        raise NotFoundError("Password reset token")

    user = await UserRepo.get(db, password_reset.user_id)
    if user is None or not user.is_active:
        raise NotFoundError("User")

    user.password_hash = hash_password(new_password)
    password_reset.used_at = datetime.now(timezone.utc)
    await db.commit()
