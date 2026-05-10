"""Ego episode ORM model — individual .egorec recordings within a dataset."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class EgoEpisode(Base):
    __tablename__ = "ego_episodes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("ego_datasets.id"), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    session_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    status: Mapped[str] = mapped_column(String(50), nullable=False, default="uploading", index=True)

    frame_count: Mapped[int] = mapped_column(Integer, default=0)
    duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    resolution_w: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resolution_h: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    s3_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    camera_serial: Mapped[str | None] = mapped_column(String(100), nullable=True)
    has_depth: Mapped[bool] = mapped_column(Boolean, default=True)
    has_imu: Mapped[bool] = mapped_column(Boolean, default=False)
    intrinsics: Mapped[Any | None] = mapped_column(JSONB, nullable=True)

    # QC: set during manual segment review (extract = passed, reject = rejected)
    qc_status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending", index=True)
    qc_metrics: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    qc_reviewer_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    qc_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    qc_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    qc_claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Browser-playable proxy video
    proxy_status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending")
    proxy_video_key: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Low-res browse proxy (fast triage at 4-10x speed over constrained networks)
    browse_proxy_status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending", server_default="pending")
    browse_proxy_key: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Last failure reason (cleared on successful retry)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Ego integration fields (from local-ego pipeline)
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    subcategory: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggested_intervals: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    camera_info: Mapped[Any | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
