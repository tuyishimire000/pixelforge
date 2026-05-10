"""State machine transition rules for collections, episodes, uploads, and QC.

Also provides enum classes for typed state references.
"""
from enum import Enum


class EpisodeState(str, Enum):
    """Episode lifecycle states. Matches EPISODE_TRANSITIONS keys."""
    recording = "recording"
    finalizing = "finalizing"
    completed = "completed"
    discarded = "discarded"
    flagged = "flagged"


class StationState(str, Enum):
    """Station approval states. Matches Station.approval_status values."""
    pending = "pending"
    approved = "approved"
    rejected = "rejected"


COLLECTION_TRANSITIONS: dict[str, list[str]] = {
    "draft": ["assigned", "cancelled"],
    "assigned": ["in_progress", "cancelled"],
    "in_progress": ["paused", "completed", "cancelled"],
    "paused": ["in_progress", "cancelled"],
    "completed": ["in_progress"],
    "cancelled": [],
}

EPISODE_TRANSITIONS: dict[str, list[str]] = {
    "recording": ["finalizing", "discarded"],
    "finalizing": ["completed", "discarded"],
    "completed": ["flagged", "discarded"],
    "discarded": [],
    "flagged": ["completed", "discarded"],
}

UPLOAD_TRANSITIONS: dict[str, list[str]] = {
    "pending": ["uploading", "failed"],
    "uploading": ["completed", "failed"],
    "completed": ["verified"],
    "failed": ["pending"],  # retry
    "verified": [],
}

QC_TRANSITIONS: dict[str, list[str]] = {
    "pending": ["needs_review", "flagged", "discarded"],
    "needs_review": ["approved", "rejected", "discarded"],
    "flagged": ["approved", "rejected", "discarded"],
    "rejected": ["approved", "needs_review", "discarded"],
    "approved": ["rejected", "needs_review", "discarded"],
    "discarded": [],
}

ANNOTATION_TRANSITIONS: dict[str, list[str]] = {
    "draft": ["submitted"],
    "submitted": ["verified", "rejected"],
    "rejected": ["draft"],
    "verified": ["exported"],
    "exported": [],
}

ASSIGNMENT_TRANSITIONS: dict[str, list[str]] = {
    "assigned": ["in_progress"],
    "in_progress": ["submitted"],
    "submitted": ["verified", "rejected"],
    "rejected": ["in_progress"],
    "verified": [],
}


EGO_EPISODE_TRANSITIONS: dict[str, list[str]] = {
    "uploading": ["uploaded", "failed"],
    "uploaded": ["processing", "archived"],
    "processing": ["processed", "failed"],
    "processed": ["archived"],
    "failed": ["uploading", "processing"],  # retries
    "archived": [],
}

EGO_QC_TRANSITIONS: dict[str, list[str]] = {
    "pending": ["passed", "flagged", "rejected"],
    "passed": ["rejected"],
    "flagged": ["passed", "rejected"],
    "rejected": [],
}

def validate_transition(current: str, target: str, transitions: dict[str, list[str]]) -> None:
    """Raises ValueError if transition is invalid."""
    if current not in transitions:
        raise ValueError(f"Unknown state: {current}")
    allowed = transitions[current]
    if target not in allowed:
        raise ValueError(
            f"Invalid transition from '{current}' to '{target}'. "
            f"Allowed transitions: {allowed}"
        )
