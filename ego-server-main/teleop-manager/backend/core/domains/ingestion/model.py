"""Ingestion job ORM model."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class IngestionJob(Base):
    __tablename__ = "ingestion_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    staging_key: Mapped[str | None] = mapped_column(String(512), nullable=True)

    detected_format: Mapped[str | None] = mapped_column(String(100), nullable=True)
    episode_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    robot_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    cameras: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    fps: Mapped[int | None] = mapped_column(Integer, nullable=True)

    target_format: Mapped[str] = mapped_column(String(100), default="robodm")
    conversion_requested: Mapped[bool] = mapped_column(Boolean, default=True)
    conversion_strategy: Mapped[str | None] = mapped_column(String(100), nullable=True)

    source_validation_passed: Mapped[bool | None] = mapped_column(nullable=True)
    source_validation_checks: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    conversion_validation_passed: Mapped[bool | None] = mapped_column(nullable=True)
    conversion_validation_checks: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    output_bucket: Mapped[str] = mapped_column(String(255), default="verlet-robotics-internal")
    output_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    output_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_file_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    status: Mapped[str] = mapped_column(String(50), default="pending")
    stage: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
