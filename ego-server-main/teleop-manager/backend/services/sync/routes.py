"""Sync service routes: batch sync push endpoint for offline station data synchronization."""
import json
import logging
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.station.auth import require_approved_station
from services.sync.workflows import process_sync_batch
from core.middleware.rate_limit import sync_limiter

logger = logging.getLogger(__name__)

router = APIRouter(tags=["sync"])


# ---------------------------------------------------------------------------
# Schemas (sync-specific, defined inline)
# ---------------------------------------------------------------------------


class SyncOperation(BaseModel):
    op: Literal["create_episode", "update_episode", "create_upload", "update_upload"]
    idempotency_key: str
    payload: dict
    queued_at: datetime


class SyncPushRequest(BaseModel):
    station_id: str
    operations: list[SyncOperation]


class SyncOperationError(BaseModel):
    index: int
    op: str
    idempotency_key: str
    error: str


class SyncPushResponse(BaseModel):
    applied: int
    skipped: int
    errors: list[dict]


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------


@router.post("/push", response_model=SyncPushResponse)
@sync_limiter.limit("60/minute")
async def sync_push(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Accept a batch of offline-queued changes from a station.

    Authentication: station signature (X-Station-Signature header).
    The station_id is extracted from the JSON body and used to look up
    the station's registered public key for signature verification.
    """
    # 1. Read and parse body to extract station_id
    body_bytes = await request.body()
    try:
        body_json = json.loads(body_bytes)
    except (json.JSONDecodeError, ValueError) as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid JSON body: {e}",
        )

    station_id = body_json.get("station_id")
    if not station_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="station_id is required",
        )

    # Cache station_id for rate limiter key function
    request.state.station_id = station_id

    # 2. Verify station signature AND approval status
    await require_approved_station(station_id, request, db)

    # 3. Parse full request
    try:
        req = SyncPushRequest(**body_json)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid sync push request: {e}",
        )

    # 4. Delegate batch processing to core feature
    operations = [
        {"op": op.op, "idempotency_key": op.idempotency_key, "payload": op.payload}
        for op in req.operations
    ]
    result = await process_sync_batch(db, req.station_id, operations)

    # 5. Commit all successful operations
    await db.commit()

    return SyncPushResponse(
        applied=result["applied"],
        skipped=result["skipped"],
        errors=result["errors"],
    )
