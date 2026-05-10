"""Vocabulary and TaskVocabulary repositories."""
from typing import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.vocabulary.model import Vocabulary, TaskVocabulary
from core.base.repository import BaseRepository


class VocabularyRepo(BaseRepository[Vocabulary]):
    model = Vocabulary

    @classmethod
    async def list_active(cls, db: AsyncSession) -> Sequence[Vocabulary]:
        """List vocabularies that are not archived."""
        result = await db.execute(
            select(Vocabulary).where(Vocabulary.is_archived == False)  # noqa: E712
        )
        return result.scalars().all()

    @classmethod
    async def list_filtered(
        cls, db: AsyncSession, *, include_archived: bool = False
    ) -> Sequence[Vocabulary]:
        """List vocabularies with optional archive filter."""
        stmt = select(Vocabulary)
        if not include_archived:
            stmt = stmt.where(Vocabulary.is_archived.is_(False))
        result = await db.execute(stmt)
        return result.scalars().all()


class TaskVocabularyRepo(BaseRepository[TaskVocabulary]):
    model = TaskVocabulary

    @classmethod
    async def list_by_task(
        cls, db: AsyncSession, task_id: str
    ) -> Sequence[TaskVocabulary]:
        """List all vocabulary associations for a task."""
        result = await db.execute(
            select(TaskVocabulary).where(TaskVocabulary.task_id == task_id)
        )
        return result.scalars().all()

    @classmethod
    async def get_by_task_and_vocabulary(
        cls, db: AsyncSession, task_id: str, vocabulary_id: str
    ) -> TaskVocabulary | None:
        """Get a specific task-vocabulary link (for duplicate checking)."""
        result = await db.execute(
            select(TaskVocabulary).where(
                TaskVocabulary.task_id == task_id,
                TaskVocabulary.vocabulary_id == vocabulary_id,
            )
        )
        return result.scalar_one_or_none()

    @classmethod
    async def list_with_vocabulary(
        cls, db: AsyncSession, task_id: str
    ) -> list[tuple]:
        """List task-vocabulary links with joined Vocabulary data.

        Returns rows of (TaskVocabulary, Vocabulary).
        """
        result = await db.execute(
            select(TaskVocabulary, Vocabulary)
            .join(Vocabulary, TaskVocabulary.vocabulary_id == Vocabulary.id)
            .where(TaskVocabulary.task_id == task_id)
        )
        return result.all()

    @classmethod
    async def list_active_with_vocabulary(
        cls, db: AsyncSession, task_id: str
    ) -> list[tuple]:
        """List task-vocabulary links with joined non-archived Vocabulary.

        Returns rows of (TaskVocabulary, Vocabulary).
        """
        result = await db.execute(
            select(TaskVocabulary, Vocabulary)
            .join(Vocabulary, TaskVocabulary.vocabulary_id == Vocabulary.id)
            .where(
                TaskVocabulary.task_id == task_id,
                Vocabulary.is_archived.is_(False),
            )
        )
        return result.all()

    @classmethod
    async def count_by_vocabulary(cls, db: AsyncSession, vocabulary_id: str) -> int:
        """Count how many tasks link to a given vocabulary (for fork-vs-update decision)."""
        result = await db.execute(
            select(func.count(TaskVocabulary.id)).where(
                TaskVocabulary.vocabulary_id == vocabulary_id
            )
        )
        return int(result.scalar_one() or 0)

    @classmethod
    async def delete_by_task_and_vocabulary(
        cls, db: AsyncSession, task_id: str, vocabulary_id: str
    ) -> bool:
        """Delete a specific task-vocabulary link. Returns True if deleted."""
        tv = await cls.get_by_task_and_vocabulary(db, task_id, vocabulary_id)
        if tv is None:
            return False
        await db.delete(tv)
        await db.flush()
        return True
