"""Ego segment ORM model — curated .egorec clips extracted from episodes."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class EgoSegment(Base):
    """Curated segment extracted from an ego episode.

    Stored at segments/{dataset_id}/{episode_id}/{id}.egorec in R2.
    Long-term curated data — episodes may be pruned, segments are kept.
    """

    __tablename__ = "ego_segments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    episode_id: Mapped[str] = mapped_column(String(36), ForeignKey("ego_episodes.id"), nullable=False, index=True)
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("ego_datasets.id"), nullable=False, index=True)
    start_s: Mapped[float] = mapped_column(Float, nullable=False)
    end_s: Mapped[float] = mapped_column(Float, nullable=False)
    duration_s: Mapped[float] = mapped_column(Float, nullable=False)

    s3_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending", index=True)

    # Pipeline output keys (from local-ego workers)
    clean_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    hamer_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    rrd_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    overlay_key: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Quality metrics from HaMeR
    hand_coverage: Mapped[float | None] = mapped_column(Float, nullable=True)
    mean_hand_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Camera intrinsics and metadata
    camera_info: Mapped[Any | None] = mapped_column(JSONB, nullable=True)
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    subcategory: Mapped[str | None] = mapped_column(Text, nullable=True)
    egodex_keys: Mapped[Any | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
