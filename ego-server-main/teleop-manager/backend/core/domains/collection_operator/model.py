"""Collection-Operator many-to-many junction table."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.base.model import Base


class CollectionOperator(Base):
    __tablename__ = "collection_operators"
    __table_args__ = (
        UniqueConstraint("collection_id", "operator_id", name="uq_collection_operator"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    collection_id: Mapped[str] = mapped_column(String(36), ForeignKey("task_collections.id", ondelete="CASCADE"), nullable=False, index=True)
    operator_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
