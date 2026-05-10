"""Tasks service routes: CRUD, config auditing, dataset aggregation, QC distribution, reviewer management."""
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, require_role, require_worker_secret
from core.models import User
from core.schemas.robot_config import RobotConfig, StationHardwareConfig
from core.domains.task.schema import (
    AssignmentConfig,
    CollectionStats,
    EpisodeStats,
    QcStats,
    TaskCreate,
    TaskStatsResponse,
    TaskUpdate,
    TaskResponse,
)
from core.domains.task_dataset.schema import AggregateRequest, TaskDatasetListItem, TaskDatasetResponse
from core.rules.compatibility import check_compatibility
from core.domains.config_change.utils import log_config_change
from core.services.work_distribution import (
    DistributableItem,
    distribute_round_robin,
    get_assignee_names,
)
from services.tasks.workflows import (
    ANNOTATOR_SENTINEL_NAME,
    distribute_qc,
    get_assignee_ids,
    get_or_create_sentinel,
    get_task_stats,
    require_task_labels,
    sentinel_name_for_task,
    trigger_aggregation,
    trigger_auto_pipeline,
)
from core.models import AnnotationAssignment, Episode, EnsembleRun, QcResult, TaskCollection
from core.repository import (
    AnnotationAssignmentRepo,
    CollectionOperatorRepo,
    CollectionRepo,
    ConfigChangeRepo,
    StationRepo,
    TaskDatasetRepo,
    TaskRepo,
    UserRepo,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["tasks"])


