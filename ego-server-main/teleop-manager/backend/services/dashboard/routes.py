"""Dashboard service routes: analytics overview, activity feed, admin summary."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user
from core.models import User
from services.dashboard.workflows import get_activity_feed, get_admin_summary, get_dashboard_overview

router = APIRouter(tags=["dashboard"])


@router.get("/overview")
async def overview(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return await get_dashboard_overview(db)


@router.get("/activity")
async def activity(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Cross-entity activity feed. Merges recent events from multiple tables."""
    return await get_activity_feed(db, limit=limit, offset=offset)


@router.get("/admin-summary")
async def admin_summary(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Rich admin dashboard summary with QC, collections, station health, leaderboard, alerts."""
    return await get_admin_summary(db)
