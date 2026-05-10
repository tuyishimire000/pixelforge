"""Facility model — physical site with its own MinIO storage."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class Facility(Base):
    __tablename__ = "facilities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    tailscale_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    minio_internal_endpoint: Mapped[str] = mapped_column(Text, nullable=False, default="http://localhost:9000")
    minio_external_endpoint: Mapped[str] = mapped_column(Text, nullable=False, default="http://localhost:9000")
    minio_access_key: Mapped[str] = mapped_column(Text, nullable=False, default="teleop-admin")
    minio_secret_key: Mapped[str] = mapped_column(Text, nullable=False, default="changeme-in-production")
    minio_bucket: Mapped[str] = mapped_column(String(255), nullable=False, default="teleop-staging")
    minio_region: Mapped[str] = mapped_column(String(50), nullable=False, default="us-east-1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
