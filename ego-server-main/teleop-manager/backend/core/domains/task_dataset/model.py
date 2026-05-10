"""Task dataset model — aggregated dataset for a task."""
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, Integer, String, Text, ForeignKey, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class TaskDataset(Base):
    __tablename__ = "task_datasets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("tasks.id"), nullable=False, index=True)
    s3_bucket: Mapped[str | None] = mapped_column(Text, nullable=True)
    s3_prefix: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="building",
    )
    total_episodes: Mapped[int] = mapped_column(Integer, default=0)
    total_frames: Mapped[int] = mapped_column(Integer, default=0)
    total_duration_secs: Mapped[float] = mapped_column(Float, default=0.0)
    total_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source_collection_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    qc_filter_used: Mapped[str | None] = mapped_column(String(50), nullable=True)
    skipped_episodes: Mapped[int] = mapped_column(Integer, default=0)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    is_showcase: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False, default=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    episode_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
