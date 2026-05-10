"""Annotations service routes: annotation CRUD, immutable versioning, optimistic locking."""
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user
from core.models import User
from core.domains.annotation.schema import (
    AnnotationCreate,
    AnnotationResponse,
    AnnotationUpdate,
)
from services.annotations.workflows import (
    create_annotation,
    create_annotation_version,
    regenerate_narration,
)
from core.rules.state_machines import ANNOTATION_TRANSITIONS, validate_transition
from core.repository import AnnotationRepo

logger = logging.getLogger(__name__)

router = APIRouter(tags=["annotations"])


@router.post("", response_model=AnnotationResponse, status_code=status.HTTP_201_CREATED)
async def create_annotation_endpoint(
    body: AnnotationCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Create the first annotation version for an episode."""
    data = body.model_dump(by_alias=True)
    metadata_val = data.pop("metadata", None)

    try:
        annotation = await create_annotation(
            db,
            episode_id=data["episode_id"],
            vocabulary_id=data.get("vocabulary_id"),
            segments=[s.model_dump() for s in body.segments] if body.segments else None,
            source=data.get("source", "manual"),
            created_by=user.id,
            metadata_=metadata_val,
        )
    except ValueError as e:
        msg = str(e)
        if "draft annotation already exists" in msg.lower():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg)

    await db.commit()
    return annotation


@router.get("/episode/{episode_id}", response_model=list[AnnotationResponse])
async def list_annotation_versions(
    episode_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get all annotation versions for an episode, ordered by version DESC."""
    return await AnnotationRepo.list_by_episode_ordered(db, episode_id)


@router.get("/episode/{episode_id}/latest", response_model=AnnotationResponse)
async def get_latest_annotation(
    episode_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get the latest annotation version for an episode."""
    annotation = await AnnotationRepo.get_latest_for_episode(db, episode_id)
    if annotation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No annotations found for this episode",
        )
    return annotation


@router.get("/{annotation_id}", response_model=AnnotationResponse)
async def get_annotation(
    annotation_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get a specific annotation by ID."""
    annotation = await AnnotationRepo.get(db, annotation_id)
    if annotation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Annotation not found",
        )
    return annotation


@router.put("/episode/{episode_id}", response_model=AnnotationResponse, status_code=status.HTTP_201_CREATED)
async def create_new_version(
    episode_id: str,
    body: AnnotationUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Create a new annotation version (immutable update) with optimistic locking."""
    metadata_val = body.model_dump(by_alias=True).get("metadata")

    try:
        new_annotation = await create_annotation_version(
            db,
            episode_id=episode_id,
            expected_version=body.expected_version,
            segments=[s.model_dump() for s in body.segments] if body.segments else None,
            status=body.status,
            created_by=user.id,
            metadata_=metadata_val,
        )
    except ValueError as e:
        msg = str(e)
        if "no annotations found" in msg.lower():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=msg)
        if "version mismatch" in msg.lower():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg)

    await db.commit()
    return new_annotation


@router.patch("/{annotation_id}/status", response_model=AnnotationResponse)
async def update_annotation_status(
    annotation_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Update annotation status only. Enforces state machine transitions."""
    annotation = await AnnotationRepo.get(db, annotation_id)
    if annotation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Annotation not found",
        )

    new_status = body.get("status")
    if not new_status:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="'status' field is required",
        )

    try:
        validate_transition(annotation.status, new_status, ANNOTATION_TRANSITIONS)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    annotation.status = new_status
    await db.commit()
    await db.refresh(annotation)
    return annotation


@router.post("/{annotation_id}/segments/{segment_id}/regenerate")
async def regenerate_narration_endpoint(
    annotation_id: str,
    segment_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Regenerate narration for a single segment using the cheapest VLM (GPT-4o-mini)."""
    try:
        result = await regenerate_narration(db, annotation_id, segment_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))

    return result
