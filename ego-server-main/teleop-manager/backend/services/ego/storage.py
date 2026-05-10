"""Helpers for resolving cloud storage locations for ego data."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.r2 import get_ego_r2_bucket_name
from core.repository import EgoDatasetRepo


async def get_ego_dataset_r2_bucket(db: AsyncSession, dataset_id: str) -> str:
    """Return the Cloudflare R2 bucket that stores a dataset's ego objects."""
    dataset = await EgoDatasetRepo.get(db, dataset_id)
    configured_bucket = dataset.s3_bucket if dataset else None
    return get_ego_r2_bucket_name(configured_bucket)
