"""Vocabularies service routes: CRUD with task-vocabulary linking and merged label sets."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, require_role
from core.models import User
from core.domains.vocabulary.schema import (
    TaskVocabularyCreate,
    TaskVocabularyResponse,
    VocabularyCreate,
    VocabularyGenerateRequest,
    VocabularyResponse,
    VocabularyUpdate,
    assign_label_color,
)
from core.repository import VocabularyRepo, TaskVocabularyRepo
from services.vocabularies.workflows import (
    VocabularyGenerationWorkflowError,
    generate_vocabulary_for_task,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["vocabularies"])


def _auto_assign_colors(labels: list[dict] | None) -> list[dict] | None:
    """Assign colors to labels that are missing one."""
    if not labels:
        return labels
    for i, label in enumerate(labels):
        if not label.get("color"):
            label["color"] = assign_label_color(i)
    return labels


@router.post("", response_model=VocabularyResponse, status_code=status.HTTP_201_CREATED)
async def create_vocabulary(
    body: VocabularyCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Create a new vocabulary."""
    data = body.model_dump()
    # Auto-assign colors to labels missing a color
    if data.get("labels"):
        data["labels"] = _auto_assign_colors(data["labels"])
    vocab = await VocabularyRepo.create(db, **data, created_by=user.id)
    await db.commit()
    return vocab


@router.get("", response_model=list[VocabularyResponse])
async def list_vocabularies(
    include_archived: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """List all vocabularies."""
    return await VocabularyRepo.list_filtered(db, include_archived=include_archived)


@router.get("/{vocabulary_id}", response_model=VocabularyResponse)
async def get_vocabulary(
    vocabulary_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get a single vocabulary by ID."""
    vocab = await VocabularyRepo.get(db, vocabulary_id)
    if vocab is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vocabulary not found")
    return vocab


@router.patch("/{vocabulary_id}", response_model=VocabularyResponse)
async def update_vocabulary(
    vocabulary_id: str,
    body: VocabularyUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Update a vocabulary. Increments version on each update."""
    vocab = await VocabularyRepo.get(db, vocabulary_id)
    if vocab is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vocabulary not found")

    updates = body.model_dump(exclude_unset=True)
    # Auto-assign colors to new labels
    if "labels" in updates and updates["labels"]:
        updates["labels"] = _auto_assign_colors(updates["labels"])
    if "labels" in updates and not updates["labels"]:
        link_count = await TaskVocabularyRepo.count_by_vocabulary(db, vocabulary_id)
        if link_count > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot clear labels on a vocabulary linked to a task.",
            )

    # Bump version as part of the update kwargs
    updates["version"] = vocab.version + 1
    updated = await VocabularyRepo.update(db, vocabulary_id, **updates)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vocabulary not found")

    await db.commit()
    return updated


@router.delete("/{vocabulary_id}", status_code=status.HTTP_204_NO_CONTENT)
async def archive_vocabulary(
    vocabulary_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Soft-delete a vocabulary (set is_archived=True)."""
    result = await VocabularyRepo.update(db, vocabulary_id, is_archived=True)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vocabulary not found")
    await db.commit()


# ---- Task-Vocabulary linking ----


@router.post(
    "/tasks/{task_id}/vocabularies",
    response_model=TaskVocabularyResponse,
    status_code=status.HTTP_201_CREATED,
)
async def link_vocabulary_to_task(
    task_id: str,
    body: TaskVocabularyCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Link a vocabulary to a task with optional extra labels."""
    # Check for duplicate link
    existing = await TaskVocabularyRepo.get_by_task_and_vocabulary(
        db, task_id, body.vocabulary_id
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Vocabulary already linked to this task",
        )

    # Verify vocabulary exists and has labels
    vocab = await VocabularyRepo.get(db, body.vocabulary_id)
    if vocab is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Vocabulary not found"
        )
    if not vocab.labels:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot link a vocabulary with no labels to a task.",
        )

    tv = await TaskVocabularyRepo.create(
        db,
        task_id=task_id,
        vocabulary_id=body.vocabulary_id,
        extra_labels=[l.model_dump() for l in body.extra_labels] if body.extra_labels else None,
    )
    await db.commit()

    return TaskVocabularyResponse(
        id=tv.id,
        task_id=tv.task_id,
        vocabulary_id=tv.vocabulary_id,
        extra_labels=tv.extra_labels,
        created_at=tv.created_at,
        vocabulary=vocab,
    )


@router.get("/tasks/{task_id}/vocabularies", response_model=list[TaskVocabularyResponse])
async def get_task_vocabularies(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get vocabularies linked to a task, including full vocabulary data."""
    rows = await TaskVocabularyRepo.list_with_vocabulary(db, task_id)

    return [
        TaskVocabularyResponse(
            id=tv.id,
            task_id=tv.task_id,
            vocabulary_id=tv.vocabulary_id,
            extra_labels=tv.extra_labels,
            created_at=tv.created_at,
            vocabulary=vocab,
        )
        for tv, vocab in rows
    ]


@router.delete(
    "/tasks/{task_id}/vocabularies/{vocabulary_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def unlink_vocabulary_from_task(
    task_id: str,
    vocabulary_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Unlink a vocabulary from a task."""
    tv = await TaskVocabularyRepo.get_by_task_and_vocabulary(db, task_id, vocabulary_id)
    if tv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task-vocabulary link not found")
    await db.delete(tv)
    await db.commit()


@router.post(
    "/tasks/{task_id}/generate",
    response_model=TaskVocabularyResponse,
    status_code=status.HTTP_201_CREATED,
)
async def generate_task_vocabulary_for_task(
    task_id: str,
    body: VocabularyGenerateRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    """Generate (or regenerate) a task-specific vocabulary using an LLM."""
    try:
        tv, vocab = await generate_vocabulary_for_task(
            db,
            task_id=task_id,
            user_id=_user.id,
            max_extra_primitives=body.max_extra_primitives or 3,
            max_labels=body.max_labels or 16,
        )
    except VocabularyGenerationWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    await db.commit()
    await db.refresh(vocab)
    await db.refresh(tv)

    return TaskVocabularyResponse(
        id=tv.id,
        task_id=tv.task_id,
        vocabulary_id=tv.vocabulary_id,
        extra_labels=tv.extra_labels,
        created_at=tv.created_at,
        vocabulary=vocab,
    )


@router.get("/tasks/{task_id}/labels")
async def get_merged_task_labels(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get the merged label set for a task: all labels from linked vocabularies + extra_labels.

    This is the full constraint set available for annotation on this task.
    """
    rows = await TaskVocabularyRepo.list_active_with_vocabulary(db, task_id)

    merged_labels: list[dict] = []
    seen_ids: set[str] = set()

    for tv, vocab in rows:
        # Add labels from the vocabulary
        if vocab.labels:
            for label in vocab.labels:
                label_id = label.get("id", "")
                if label_id not in seen_ids:
                    merged_labels.append(label)
                    seen_ids.add(label_id)

        # Add extra_labels from the task-vocabulary link
        if tv.extra_labels:
            for label in tv.extra_labels:
                label_id = label.get("id", "")
                if label_id not in seen_ids:
                    merged_labels.append(label)
                    seen_ids.add(label_id)

    return merged_labels
