"""QC assignment model — links QC results to reviewers for distributed review."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class QcAssignment(Base):
    __tablename__ = "qc_assignments"
    __table_args__ = (
        UniqueConstraint("qc_result_id", name="uq_qc_assignment_result"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    collection_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("task_collections.id"), nullable=False, index=True
    )
    qc_result_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("qc_results.id"), nullable=False
    )
    reviewer_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        Enum("pending", "reviewed", name="qc_assignment_status", create_constraint=False),
        nullable=False,
        default="pending",
    )
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
