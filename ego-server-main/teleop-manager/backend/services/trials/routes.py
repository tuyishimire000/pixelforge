"""Trials service routes: CRUD with eval criteria auto-derivation."""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user
from core.models import User, Trial
from core.schemas.eval_criteria import derive_trial_result
from core.domains.trial.schema import TrialCreate, TrialUpdate, TrialResponse
from core.repository import TaskRepo, TrialRepo

router = APIRouter(tags=["trials"])


@router.get("", response_model=list[TrialResponse])
async def list_trials(
    collection_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    if collection_id:
        return await TrialRepo.list_by_collection(db, collection_id)
    return await TrialRepo.list(db)


@router.post("", response_model=TrialResponse, status_code=status.HTTP_201_CREATED)
async def create_trial(
    body: TrialCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    trial = await TrialRepo.create(db, **body.model_dump(), operator_id=user.id)
    await db.commit()
    await db.refresh(trial)
    return trial


@router.get("/{trial_id}", response_model=TrialResponse)
async def get_trial(
    trial_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    trial = await TrialRepo.get(db, trial_id)
    if trial is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trial not found")
    return trial


@router.patch("/{trial_id}", response_model=TrialResponse)
async def update_trial(
    trial_id: str,
    body: TrialUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    updates = body.model_dump(exclude_unset=True)

    updated = await TrialRepo.update(db, trial_id, **updates)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trial not found")

    # Auto-derive result and progress from condition responses
    if "metrics" in updates and updated.metrics and isinstance(updated.metrics, dict):
        conditions = updated.metrics.get("conditions")
        if conditions and isinstance(conditions, dict):
            eval_criteria = await _get_eval_criteria_for_trial(updated, db)
            if eval_criteria and eval_criteria.get("schema_version") == 2:
                result, progress = derive_trial_result(eval_criteria, conditions)
                updated = await TrialRepo.update(db, trial_id, result=result, progress=progress)

    await db.commit()
    return updated


async def _get_eval_criteria_for_trial(
    trial: Trial, db: AsyncSession
) -> dict | None:
    """Look up the eval_criteria for the task associated with this trial.

    Path: trial.collection_id -> TaskCollection.task_id -> Task.eval_criteria
    """
    if not trial.collection_id:
        return None
    return await TaskRepo.get_eval_criteria_for_collection(db, trial.collection_id)
