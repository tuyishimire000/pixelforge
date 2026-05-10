"""Shift schedule repositories."""
from datetime import date
from typing import Sequence

from sqlalchemy import select, delete, and_
from sqlalchemy.ext.asyncio import AsyncSession

from core.base.repository import BaseRepository
from core.domains.shift_schedule.model import (
    ShiftAssignment,
    ShiftCollectionLink,
    ShiftPlan,
    ShiftPlanOperator,
    ShiftTemplate,
    ShiftTemplateEntry,
)


class ShiftTemplateRepo(BaseRepository[ShiftTemplate]):
    model = ShiftTemplate


class ShiftTemplateEntryRepo(BaseRepository[ShiftTemplateEntry]):
    model = ShiftTemplateEntry

    @classmethod
    async def list_by_template(cls, db: AsyncSession, template_id: str) -> Sequence[ShiftTemplateEntry]:
        result = await db.execute(
            select(cls.model).where(cls.model.template_id == template_id)
        )
        return result.scalars().all()

    @classmethod
    async def replace_for_template(
        cls, db: AsyncSession, template_id: str, entries: list[dict],
    ) -> Sequence[ShiftTemplateEntry]:
        await db.execute(
            delete(cls.model).where(cls.model.template_id == template_id)
        )
        created = []
        for entry in entries:
            instance = cls.model(template_id=template_id, **entry)
            db.add(instance)
            created.append(instance)
        await db.flush()
        for inst in created:
            await db.refresh(inst)
        return created


