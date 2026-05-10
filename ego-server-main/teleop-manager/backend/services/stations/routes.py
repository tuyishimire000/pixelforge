"""Stations service routes: CRUD, register (TOFU), heartbeat (sig verify), events, rotate-key, WebSocket."""
import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db, async_session_factory
from core.domains.config_change.utils import log_config_change
from core.domains.user.middleware import get_current_user, require_role
from core.domains.station.auth import require_approved_station, verify_station_signature
from core.models import User
from core.domains.station.schema import (
    StationApprovalUpdate,
    StationCreate,
    StationEventResponse,
    StationHardwareConfigUpdate,
    StationRegister,
    StationResponse,
    StationUpdate,
)
from services.stations.workflows import (
    approve_station,
    log_station_event,
    process_heartbeat,
    register_station,
    rotate_station_key,
)
from core.domains.user.auth import decode_access_token

from core.infrastructure.config import settings
from core.middleware.rate_limit import limiter, station_limiter
from core.repository import ConfigChangeRepo, StationEventRepo, StationRepo

router = APIRouter(tags=["stations"])
ws_router = APIRouter(tags=["websocket"])


@router.get("", response_model=list[StationResponse])
@limiter.limit("200/minute")
async def list_stations(
    request: Request,
    include_archived: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    return await StationRepo.list_active(db, include_archived=include_archived)


@router.post("", response_model=StationResponse, status_code=status.HTTP_201_CREATED)
async def create_station(
    body: StationCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("admin")),
):
    station = await StationRepo.create(db, **body.model_dump())
    await db.commit()
    return station


@router.get("/{station_id}", response_model=StationResponse)
async def get_station(
    station_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    station = await StationRepo.get(db, station_id)
    if station is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")
    return station


@router.patch("/{station_id}", response_model=StationResponse)
async def update_station(
    station_id: str,
    body: StationUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("admin")),
):
    station = await StationRepo.get(db, station_id)
    if station is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")

    # Capture old config for audit
    old_hw_config = station.hardware_config.copy() if station.hardware_config else None

    updates = body.model_dump(exclude_unset=True)
    updated = await StationRepo.update(db, station_id, **updates)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")

    # Log config change if hardware_config was updated
    if "hardware_config" in updates:
        await log_config_change(db, "station", station_id, old_hw_config, updated.hardware_config, changed_by=_user.id)

    await db.commit()
    return updated


@router.delete("/{station_id}", status_code=status.HTTP_204_NO_CONTENT)
async def archive_station(
    station_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("admin")),
):
    station = await StationRepo.get(db, station_id)
    if station is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")
    await StationRepo.update(db, station_id, is_archived=True)
    await db.commit()


@router.post("/{station_id}/restore", status_code=status.HTTP_204_NO_CONTENT)
async def restore_station(
    station_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("admin")),
):
    station = await StationRepo.get(db, station_id)
    if station is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")
    await StationRepo.update(db, station_id, is_archived=False)
    await db.commit()


@router.patch("/{station_id}/hardware-config", response_model=StationResponse)
async def update_hardware_config(
    station_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Update a station's hardware_config using station signature auth.

    This allows any operator on the physical station to sync hardware
    configuration without needing admin privileges. Only approved stations
    can call this endpoint (verified via Ed25519 signature).
    """
    station = await require_approved_station(station_id, request, db)

    body = await request.body()
    try:
        payload = json.loads(body) if body else {}
    except (json.JSONDecodeError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid JSON: {e}")

    parsed = StationHardwareConfigUpdate.model_validate(payload)

    old_hw_config = station.hardware_config.copy() if station.hardware_config else None
    updated = await StationRepo.update(db, station_id, hardware_config=parsed.hardware_config)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")

    await log_config_change(db, "station", station_id, old_hw_config, updated.hardware_config, changed_by=None)
    await db.commit()
    return updated


@router.get("/{station_id}/config-history")
async def get_station_config_history(
    station_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    changes = await ConfigChangeRepo.list_by_entity(db, "station", station_id, limit=50)
    return [
        {
            "id": c.id,
            "changed_by": c.changed_by,
            "change_summary": c.change_summary,
            "created_at": c.created_at.isoformat(),
        }
        for c in changes
    ]


# --- Approval (admin only) ---

@router.patch("/{station_id}/approve", response_model=StationResponse)
async def approve_station_endpoint(
    station_id: str,
    body: StationApprovalUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("admin")),
):
    station = await StationRepo.get(db, station_id)
    if station is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")
    updated = await approve_station(db, station, body.approval_status)
    return updated


# --- Registration (TOFU) ---

@router.post("/register", response_model=StationResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
async def register(request: Request, body: StationRegister, db: AsyncSession = Depends(get_db)):
    station = await register_station(
        db,
        name=body.name,
        public_key_ed25519=body.public_key_ed25519,
        hardware_fingerprint=body.hardware_fingerprint,
        station_type=body.station_type,
        minio_endpoint=body.minio_endpoint,
    )
    return station


# --- Heartbeat (station signature required) ---

@router.post("/{station_id}/heartbeat")
@station_limiter.limit("120/minute")
async def heartbeat(
    station_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    station = await verify_station_signature(station_id, request, db)
    body = await request.body()
    try:
        payload = json.loads(body) if body else {}
    except (json.JSONDecodeError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid JSON: {e}")
    event = await process_heartbeat(db, station, payload)
    return {"ok": True, "event_id": event.id}


# --- Storage credentials (station signature required) ---

@router.post("/{station_id}/storage-credentials")
@station_limiter.limit("10/minute")
async def get_storage_credentials(
    station_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Return R2 storage credentials for direct upload.

    Authenticated via Ed25519 station signature. Returns org-wide R2
    credentials — stations are trusted devices enrolled via TOFU.
    Ego stations get the ego-specific bucket; all others get the default.
    """
    station = await require_approved_station(station_id, request, db)

    if not settings.r2_endpoint_url or not settings.r2_access_key_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="R2 storage not configured on this server",
        )

    bucket = settings.r2_ego_bucket_name if station.station_type == "ego" else settings.r2_bucket_name

    return {
        "endpoint": settings.r2_endpoint_url,
        "access_key": settings.r2_access_key_id,
        "secret_key": settings.r2_secret_access_key,
        "bucket": bucket,
        "region": "auto",
    }


