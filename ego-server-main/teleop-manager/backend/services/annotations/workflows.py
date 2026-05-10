"""Annotation CRUD with versioning and locking.

Extracted from api/routers/annotations.py inline logic.
All functions accept AsyncSession as first parameter.
"""
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from core.repository import (
    AnnotationRepo,
    CollectionRepo,
    EpisodeRepo,
    TaskVocabularyRepo,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


async def _get_merged_labels_for_episode(db: AsyncSession, episode_id: str) -> list[dict]:
    """Get the merged label set for the task associated with an episode.

    Episode -> Collection -> Task -> TaskVocabulary + Vocabulary.
    """
    episode = await EpisodeRepo.get(db, episode_id)
    if episode is None:
        return []

    coll = await CollectionRepo.get(db, episode.collection_id)
    if coll is None:
        return []

    rows = await TaskVocabularyRepo.list_active_with_vocabulary(db, coll.task_id)

    merged: list[dict] = []
    seen: set[str] = set()
    for tv, vocab in rows:
        if vocab.labels:
            for label in vocab.labels:
                lid = label.get("id", "")
                if lid not in seen:
                    merged.append(label)
                    seen.add(lid)
        if tv.extra_labels:
            for label in tv.extra_labels:
                lid = label.get("id", "")
                if lid not in seen:
                    merged.append(label)
                    seen.add(lid)
    return merged


def _validate_segment_labels(segments: list[dict] | None, valid_labels: list[dict]) -> None:
    """Validate that all segment labels are in the valid label set.

    Raises ValueError if any segment has an invalid label.
    """
    if not segments or not valid_labels:
        return
    valid_ids = {l.get("id") for l in valid_labels}
    for seg in segments:
        seg_label = seg.get("label", "")
        if seg_label and seg_label not in valid_ids:
            raise ValueError(
                f"Label '{seg_label}' is not in the task's vocabulary. Valid labels: {sorted(valid_ids)}"
            )


# ---------------------------------------------------------------------------
# Create annotation
# ---------------------------------------------------------------------------


async def create_annotation(
    db: AsyncSession,
    *,
    episode_id: str,
    vocabulary_id: str | None = None,
    segments: list[dict] | None = None,
    source: str = "manual",
    created_by: str,
    metadata_: dict | None = None,
) -> object:
    """Create the first annotation version for an episode.

    Validates no existing draft and validates segment labels against task vocabulary.

    Caller is responsible for commit.

    Raises ValueError if:
    - Draft already exists for episode
    - Segment labels not in vocabulary
    """
    existing = await AnnotationRepo.get_draft_for_episode(db, episode_id)
    if existing is not None:
        raise ValueError("A draft annotation already exists for this episode")

    # Validate segment labels
    valid_labels = await _get_merged_labels_for_episode(db, episode_id)
    if segments:
        _validate_segment_labels(segments, valid_labels)

    annotation = await AnnotationRepo.create(
        db,
        episode_id=episode_id,
        vocabulary_id=vocabulary_id,
        segments=segments,
        source=source,
        version=1,
        status="draft",
        created_by=created_by,
        metadata_=metadata_,
    )

    return annotation


# ---------------------------------------------------------------------------
# Create new version (immutable update with optimistic locking)
# ---------------------------------------------------------------------------


async def create_annotation_version(
    db: AsyncSession,
    *,
    episode_id: str,
    expected_version: int,
    segments: list[dict] | None = None,
    status: str | None = None,
    created_by: str,
    metadata_: dict | None = None,
) -> object:
    """Create a new annotation version with optimistic locking.

    Requires expected_version. If the current max version does not match,
    raises ValueError (conflict).

    Caller is responsible for commit.

    Raises ValueError if:
    - No annotations found for episode
    - Version mismatch (concurrent modification)
    - Segment labels not in vocabulary
    """
    max_version = await AnnotationRepo.get_max_version(db, episode_id)

    if max_version is None:
        raise ValueError("No annotations found for this episode")

    if max_version != expected_version:
        raise ValueError(
            f"Version mismatch: expected {expected_version}, but current version is {max_version}. "
            f"Another user may have modified this annotation."
        )

    prev = await AnnotationRepo.get_by_version(db, episode_id, max_version)

    # Validate segment labels
    if segments:
        valid_labels = await _get_merged_labels_for_episode(db, episode_id)
        _validate_segment_labels(segments, valid_labels)

    new_annotation = await AnnotationRepo.create(
        db,
        episode_id=episode_id,
        vocabulary_id=prev.vocabulary_id,
        version=max_version + 1,
        status=status or "draft",
        segments=segments if segments else prev.segments,
        source=prev.source,
        created_by=created_by,
        metadata_=metadata_ if metadata_ is not None else prev.metadata_,
    )

    return new_annotation


# ---------------------------------------------------------------------------
# Regenerate narration
# ---------------------------------------------------------------------------


async def regenerate_narration(
    db: AsyncSession,
    annotation_id: str,
    segment_id: str,
) -> dict:
    """Regenerate narration for a single segment using the cheapest VLM (GPT-4o-mini).

    Raises ValueError if annotation/segment not found.
    Raises RuntimeError if VLM adapter unavailable or fails.

    Returns dict with narration and source marker.
    """
    annotation = await AnnotationRepo.get(db, annotation_id)
    if annotation is None:
        raise ValueError("Annotation not found")

    if not annotation.segments:
        raise ValueError("Annotation has no segments")

    target_segment = None
    for seg in annotation.segments:
        if seg.get("id") == segment_id:
            target_segment = seg
            break

    if target_segment is None:
        raise ValueError(f"Segment '{segment_id}' not found in annotation")

    try:
        from core.ensemble.adapters.gpt import GPTAdapter

        adapter = GPTAdapter()

        episode = await EpisodeRepo.get(db, annotation.episode_id)
        if episode is None:
            raise ValueError("Episode not found for this annotation")

        narration = await adapter.regenerate_segment_narration(
            episode_id=annotation.episode_id,
            start_frame=target_segment.get("start_frame", 0),
            end_frame=target_segment.get("end_frame", 0),
            label_text=target_segment.get("label_text", ""),
        )

        return {"narration": narration, "source": "ai_regenerated"}

    except ImportError:
        logger.warning("GPT-4o adapter not available for narration regeneration")
        raise RuntimeError("VLM adapter not available. Ensure the GPT-4o adapter is configured.")
    except ValueError:
        raise
    except Exception as e:
        logger.error(f"Narration regeneration failed: {e}")
        raise RuntimeError(f"Narration regeneration failed: {str(e)}")
