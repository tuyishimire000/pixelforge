"""EnsembleRun model -- stores per-episode ensemble VLM pipeline results."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, Index, Integer, String, Text, ForeignKey, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class EnsembleRun(Base):
    __tablename__ = "ensemble_runs"
    __table_args__ = (
        Index("ix_ensemble_runs_status", "status"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    episode_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("episodes.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )
    adapter_results: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    boundaries: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    agreement_scores: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    segments: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    total_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    triggered_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
