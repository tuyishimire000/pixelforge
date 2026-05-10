"""Domain event type definitions.

Events decouple producers from consumers. A service emits an event after
a significant state change; other services can react asynchronously.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass(frozen=True)
class DomainEvent:
    """Base class for all domain events."""
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(frozen=True)
class EpisodeCompleted(DomainEvent):
    """Fired when an episode transitions to 'completed'."""
    episode_id: str = ""
    collection_id: str = ""
    operator_id: str | None = None


@dataclass(frozen=True)
class EpisodeDiscarded(DomainEvent):
    """Fired when an episode is discarded."""
    episode_id: str = ""
    collection_id: str = ""


@dataclass(frozen=True)
class CollectionCompleted(DomainEvent):
    """Fired when a collection reaches its target and transitions to 'completed'."""
    collection_id: str = ""
    task_id: str = ""


@dataclass(frozen=True)
class UploadCompleted(DomainEvent):
    """Fired when a dataset upload transitions to 'completed' or 'verified'."""
    upload_id: str = ""
    episode_id: str = ""


@dataclass(frozen=True)
class QcResultCreated(DomainEvent):
    """Fired when a QC result is auto-created for an episode."""
    qc_result_id: str = ""
    episode_id: str = ""
    status: str = ""


@dataclass(frozen=True)
class StationRegistered(DomainEvent):
    """Fired when a new station registers via TOFU."""
    station_id: str = ""
    station_name: str = ""


@dataclass(frozen=True)
class UserRegistered(DomainEvent):
    """Fired when a new user account is created."""
    user_id: str = ""
    email: str = ""
    role: str = ""