class ShiftAssignmentRepo(BaseRepository[ShiftAssignment]):
    model = ShiftAssignment

    @classmethod
    async def list_for_week(
        cls, db: AsyncSession, start: date, end: date, category: str | None = None,
    ) -> Sequence[ShiftAssignment]:
        filters = [cls.model.date >= start, cls.model.date <= end]
        if category:
            filters.append(cls.model.category == category)
        result = await db.execute(
            select(cls.model).where(and_(*filters))
        )
        return result.scalars().all()

    @classmethod
    async def list_for_operator(
        cls, db: AsyncSession, operator_id: str, start: date, end: date,
    ) -> Sequence[ShiftAssignment]:
        result = await db.execute(
            select(cls.model).where(
                and_(
                    cls.model.operator_id == operator_id,
                    cls.model.date >= start,
                    cls.model.date <= end,
                )
            ).order_by(cls.model.date, cls.model.shift_type)
        )
        return result.scalars().all()

    @classmethod
    async def delete_template_assignments_for_week(
        cls, db: AsyncSession, start: date, end: date, category: str | None = None,
    ) -> None:
        filters = [
            cls.model.date >= start,
            cls.model.date <= end,
            cls.model.source == "template",
        ]
        if category:
            filters.append(cls.model.category == category)
        await db.execute(
            delete(cls.model).where(and_(*filters))
        )
        await db.flush()

    @classmethod
    async def delete_for_shift(
        cls, db: AsyncSession, dt: date, shift_type: str,
    ) -> list[str]:
        result = await db.execute(
            select(cls.model.id).where(
                and_(cls.model.date == dt, cls.model.shift_type == shift_type)
            )
        )
        ids = list(result.scalars().all())
        if ids:
            await db.execute(
                delete(cls.model).where(cls.model.id.in_(ids))
            )
            await db.flush()
        return ids

    @classmethod
    async def bulk_delete_by_ids(
        cls, db: AsyncSession, ids: list[str],
    ) -> None:
        if not ids:
            return
        await db.execute(
            delete(cls.model).where(cls.model.id.in_(ids))
        )
        await db.flush()

    @classmethod
    async def exists(
        cls, db: AsyncSession, dt: date, shift_type: str, operator_id: str, category: str = "teleop",
    ) -> bool:
        result = await db.execute(
            select(cls.model.id).where(
                and_(
                    cls.model.date == dt,
                    cls.model.shift_type == shift_type,
                    cls.model.operator_id == operator_id,
                    cls.model.category == category,
                )
            ).limit(1)
        )
        return result.scalar_one_or_none() is not None

    @classmethod
    async def exists_cross_category(
        cls, db: AsyncSession, dt: date, shift_type: str, operator_id: str, exclude_category: str,
    ) -> str | None:
        """Check if operator is assigned in another category. Returns that category or None."""
        result = await db.execute(
            select(cls.model.category).where(
                and_(
                    cls.model.date == dt,
                    cls.model.shift_type == shift_type,
                    cls.model.operator_id == operator_id,
                    cls.model.category != exclude_category,
                )
            ).limit(1)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def list_cross_category_conflicts(
        cls, db: AsyncSession, start: date, end: date, category: str,
    ) -> Sequence[ShiftAssignment]:
        """List assignments in OTHER categories for operators also assigned in the given category."""
        subq = (
            select(cls.model.operator_id)
            .where(and_(
                cls.model.date >= start,
                cls.model.date <= end,
                cls.model.category == category,
            ))
            .distinct()
        ).subquery()

        result = await db.execute(
            select(cls.model).where(and_(
                cls.model.date >= start,
                cls.model.date <= end,
                cls.model.category != category,
                cls.model.operator_id.in_(select(subq.c.operator_id)),
            ))
        )
        return result.scalars().all()


class ShiftCollectionLinkRepo(BaseRepository[ShiftCollectionLink]):
    model = ShiftCollectionLink

    @classmethod
    async def list_by_assignment(
        cls, db: AsyncSession, assignment_id: str,
    ) -> Sequence[ShiftCollectionLink]:
        result = await db.execute(
            select(cls.model).where(cls.model.shift_assignment_id == assignment_id)
        )
        return result.scalars().all()

    @classmethod
    async def list_by_assignments(
        cls, db: AsyncSession, assignment_ids: list[str],
    ) -> Sequence[ShiftCollectionLink]:
        if not assignment_ids:
            return []
        result = await db.execute(
            select(cls.model).where(cls.model.shift_assignment_id.in_(assignment_ids))
        )
        return result.scalars().all()

    @classmethod
    async def replace_for_assignment(
        cls, db: AsyncSession, assignment_id: str, collection_ids: list[str], assigned_by: str,
    ) -> Sequence[ShiftCollectionLink]:
        await db.execute(
            delete(cls.model).where(cls.model.shift_assignment_id == assignment_id)
        )
        created = []
        for cid in collection_ids:
            instance = cls.model(
                shift_assignment_id=assignment_id,
                collection_id=cid,
                assigned_by=assigned_by,
            )
            db.add(instance)
            created.append(instance)
        await db.flush()
        for inst in created:
            await db.refresh(inst)
        return created


class ShiftPlanRepo(BaseRepository[ShiftPlan]):
    model = ShiftPlan

    @classmethod
    async def list_for_shift(
        cls, db: AsyncSession, dt: date, shift_type: str, category: str | None = None,
    ) -> Sequence[ShiftPlan]:
        filters = [cls.model.date == dt, cls.model.shift_type == shift_type]
        if category:
            filters.append(cls.model.category == category)
        result = await db.execute(
            select(cls.model).where(and_(*filters))
        )
        return result.scalars().all()

    @classmethod
    async def list_for_week(
        cls, db: AsyncSession, start: date, end: date,
    ) -> Sequence[ShiftPlan]:
        result = await db.execute(
            select(cls.model).where(
                and_(cls.model.date >= start, cls.model.date <= end)
            )
        )
        return result.scalars().all()


class ShiftPlanOperatorRepo(BaseRepository[ShiftPlanOperator]):
    model = ShiftPlanOperator

    @classmethod
    async def list_by_plan(
        cls, db: AsyncSession, shift_plan_id: str,
    ) -> Sequence[ShiftPlanOperator]:
        result = await db.execute(
            select(cls.model).where(cls.model.shift_plan_id == shift_plan_id)
        )
        return result.scalars().all()

    @classmethod
    async def list_by_plans(
        cls, db: AsyncSession, plan_ids: list[str],
    ) -> Sequence[ShiftPlanOperator]:
        if not plan_ids:
            return []
        result = await db.execute(
            select(cls.model).where(cls.model.shift_plan_id.in_(plan_ids))
        )
        return result.scalars().all()

    @classmethod
    async def replace_for_plan(
        cls, db: AsyncSession, shift_plan_id: str, operator_ids: list[str], assigned_by: str,
    ) -> Sequence[ShiftPlanOperator]:
        await db.execute(
            delete(cls.model).where(cls.model.shift_plan_id == shift_plan_id)
        )
        created = []
        for oid in operator_ids:
            instance = cls.model(
                shift_plan_id=shift_plan_id,
                operator_id=oid,
                assigned_by=assigned_by,
            )
            db.add(instance)
            created.append(instance)
        await db.flush()
        for inst in created:
            await db.refresh(inst)
        return created
