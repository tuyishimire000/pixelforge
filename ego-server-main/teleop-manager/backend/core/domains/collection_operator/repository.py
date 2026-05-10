"""CollectionOperator repository."""
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.collection_operator.model import CollectionOperator
from core.models import TaskCollection
from core.base.repository import BaseRepository


class CollectionOperatorRepo(BaseRepository[CollectionOperator]):
    model = CollectionOperator

    @classmethod
    async def list_operator_ids(
        cls, db: AsyncSession, collection_id: str
    ) -> list[str]:
        """Return operator IDs assigned to a collection."""
        result = await db.execute(
            select(CollectionOperator.operator_id)
            .where(CollectionOperator.collection_id == collection_id)
        )
        return [row[0] for row in result.all()]

    @classmethod
    async def get_operator_map(
        cls, db: AsyncSession, collection_ids: list[str]
    ) -> dict[str, list[str]]:
        """Fetch assigned operator IDs for a batch of collections.

        Returns {collection_id: [operator_id, ...]}
        """
        if not collection_ids:
            return {}
        result = await db.execute(
            select(CollectionOperator.collection_id, CollectionOperator.operator_id)
            .where(CollectionOperator.collection_id.in_(collection_ids))
        )
        mapping: dict[str, list[str]] = {}
        for cid, oid in result.all():
            mapping.setdefault(cid, []).append(oid)
        return mapping

    @classmethod
    async def replace_for_collection(
        cls, db: AsyncSession, collection_id: str, operator_ids: list[str]
    ) -> None:
        """Replace all operators for a collection (idempotent PUT-style)."""
        await db.execute(
            delete(CollectionOperator).where(
                CollectionOperator.collection_id == collection_id
            )
        )
        for oid in operator_ids:
            db.add(CollectionOperator(collection_id=collection_id, operator_id=oid))
        await db.flush()

    @classmethod
    async def list_collection_ids_for_operator(
        cls, db: AsyncSession, operator_id: str
    ) -> list[str]:
        """Return all collection IDs assigned to an operator."""
        result = await db.execute(
            select(CollectionOperator.collection_id)
            .where(CollectionOperator.operator_id == operator_id)
        )
        return [row[0] for row in result.all()]

    @classmethod
    async def is_assigned(
        cls, db: AsyncSession, collection_id: str, operator_id: str
    ) -> bool:
        """Check whether an operator is assigned to a specific collection."""
        result = await db.execute(
            select(CollectionOperator.collection_id)
            .where(CollectionOperator.collection_id == collection_id)
            .where(CollectionOperator.operator_id == operator_id)
        )
        return result.scalar_one_or_none() is not None

    @classmethod
    async def list_reviewer_ids_for_task(
        cls, db: AsyncSession, task_id: str, sentinel_name: str = "__qc_reviewers__"
    ) -> list[str]:
        """Return distinct reviewer operator IDs for a QC task's sentinel collection."""
        from sqlalchemy import distinct as sa_distinct
        result = await db.execute(
            select(sa_distinct(CollectionOperator.operator_id))
            .join(TaskCollection, CollectionOperator.collection_id == TaskCollection.id)
            .where(
                TaskCollection.task_id == task_id,
                TaskCollection.name == sentinel_name,
            )
        )
        return [r[0] for r in result.all()]

    @classmethod
    async def delete_one(
        cls, db: AsyncSession, collection_id: str, operator_id: str
    ) -> int:
        """Delete a single operator assignment. Returns rowcount."""
        result = await db.execute(
            delete(CollectionOperator).where(
                CollectionOperator.collection_id == collection_id,
                CollectionOperator.operator_id == operator_id,
            )
        )
        return result.rowcount
