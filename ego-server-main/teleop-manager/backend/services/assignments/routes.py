"""Assignments service routes: annotation assignment CRUD, round-robin distribution, annotator queue, manager review."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, require_role
from core.models import AnnotationAssignment, User
from core.domains.annotation.schema import (
    AnnotationAssignmentCreate,
    AnnotationAssignmentResponse,
    AnnotationAssignmentUpdate,
    AnnotatorQueueGroup,
    AnnotatorQueueItem,
    DistributeRequest,
    DistributeResponse,
)
from services.assignments.workflows import (
    distribute_episodes,
    get_annotator_stats,
    get_my_queue,
    get_review_queue,
    reassign_episode,
    update_assignment_status,
)
from core.repository import (
    AnnotationAssignmentRepo,
    EpisodeRepo,
    TaskRepo,
    UserRepo,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["assignments"])


# ---- Round-robin distribution ----


@router.post("/distribute", response_model=DistributeResponse)
async def distribute_episodes_endpoint(
    body: DistributeRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Round-robin distribute episodes to annotators with min-count balancing."""
    try:
        result = await distribute_episodes(
            db,
            episode_ids=body.episode_ids,
            annotator_ids=body.annotator_ids,
            assigned_by=user.id,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    await db.commit()

    return DistributeResponse(
        total_distributed=result["total_distributed"],
        assignments=result["assignments"],
    )


# ---- Single assignment CRUD ----


@router.post("", response_model=AnnotationAssignmentResponse, status_code=status.HTTP_201_CREATED)
async def create_assignment(
    body: AnnotationAssignmentCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Create a single annotation assignment."""
    # Check for existing active assignment
    existing = await AnnotationAssignmentRepo.get_active_for_episode(db, body.episode_id)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An active assignment already exists for this episode",
        )

    assignment = await AnnotationAssignmentRepo.create(
        db,
        episode_id=body.episode_id,
        task_id=body.task_id,
        annotator_id=body.annotator_id,
        status="assigned",
        assigned_by=user.id,
    )
    await db.commit()
    return assignment


@router.get("", response_model=list[AnnotationAssignmentResponse])
async def list_assignments(
    task_id: str | None = Query(None),
    annotator_id: str | None = Query(None),
    assignment_status: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """List assignments with optional filters and pagination."""
    assignments = await AnnotationAssignmentRepo.list_filtered(
        db,
        task_id=task_id,
        annotator_id=annotator_id,
        status=assignment_status,
        page=page,
        per_page=per_page,
    )

    # Batch-load related entities to avoid N+1 queries
    ep_ids = list({a.episode_id for a in assignments})
    task_ids = list({a.task_id for a in assignments})
    user_ids = list({a.annotator_id for a in assignments})

    episodes = {e.id: e for e in await EpisodeRepo.list_by_ids(db, ep_ids)} if ep_ids else {}
    tasks = {t.id: t for t in await TaskRepo.list_by_ids(db, task_ids)} if task_ids else {}
    users = {u.id: u for u in await UserRepo.list_by_ids(db, user_ids)} if user_ids else {}

    enriched = []
    for a in assignments:
        data = {c.key: getattr(a, c.key) for c in AnnotationAssignment.__table__.columns}
        ep = episodes.get(a.episode_id)
        data["episode_index"] = ep.episode_index if ep else None
        data["task_name"] = tasks.get(a.task_id, None) and tasks[a.task_id].name
        data["annotator_name"] = users.get(a.annotator_id, None) and users[a.annotator_id].display_name
        enriched.append(data)

    return enriched


# ---- Annotator queue ----


@router.get("/my/queue", response_model=list[AnnotatorQueueGroup])
async def my_queue(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Get the annotator's personal queue grouped by task with per-task progress."""
    queue_groups = await get_my_queue(db, user.id)

    # Convert dicts to schema objects
    result = []
    for group_data in queue_groups:
        items = [AnnotatorQueueItem(**item) for item in group_data["items"]]
        result.append(
            AnnotatorQueueGroup(
                task_id=group_data["task_id"],
                task_name=group_data["task_name"],
                total=group_data["total"],
                done=group_data["done"],
                items=items,
            )
        )
    return result


@router.get("/my/next/{task_id}", response_model=AnnotationAssignmentResponse)
async def my_next_assignment(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Get the next unfinished assignment for the annotator in a specific task."""
    assignment = await AnnotationAssignmentRepo.get_next_for_annotator(db, user.id, task_id)
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No more assignments in this task",
        )
    return assignment


# ---- Status updates ----


@router.patch("/{assignment_id}", response_model=AnnotationAssignmentResponse)
async def update_assignment_status_endpoint(
    assignment_id: str,
    body: AnnotationAssignmentUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Update assignment status with state machine enforcement."""
    assignment = await AnnotationAssignmentRepo.get(db, assignment_id)
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assignment not found",
        )

    updates = body.model_dump(exclude_unset=True)

    try:
        await update_assignment_status(
            db, assignment, updates, user_id=user.id, user_role=user.role,
        )
    except ValueError as e:
        msg = str(e)
        if "only managers" in msg.lower() or "only the assigned" in msg.lower():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)

    await db.commit()
    await db.refresh(assignment)
    return assignment


# ---- Reassign / Unassign ----


@router.patch("/{assignment_id}/reassign", response_model=AnnotationAssignmentResponse)
async def reassign_assignment(
    assignment_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Reassign an assignment to a different annotator."""
    assignment = await AnnotationAssignmentRepo.get(db, assignment_id)
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assignment not found",
        )

    try:
        await reassign_episode(db, assignment, body.get("annotator_id", ""))
    except ValueError as e:
        msg = str(e)
        if "cannot reassign" in msg.lower():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg)

    await db.commit()
    await db.refresh(assignment)
    return assignment


@router.delete("/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assignment(
    assignment_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Unassign (delete) an assignment. Only allowed when status NOT IN (submitted, verified)."""
    assignment = await AnnotationAssignmentRepo.get(db, assignment_id)
    if assignment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assignment not found",
        )

    if assignment.status in ("submitted", "verified"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete assignment in '{assignment.status}' status",
        )

    await db.delete(assignment)
    await db.commit()


# ---- Annotator stats ----


@router.get("/stats/annotators")
async def annotator_stats_endpoint(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Per-annotator stats for managers."""
    return await get_annotator_stats(db)


# ---- Manager review queue ----


@router.get("/review/queue")
async def review_queue_endpoint(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Manager review queue: assignments with status=submitted, including annotation data."""
    return await get_review_queue(db)
