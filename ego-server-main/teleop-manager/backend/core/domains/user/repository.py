"""User and Session repositories."""
from typing import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.user.model import User, Session
from core.base.repository import BaseRepository


class UserRepo(BaseRepository[User]):
    model = User

    @classmethod
    async def get_by_email(cls, db: AsyncSession, email: str) -> User | None:
        """Look up a user by email address."""
        result = await db.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()

    @classmethod
    async def get_operators_pending(cls, db: AsyncSession) -> Sequence[User]:
        """Return operators with pending approval status."""
        result = await db.execute(
            select(User)
            .where(User.role == "operator")
            .where(User.approval_status == "pending")
        )
        return result.scalars().all()

    @classmethod
    async def count_all(cls, db: AsyncSession) -> int:
        """Count total number of users."""
        from sqlalchemy import func
        result = await db.execute(select(func.count(User.id)))
        return result.scalar() or 0

    @classmethod
    async def count_pending(cls, db: AsyncSession) -> int:
        """Count users with pending approval status."""
        from sqlalchemy import func
        result = await db.execute(
            select(func.count(User.id)).where(User.approval_status == "pending")
        )
        return result.scalar() or 0

    @classmethod
    async def list_pending_recent(
        cls, db: AsyncSession, limit: int = 20
    ) -> Sequence[User]:
        """List recent users with pending approval status."""
        result = await db.execute(
            select(User)
            .where(User.approval_status == "pending")
            .order_by(User.created_at.desc())
            .limit(limit)
        )
        return result.scalars().all()


class SessionRepo(BaseRepository[Session]):
    model = Session

    @classmethod
    async def get_by_refresh_token(
        cls, db: AsyncSession, refresh_token: str
    ) -> Session | None:
        """Look up a session by its refresh token."""
        result = await db.execute(
            select(Session).where(Session.refresh_token == refresh_token)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def list_by_user(cls, db: AsyncSession, user_id: str) -> Sequence[Session]:
        """All sessions for a user, ordered by last_used_at desc."""
        result = await db.execute(
            select(Session)
            .where(Session.user_id == user_id)
            .order_by(Session.last_used_at.desc())
        )
        return result.scalars().all()

    @classmethod
    async def count_by_user(cls, db: AsyncSession, user_id: str) -> int:
        """Count active sessions for a user."""
        result = await db.execute(
            select(func.count(Session.id)).where(Session.user_id == user_id)
        )
        return result.scalar() or 0

    @classmethod
    async def delete_oldest_for_user(
        cls, db: AsyncSession, user_id: str, keep_count: int
    ) -> None:
        """Delete sessions beyond the limit (oldest first by created_at)."""
        # Fetch all sessions ordered newest-first, delete everything past keep_count
        result = await db.execute(
            select(Session)
            .where(Session.user_id == user_id)
            .order_by(Session.created_at.desc())
        )
        all_sessions = result.scalars().all()
        for session in all_sessions[keep_count:]:
            await db.delete(session)
        await db.flush()

    @classmethod
    async def delete_by_id_and_user(
        cls, db: AsyncSession, session_id: str, user_id: str
    ) -> bool:
        """Revoke a specific session. Returns True if deleted."""
        result = await db.execute(
            select(Session).where(Session.id == session_id, Session.user_id == user_id)
        )
        session = result.scalar_one_or_none()
        if session is None:
            return False
        await db.delete(session)
        await db.flush()
        return True

    @classmethod
    async def delete_all_for_user(
        cls, db: AsyncSession, user_id: str, except_id: str | None = None
    ) -> int:
        """Revoke all sessions for user, optionally keeping one. Returns count deleted."""
        query = select(Session).where(Session.user_id == user_id)
        if except_id is not None:
            query = query.where(Session.id != except_id)
        result = await db.execute(query)
        sessions = result.scalars().all()
        count = len(sessions)
        for s in sessions:
            await db.delete(s)
        await db.flush()
        return count

    @classmethod
    async def get_by_id_and_user(
        cls, db: AsyncSession, session_id: str, user_id: str
    ) -> Session | None:
        """Get a specific session by ID and user."""
        result = await db.execute(
            select(Session).where(Session.id == session_id, Session.user_id == user_id)
        )
        return result.scalar_one_or_none()
