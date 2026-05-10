"""Invitations service routes: create, list, delete, validate, resend invitations."""
import logging
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import require_role
from core.models import User
from core.domains.invitation.schema import (
    BulkInviteRequest,
    InviteRequest,
    InvitationResponse,
    ValidateInviteResponse,
)
from core.integrations.email import email_service
from core.middleware.rate_limit import limiter
from core.repository import InvitationRepo, UserRepo

logger = logging.getLogger(__name__)
router = APIRouter(tags=["invitations"])


@router.post("", response_model=InvitationResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def create_invitation(
    request: Request,
    body: InviteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("admin", "manager")),
):
    """Create a new invitation. Only admins and managers can create invitations."""
    # Check if email is already registered
    existing_user = await UserRepo.get_by_email(db, body.email)
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    # Check if there's already a pending unexpired invitation for this email
    existing_invite = await InvitationRepo.get_pending_unexpired_for_email(db, body.email)
    if existing_invite is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Pending invitation already exists for this email",
        )

    # Create invitation
    invitation = await InvitationRepo.create(
        db,
        email=body.email,
        role=body.role,
        invited_by=current_user.id,
    )
    await db.commit()

    # Send email (non-blocking)
    try:
        await email_service.send_invite_email(
            body.email, current_user.display_name, body.role, invitation.token
        )
    except Exception as e:
        logger.error(f"Failed to send invitation email to {body.email}: {e}")

    return invitation


@router.post("/bulk", response_model=List[InvitationResponse], status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
async def bulk_invite(
    request: Request,
    body: BulkInviteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("admin", "manager")),
):
    """Create multiple invitations at once. Only admins and managers can bulk invite."""
    created_invitations = []

    for email in body.emails:
        # Check if email is already registered
        existing_user = await UserRepo.get_by_email(db, email)
        if existing_user is not None:
            logger.warning(f"Skipping bulk invite for already registered email: {email}")
            continue

        # Check if there's already a pending unexpired invitation for this email
        existing_invite = await InvitationRepo.get_pending_unexpired_for_email(db, email)
        if existing_invite is not None:
            logger.warning(f"Skipping bulk invite for email with pending invitation: {email}")
            continue

        # Create invitation
        invitation = await InvitationRepo.create(
            db,
            email=email,
            role=body.role,
            invited_by=current_user.id,
        )
        created_invitations.append(invitation)

    await db.commit()

    # Send emails (non-blocking)
    for invitation in created_invitations:
        try:
            await email_service.send_invite_email(
                invitation.email, current_user.display_name, invitation.role, invitation.token
            )
        except Exception as e:
            logger.error(f"Failed to send bulk invitation email to {invitation.email}: {e}")

    return created_invitations


@router.get("", response_model=List[InvitationResponse])
@limiter.limit("100/minute")
async def list_invitations(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _current_user: User = Depends(require_role("admin", "manager")),
):
    """List all invitations. Only admins and managers can see invitations."""
    return await InvitationRepo.list_ordered(db)


@router.post("/{invitation_id}/resend", response_model=InvitationResponse)
@limiter.limit("10/minute")
async def resend_invitation(
    request: Request,
    invitation_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("admin", "manager")),
):
    """Resend an invitation email with a fresh token and expiry."""
    import secrets
    from datetime import timedelta
    from core.infrastructure.config import settings as app_settings

    invitation = await InvitationRepo.get(db, invitation_id)

    if invitation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invitation not found")

    if invitation.accepted_at is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invitation already accepted")

    # Reset token and expiry
    invitation.token = secrets.token_urlsafe(32)
    invitation.expires_at = datetime.now(timezone.utc) + timedelta(hours=app_settings.invite_token_expire_hours)

    await db.commit()
    await db.refresh(invitation)

    # Send email
    try:
        await email_service.send_invite_email(
            invitation.email, current_user.display_name, invitation.role, invitation.token
        )
    except Exception as e:
        logger.error(f"Failed to resend invitation email to {invitation.email}: {e}")

    return invitation


@router.delete("/{invitation_id}")
@limiter.limit("50/minute")
async def delete_invitation(
    request: Request,
    invitation_id: str,
    db: AsyncSession = Depends(get_db),
    _current_user: User = Depends(require_role("admin", "manager")),
):
    """Revoke/delete an invitation. Only admins and managers can delete invitations."""
    invitation = await InvitationRepo.get(db, invitation_id)

    if invitation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found",
        )

    await db.delete(invitation)
    await db.commit()

    return {"message": "Invitation deleted successfully"}


@router.get("/{token}/validate", response_model=ValidateInviteResponse)
@limiter.limit("20/minute")
async def validate_invitation(
    request: Request,
    token: str,
    db: AsyncSession = Depends(get_db),
):
    """Validate an invitation token (public endpoint)."""
    invitation = await InvitationRepo.get_by_token(db, token)

    if invitation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid invitation token",
        )

    if invitation.expires_at < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Invitation has expired",
        )

    if invitation.accepted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Invitation has already been accepted",
        )

    return ValidateInviteResponse(
        email=invitation.email,
        role=invitation.role,
        expires_at=invitation.expires_at,
    )
