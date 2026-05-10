"""Task and model models."""
import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import Boolean, DateTime, Enum, Integer, String, Text, ForeignKey, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    task_type: Mapped[str] = mapped_column(
        Enum("data_collection", "model_eval", "dagger", "qc_review", name="task_type", create_constraint=False),
        nullable=False,
        default="data_collection",
    )
    objects_list: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    expected_action_sequence: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    setup_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    robot_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    model_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("models.id"), nullable=True)
    qc_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    eval_criteria: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    intervention_conditions: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    demo_video_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    assignment_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    review_priority: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Model(Base):
    __tablename__ = "models"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    checkpoint_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_type: Mapped[str] = mapped_column(
        Enum("openpi", "xvla", "smolvla", name="model_type", create_constraint=False),
        nullable=False,
    )
    checkpoint_source: Mapped[str] = mapped_column(String(20), nullable=False, server_default="minio")
    hf_repo_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    hf_revision: Mapped[str | None] = mapped_column(String(255), nullable=True)
    checkpoint_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    checkpoint_size_bytes: Mapped[int | None] = mapped_column(sa.BigInteger, nullable=True)
    config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    min_vram_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tags: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    input_shape: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    output_shape: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true", nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
