"""Ensemble service routes: pipeline runs, batch triggers, cost reporting, status dashboard."""
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, require_role
from core.models import User
from core.domains.ensemble_run.schema import (
    EnsembleRunBatchResponse,
    EnsembleRunCreate,
    EnsembleRunListResponse,
    EnsembleRunResponse,
)
from services.ensemble.workflows import retry_ensemble_run, trigger_batch
from core.repository import EnsembleRunRepo

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ensemble"])


@router.post("/batch", response_model=EnsembleRunBatchResponse, status_code=status.HTTP_202_ACCEPTED)
async def trigger_batch_endpoint(
    body: EnsembleRunCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Trigger ensemble pipeline for selected episodes (manual batch)."""
    if not body.episode_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="episode_ids must not be empty",
        )

    # Validate at least the required VLM adapters are configured
    from core.ensemble.adapters.registry import (
        MIN_REQUIRED_ADAPTERS,
        get_enabled_adapters,
    )

    adapters = get_enabled_adapters()
    if len(adapters) < MIN_REQUIRED_ADAPTERS:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"Ensemble pipeline requires at least {MIN_REQUIRED_ADAPTERS} VLM adapters, "
                f"but only {len(adapters)} configured. "
                "Set GEMINI_API_KEY and ANTHROPIC_API_KEY (OPENAI_API_KEY optional)."
            ),
        )

    try:
        result = await trigger_batch(
            db,
            episode_ids=body.episode_ids,
            triggered_by=user.id,
            config_override=body.config.model_dump() if body.config else None,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))

    return EnsembleRunBatchResponse(
        run_ids=result["run_ids"],
        episode_count=result["episode_count"],
        message=result["message"],
    )


@router.post("/{episode_id}/retry", response_model=EnsembleRunResponse)
async def retry_failed_run(
    episode_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Retry the most recent failed run for an episode."""
    try:
        run = await retry_ensemble_run(db, episode_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    return run


@router.get("", response_model=list[EnsembleRunListResponse])
async def list_runs(
    status_filter: str | None = Query(None, alias="status"),
    episode_id: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """List ensemble runs with optional filtering by status and episode."""
    return await EnsembleRunRepo.list_filtered(
        db,
        status=status_filter,
        episode_id=episode_id,
        limit=limit,
        offset=offset,
    )


@router.get("/cost-summary")
async def cost_summary(
    since: datetime | None = Query(None),
    status_filter: str = Query("completed", alias="status"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Aggregate cost report for completed runs."""
    runs = await EnsembleRunRepo.list_by_status(db, status_filter, since=since)

    total_cost = 0.0
    per_adapter: dict[str, float] = {}
    synthesis_cost = 0.0
    for run in runs:
        run_total_cost = float(run.total_cost or 0.0)
        total_cost += run_total_cost

        run_adapter_cost = 0.0
        if run.adapter_results:
            for adapter_name, adapter_data in run.adapter_results.items():
                cost = adapter_data.get("cost", 0.0) if isinstance(adapter_data, dict) else 0.0
                run_adapter_cost += cost
                per_adapter[adapter_name] = per_adapter.get(adapter_name, 0.0) + cost
        synthesis_cost += max(0.0, run_total_cost - run_adapter_cost)

    run_count = len(runs)
    avg_cost = total_cost / run_count if run_count > 0 else 0.0

    return {
        "total_cost": round(total_cost, 6),
        "synthesis_cost": round(synthesis_cost, 6),
        "run_count": run_count,
        "per_adapter": {k: round(v, 6) for k, v in per_adapter.items()},
        "avg_cost_per_episode": round(avg_cost, 6),
    }


@router.get("/status-summary")
async def status_summary(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Pipeline status dashboard: count of runs by status."""
    counts = await EnsembleRunRepo.get_status_counts(db)

    return {
        "pending": counts.get("pending", 0),
        "running": counts.get("running", 0),
        "batch_pending": counts.get("batch_pending", 0),
        "completed": counts.get("completed", 0),
        "failed": counts.get("failed", 0),
        "total": sum(counts.values()),
    }


@router.get("/episode/{episode_id}", response_model=list[EnsembleRunListResponse])
async def runs_for_episode(
    episode_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get all ensemble runs for a specific episode (run history)."""
    return await EnsembleRunRepo.list_by_episode(db, episode_id)


@router.get("/{run_id}", response_model=EnsembleRunResponse)
async def get_run(
    run_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """Get full run details including adapter results, boundaries, and segments."""
    run = await EnsembleRunRepo.get(db, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ensemble run not found",
        )
    return run