@router.get("", response_model=list[TaskResponse])
async def list_tasks(
    include_archived: bool = False,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return await TaskRepo.list_active(db, include_archived=include_archived)


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task(
    body: TaskCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    task = await TaskRepo.create(db, **body.model_dump(), created_by=user.id)
    await db.commit()
    await db.refresh(task)
    return task


@router.get("/datasets", response_model=list[TaskDatasetListItem])
async def list_all_datasets(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """List all active tasks with their latest dataset (if any)."""
    from core.domains.task.model import Task
    from core.domains.task_dataset.model import TaskDataset

    # Subquery: latest dataset per task
    latest = (
        select(
            TaskDataset.task_id,
            func.max(TaskDataset.created_at).label("max_created"),
        )
        .group_by(TaskDataset.task_id)
        .subquery()
    )

    result = await db.execute(
        select(Task, TaskDataset)
        .outerjoin(latest, Task.id == latest.c.task_id)
        .outerjoin(
            TaskDataset,
            (TaskDataset.task_id == latest.c.task_id)
            & (TaskDataset.created_at == latest.c.max_created),
        )
        .where(Task.is_archived.is_(False))
        .order_by(Task.name)
    )

    items: list[TaskDatasetListItem] = []
    for task, td in result.all():
        item = TaskDatasetListItem(task_id=task.id, task_name=task.name)
        if td is not None:
            item.id = td.id
            item.s3_prefix = td.s3_prefix
            item.status = td.status
            item.total_episodes = td.total_episodes
            item.total_frames = td.total_frames
            item.total_duration_secs = td.total_duration_secs
            item.total_bytes = td.total_bytes
            item.qc_filter_used = td.qc_filter_used
            item.skipped_episodes = td.skipped_episodes
            item.error_message = td.error_message
            item.is_showcase = td.is_showcase
            item.version = td.version
            item.created_at = td.created_at
            item.last_synced_at = td.last_synced_at
        items.append(item)
    return items


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return task


@router.get("/{task_id}/compatibility/{station_id}", response_model=list[dict])
async def check_task_station_compatibility(
    task_id: str,
    station_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Check compatibility between a task's robot config and a station's hardware config."""
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    station = await StationRepo.get(db, station_id)
    if station is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")

    if not task.robot_config or not isinstance(task.robot_config, dict) or task.robot_config.get("schema_version") != 1:
        return []
    if not station.hardware_config or not isinstance(station.hardware_config, dict) or station.hardware_config.get("schema_version") != 1:
        return []

    try:
        task_cfg = RobotConfig.model_validate(task.robot_config)
        station_cfg = StationHardwareConfig.model_validate(station.hardware_config)
    except Exception:
        return []

    warnings = check_compatibility(task_cfg, station_cfg)
    return [w.model_dump() for w in warnings]


@router.get("/{task_id}/stats", response_model=TaskStatsResponse)
async def get_task_stats_endpoint(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    try:
        stats = await get_task_stats(db, task_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    collection_stats = CollectionStats(**stats["collections"])

    if "episodes" not in stats:
        return TaskStatsResponse(collections=collection_stats)

    episode_stats = EpisodeStats(**stats["episodes"])
    qc_stats = QcStats(**stats["qc"])

    return TaskStatsResponse(
        collections=collection_stats,
        episodes=episode_stats,
        qc=qc_stats,
        operators=stats["operators"],
        stations=stats["stations"],
        total_duration_secs=stats["total_duration_secs"],
    )


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def archive_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    result = await TaskRepo.update(db, task_id, is_archived=True)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    await db.commit()


@router.post("/{task_id}/restore", status_code=status.HTTP_204_NO_CONTENT)
async def restore_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if not task.is_archived:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Task is not archived")
    result = await TaskRepo.update(db, task_id, is_archived=False)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    await db.commit()


@router.patch("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: str,
    body: TaskUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if task.is_archived:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cannot update an archived task")

    old_config = task.robot_config.copy() if task.robot_config else None
    updates = body.model_dump(exclude_unset=True)
    updated = await TaskRepo.update(db, task_id, **updates)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    if "robot_config" in updates:
        await log_config_change(db, "task", task_id, old_config, updated.robot_config, changed_by=_user.id)

    await db.commit()
    return updated


@router.get("/{task_id}/config-history")
async def get_task_config_history(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    changes = await ConfigChangeRepo.list_by_entity(db, "task", task_id)
    return [
        {
            "id": c.id,
            "changed_by": c.changed_by,
            "change_summary": c.change_summary,
            "created_at": c.created_at.isoformat(),
        }
        for c in changes
    ]


# ---------------------------------------------------------------------------
# Dataset aggregation
# ---------------------------------------------------------------------------


@router.post("/{task_id}/aggregate", response_model=TaskDatasetResponse, status_code=status.HTTP_201_CREATED)
async def aggregate_dataset(
    task_id: str,
    body: AggregateRequest | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Trigger dataset aggregation for a task. Returns immediately with a building record."""
    if body is None:
        body = AggregateRequest()

    try:
        td = await trigger_aggregation(
            db,
            task_id=task_id,
            collection_ids=body.collection_ids,
            qc_filter=body.qc_filter,
        )
    except ValueError as e:
        msg = str(e)
        if "not found" in msg.lower():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=msg)
        if "already in progress" in msg.lower():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)

    return td


@router.get("/{task_id}/dataset", response_model=TaskDatasetResponse)
async def get_task_dataset(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    td = await TaskDatasetRepo.get_latest_by_task(db, task_id)
    if td is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No dataset found for this task")
    return td


@router.get("/{task_id}/dataset/{dataset_id}", response_model=TaskDatasetResponse)
async def get_task_dataset_by_id(
    task_id: str,
    dataset_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    td = await TaskDatasetRepo.get(db, dataset_id)
    if td is None or td.task_id != task_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    return td


# ---------------------------------------------------------------------------
# Dataset showcase toggle
# ---------------------------------------------------------------------------


@router.patch("/{task_id}/dataset/{dataset_id}", response_model=TaskDatasetResponse)
async def update_task_dataset(
    task_id: str,
    dataset_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Update a task dataset (e.g. toggle is_showcase)."""
    td = await TaskDatasetRepo.get(db, dataset_id)
    if td is None or td.task_id != task_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")

    allowed_fields = {"is_showcase"}
    kwargs = {field: value for field, value in body.items() if field in allowed_fields}
    if not kwargs:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No valid fields to update")

    updated = await TaskDatasetRepo.update(db, dataset_id, **kwargs)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    await db.commit()
    return updated


@router.delete("/{task_id}/dataset/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task_dataset(
    task_id: str,
    dataset_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Delete a task dataset record."""
    td = await TaskDatasetRepo.get(db, dataset_id)
    if td is None or td.task_id != task_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    if td.status in ("building", "syncing"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot delete while sync is in progress")
    await db.delete(td)
    await db.commit()


# ---------------------------------------------------------------------------
# Internal endpoints (worker coordination)
# ---------------------------------------------------------------------------


@router.get("/internal/aggregation-jobs")
async def list_aggregation_jobs(
    status_filter: str = "queued",
    limit: int = 5,
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(require_worker_secret),
):
    datasets = await TaskDatasetRepo.list_by_status(db, status_filter, limit=limit)
    return {
        "jobs": [
            {
                "id": td.id,
                "task_id": td.task_id,
                "status": td.status,
                "source_collection_ids": td.source_collection_ids,
                "qc_filter_used": td.qc_filter_used,
                "created_at": td.created_at.isoformat() if td.created_at else None,
            }
            for td in datasets
        ]
    }


@router.patch("/internal/aggregation-jobs/{td_id}")
async def update_aggregation_job(
    td_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(require_worker_secret),
):
    td = await TaskDatasetRepo.get(db, td_id)
    if td is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task dataset not found")

    allowed_fields = {"status", "error_message", "progress", "total_episodes", "total_frames",
                      "total_duration_secs", "total_bytes", "s3_bucket", "s3_prefix", "skipped_episodes"}
    kwargs = {field: value for field, value in body.items() if field in allowed_fields}

    if body.get("status") == "completed" and td.completed_at is None:
        from datetime import datetime, timezone
        kwargs["completed_at"] = datetime.now(timezone.utc)

    updated = await TaskDatasetRepo.update(db, td_id, **kwargs)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task dataset not found")

    await db.commit()
    return {"id": updated.id, "status": updated.status}


# ---- QC Batch Distribution ----


@router.post("/{task_id}/distribute-qc")
async def distribute_qc_endpoint(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Distribute unassigned QC results to reviewers for a qc_review task."""
    try:
        result = await distribute_qc(db, task_id=task_id, distributor_id=user.id)
    except ValueError as e:
        msg = str(e)
        if "not found" in msg.lower():
            raise HTTPException(status_code=404, detail=msg)
        raise HTTPException(status_code=400, detail=msg)

    await db.commit()
    return result


# ---- QC Reviewer Management ----

QC_SENTINEL_NAME = "__qc_reviewers__"


async def _get_qc_task(task_id: str, db: AsyncSession):
    """Fetch a task and verify it's a qc_review task."""
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.task_type != "qc_review":
        raise HTTPException(status_code=400, detail="Task is not a QC review task")
    return task


@router.get("/{task_id}/reviewers")
async def get_task_reviewers(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Return current reviewers for a QC review task with per-reviewer assignment stats."""
    await _get_qc_task(task_id, db)

    from core.repository import QcAssignmentRepo

    sentinel = await CollectionRepo.get_sentinel(db, task_id, QC_SENTINEL_NAME)
    if sentinel is None:
        return {"reviewers": []}

    reviewer_ids = await CollectionOperatorRepo.list_operator_ids(db, sentinel.id)
    if not reviewer_ids:
        return {"reviewers": []}

    users = await UserRepo.list_by_ids(db, reviewer_ids)
    user_map = {u.id: u for u in users}
    stats_map = await QcAssignmentRepo.get_reviewer_stats(db, sentinel.id)

    reviewers = []
    for rid in reviewer_ids:
        u = user_map.get(rid)
        s = stats_map.get(rid, {"assigned": 0, "reviewed": 0})
        reviewers.append({
            "id": rid,
            "display_name": u.display_name if u else rid,
            "email": u.email if u else "",
            "assigned_count": s["assigned"],
            "reviewed_count": s["reviewed"],
        })

    return {"reviewers": reviewers}


@router.put("/{task_id}/reviewers")
async def set_task_reviewers(
    task_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Set the reviewer list for a QC review task."""
    await _get_qc_task(task_id, db)

    reviewer_ids = body.get("reviewer_ids", [])
    if not isinstance(reviewer_ids, list):
        raise HTTPException(status_code=422, detail="reviewer_ids must be a list")

    sentinel = await get_or_create_sentinel(db, task_id)
    await CollectionOperatorRepo.replace_for_collection(db, sentinel.id, reviewer_ids)

    await db.commit()
    return {"detail": f"Set {len(reviewer_ids)} reviewer(s) for task {task_id}"}


@router.delete("/{task_id}/reviewers/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_task_reviewer(
    task_id: str,
    user_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Remove a single reviewer from a QC review task."""
    await _get_qc_task(task_id, db)

    sentinel = await CollectionRepo.get_sentinel(db, task_id, QC_SENTINEL_NAME)
    if sentinel is None:
        raise HTTPException(status_code=404, detail="No reviewers collection found")

    rowcount = await CollectionOperatorRepo.delete_one(db, sentinel.id, user_id)
    if rowcount == 0:
        raise HTTPException(status_code=404, detail="Reviewer not found")

    await db.commit()


# ---------------------------------------------------------------------------
# Assignment configuration
# ---------------------------------------------------------------------------


@router.get("/{task_id}/assignment-config")
async def get_assignment_config(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get assignment configuration for a task."""
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    config = task.assignment_config or {}
    validated = AssignmentConfig(**config)
    return validated.model_dump()


@router.patch("/{task_id}/assignment-config")
async def update_assignment_config(
    task_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Update assignment configuration for a task.

    Validates against AssignmentConfig schema. Merges with existing config.
    """
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    existing = task.assignment_config or {}
    merged = {**existing, **body}

    try:
        validated = AssignmentConfig(**merged)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid assignment config: {e}")

    task.assignment_config = validated.model_dump()
    await db.commit()
    await db.refresh(task)
    return validated.model_dump()


# ---------------------------------------------------------------------------
# Unified assignee pool management
# ---------------------------------------------------------------------------


@router.get("/{task_id}/assignees")
async def get_task_assignees(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get the assignee pool for any task type with per-annotator stats.

    For qc_review tasks, returns QC reviewers.
    For other tasks, returns annotators with annotation assignment counts.
    """
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    s_name = sentinel_name_for_task(task)
    assignee_id_list = await get_assignee_ids(db, task_id, s_name)

    if not assignee_id_list:
        return {"assignees": []}

    users_result = await db.execute(
        select(User).where(User.id.in_(assignee_id_list))
    )
    users = {u.id: u for u in users_result.scalars().all()}

    # Get per-assignee annotation stats for this task
    stats: dict[str, dict] = {}
    if task.task_type != "qc_review":
        stats_result = await db.execute(
            select(
                AnnotationAssignment.annotator_id,
                AnnotationAssignment.status,
                func.count(AnnotationAssignment.id).label("count"),
            )
            .where(AnnotationAssignment.task_id == task_id)
            .group_by(AnnotationAssignment.annotator_id, AnnotationAssignment.status)
        )
        for row in stats_result.all():
            if row.annotator_id not in stats:
                stats[row.annotator_id] = {}
            stats[row.annotator_id][row.status] = row.count

    assignees = []
    for aid in assignee_id_list:
        u = users.get(aid)
        s = stats.get(aid, {})
        total = sum(s.values())
        assignees.append({
            "id": aid,
            "display_name": u.display_name if u else aid,
            "email": u.email if u else "",
            "role": u.role if u else "",
            "total_assigned": total,
            "completed_count": s.get("verified", 0),
            "in_progress_count": s.get("in_progress", 0) + s.get("assigned", 0),
        })

    return {"assignees": assignees}


@router.put("/{task_id}/assignees")
async def set_task_assignees(
    task_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Set the assignee pool for any task type (idempotent PUT-style replacement).

    Body: { "assignee_ids": ["user-id-1", "user-id-2"] }
    """
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    assignee_ids = body.get("assignee_ids", [])
    if not isinstance(assignee_ids, list):
        raise HTTPException(status_code=422, detail="assignee_ids must be a list")

    s_name = sentinel_name_for_task(task)
    sentinel = await get_or_create_sentinel(db, task_id, s_name)
    await CollectionOperatorRepo.replace_for_collection(db, sentinel.id, assignee_ids)

    await db.commit()
    return {"detail": f"Set {len(assignee_ids)} assignee(s) for task {task_id}"}


# ---------------------------------------------------------------------------
# Annotation distribution
# ---------------------------------------------------------------------------


@router.post("/{task_id}/distribute-annotations")
async def distribute_task_annotations(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Auto-find QC-approved episodes without active annotation assignments
    and distribute them to the task's annotator pool.
    """
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    try:
        await require_task_labels(db, task_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    # Get annotator pool
    annotator_ids = await get_assignee_ids(db, task_id, ANNOTATOR_SENTINEL_NAME)
    if not annotator_ids:
        raise HTTPException(
            status_code=400,
            detail="No annotators assigned. Add annotators first.",
        )

    # Read assignment config
    ac = None
    if task.assignment_config:
        ac = AssignmentConfig(**task.assignment_config)

    prevent_self_review = ac.self_review_prevention if ac else True
    max_concurrent = ac.max_concurrent_per_user if ac else None

    # Pre-load existing active assignment counts for balancing
    existing_counts: dict[str, int] = {}
    for aid in annotator_ids:
        existing_counts[aid] = await AnnotationAssignmentRepo.count_active_for_annotator(db, aid)

    # Find QC-approved episodes without active annotation assignments
    ep_query = (
        select(Episode)
        .join(TaskCollection, Episode.collection_id == TaskCollection.id)
        .join(QcResult, QcResult.episode_id == Episode.id)
        .outerjoin(
            AnnotationAssignment,
            (AnnotationAssignment.episode_id == Episode.id)
            & (AnnotationAssignment.status.notin_(("verified", "rejected"))),
        )
        .where(
            TaskCollection.task_id == task_id,
            or_(
                TaskCollection.name.is_(None),
                TaskCollection.name.notin_(("__qc_reviewers__", "__annotators__")),
            ),
            QcResult.status == "approved",
            AnnotationAssignment.id.is_(None),
        )
    )
    ep_result = await db.execute(ep_query)
    episodes = ep_result.scalars().all()

    if not episodes:
        return {
            "total_distributed": 0,
            "total_unassignable": 0,
            "assignments": [],
            "message": "No eligible episodes to distribute.",
        }

    items = [
        DistributableItem(id=ep.id, operator_id=ep.operator_id)
        for ep in episodes
    ]

    dist_result = distribute_round_robin(
        items=items,
        assignee_ids=annotator_ids,
        existing_counts=existing_counts,
        prevent_self_review=prevent_self_review,
        max_concurrent_per_user=max_concurrent,
    )

    # Create AnnotationAssignment records
    distributed_episode_ids = []
    for assignment in dist_result.assignments:
        db.add(AnnotationAssignment(
            episode_id=assignment.item_id,
            task_id=task_id,
            annotator_id=assignment.assignee_id,
            status="assigned",
            assigned_by=user.id,
        ))
        distributed_episode_ids.append(assignment.item_id)

    await db.commit()

    # Trigger auto_pipeline if enabled
    if dist_result.total_distributed > 0 and ac and ac.auto_pipeline:
        await trigger_auto_pipeline(db, distributed_episode_ids, user.id)

    name_map = await get_assignee_names(db, annotator_ids)
    annotator_info = [
        {
            "annotator_id": aid,
            "annotator_name": name_map.get(aid, aid),
            "assigned_count": count,
        }
        for aid, count in dist_result.per_assignee.items()
    ]

    return {
        "total_distributed": dist_result.total_distributed,
        "total_unassignable": dist_result.total_unassignable,
        "assignments": annotator_info,
    }


# ---------------------------------------------------------------------------
# Pipeline episodes & run
# ---------------------------------------------------------------------------


@router.get("/{task_id}/pipeline-episodes")
async def get_pipeline_episodes(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get QC-approved episodes for a task with their latest ensemble run status."""
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    # Get QC-approved episodes for this task (exclude sentinels)
    ep_query = (
        select(Episode, TaskCollection.name.label("collection_name"))
        .join(TaskCollection, Episode.collection_id == TaskCollection.id)
        .join(QcResult, QcResult.episode_id == Episode.id)
        .where(
            TaskCollection.task_id == task_id,
            or_(
                TaskCollection.name.is_(None),
                TaskCollection.name.notin_(("__qc_reviewers__", "__annotators__")),
            ),
            QcResult.status == "approved",
        )
        .order_by(Episode.episode_index.asc())
    )
    ep_result = await db.execute(ep_query)
    rows = ep_result.all()

    if not rows:
        return {"episodes": [], "available_cameras": []}

    episode_ids = [ep.id for ep, _ in rows]

    # Get latest ensemble run per episode via subquery
    latest_run_subq = (
        select(
            EnsembleRun.episode_id,
            func.max(EnsembleRun.created_at).label("latest_created"),
        )
        .where(EnsembleRun.episode_id.in_(episode_ids))
        .group_by(EnsembleRun.episode_id)
        .subquery()
    )

    runs_result = await db.execute(
        select(EnsembleRun)
        .join(
            latest_run_subq,
            (EnsembleRun.episode_id == latest_run_subq.c.episode_id)
            & (EnsembleRun.created_at == latest_run_subq.c.latest_created),
        )
    )
    run_map: dict[str, dict] = {}
    for run in runs_result.scalars().all():
        run_map[run.episode_id] = {
            "run_id": run.id,
            "status": run.status,
            "error_message": run.error_message,
            "total_cost": run.total_cost,
            "started_at": run.started_at.isoformat() if run.started_at else None,
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            "created_at": run.created_at.isoformat() if run.created_at else None,
        }

    episodes_out = []
    available_cameras: set[str] = set()
    for ep, collection_name in rows:
        run_info = run_map.get(ep.id)
        camera_names = sorted((ep.video_paths or {}).keys())
        available_cameras.update(camera_names)
        episodes_out.append({
            "id": ep.id,
            "episode_index": ep.episode_index,
            "collection_name": collection_name,
            "camera_names": camera_names,
            "pipeline_run": run_info,
        })

    return {"episodes": episodes_out, "available_cameras": sorted(available_cameras)}


@router.post("/{task_id}/run-pipeline")
async def run_task_pipeline(
    task_id: str,
    body: dict | None = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Trigger ensemble pipeline for QC-approved episodes in a task.

    If body contains episode_ids, only runs pipeline for those specific episodes.
    Otherwise, auto-finds all eligible episodes (QC-approved, no active run).
    """
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    try:
        await require_task_labels(db, task_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    selected_ids = (body or {}).get("episode_ids")
    config_override = (body or {}).get("config")

    if selected_ids:
        # Validate selected episodes belong to this task and are QC-approved
        ep_query = (
            select(Episode)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .join(QcResult, QcResult.episode_id == Episode.id)
            .where(
                TaskCollection.task_id == task_id,
                QcResult.status == "approved",
                Episode.id.in_(selected_ids),
            )
        )
        ep_result = await db.execute(ep_query)
        episodes = ep_result.scalars().all()
    else:
        # Auto-find: QC-approved episodes without existing active ensemble runs
        ep_query = (
            select(Episode)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .join(QcResult, QcResult.episode_id == Episode.id)
            .outerjoin(
                EnsembleRun,
                (EnsembleRun.episode_id == Episode.id)
                & (EnsembleRun.status.in_(("pending", "running", "completed"))),
            )
            .where(
                TaskCollection.task_id == task_id,
                or_(
                    TaskCollection.name.is_(None),
                    TaskCollection.name.notin_(("__qc_reviewers__", "__annotators__")),
                ),
                QcResult.status == "approved",
                EnsembleRun.id.is_(None),
            )
        )
        ep_result = await db.execute(ep_query)
        episodes = ep_result.scalars().all()

    if not episodes:
        return {
            "triggered": 0,
            "episode_ids": [],
            "message": "No eligible episodes for pipeline.",
        }

    episode_ids = [ep.id for ep in episodes]
    await trigger_auto_pipeline(db, episode_ids, user.id, config_override=config_override)

    return {
        "triggered": len(episode_ids),
        "episode_ids": episode_ids,
    }
