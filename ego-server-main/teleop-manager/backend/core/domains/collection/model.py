"""Task collection model."""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, Date, DateTime, Enum, Integer, String, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class TaskCollection(Base):
    __tablename__ = "task_collections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("tasks.id"), nullable=False, index=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        Enum(
            "draft", "assigned", "in_progress", "paused", "completed", "cancelled",
            name="collection_status", create_constraint=False,
        ),
        nullable=False,
        default="draft",
        index=True,
    )
    target_episodes: Mapped[int] = mapped_column(Integer, default=0)
    completed_episodes: Mapped[int] = mapped_column(Integer, default=0)
    assigned_operator_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True, index=True)
    assigned_station_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("stations.id"), nullable=True, index=True)
    dataset_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    is_archived: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False, index=True)
    target_trials: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completed_trials: Mapped[int | None] = mapped_column(Integer, nullable=True)
    due_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
