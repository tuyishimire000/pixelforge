"""DatasetEpisode model — ledger tracking which episodes are in a dataset."""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class DatasetEpisode(Base):
    __tablename__ = "dataset_episodes"
    __table_args__ = (
        UniqueConstraint("dataset_id", "episode_id", name="uq_dataset_episode"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("task_datasets.id"), nullable=False, index=True)
    episode_id: Mapped[str] = mapped_column(String(36), ForeignKey("episodes.id"), nullable=False)
    dataset_index: Mapped[int] = mapped_column(Integer, nullable=False)
    source_prefix: Mapped[str] = mapped_column(Text, nullable=False)
    source_ep_index: Mapped[int] = mapped_column(Integer, nullable=False)
    frame_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_secs: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    parquet_synced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    videos_synced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
