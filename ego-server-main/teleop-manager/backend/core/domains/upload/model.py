"""Dataset upload and QC result models."""
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, Enum, Float, Integer, String, Text, ForeignKey, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class DatasetUpload(Base):
    __tablename__ = "dataset_uploads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    episode_id: Mapped[str] = mapped_column(String(36), ForeignKey("episodes.id"), nullable=False, index=True)
    station_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("stations.id"), nullable=True, index=True)
    facility_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("facilities.id"), nullable=True, index=True)
    local_directory: Mapped[str | None] = mapped_column(Text, nullable=True)
    s3_bucket: Mapped[str | None] = mapped_column(Text, nullable=True)
    s3_prefix: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        Enum(
            "pending", "uploading", "completed", "failed", "verified",
            name="upload_status", create_constraint=False,
        ),
        nullable=False,
        default="pending",
        index=True,
    )
    total_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    transferred_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    transfer_speed_bps: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    manifest: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_progress_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(Text, unique=True, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    cloud_sync_status: Mapped[str] = mapped_column(
        Enum("local_only", "syncing", "synced", "failed", "direct", name="cloud_sync_status", create_constraint=False),
        nullable=False,
        default="direct",
        server_default="direct",
    )
    cloud_sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    cloud_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class QcResult(Base):
    __tablename__ = "qc_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    episode_id: Mapped[str] = mapped_column(String(36), ForeignKey("episodes.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        Enum(
            "pending", "needs_review", "flagged", "rejected", "approved", "discarded",
            name="qc_status", create_constraint=False,
        ),
        nullable=False,
        default="pending",
        index=True,
    )
    manifest_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    hz_variance: Mapped[float | None] = mapped_column(Float, nullable=True)
    dropped_frames: Mapped[int | None] = mapped_column(Integer, nullable=True)
    alignment_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    frozen_frame_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mean_jerk: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_jerk: Mapped[float | None] = mapped_column(Float, nullable=True)
    mean_action_norm: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_action_norm: Mapped[float | None] = mapped_column(Float, nullable=True)
    idle_frame_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_zscore: Mapped[float | None] = mapped_column(Float, nullable=True)
    start_state: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    end_state: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    video_frame_aligned: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    video_frame_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    parquet_frame_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    proxy_video_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
