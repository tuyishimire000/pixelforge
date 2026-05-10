"""Dashboard aggregation (read-only).

Extracted from api/routers/dashboard.py inline logic.
All functions accept AsyncSession as first parameter.
Read-only -- imports only from core.repository, no sibling feature imports.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from core.repository import (
    CollectionRepo,
    DatasetUploadRepo,
    EpisodeRepo,
    QcResultRepo,
    StationRepo,
    TaskRepo,
    UserRepo,
)


async def get_dashboard_overview(db: AsyncSession) -> dict:
    """Compute dashboard overview with station, task, collection, episode, upload counts."""
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    # Sequential execution: AsyncSession does not support concurrent operations on the same session.
    stations_total = await StationRepo.count_total(db)
    stations_active = await StationRepo.count_active(db)
    tasks_total = await TaskRepo.count_active(db)
    collections_total = await CollectionRepo.count_all(db)
    collections_in_progress = await CollectionRepo.count_in_progress(db)
    episodes_total = await EpisodeRepo.count_all(db)
    episodes_completed = await EpisodeRepo.count_all_completed(db)
    episodes_today = await EpisodeRepo.count_since(db, today_start)
    uploads_pending = await DatasetUploadRepo.count_by_status_global(db, "pending")
    uploads_failed = await DatasetUploadRepo.count_by_status_global(db, "failed")
    users_pending = await UserRepo.count_pending(db)

    return {
        "stations": {"total": stations_total, "active": stations_active},
        "tasks": {"total": tasks_total},
        "collections": {"total": collections_total, "in_progress": collections_in_progress},
        "episodes": {
            "total": episodes_total,
            "completed": episodes_completed,
            "today": episodes_today,
        },
        "uploads": {"pending": uploads_pending, "failed": uploads_failed},
        "users": {"pending": users_pending},
    }


async def get_activity_feed(
    db: AsyncSession,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Cross-entity activity feed. Merges recent events from multiple tables."""
    events: list[dict] = []

    # Recent episodes
    recent_episodes = await EpisodeRepo.list_recent(db, limit=20)
    for ep in recent_episodes:
        events.append({
            "id": ep.id,
            "event_type": "episode_recorded",
            "message": f"Episode {ep.episode_index} recorded",
            "entity_type": "episode",
            "entity_id": ep.id,
            "created_at": ep.created_at,
        })

    # Recent collection status changes (non-draft)
    recent_collections = await CollectionRepo.list_recent_non_draft(db, limit=20)
    for col in recent_collections:
        events.append({
            "id": col.id,
            "event_type": f"collection_{col.status}",
            "message": f"Collection '{col.name or col.id}' is {col.status}",
            "entity_type": "collection",
            "entity_id": col.id,
            "created_at": col.created_at,
        })

    # Recent upload completions/failures
    recent_uploads = await DatasetUploadRepo.list_recent_by_statuses(
        db, ["completed", "failed"], limit=20
    )
    for up in recent_uploads:
        ts = up.completed_at or up.created_at
        events.append({
            "id": up.id,
            "event_type": f"upload_{up.status}",
            "message": f"Upload {up.status}" + (f": {up.error_message}" if up.error_message else ""),
            "entity_type": "upload",
            "entity_id": up.id,
            "created_at": ts,
        })

    # Recent station registrations
    stations = await StationRepo.list_recently_registered(db, limit=20)
    for st in stations:
        events.append({
            "id": st.id,
            "event_type": "station_registered",
            "message": f"Station '{st.name}' registered",
            "entity_type": "station",
            "entity_id": st.id,
            "created_at": st.registered_at,
        })

    # Recent pending user registrations
    pending_users = await UserRepo.list_pending_recent(db, limit=20)
    for u in pending_users:
        events.append({
            "id": u.id,
            "event_type": "user_registered",
            "message": f"User '{u.display_name}' awaiting approval",
            "entity_type": "user",
            "entity_id": u.id,
            "created_at": u.created_at,
        })

    # Sort by created_at descending, apply offset/limit
    events.sort(key=lambda e: e["created_at"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return events[offset: offset + limit]


async def get_admin_summary(db: AsyncSession) -> dict:
    """Rich admin dashboard summary with QC, collections, station health, leaderboard, alerts."""
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today_start - timedelta(days=today_start.weekday())  # Monday
    heartbeat_cutoff = now - timedelta(seconds=15)

    # Sequential execution: AsyncSession does not support concurrent operations on the same session.
    qc_status_counts = await QcResultRepo.count_by_status(db)
    top_cols_rows = await CollectionRepo.get_top_in_progress_with_task(db, limit=5)
    station_rows = await StationRepo.get_health_rows(db)
    episodes_this_week = await EpisodeRepo.count_since(db, week_start)
    lb_rows = await EpisodeRepo.get_leaderboard(db, since=week_start, limit=5)
    users_pending = await UserRepo.count_pending(db)
    uploads_failed = await DatasetUploadRepo.count_by_status_global(db, "failed")
    recently_completed_count = await CollectionRepo.count_recently_completed(
        db, now - timedelta(hours=24)
    )
    recent_completed_rows = await CollectionRepo.get_recently_completed_with_task(db, limit=10)

    # -- Batch 2: leaderboard QC counts depend on lb_rows --
    lb_operator_ids = [row.operator_id for row in lb_rows]
    qc_counts_map = (
        await QcResultRepo.count_approved_rejected_for_operators(db, lb_operator_ids)
        if lb_operator_ids
        else {}
    )

    # -- QC Summary --
    qc_needs_review = qc_status_counts.get("needs_review", 0)
    qc_flagged = qc_status_counts.get("flagged", 0)
    qc_approved = qc_status_counts.get("approved", 0)
    qc_rejected = qc_status_counts.get("rejected", 0)
    human_reviewed = qc_approved + qc_rejected
    pass_rate = round(qc_approved / human_reviewed, 3) if human_reviewed > 0 else None

    qc_summary = {
        "needs_review": qc_needs_review,
        "flagged": qc_flagged,
        "human_reviewed": human_reviewed,
        "pass_rate": pass_rate,
    }

    # -- Top Collections --
    top_collections = []
    for row in top_cols_rows:
        completed = int(row.completed_episodes)
        pct = round(completed / row.target_episodes * 100, 1) if row.target_episodes > 0 else 0
        top_collections.append({
            "id": row.id,
            "name": row.name or f"Collection {row.id[:8]}",
            "task_name": row.task_name,
            "completed_episodes": completed,
            "target_episodes": row.target_episodes,
            "progress_pct": pct,
        })

    # -- Station Health --
    sh = {"online": 0, "idle": 0, "error": 0, "offline": 0, "pending_approval": 0}
    for row in station_rows:
        if row.approval_status == "pending":
            sh["pending_approval"] += 1
            continue
        if row.approval_status != "approved":
            sh["offline"] += 1
            continue
        if not row.last_heartbeat or row.last_heartbeat < heartbeat_cutoff:
            sh["offline"] += 1
        elif row.status == "active" or row.status == "recording":
            sh["online"] += 1
        elif row.status == "idle":
            sh["idle"] += 1
        elif row.status == "error":
            sh["error"] += 1
        else:
            sh["offline"] += 1

    # -- Operator Leaderboard --
    leaderboard = []
    for row in lb_rows:
        op_approved, op_rejected = qc_counts_map.get(row.operator_id, (0, 0))
        op_total = op_approved + op_rejected
        op_rate = round(op_approved / op_total, 3) if op_total > 0 else None
        leaderboard.append({
            "user_id": row.operator_id,
            "display_name": row.display_name,
            "episodes_this_week": row.episodes_this_week,
            "qc_pass_rate": op_rate,
        })

    # -- Alerts --
    alerts = []
    if users_pending > 0:
        alerts.append({
            "type": "users_pending",
            "message": f"{users_pending} user{'s' if users_pending != 1 else ''} pending approval",
            "count": users_pending,
            "link": "/users?filter=pending",
        })

    if uploads_failed > 0:
        alerts.append({
            "type": "uploads_failed",
            "message": f"{uploads_failed} upload{'s' if uploads_failed != 1 else ''} failed",
            "count": uploads_failed,
            "link": "/uploads",
        })

    if qc_flagged > 0:
        alerts.append({
            "type": "episodes_flagged",
            "message": f"{qc_flagged} episode{'s' if qc_flagged != 1 else ''} flagged for review",
            "count": qc_flagged,
            "link": "/qc",
        })

    stations_pending = sh["pending_approval"]
    if stations_pending > 0:
        alerts.append({
            "type": "stations_pending",
            "message": f"{stations_pending} station{'s' if stations_pending != 1 else ''} pending approval",
            "count": stations_pending,
            "link": "/stations",
        })

    if recently_completed_count > 0:
        alerts.append({
            "type": "collections_completed",
            "message": f"{recently_completed_count} collection{'s' if recently_completed_count != 1 else ''} completed in last 24h",
            "count": recently_completed_count,
            "link": "/collections?status=completed",
        })

    # -- Recently completed collections --
    recently_completed_list = []
    for row in recent_completed_rows:
        recently_completed_list.append({
            "id": row.id,
            "name": row.name or f"Collection {row.id[:8]}",
            "task_name": row.task_name,
            "completed_episodes": int(row.completed_episodes),
            "target_episodes": row.target_episodes,
            "completed_at": row.updated_at.isoformat() if row.updated_at else None,
        })

    return {
        "qc_summary": qc_summary,
        "top_collections": top_collections,
        "station_health": sh,
        "episodes_this_week": episodes_this_week,
        "operator_leaderboard": leaderboard,
        "alerts": alerts,
        "recently_completed": recently_completed_list,
    }
