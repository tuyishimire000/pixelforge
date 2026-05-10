"""Ego dataset ORM model — top-level grouping of egocentric recordings."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class EgoDataset(Base):
    __tablename__ = "ego_datasets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    collector_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True, index=True)
    facility_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("facilities.id"), nullable=True, index=True)
    device_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    station_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("stations.id"), nullable=True, index=True)
    target_episodes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    s3_bucket: Mapped[str | None] = mapped_column(Text, nullable=True)
    s3_prefix: Mapped[str | None] = mapped_column(Text, nullable=True)
    episode_count: Mapped[int] = mapped_column(Integer, default=0)
    total_duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    total_size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    review_priority: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="active", index=True)
    extra_metadata: Mapped[Any | None] = mapped_column("metadata", JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
