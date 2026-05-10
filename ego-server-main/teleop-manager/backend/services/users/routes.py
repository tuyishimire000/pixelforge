"""Users service routes: user CRUD, profile, assignments, QC feedback."""
import logging
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, require_role
from core.models import User
from core.domains.user.schema import UserCreate, UserListResponse, UserUpdate
from core.domains.user.auth import hash_password
from core.integrations.email import email_service
from core.repository import (
    CollectionOperatorRepo,
    CollectionRepo,
    EpisodeRepo,
    QcAssignmentRepo,
    QcResultRepo,
    UserRepo,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["users"])
me_router = APIRouter(tags=["me"])


# ---- User CRUD (manager/admin) ----


@router.get("", response_model=list[UserListResponse])
async def list_users(
    role: str | None = None,
    approval_status: str | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """List all users. Supports filtering by role and approval_status. Manager/admin only."""
    filters = {}
    if role:
        filters["role"] = role
    if approval_status:
        filters["approval_status"] = approval_status
    users = await UserRepo.list(db, **filters)
    return users


@router.post("", response_model=UserListResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Create a new user. Admin-created users are approved and active by default. Manager/admin only."""
    # Check email uniqueness
    existing = await UserRepo.get_by_email(db, body.email)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    user = await UserRepo.create(
        db,
        email=body.email,
        display_name=body.display_name,
        password_hash=hash_password(body.password),
        role=body.role,
        is_active=True,
        approval_status="approved",
    )
    await db.commit()
    return user


@router.get("/{user_id}", response_model=UserListResponse)
async def get_user(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Get a single user by ID. Manager/admin only."""
    user = await UserRepo.get(db, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@router.patch("/{user_id}", response_model=UserListResponse)
async def update_user(
    user_id: str,
    body: UserUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Update user fields. Approval workflow: approved -> is_active=True, rejected -> is_active=False."""
    user = await UserRepo.get(db, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    updates = body.model_dump(exclude_unset=True)
    old_approval_status = user.approval_status

    # Approval workflow logic
    if "approval_status" in updates:
        new_status = updates["approval_status"]
        if new_status == "approved":
            updates["is_active"] = True
        elif new_status == "rejected":
            updates["is_active"] = False

    updated = await UserRepo.update(db, user_id, **updates)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    # Send approval/rejection emails when status changes
    if "approval_status" in updates and updates["approval_status"] != old_approval_status:
        try:
            if updates["approval_status"] == "approved":
                await email_service.send_approval_email(updated.email, updated.display_name)
                logger.info(f"Sent approval email to user {updated.email}")
            elif updates["approval_status"] == "rejected":
                await email_service.send_rejection_email(updated.email, updated.display_name)
                logger.info(f"Sent rejection email to user {updated.email}")
        except Exception as e:
            logger.error(f"Failed to send approval/rejection email to {updated.email}: {e}")

    await db.commit()
    return updated


# ---- Operator self-service (me) ----


@me_router.get("/stats")
async def my_stats(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return the current user's performance statistics."""
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today_start - timedelta(days=today_start.weekday())

    my_collection_ids = await CollectionOperatorRepo.list_collection_ids_for_operator(
        db, user.id
    )

    if my_collection_ids:
        total_eps = await EpisodeRepo.count_for_collections(
            db, my_collection_ids, status="completed"
        )
        today_eps = await EpisodeRepo.count_for_collections(
            db, my_collection_ids, status="completed", since=today_start
        )
        week_eps = await EpisodeRepo.count_for_collections(
            db, my_collection_ids, status="completed", since=week_start
        )
        avg_duration = await EpisodeRepo.avg_duration_for_collections(
            db, my_collection_ids
        )
        total_duration = await EpisodeRepo.total_duration_for_collections(
            db, my_collection_ids
        )

        my_episode_ids = await EpisodeRepo.list_ids_for_collections(
            db, my_collection_ids, status="completed"
        )

        qc_total = 0
        qc_passed = 0
        if my_episode_ids:
            qc_counts = await QcResultRepo.count_by_status_for_episodes(
                db, my_episode_ids
            )
            qc_total = qc_counts.get("approved", 0) + qc_counts.get("rejected", 0)
            qc_passed = qc_counts.get("approved", 0)

        discarded = await EpisodeRepo.count_for_collections(
            db, my_collection_ids, status="discarded"
        )
    else:
        total_eps = today_eps = week_eps = discarded = qc_total = qc_passed = 0
        avg_duration = total_duration = 0.0

    return {
        "episodes": {
            "total": total_eps,
            "today": today_eps,
            "this_week": week_eps,
            "discarded": discarded,
        },
        "duration": {
            "average_secs": round(float(avg_duration), 1),
            "total_secs": round(float(total_duration), 1),
        },
        "qc": {
            "total": qc_total,
            "passed": qc_passed,
            "pass_rate": round(qc_passed / qc_total, 3) if qc_total > 0 else 0.0,
        },
        "assignments": len(my_collection_ids),
    }


@me_router.get("/assignments")
async def my_assignments(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return collections assigned to the current user with task info and progress."""
    my_collection_ids = await CollectionOperatorRepo.list_collection_ids_for_operator(
        db, user.id
    )

    if not my_collection_ids:
        return []

    collections_rows = await CollectionRepo.list_with_task_for_ids(
        db, my_collection_ids
    )

    # Batch-load episode counts to avoid N+1 queries
    all_coll_ids = [row[0].id for row in collections_rows]
    completed_map = await EpisodeRepo.count_by_status_for_collection_ids(
        db, all_coll_ids, status="completed"
    )
    discarded_map = await EpisodeRepo.count_by_status_for_collection_ids(
        db, all_coll_ids, status="discarded"
    )

    assignments = []
    for row in collections_rows:
        collection = row[0]
        assignments.append({
            "id": collection.id,
            "name": collection.name,
            "status": collection.status,
            "target_episodes": collection.target_episodes,
            "completed_episodes": completed_map.get(collection.id, 0),
            "discarded_episodes": discarded_map.get(collection.id, 0),
            "priority": collection.priority,
            "due_date": collection.due_date.isoformat() if collection.due_date else None,
            "created_at": collection.created_at.isoformat() if collection.created_at else None,
            "task": {
                "name": row.task_name,
                "description": row.task_description,
                "setup_notes": row.setup_notes,
                "objects_list": row.objects_list,
                "expected_action_sequence": row.expected_action_sequence,
                "robot_config": row.robot_config,
            },
        })

    return assignments


@me_router.get("/episodes")
async def my_episodes(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    collection_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return episodes from collections assigned to the current user."""
    my_collection_ids = await CollectionOperatorRepo.list_collection_ids_for_operator(
        db, user.id
    )

    if not my_collection_ids:
        return []

    episodes = await EpisodeRepo.list_for_collections(
        db,
        my_collection_ids,
        collection_id=collection_id,
        offset=offset,
        limit=limit,
    )

    ep_ids = [ep.id for ep in episodes]
    qc_map: dict[str, dict] = {}
    if ep_ids:
        qc_results = await QcResultRepo.list_for_episodes(db, ep_ids)
        for qc in qc_results:
            qc_map[qc.episode_id] = {
                "status": qc.status,
                "alignment_score": qc.alignment_score,
                "notes": qc.notes,
                "manifest_verified": qc.manifest_verified,
                "hz_variance": qc.hz_variance,
                "dropped_frames": qc.dropped_frames,
                "frozen_frame_count": qc.frozen_frame_count,
                "mean_jerk": qc.mean_jerk,
                "max_jerk": qc.max_jerk,
                "mean_action_norm": qc.mean_action_norm,
                "max_action_norm": qc.max_action_norm,
                "idle_frame_count": qc.idle_frame_count,
                "duration_zscore": qc.duration_zscore,
                "video_frame_aligned": qc.video_frame_aligned,
                "reviewed_at": qc.reviewed_at.isoformat() if qc.reviewed_at else None,
            }

    return [
        {
            "id": ep.id,
            "episode_index": ep.episode_index,
            "collection_id": ep.collection_id,
            "status": ep.status,
            "duration_secs": ep.duration_secs,
            "created_at": ep.created_at.isoformat() if ep.created_at else None,
            "qc": qc_map.get(ep.id),
        }
        for ep in episodes
    ]


@me_router.get("/episodes/{episode_id}/qc")
async def my_episode_qc(
    episode_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Get detailed QC results for a specific episode owned by the current user."""
    # Verify episode belongs to user's collections
    my_collection_ids = await CollectionOperatorRepo.list_collection_ids_for_operator(
        db, user.id
    )

    ep = await EpisodeRepo.get(db, episode_id)

    if not ep or ep.collection_id not in my_collection_ids:
        raise HTTPException(status_code=404, detail="Episode not found")

    qc = await QcResultRepo.get_by_episode(db, episode_id)

    if not qc:
        return None

    return {
        "id": qc.id,
        "episode_id": qc.episode_id,
        "status": qc.status,
        "manifest_verified": qc.manifest_verified,
        "hz_variance": qc.hz_variance,
        "dropped_frames": qc.dropped_frames,
        "alignment_score": qc.alignment_score,
        "frozen_frame_count": qc.frozen_frame_count,
        "mean_jerk": qc.mean_jerk,
        "max_jerk": qc.max_jerk,
        "mean_action_norm": qc.mean_action_norm,
        "max_action_norm": qc.max_action_norm,
        "idle_frame_count": qc.idle_frame_count,
        "duration_zscore": qc.duration_zscore,
        "video_frame_aligned": qc.video_frame_aligned,
        "video_frame_count": qc.video_frame_count,
        "parquet_frame_count": qc.parquet_frame_count,
        "notes": qc.notes,
        "auto_checked_at": qc.auto_checked_at.isoformat() if qc.auto_checked_at else None,
        "reviewed_at": qc.reviewed_at.isoformat() if qc.reviewed_at else None,
    }


# ---- Assignment Control Endpoints ----


async def _get_operator_collection(
    db: AsyncSession, user: User, collection_id: str, required_status: str,
):
    """Verify operator owns the collection and it's in the expected status."""
    # Check operator assignment via junction table
    if not await CollectionOperatorRepo.is_assigned(db, collection_id, user.id):
        raise HTTPException(status_code=404, detail="Assignment not found")

    collection = await CollectionRepo.get(db, collection_id)
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    if collection.is_archived:
        raise HTTPException(status_code=422, detail="Collection is archived")
    if collection.status != required_status:
        raise HTTPException(
            status_code=409,
            detail=f"Collection is '{collection.status}', expected '{required_status}'",
        )
    return collection


@me_router.post("/assignments/{collection_id}/start")
async def start_assignment(
    collection_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Operator starts an assigned collection -> transitions to in_progress."""
    collection = await _get_operator_collection(db, user, collection_id, "assigned")
    collection.status = "in_progress"
    await db.commit()
    return {"detail": "Collection started", "status": "in_progress"}


@me_router.post("/assignments/{collection_id}/pause")
async def pause_assignment(
    collection_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Operator pauses an in_progress collection."""
    collection = await _get_operator_collection(db, user, collection_id, "in_progress")
    collection.status = "paused"
    await db.commit()
    return {"detail": "Collection paused", "status": "paused"}


@me_router.post("/assignments/{collection_id}/resume")
async def resume_assignment(
    collection_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Operator resumes a paused or completed collection."""
    # Allow resume from both paused and completed
    if not await CollectionOperatorRepo.is_assigned(db, collection_id, user.id):
        raise HTTPException(status_code=404, detail="Assignment not found")

    collection = await CollectionRepo.get(db, collection_id)
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    if collection.status not in ("paused", "completed"):
        raise HTTPException(
            status_code=409,
            detail=f"Collection is '{collection.status}', expected 'paused' or 'completed'",
        )
    collection.status = "in_progress"
    await db.commit()
    return {"detail": "Collection resumed", "status": "in_progress"}


@me_router.post("/assignments/{collection_id}/complete")
async def complete_assignment(
    collection_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Operator manually marks a collection as complete."""
    from core.domains.episode.lifecycle import trigger_collection_qc

    collection = await _get_operator_collection(db, user, collection_id, "in_progress")
    collection.status = "completed"
    await db.flush()
    await trigger_collection_qc(db, collection.id)
    await db.commit()
    return {"detail": "Collection completed", "status": "completed"}


@me_router.get("/qc-assignments")
async def my_qc_assignments_dashboard(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """QC assignment summary for the operator dashboard."""
    rows = await QcAssignmentRepo.get_dashboard_summary(db, user.id)
    return [
        {
            "collection_id": r.collection_id,
            "collection_name": r.task_name if r.collection_name == "__qc_reviewers__" else r.collection_name,
            "task_name": r.task_name,
            "total_assigned": r.total_assigned,
            "reviewed_count": r.reviewed_count,
            "pending_count": r.pending_count,
        }
        for r in rows
    ]


@me_router.get("/qc-feedback")
async def my_qc_feedback(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    limit: int = Query(20, ge=1, le=100),
):
    """Return operator's rejected/flagged episodes with reviewer feedback."""
    rows, status_counts = await QcResultRepo.get_operator_feedback(
        db, user.id, limit=limit
    )

    approved = status_counts.get("approved", 0)
    rejected = status_counts.get("rejected", 0)
    flagged = status_counts.get("flagged", 0)
    needs_review = status_counts.get("needs_review", 0)
    human_reviewed = approved + rejected
    pass_rate = round(approved / human_reviewed, 3) if human_reviewed > 0 else None

    feedback_items = []
    for qc, ep, coll, task, reviewer in rows:
        feedback_items.append({
            "episode_id": ep.id,
            "episode_index": ep.episode_index,
            "collection_name": coll.name,
            "task_name": task.name,
            "qc_status": qc.status,
            "notes": qc.notes,
            "reviewer_name": reviewer.display_name if reviewer else None,
            "reviewed_at": qc.reviewed_at.isoformat() if qc.reviewed_at else None,
            # Key metrics that triggered flags
            "metrics": {
                k: getattr(qc, k)
                for k in (
                    "hz_variance", "dropped_frames", "frozen_frame_count",
                    "idle_frame_count", "mean_jerk", "max_jerk",
                    "alignment_score", "duration_zscore",
                )
                if getattr(qc, k) is not None
            },
        })

    return {
        "summary": {
            "approved": approved,
            "rejected": rejected,
            "flagged": flagged,
            "needs_review": needs_review,
            "total_reviewed": human_reviewed,
            "pass_rate": pass_rate,
        },
        "feedback": feedback_items,
    }