# --- Events (station signature required) ---

@router.post("/{station_id}/events")
async def create_event(
    station_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    station = await verify_station_signature(station_id, request, db)
    body = await request.body()
    try:
        payload = json.loads(body) if body else {}
    except (json.JSONDecodeError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid JSON: {e}")
    event = await log_station_event(
        db,
        station_id=station.id,
        event_type=payload.get("event_type", "unknown"),
        payload=payload.get("payload"),
    )
    return {"ok": True, "event_id": event.id}


# --- Event listing (dashboard user auth) ---

@router.get("/{station_id}/events", response_model=list[StationEventResponse])
async def list_station_events(
    station_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    event_type: str | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """List station events for the dashboard. Paginated and filterable by event_type."""
    # Verify station exists
    station = await StationRepo.get(db, station_id)
    if station is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")

    events = await StationEventRepo.list_for_station(
        db, station_id, event_type=event_type, offset=offset, limit=limit
    )
    return events


# --- Approval status (station signature required) ---


@router.get("/{station_id}/approval-status")
async def get_approval_status(
    station_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Return the station's approval status. Authenticated by station signature only (no Bearer token needed)."""
    station = await verify_station_signature(station_id, request, db)
    return {"approval_status": station.approval_status}


# --- Key rotation (station signature required) ---

@router.post("/{station_id}/rotate-key", response_model=StationResponse)
async def rotate_key(
    station_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    station = await verify_station_signature(station_id, request, db)
    body = await request.body()
    try:
        payload = json.loads(body) if body else {}
    except (json.JSONDecodeError, ValueError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid JSON: {e}")
    new_key = payload.get("new_public_key")
    if not new_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="new_public_key required")
    updated = await rotate_station_key(db, station, new_key)
    return updated


# --- WebSocket (real-time station updates) ---

@ws_router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket, token: str = Query(None)):
    # Accept connection first, then authenticate via first message or query param
    await ws.accept()

    payload = None

    # If token is provided via query param (backward compatibility)
    if token:
        payload = decode_access_token(token)
        if payload is None:
            await ws.close(code=4001, reason="Invalid token")
            return
    else:
        # Wait for authentication message
        try:
            # Set a timeout for authentication message
            auth_message = await asyncio.wait_for(ws.receive_json(), timeout=10.0)

            if not isinstance(auth_message, dict) or auth_message.get("type") != "auth":
                await ws.close(code=4001, reason="Expected auth message")
                return

            auth_token = auth_message.get("token")
            if not auth_token:
                await ws.close(code=4001, reason="Missing token in auth message")
                return

            payload = decode_access_token(auth_token)
            if payload is None:
                await ws.close(code=4001, reason="Invalid token")
                return

        except WebSocketDisconnect:
            return
        except (asyncio.TimeoutError, json.JSONDecodeError):
            await ws.close(code=4001, reason="Authentication timeout or invalid message")
            return
        except Exception:
            await ws.close(code=4001, reason="Authentication failed")
            return

    # Authentication successful, start sending updates
    try:
        while True:
            async with async_session_factory() as db:
                stations = await StationRepo.list_active(db)
                data = [
                    {
                        "id": s.id,
                        "name": s.name,
                        "status": s.status,
                        "last_heartbeat": s.last_heartbeat.isoformat() if s.last_heartbeat else None,
                        "recording_status": s.recording_status,
                        "upload_queue_depth": s.upload_queue_depth,
                        "gpu_live_stats": s.gpu_live_stats,
                        "connected_hardware": s.connected_hardware,
                        "current_operator": s.current_operator,
                        "current_task_context": s.current_task_context,
                        "app_version": s.app_version,
                        "dora_session": s.dora_session,
                    }
                    for s in stations
                ]
            await ws.send_json({"type": "station_update", "stations": data})
            await asyncio.sleep(2)
    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await ws.close()
        except Exception:
            pass
