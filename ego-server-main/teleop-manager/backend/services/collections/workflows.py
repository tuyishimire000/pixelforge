"""Collection batch creation, annotation helpers, and lifecycle cascades.

Extracted from api/routers/collections.py inline logic.
All functions accept AsyncSession as first parameter.
"""
from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.collection.model import TaskCollection
from core.rules.state_machines import COLLECTION_TRANSITIONS, validate_transition
from core.repository import (
    CollectionOperatorRepo,
    CollectionRepo,
    TaskRepo,
    UserRepo,
)


# ---------------------------------------------------------------------------
# Annotation helpers (enrich ORM models with computed data)
# ---------------------------------------------------------------------------


async def get_operator_ids_map(
    db: AsyncSession, collections: list[TaskCollection],
) -> dict[str, list[str]]:
    """Fetch assigned operator IDs from the junction table for a batch of collections."""
    if not collections:
        return {}
    collection_ids = [c.id for c in collections]
    return await CollectionOperatorRepo.get_operator_map(db, collection_ids)


# ---------------------------------------------------------------------------
# Batch creation
# ---------------------------------------------------------------------------


async def batch_create_collections(
    db: AsyncSession,
    *,
    task_id: str,
    operator_ids: list[str],
    target_episodes: int,
    target_trials: int | None = None,
    priority: str | None = None,
    due_date=None,
) -> tuple[list[TaskCollection], dict[str, list[str]]]:
    """Create one collection per operator for a task, each auto-assigned.

    Returns (collections, operator_ids_map) tuple.
    Caller is responsible for commit.

    Raises ValueError if:
    - No operator_ids provided
    - Task not found or archived
    - Any operator IDs not found
    """
    if not operator_ids:
        raise ValueError("At least one operator required")

    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise ValueError("Task not found")
    if task.is_archived:
        raise ValueError("Cannot create collections for an archived task")

    # Fetch operator display names for auto-naming
    all_users = await UserRepo.list(db)
    operators = {u.id: u for u in all_users if u.id in operator_ids}
    missing = set(operator_ids) - set(operators.keys())
    if missing:
        raise ValueError(f"Operators not found: {', '.join(missing)}")

    collections: list[TaskCollection] = []
    for operator_id in operator_ids:
        op_name = operators[operator_id].display_name
        collection = await CollectionRepo.create(
            db,
            task_id=task_id,
            name=f"{task.name} — {op_name}",
            target_episodes=target_episodes,
            target_trials=target_trials,
            priority=priority,
            due_date=due_date,
            status="assigned",
            assigned_operator_id=operator_id,
        )
        collections.append(collection)

    # Create junction table entries
    for collection, operator_id in zip(collections, operator_ids):
        await CollectionOperatorRepo.create(db, collection_id=collection.id, operator_id=operator_id)

    operator_ids_map = {c.id: [oid] for c, oid in zip(collections, operator_ids)}
    return collections, operator_ids_map


# ---------------------------------------------------------------------------
# Update with cascade
# ---------------------------------------------------------------------------


async def update_collection_with_cascade(
    db: AsyncSession,
    collection: TaskCollection,
    updates: dict,
) -> TaskCollection:
    """Apply updates to a collection with state machine enforcement and QC trigger.

    Validates status transitions. When status transitions to 'completed',
    triggers QC for all completed episodes in the collection.

    Caller is responsible for commit.

    Raises ValueError for invalid state transitions.
    """
    if "status" in updates:
        try:
            validate_transition(collection.status, updates["status"], COLLECTION_TRANSITIONS)
        except ValueError:
            raise

    for field, value in updates.items():
        setattr(collection, field, value)

    if updates.get("status") == "completed":
        from core.domains.episode.lifecycle import trigger_collection_qc

        await db.flush()
        await trigger_collection_qc(db, collection.id)

    return collection
