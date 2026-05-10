"""Trial model."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, Float, Integer, String, Text, ForeignKey, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class Trial(Base):
    __tablename__ = "trials"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    collection_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("task_collections.id"), nullable=True, index=True)
    episode_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("episodes.id"), nullable=True, index=True)
    station_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("stations.id"), nullable=True, index=True)
    operator_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True, index=True)
    model_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("models.id"), nullable=True, index=True)
    trial_index: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[str | None] = mapped_column(
        Enum("success", "failure", "partial", "error", name="trial_result", create_constraint=False),
        nullable=True,
    )
    duration_secs: Mapped[float | None] = mapped_column(Float, nullable=True)
    metrics: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    intervention_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    intervention_events: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    progress: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
