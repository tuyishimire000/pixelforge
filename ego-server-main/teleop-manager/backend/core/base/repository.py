"""Generic async CRUD repository.

This module lives outside `core/repository/` so that domain repository files
can import BaseRepository without triggering the repository barrel
(`core/repository/__init__.py`), which re-imports all domain repos and would
create a circular dependency.

Domain repos:    from core.base.repository import BaseRepository
Everything else: from core.repository.base import BaseRepository  (re-exported)

Every method accepts ``db: AsyncSession`` as its first parameter.
The repository NEVER creates its own engine or session.
Repositories FLUSH only -- the caller (router / service) owns the commit.
"""
from typing import Generic, TypeVar, Type, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")


class BaseRepository(Generic[T]):
    """Generic base repository providing standard CRUD operations.

    Subclasses must set ``model`` to the SQLAlchemy model class::

        class UserRepo(BaseRepository[User]):
            model = User
    """

    model: Type[T]

    @classmethod
    async def get(cls, db: AsyncSession, id: str) -> T | None:
        """Select a single record by primary key."""
        result = await db.execute(select(cls.model).where(cls.model.id == id))
        return result.scalar_one_or_none()

    @classmethod
    async def list_by_ids(cls, db: AsyncSession, ids: list[str]) -> Sequence[T]:
        """Select records whose primary key is in *ids*."""
        if not ids:
            return []
        result = await db.execute(select(cls.model).where(cls.model.id.in_(ids)))
        return result.scalars().all()

    @classmethod
    async def list(cls, db: AsyncSession, **filters) -> Sequence[T]:
        """Select records with optional equality filters on model attributes."""
        query = select(cls.model)
        for field, value in filters.items():
            if value is not None and hasattr(cls.model, field):
                query = query.where(getattr(cls.model, field) == value)
        result = await db.execute(query)
        return result.scalars().all()

    @classmethod
    async def create(cls, db: AsyncSession, **kwargs) -> T:
        """Create a new record. Flushes (does NOT commit)."""
        instance = cls.model(**kwargs)
        db.add(instance)
        await db.flush()
        await db.refresh(instance)
        return instance

    @classmethod
    async def update(cls, db: AsyncSession, id: str, **kwargs) -> T | None:
        """Update a record by id. Returns None if not found."""
        instance = await cls.get(db, id)
        if instance is None:
            return None
        for field, value in kwargs.items():
            if hasattr(instance, field):
                setattr(instance, field, value)
        await db.flush()
        await db.refresh(instance)
        return instance

    @classmethod
    async def delete(cls, db: AsyncSession, id: str) -> bool:
        """Delete a record by id. Returns True if deleted, False if not found."""
        instance = await cls.get(db, id)
        if instance is None:
            return False
        await db.delete(instance)
        await db.flush()
        return True
