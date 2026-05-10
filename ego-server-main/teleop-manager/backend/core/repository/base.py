"""Backward-compat shim — canonical location is core.base.repository."""
from core.base.repository import BaseRepository  # noqa: F401

__all__ = ["BaseRepository"]
