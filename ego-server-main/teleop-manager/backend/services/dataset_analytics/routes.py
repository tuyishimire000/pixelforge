"""Dataset analytics routes: overview stats, episode metrics, and pre-computed insights."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user
from core.models import User
from core.domains.task_dataset.schema import (
    DatasetOverviewResponse,
    DatasetEpisodesResponse,
    DatasetInsightsResponse,
)

from .workflows import compute_dataset_overview, compute_dataset_episodes, get_dataset_insights

logger = logging.getLogger(__name__)

router = APIRouter(tags=["dataset-analytics"])


@router.get("/{dataset_id}/overview", response_model=DatasetOverviewResponse)
async def dataset_overview(
    dataset_id: str,
    bin_count: int = Query(20, ge=5, le=50),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Aggregate QC stats + histogram distributions for a dataset."""
    result = await compute_dataset_overview(db, dataset_id, bin_count)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    return result


@router.get("/{dataset_id}/episodes", response_model=DatasetEpisodesResponse)
async def dataset_episodes(
    dataset_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Per-episode metrics + operator aggregates for a dataset."""
    result = await compute_dataset_episodes(db, dataset_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    return result


@router.get("/{dataset_id}/insights", response_model=DatasetInsightsResponse)
async def dataset_insights(
    dataset_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Return pre-computed insights (autocorrelation, variance, PCA) from S3 cache."""
    result = await get_dataset_insights(db, dataset_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    return result
