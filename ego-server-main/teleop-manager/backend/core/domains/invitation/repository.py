"""Invitation repository."""
from datetime import datetime, timezone
from typing import Sequence

from sqlalchemy import and_, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.invitation.model import Invitation
from core.base.repository import BaseRepository


class InvitationRepo(BaseRepository[Invitation]):
    model = Invitation

    @classmethod
    async def get_by_token(cls, db: AsyncSession, token: str) -> Invitation | None:
        """Look up an invitation by its token."""
        result = await db.execute(
            select(Invitation).where(Invitation.token == token)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_pending_for_email(
        cls, db: AsyncSession, email: str
    ) -> Invitation | None:
        """Find a pending (not yet accepted) invitation for an email."""
        result = await db.execute(
            select(Invitation)
            .where(Invitation.email == email)
            .where(Invitation.accepted_at.is_(None))
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_pending_unexpired_for_email(
        cls, db: AsyncSession, email: str
    ) -> Invitation | None:
        """Find a pending, unexpired invitation for an email."""
        result = await db.execute(
            select(Invitation).where(
                and_(
                    Invitation.email == email,
                    Invitation.expires_at > datetime.now(timezone.utc),
                    Invitation.accepted_at.is_(None),
                )
            )
        )
        return result.scalar_one_or_none()

    @classmethod
    async def list_ordered(cls, db: AsyncSession) -> Sequence[Invitation]:
        """List all invitations ordered by created_at DESC."""
        result = await db.execute(
            select(Invitation).order_by(desc(Invitation.created_at))
        )
        return result.scalars().all()
