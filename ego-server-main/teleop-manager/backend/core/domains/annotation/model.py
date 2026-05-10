"""Annotation and AnnotationAssignment models."""
import uuid
from datetime import datetime

from sqlalchemy import Column, DateTime, Enum, Index, Integer, String, Text, ForeignKey, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class Annotation(Base):
    __tablename__ = "annotations"
    __table_args__ = (
        Index("ix_annotations_episode_version", "episode_id", "version"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    episode_id: Mapped[str] = mapped_column(String(36), ForeignKey("episodes.id"), nullable=False, index=True)
    vocabulary_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("vocabularies.id"), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(
        Enum("draft", "submitted", "verified", "rejected", "exported",
             name="annotation_status", create_constraint=False),
        nullable=False,
        default="draft",
        index=True,
    )
    segments: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    metadata_ = Column("metadata", JSONB, nullable=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="manual")
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnnotationAssignment(Base):
    __tablename__ = "annotation_assignments"
    __table_args__ = (
        Index(
            "uq_annotation_assignment_episode_active",
            "episode_id",
            unique=True,
            postgresql_where=text("status NOT IN ('verified', 'rejected')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    episode_id: Mapped[str] = mapped_column(String(36), ForeignKey("episodes.id"), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("tasks.id"), nullable=False, index=True)
    annotator_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="assigned",
        index=True,
    )
    rejection_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    assigned_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
