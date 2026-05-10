"""Round-robin distribution, annotator queue, review workflow.

Extracted from api/routers/annotation_assignments.py inline logic.
All functions accept AsyncSession as first parameter.
"""
import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from core.rules.state_machines import ASSIGNMENT_TRANSITIONS, validate_transition
from core.repository import (
    AnnotationAssignmentRepo,
    AnnotationRepo,
    CollectionRepo,
    EpisodeRepo,
    UserRepo,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Round-robin distribution
# ---------------------------------------------------------------------------


async def distribute_episodes(
    db: AsyncSession,
    *,
    episode_ids: list[str],
    annotator_ids: list[str],
    assigned_by: str,
) -> dict:
    """Round-robin distribute episodes to annotators with min-count balancing.

    For each episode, skips if an active assignment already exists (status NOT IN
    verified, rejected). Assigns to the annotator with the fewest current assignments.

    Caller is responsible for commit.

    Raises ValueError if no annotator_ids provided.

    Returns dict with total_distributed and assignments list.
    """
    if not annotator_ids:
        raise ValueError("At least one annotator_id is required")

    # Pre-load assignment counts for balancing
    assignment_counts: dict[str, int] = {}
    for aid in annotator_ids:
        assignment_counts[aid] = await AnnotationAssignmentRepo.count_active_for_annotator(db, aid)

    # Batch-load episodes and collections to avoid N+1 queries
    episodes_list = await EpisodeRepo.list_by_ids(db, episode_ids)
    episode_map = {e.id: e for e in episodes_list}

    coll_ids = list({e.collection_id for e in episodes_list})
    collections_list = await CollectionRepo.list_by_ids(db, coll_ids) if coll_ids else []
    coll_map = {c.id: c for c in collections_list}

    # Batch-check existing active assignments
    existing_active = await AnnotationAssignmentRepo.list_active_for_episodes(db, episode_ids)
    already_assigned = {a.episode_id for a in existing_active}

    total_distributed = 0
    distributed_counts: dict[str, int] = {aid: 0 for aid in annotator_ids}

    for episode_id in episode_ids:
        if episode_id in already_assigned:
            continue

        episode = episode_map.get(episode_id)
        if episode is None:
            continue

        coll = coll_map.get(episode.collection_id)
        if coll is None:
            continue

        # Find annotator with fewest assignments (min-count balancing)
        best = min(annotator_ids, key=lambda aid: assignment_counts[aid])

        await AnnotationAssignmentRepo.create(
            db,
            episode_id=episode_id,
            task_id=coll.task_id,
            annotator_id=best,
            status="assigned",
            assigned_by=assigned_by,
        )
        assignment_counts[best] += 1
        distributed_counts[best] += 1
        total_distributed += 1

    # Build annotator summary with names
    annotator_info = []
    if any(v > 0 for v in distributed_counts.values()):
        user_map = await AnnotationAssignmentRepo.get_users_by_ids(db, annotator_ids)
        for aid in annotator_ids:
            if distributed_counts[aid] > 0:
                annotator_info.append({
                    "annotator_id": aid,
                    "annotator_name": user_map.get(aid, aid),
                    "assigned_count": distributed_counts[aid],
                })

    return {
        "total_distributed": total_distributed,
        "assignments": annotator_info,
    }


# ---------------------------------------------------------------------------
# Annotator queue
# ---------------------------------------------------------------------------


async def get_my_queue(db: AsyncSession, user_id: str) -> list[dict]:
    """Get the annotator's personal queue grouped by task with per-task progress.

    Returns list of task groups, each with task_id, task_name, total, done, items.
    """
    rows = await AnnotationAssignmentRepo.get_queue_for_annotator(db, user_id)

    # Group by task
    groups: dict[str, dict] = {}
    for assignment, episode, task, collection in rows:
        if task.id not in groups:
            groups[task.id] = {
                "task_id": task.id,
                "task_name": task.name,
                "items": [],
                "in_progress_count": 0,
            }

        groups[task.id]["items"].append({
            "id": assignment.id,
            "episode_id": assignment.episode_id,
            "task_id": assignment.task_id,
            "annotator_id": assignment.annotator_id,
            "status": assignment.status,
            "assigned_at": assignment.assigned_at,
            "started_at": assignment.started_at,
            "submitted_at": assignment.submitted_at,
            "episode_index": episode.episode_index,
            "task_name": task.name,
            "collection_name": collection.name,
        })
        if assignment.status == "in_progress":
            groups[task.id]["in_progress_count"] += 1

    # Compute done/total for each task
    queue_groups: list[dict] = []
    for task_id, group_data in groups.items():
        done_count = await AnnotationAssignmentRepo.count_verified_for_user_task(
            db, user_id, task_id
        )

        total = len(group_data["items"]) + done_count

        queue_groups.append({
            "task_id": task_id,
            "task_name": group_data["task_name"],
            "total": total,
            "done": done_count,
            "items": group_data["items"],
        })

    # Sort: most in-progress first, then by task name
    queue_groups.sort(
        key=lambda g: (-sum(1 for i in g["items"] if i["status"] == "in_progress"), g["task_name"])
    )

    return queue_groups


# ---------------------------------------------------------------------------
# Status updates
# ---------------------------------------------------------------------------


async def update_assignment_status(
    db: AsyncSession,
    assignment,
    updates: dict,
    user_id: str,
    user_role: str,
) -> object:
    """Update assignment status with state machine enforcement and role checks.

    Manager-only transitions: submitted -> verified, submitted -> rejected.
    Annotator transitions: assigned -> in_progress, in_progress -> submitted, rejected -> in_progress.

    Caller is responsible for commit.

    Raises ValueError for invalid transitions or permission issues.
    """
    if "status" in updates:
        new_status = updates["status"]

        try:
            validate_transition(assignment.status, new_status, ASSIGNMENT_TRANSITIONS)
        except ValueError:
            raise

        # Check role-based permissions
        manager_transitions = {("submitted", "verified"), ("submitted", "rejected")}
        annotator_transitions = {
            ("assigned", "in_progress"),
            ("in_progress", "submitted"),
            ("rejected", "in_progress"),
        }

        transition = (assignment.status, new_status)
        if transition in manager_transitions and user_role not in ("manager", "admin"):
            raise ValueError(
                f"Only managers can transition from '{assignment.status}' to '{new_status}'"
            )
        if transition in annotator_transitions and user_id != assignment.annotator_id:
            if user_role not in ("manager", "admin"):
                raise ValueError(
                    "Only the assigned annotator (or a manager) can perform this transition"
                )

        assignment.status = new_status

        now = datetime.now(timezone.utc)
        if new_status == "in_progress":
            assignment.started_at = now
        elif new_status == "submitted":
            assignment.submitted_at = now
        elif new_status == "verified":
            assignment.verified_at = now

    if "rejection_notes" in updates:
        assignment.rejection_notes = updates["rejection_notes"]

    return assignment


# ---------------------------------------------------------------------------
# Reassign
# ---------------------------------------------------------------------------


async def reassign_episode(
    db: AsyncSession,
    assignment,
    new_annotator_id: str,
) -> object:
    """Reassign an assignment to a different annotator.

    Only allowed when status NOT IN (submitted, verified).

    Caller is responsible for commit.

    Raises ValueError if assignment is in a non-reassignable status.
    """
    if assignment.status in ("submitted", "verified"):
        raise ValueError(f"Cannot reassign assignment in '{assignment.status}' status")

    if not new_annotator_id:
        raise ValueError("'annotator_id' is required")

    assignment.annotator_id = new_annotator_id
    return assignment


# ---------------------------------------------------------------------------
# Annotator stats
# ---------------------------------------------------------------------------


async def get_annotator_stats(db: AsyncSession) -> list[dict]:
    """Per-annotator stats for managers."""
    annotator_ids = await AnnotationAssignmentRepo.get_distinct_annotator_ids(db)

    if not annotator_ids:
        return []

    stats = []
    for aid in annotator_ids:
        counts = await AnnotationAssignmentRepo.get_status_counts_for_annotator(db, aid)

        completion_count = counts.get("verified", 0)
        rejection_count = counts.get("rejected", 0)
        in_progress_count = counts.get("in_progress", 0)
        total = sum(counts.values())

        avg_seconds = await AnnotationAssignmentRepo.get_avg_turnaround_for_annotator(db, aid)
        avg_hours = round(avg_seconds / 3600, 2) if avg_seconds else None

        annotator = await UserRepo.get(db, aid)

        stats.append({
            "annotator_id": aid,
            "annotator_name": annotator.display_name if annotator else aid,
            "completion_count": completion_count,
            "rejection_count": rejection_count,
            "in_progress_count": in_progress_count,
            "total_assigned": total,
            "average_turnaround_hours": avg_hours,
        })

    return stats


# ---------------------------------------------------------------------------
# Manager review queue
# ---------------------------------------------------------------------------


async def get_review_queue(db: AsyncSession) -> list[dict]:
    """Manager review queue: assignments with status=submitted, including annotation data."""
    rows = await AnnotationAssignmentRepo.get_review_queue(db)

    review_items = []
    for assignment, episode, task in rows:
        latest_ann = await AnnotationRepo.get_latest_for_episode(db, assignment.episode_id)
        annotator = await UserRepo.get(db, assignment.annotator_id)

        segments_count = 0
        if latest_ann and latest_ann.segments:
            segments_count = len(latest_ann.segments)

        review_items.append({
            "assignment_id": assignment.id,
            "episode_id": assignment.episode_id,
            "episode_index": episode.episode_index,
            "task_id": task.id,
            "task_name": task.name,
            "annotator_id": assignment.annotator_id,
            "annotator_name": annotator.display_name if annotator else assignment.annotator_id,
            "submitted_at": assignment.submitted_at.isoformat() if assignment.submitted_at else None,
            "segments_count": segments_count,
            "annotation_id": latest_ann.id if latest_ann else None,
            "annotation_version": latest_ann.version if latest_ann else None,
        })

    return review_items
