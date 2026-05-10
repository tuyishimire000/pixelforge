"""Sync and heartbeat relay endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status

from products.facility.auth import verify_station_signature
from products.facility.models import (
    HeartbeatRequest,
    HeartbeatResponse,
    StationAuth,
    SyncPushRequest,
    SyncPushResponse,
)

router = APIRouter()


@router.post("/facility/heartbeat", response_model=HeartbeatResponse)
async def station_heartbeat(
    request: Request,
    body: HeartbeatRequest,
    station: StationAuth = Depends(verify_station_signature),
) -> HeartbeatResponse:
    """Receive station heartbeat — cached locally and relayed to cloud."""
    if body.station_id != station.station_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Station ID mismatch",
        )

    registry = request.app.state.registry
    store = request.app.state.store
    cloud_sync = request.app.state.cloud_sync

    # Update local heartbeat timestamp (sync SQLite → run off event loop)
    await store.run(registry.record_heartbeat, station.station_id)

    # Queue for cloud sync — include minute-resolution timestamp so each
    # heartbeat gets its own idempotency key (not deduped across time).
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M")
    idem_key = f"hb-{station.station_id}-{ts}"
    payload = body.model_dump()
    await store.run(
        store.enqueue_sync,
        op="heartbeat",
        station_id=station.station_id,
        payload=payload,
        idempotency_key=idem_key,
    )

    # Try immediate push
    cloud_synced = await cloud_sync.push_now(
        "heartbeat", station.station_id, payload, idem_key,
    )

    return HeartbeatResponse(acknowledged=True, cloud_synced=cloud_synced)


@router.post("/facility/sync/push", response_model=SyncPushResponse)
async def sync_push(
    request: Request,
    body: SyncPushRequest,
    station: StationAuth = Depends(verify_station_signature),
) -> SyncPushResponse:
    """Receive episode metadata — cached locally and forwarded to cloud.

    Used for offline relay: station pushes metadata to facility,
    facility forwards to cloud when connectivity is available.
    """
    if body.station_id != station.station_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Station ID mismatch",
        )

    store = request.app.state.store
    cloud_sync = request.app.state.cloud_sync

    # Queue in SQLite (sync → run off event loop)
    await store.run(
        store.enqueue_sync,
        op=body.op,
        station_id=station.station_id,
        payload=body.payload,
        idempotency_key=body.idempotency_key,
    )

    # Try immediate push
    cloud_synced = await cloud_sync.push_now(
        body.op, station.station_id, body.payload, body.idempotency_key,
    )

    return SyncPushResponse(queued=True, cloud_synced=cloud_synced)
