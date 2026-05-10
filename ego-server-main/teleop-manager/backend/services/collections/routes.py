"""Collections service routes: collection CRUD, operator assignments, batch creation."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, require_role
from core.models import User
from core.domains.collection.schema import (
    AssignOperatorsRequest,
    BatchCollectionCreate,
    CollectionCreate,
    CollectionUpdate,
    CollectionResponse,
)
from services.collections.workflows import (
    batch_create_collections,
    get_operator_ids_map,
    update_collection_with_cascade,
)
from core.repository import (
    CollectionOperatorRepo,
    CollectionRepo,
    TaskRepo,
    TrialRepo,
)

router = APIRouter(tags=["collections"])


def _build_responses(collections, operator_ids_map):
    """Convert ORM models to response dicts with assigned_operator_ids."""
    responses = []
    for c in collections:
        resp = CollectionResponse.model_validate(c)
        resp.assigned_operator_ids = operator_ids_map.get(c.id, [])
        responses.append(resp)
    return responses


@router.get("/collections", response_model=list[CollectionResponse])
async def list_collections(
    include_archived: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    collections = list(await CollectionRepo.list_active(db, include_archived=include_archived))
    await CollectionRepo.hydrate_episode_counts(db, collections)
    operator_ids_map = await get_operator_ids_map(db, collections)
    return _build_responses(collections, operator_ids_map)


@router.post("/collections", response_model=CollectionResponse, status_code=status.HTTP_201_CREATED)
async def create_collection(
    body: CollectionCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    task = await TaskRepo.get(db, body.task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if task.is_archived:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cannot create collections for an archived task")
    collection = await CollectionRepo.create(db, **body.model_dump())
    await db.commit()
    await db.refresh(collection)
    return collection


@router.post("/collections/batch", response_model=list[CollectionResponse], status_code=status.HTTP_201_CREATED)
async def batch_create_collections_endpoint(
    body: BatchCollectionCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Create one collection per operator for the given task, each auto-assigned."""
    try:
        collections, operator_ids_map = await batch_create_collections(
            db,
            task_id=body.task_id,
            operator_ids=body.operator_ids,
            target_episodes=body.target_episodes,
            target_trials=body.target_trials,
            priority=body.priority,
            due_date=body.due_date,
        )
    except ValueError as e:
        msg = str(e)
        if "not found" in msg.lower():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=msg)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg)

    await db.commit()
    return _build_responses(collections, operator_ids_map)


@router.get("/collections/{collection_id}", response_model=CollectionResponse)
async def get_collection(
    collection_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    collection = await CollectionRepo.get(db, collection_id)
    if collection is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    await CollectionRepo.hydrate_episode_counts(db, [collection])
    operator_ids_map = await get_operator_ids_map(db, [collection])
    return _build_responses([collection], operator_ids_map)[0]


@router.delete("/collections/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def archive_collection(
    collection_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Soft-archive a collection (set is_archived = true)."""
    collection = await CollectionRepo.get(db, collection_id)
    if collection is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    if collection.name == "__qc_reviewers__":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cannot archive the QC reviewers collection")
    await CollectionRepo.update(db, collection_id, is_archived=True)
    await db.commit()


@router.post("/collections/{collection_id}/restore", status_code=status.HTTP_204_NO_CONTENT)
async def restore_collection(
    collection_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Restore an archived collection."""
    collection = await CollectionRepo.get(db, collection_id)
    if collection is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    if not collection.is_archived:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Collection is not archived")
    await CollectionRepo.update(db, collection_id, is_archived=False)
    await db.commit()


@router.delete("/collections/{collection_id}/permanent", status_code=status.HTTP_204_NO_CONTENT)
async def delete_collection_permanent(
    collection_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Permanently delete an empty collection (no episodes or trials)."""
    collection = await CollectionRepo.get(db, collection_id)
    if collection is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    if collection.name == "__qc_reviewers__":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cannot delete the QC reviewers collection")

    ep_count = await CollectionRepo.count_all_episodes(db, collection_id)
    if ep_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete collection with {ep_count} episode(s). Archive it instead.",
        )

    trial_count = await TrialRepo.count_by_collection(db, collection_id)
    if trial_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete collection with {trial_count} trial(s). Archive it instead.",
        )

    await db.delete(collection)
    await db.commit()


@router.patch("/collections/{collection_id}", response_model=CollectionResponse)
async def update_collection(
    collection_id: str,
    body: CollectionUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    collection = await CollectionRepo.get(db, collection_id)
    if collection is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    if collection.is_archived:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cannot update an archived collection")

    updates = body.model_dump(exclude_unset=True)
    try:
        await update_collection_with_cascade(db, collection, updates)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    await db.commit()
    await db.refresh(collection)
    await CollectionRepo.hydrate_episode_counts(db, [collection])
    operator_ids_map = await get_operator_ids_map(db, [collection])
    return _build_responses([collection], operator_ids_map)[0]


@router.get("/my/collections", response_model=list[CollectionResponse])
async def my_collections(
    include_archived: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    collections = list(await CollectionRepo.list_for_operator(db, user.id, include_archived=include_archived))
    await CollectionRepo.hydrate_episode_counts(db, collections)
    operator_ids_map = await get_operator_ids_map(db, collections)
    return _build_responses(collections, operator_ids_map)


# ---- Collection-Operator assignment endpoints ----


@router.post("/collections/{collection_id}/operators", status_code=status.HTTP_200_OK)
async def assign_operators(
    collection_id: str,
    body: AssignOperatorsRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Replace the set of operators assigned to a collection (idempotent PUT-style)."""
    collection = await CollectionRepo.get(db, collection_id)
    if collection is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    if collection.is_archived:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cannot modify an archived collection")

    await CollectionOperatorRepo.replace_for_collection(db, collection_id, body.operator_ids)
    await CollectionRepo.update(db, collection_id, assigned_operator_id=body.operator_ids[0] if body.operator_ids else None)

    await db.commit()
    return {"detail": f"Assigned {len(body.operator_ids)} operator(s) to collection {collection_id}"}


@router.get("/collections/{collection_id}/operators")
async def list_collection_operators(
    collection_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """List operator IDs assigned to a collection."""
    operator_ids = await CollectionOperatorRepo.list_operator_ids(db, collection_id)
    return {"operator_ids": operator_ids}
