"""SQLAlchemy DeclarativeBase — the single definition of Base.

This module lives outside `core/models/` so that domain model files can
import Base without triggering the models barrel (`core/models/__init__.py`),
which re-imports all domain models and would create a circular dependency.

Domain models:   from core.base.model import Base
Everything else: from core.models import Base  (re-exported by the barrel)
"""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
