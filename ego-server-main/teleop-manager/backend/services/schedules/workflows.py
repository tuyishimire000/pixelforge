"""Shift schedule workflows."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import Date, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import settings
from core.models import Episode, User
from core.repository import (
    QcResultRepo,
    ShiftAssignmentRepo,
    ShiftTemplateEntryRepo,
    ShiftTemplateRepo,
)

# Shift time windows (local facility hours)
SHIFT_HOURS: dict[str, tuple[int, int]] = {
    "morning": (8, 16),
    "afternoon": (16, 24),
    "night": (0, 8),
}


async def apply_template_to_week(
    db: AsyncSession,
    template_id: str,
    week_start: date,
    created_by: str,
    category: str = "teleop",
) -> list:
    if week_start.weekday() != 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="week_start must be a Monday",
        )

    template = await ShiftTemplateRepo.get(db, template_id)
    if not template:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Template not found",
        )

    entries = await ShiftTemplateEntryRepo.list_by_template(db, template_id)
    if not entries:
        return []

    week_end = week_start + timedelta(days=6)

    # Delete existing template-sourced assignments for this week
    await ShiftAssignmentRepo.delete_template_assignments_for_week(db, week_start, week_end, category=category)

    created = []
    skipped_conflicts: list[dict] = []
    for entry in entries:
        assignment_date = week_start + timedelta(days=entry.day_of_week)

        # Skip if manual assignment already exists for same slot
        if await ShiftAssignmentRepo.exists(db, assignment_date, entry.shift_type, entry.operator_id, category=category):
            continue

        # Skip if operator is assigned in another category for this slot
        conflict_cat = await ShiftAssignmentRepo.exists_cross_category(
            db, assignment_date, entry.shift_type, entry.operator_id, category,
        )
        if conflict_cat:
            skipped_conflicts.append({
                "operator_id": entry.operator_id,
                "date": assignment_date,
                "shift_type": entry.shift_type,
                "conflicting_category": conflict_cat,
            })
            continue

        assignment = await ShiftAssignmentRepo.create(
            db,
            date=assignment_date,
            shift_type=entry.shift_type,
            operator_id=entry.operator_id,
            source="template",
            template_id=template_id,
            created_by=created_by,
            category=category,
        )
        created.append(assignment)

    return created, skipped_conflicts


def _shift_time_window(dt: date, shift_type: str) -> tuple[datetime, datetime]:
    """Return (start, end) UTC datetimes for a shift slot.

    Shift hours are interpreted in the facility's local timezone,
    then converted to UTC for database queries.
    """
    tz = ZoneInfo(settings.facility_timezone)
    start_h, end_h = SHIFT_HOURS[shift_type]
    local_start = datetime.combine(dt, time(start_h, 0), tzinfo=tz)
    if end_h == 24:
        local_end = datetime.combine(dt + timedelta(days=1), time(0, 0), tzinfo=tz)
    else:
        local_end = datetime.combine(dt, time(end_h, 0), tzinfo=tz)
    return local_start.astimezone(timezone.utc), local_end.astimezone(timezone.utc)


def get_shift_labels() -> dict[str, dict[str, str]]:
    """Return shift labels with times formatted in the facility timezone."""
    tz = ZoneInfo(settings.facility_timezone)
    # Get a short timezone abbreviation (e.g., "EST", "JST")
    tz_abbr = datetime.now(tz).strftime("%Z")
    labels = {}
    for shift_type, (start_h, end_h) in SHIFT_HOURS.items():
        start_str = f"{start_h % 12 or 12} {'AM' if start_h < 12 else 'PM'}"
        end_h_display = end_h if end_h < 24 else 0
        end_str = f"{end_h_display % 12 or 12} {'AM' if end_h_display < 12 else 'PM'}"
        labels[shift_type] = {
            "label": shift_type.capitalize(),
            "time": f"{start_str} - {end_str} {tz_abbr}",
        }
    return labels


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


async def compute_productivity_analytics(
    db: AsyncSession,
    start_date: date,
    end_date: date,
    category: str = "teleop",
) -> dict:
    """Compute productivity analytics across operators for a date range.

    Returns aggregated data for KPI cards, hourly/daily charts,
    per-operator trends, and prior-period comparison.
    """
    tz = ZoneInfo(settings.facility_timezone)

    # Convert date range to UTC datetimes for episode filtering
    range_start = datetime.combine(start_date, time(0, 0), tzinfo=tz).astimezone(timezone.utc)
    range_end = datetime.combine(end_date + timedelta(days=1), time(0, 0), tzinfo=tz).astimezone(timezone.utc)

    base_filters = [
        Episode.status.in_(["completed", "flagged"]),
        Episode.created_at >= range_start,
        Episode.created_at < range_end,
        Episode.operator_id.isnot(None),
    ]

    # Optionally scope to operators assigned in this category
    assigned_op_ids = await _get_category_operator_ids(db, start_date, end_date, category)
    if assigned_op_ids:
        base_filters.append(Episode.operator_id.in_(assigned_op_ids))

    # 1. Per-operator aggregates
    tz_name = settings.facility_timezone
    op_result = await db.execute(
        select(
            Episode.operator_id,
            User.display_name,
            func.count(Episode.id).label("episode_count"),
            func.coalesce(func.sum(Episode.duration_secs), 0.0).label("total_duration"),
            func.coalesce(func.avg(Episode.duration_secs), 0.0).label("avg_duration"),
        )
        .join(User, User.id == Episode.operator_id)
        .where(and_(*base_filters))
        .group_by(Episode.operator_id, User.display_name)
        .order_by(func.count(Episode.id).desc())
    )
    op_rows = op_result.all()

    # 2. QC enrichment
    operator_ids = [row.operator_id for row in op_rows]
    qc_map = (
        await QcResultRepo.count_approved_rejected_for_operators(db, operator_ids)
        if operator_ids
        else {}
    )

    operators = []
    for row in op_rows:
        approved, rejected = qc_map.get(row.operator_id, (0, 0))
        total_reviewed = approved + rejected
        operators.append({
            "operator_id": row.operator_id,
            "operator_name": row.display_name,
            "episode_count": row.episode_count,
            "total_duration_secs": float(row.total_duration),
            "avg_duration_secs": round(float(row.avg_duration), 2),
            "qc_approved": approved,
            "qc_rejected": rejected,
            "qc_pass_rate": round(approved / total_reviewed, 3) if total_reviewed > 0 else None,
        })

    # 3. Hourly buckets (in facility timezone)
    local_hour = func.extract("hour", func.timezone(tz_name, Episode.created_at))
    hourly_result = await db.execute(
        select(
            local_hour.label("hour"),
            func.count(Episode.id).label("episode_count"),
            func.coalesce(func.sum(Episode.duration_secs), 0.0).label("total_duration"),
        )
        .where(and_(*base_filters))
        .group_by(local_hour)
        .order_by(local_hour)
    )
    hourly = [
        {"hour": int(row.hour), "episode_count": row.episode_count, "total_duration_secs": float(row.total_duration)}
        for row in hourly_result.all()
    ]

    # 4. Daily buckets (in facility timezone)
    local_date = func.cast(func.timezone(tz_name, Episode.created_at), Date)
    daily_result = await db.execute(
        select(
            local_date.label("day"),
            func.count(Episode.id).label("episode_count"),
            func.coalesce(func.sum(Episode.duration_secs), 0.0).label("total_duration"),
        )
        .where(and_(*base_filters))
        .group_by(local_date)
        .order_by(local_date)
    )
    daily = [
        {"date": row.day.isoformat(), "episode_count": row.episode_count, "total_duration_secs": float(row.total_duration)}
        for row in daily_result.all()
    ]

    # 5. Per-operator daily buckets
    op_daily_result = await db.execute(
        select(
            Episode.operator_id,
            User.display_name,
            local_date.label("day"),
            func.count(Episode.id).label("episode_count"),
            func.coalesce(func.sum(Episode.duration_secs), 0.0).label("total_duration"),
        )
        .join(User, User.id == Episode.operator_id)
        .where(and_(*base_filters))
        .group_by(Episode.operator_id, User.display_name, local_date)
        .order_by(local_date)
    )
    operator_daily = [
        {
            "operator_id": row.operator_id,
            "operator_name": row.display_name,
            "date": row.day.isoformat(),
            "episode_count": row.episode_count,
            "total_duration_secs": float(row.total_duration),
        }
        for row in op_daily_result.all()
    ]

    # 6. Prior period comparison (same duration, offset backwards)
    range_days = (end_date - start_date).days + 1
    prior_start = range_start - timedelta(days=range_days)
    prior_end = range_start

    prior_filters = [
        Episode.status.in_(["completed", "flagged"]),
        Episode.created_at >= prior_start,
        Episode.created_at < prior_end,
        Episode.operator_id.isnot(None),
    ]
    if assigned_op_ids:
        prior_filters.append(Episode.operator_id.in_(assigned_op_ids))

    prior_result = await db.execute(
        select(
            func.count(Episode.id).label("episode_count"),
            func.coalesce(func.sum(Episode.duration_secs), 0.0).label("total_duration"),
        )
        .where(and_(*prior_filters))
    )
    prior_row = prior_result.one()

    return {
        "start_date": start_date,
        "end_date": end_date,
        "operators": operators,
        "hourly": hourly,
        "daily": daily,
        "operator_daily": operator_daily,
        "prior_episode_count": prior_row.episode_count,
        "prior_total_duration_secs": float(prior_row.total_duration),
    }


async def _get_category_operator_ids(
    db: AsyncSession,
    start_date: date,
    end_date: date,
    category: str,
) -> list[str] | None:
    """Get operator IDs assigned to shifts in the given category/date range.

    Returns None if no assignments exist (caller should skip filtering).
    """
    from core.domains.shift_schedule.model import ShiftAssignment

    result = await db.execute(
        select(ShiftAssignment.operator_id)
        .where(
            ShiftAssignment.date >= start_date,
            ShiftAssignment.date <= end_date,
            ShiftAssignment.category == category,
        )
        .distinct()
    )
    ids = [row[0] for row in result.all()]
    return ids if ids else None
