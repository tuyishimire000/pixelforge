"""PasswordReset repository."""
from datetime import datetime, timezone

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.password_reset.model import PasswordReset
from core.base.repository import BaseRepository


class PasswordResetRepo(BaseRepository[PasswordReset]):
    model = PasswordReset

    @classmethod
    async def get_valid_by_token(
        cls, db: AsyncSession, token: str
    ) -> PasswordReset | None:
        """Look up a valid (unused and not expired) password reset by token."""
        result = await db.execute(
            select(PasswordReset).where(
                and_(
                    PasswordReset.token == token,
                    PasswordReset.used_at.is_(None),
                    PasswordReset.expires_at > datetime.now(timezone.utc),
                )
            )
        )
        return result.scalar_one_or_none()
