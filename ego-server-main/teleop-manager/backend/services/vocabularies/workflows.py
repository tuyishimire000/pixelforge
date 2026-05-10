"""Vocabulary generation workflow — create/fork/update orchestration.

Extracted from the monolith route handler (api/routers/vocabularies.py:273-376).
Accepts ``db: AsyncSession`` first, uses repos, flushes only (caller owns commit).
"""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.vocabulary.model import Vocabulary, TaskVocabulary
from core.domains.vocabulary.schema import assign_label_color
from core.ensemble.vocabulary_generator import (
    VocabularyGenerationConfig,
    VocabularyGenerationError,
    generate_task_vocabulary,
)
from core.repository import TaskRepo, TaskVocabularyRepo, VocabularyRepo

logger = logging.getLogger(__name__)


class VocabularyGenerationWorkflowError(Exception):
    """Raised when the generation workflow encounters a domain error."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _auto_assign_colors(labels: list[dict] | None) -> list[dict] | None:
    """Assign colors to labels that are missing one."""
    if not labels:
        return labels
    for i, label in enumerate(labels):
        if not label.get("color"):
            label["color"] = assign_label_color(i)
    return labels


async def generate_vocabulary_for_task(
    db: AsyncSession,
    *,
    task_id: str,
    user_id: str,
    max_extra_primitives: int = 3,
    max_labels: int = 16,
) -> tuple[TaskVocabulary, Vocabulary]:
    """Generate (or regenerate) a task-specific vocabulary using an LLM.

    Three code paths:
    - No existing link → create new vocabulary + link
    - Single link, exclusive (link_count == 1) → update in place with version bump
    - Single link, shared (link_count > 1) → fork: create new vocab, re-point link

    Returns (task_vocabulary, vocabulary) — flushed but NOT committed.
    """
    # Check existing task-vocabulary links
    existing_links = await TaskVocabularyRepo.list_by_task(db, task_id)
    if len(existing_links) > 1:
        raise VocabularyGenerationWorkflowError(
            "Task has multiple vocabularies linked. "
            "Switch to a single vocabulary before regenerating.",
            status_code=409,
        )
    existing_link = existing_links[0] if existing_links else None

    # Load the task
    task = await TaskRepo.get(db, task_id)
    if task is None:
        raise VocabularyGenerationWorkflowError(
            "Task not found", status_code=404,
        )

    # Run LLM generation
    config = VocabularyGenerationConfig(
        max_extra_primitives=max_extra_primitives,
        max_labels=max_labels,
    )

    try:
        groups, labels = await generate_task_vocabulary(task, config)
    except VocabularyGenerationError as exc:
        raise VocabularyGenerationWorkflowError(
            str(exc), status_code=503,
        ) from exc
    except Exception as exc:
        logger.exception("Failed to generate vocabulary for task %s", task_id)
        raise VocabularyGenerationWorkflowError(
            f"Vocabulary generation failed: {exc}", status_code=503,
        ) from exc

    generated_name = f"{task.name} Vocabulary"
    generated_description = f"Auto-generated vocabulary for task '{task.name}'."
    generated_labels = _auto_assign_colors(labels)

    if existing_link is None:
        # No existing link → create new vocabulary + link
        vocab = await VocabularyRepo.create(
            db,
            name=generated_name,
            description=generated_description,
            labels=generated_labels,
            groups=groups,
            created_by=user_id,
        )
        tv = await TaskVocabularyRepo.create(
            db,
            task_id=task_id,
            vocabulary_id=vocab.id,
            extra_labels=None,
        )
    else:
        tv = existing_link
        current_vocab = await VocabularyRepo.get(db, tv.vocabulary_id)
        if current_vocab is None:
            raise VocabularyGenerationWorkflowError(
                "Linked vocabulary not found", status_code=404,
            )

        link_count = await TaskVocabularyRepo.count_by_vocabulary(
            db, current_vocab.id,
        )

        if link_count > 1:
            # Shared vocabulary — fork a new task-specific one
            vocab = await VocabularyRepo.create(
                db,
                name=generated_name,
                description=generated_description,
                labels=generated_labels,
                groups=groups,
                created_by=user_id,
            )
            tv = await TaskVocabularyRepo.update(
                db, tv.id,
                vocabulary_id=vocab.id,
                extra_labels=None,
            )
        else:
            # Exclusive vocabulary — update in place with version bump
            vocab = await VocabularyRepo.update(
                db, current_vocab.id,
                name=generated_name,
                description=generated_description,
                labels=generated_labels,
                groups=groups,
                version=current_vocab.version + 1,
            )

    return tv, vocab
