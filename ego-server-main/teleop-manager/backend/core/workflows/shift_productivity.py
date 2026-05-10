"""Shift productivity computation — shared across services."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import settings
from core.models import Episode

# Shift time windows (local facility hours)
SHIFT_HOURS: dict[str, tuple[int, int]] = {
    "morning": (8, 16),
    "afternoon": (16, 24),
    "night": (0, 8),
}


def _shift_time_window(dt: date, shift_type: str) -> tuple[datetime, datetime]:
    """Return (start, end) UTC datetimes for a shift slot."""
    tz = ZoneInfo(settings.facility_timezone)
    start_h, end_h = SHIFT_HOURS[shift_type]
    local_start = datetime.combine(dt, time(start_h, 0), tzinfo=tz)
    if end_h == 24:
        local_end = datetime.combine(dt + timedelta(days=1), time(0, 0), tzinfo=tz)
    else:
        local_end = datetime.combine(dt, time(end_h, 0), tzinfo=tz)
    return local_start.astimezone(timezone.utc), local_end.astimezone(timezone.utc)


async def compute_shift_productivity(
    db: AsyncSession,
    dt: date,
    shift_type: str,
    plan_collection_ids: list[str],
    plan_operator_ids: list[str],
) -> dict[str, dict]:
    """Compute per-collection productivity for a shift window.

    Returns {collection_id: {"completed": int, "duration": float}}.
    """
    if not plan_collection_ids:
        return {}

    shift_start, shift_end = _shift_time_window(dt, shift_type)

    filters = [
        Episode.collection_id.in_(plan_collection_ids),
        Episode.status.in_(["completed", "flagged"]),
        Episode.created_at >= shift_start,
        Episode.created_at < shift_end,
    ]
    if plan_operator_ids:
        filters.append(Episode.operator_id.in_(plan_operator_ids))

    result = await db.execute(
        select(
            Episode.collection_id,
            func.count(Episode.id).label("completed"),
            func.coalesce(func.sum(Episode.duration_secs), 0.0).label("duration"),
        )
        .where(and_(*filters))
        .group_by(Episode.collection_id)
    )

    return {
        row.collection_id: {"completed": row.completed, "duration": float(row.duration)}
        for row in result.all()
    }
