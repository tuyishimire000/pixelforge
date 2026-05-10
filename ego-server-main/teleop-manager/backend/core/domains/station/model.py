"""Station and station event models."""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, Integer, String, Text, ForeignKey, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class Station(Base):
    __tablename__ = "stations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    station_type: Mapped[str] = mapped_column(
        Enum("single_arm", "bimanual", "teleop", "ego", name="station_type", create_constraint=False),
        nullable=False,
        default="single_arm",
    )
    hardware_config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    gpu_info: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(
        Enum("offline", "idle", "active", "recording", "error", name="station_status", create_constraint=False),
        nullable=False,
        default="offline",
        index=True,
    )
    approval_status: Mapped[str] = mapped_column(
        Enum("pending", "approved", "rejected", name="approval_status", create_constraint=False),
        nullable=False,
        default="pending",
        server_default="pending",
        index=True,
    )
    last_heartbeat: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_operator_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    facility_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("facilities.id"), nullable=True, index=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    public_key_ed25519: Mapped[str | None] = mapped_column(Text, nullable=True)
    hardware_fingerprint: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, server_default="false", nullable=False, index=True)
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Live operational data (updated every heartbeat)
    recording_status: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    upload_queue_depth: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gpu_live_stats: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    connected_hardware: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    current_operator: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    current_task_context: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    dora_session: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class StationEvent(Base):
    __tablename__ = "station_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    station_id: Mapped[str] = mapped_column(String(36), ForeignKey("stations.id"), nullable=False, index=True)
    operator_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
