"""Episode model."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, Float, Index, Integer, String, Text, ForeignKey, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class Episode(Base):
    __tablename__ = "episodes"
    __table_args__ = (
        # Partial unique index: only enforced for non-discarded episodes.
        # This allows gap-filling — a new recording can reuse the same
        # (collection, index, station) slot after the previous episode
        # was discarded.
        Index(
            "uq_episodes_collection_index_station",
            "collection_id", "episode_index", "station_id",
            unique=True,
            postgresql_where=text("status != 'discarded'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    collection_id: Mapped[str] = mapped_column(String(36), ForeignKey("task_collections.id"), nullable=False, index=True)
    station_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("stations.id"), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    operator_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True, index=True)
    episode_index: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(
        Enum(
            "recording", "finalizing", "completed", "discarded", "flagged",
            name="episode_status", create_constraint=False,
        ),
        nullable=False,
        default="recording",
        index=True,
    )
    frame_count: Mapped[int] = mapped_column(Integer, default=0)
    duration_secs: Mapped[float] = mapped_column(Float, default=0.0)
    task_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    dataset_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    parquet_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    video_paths: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    camera_config: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
