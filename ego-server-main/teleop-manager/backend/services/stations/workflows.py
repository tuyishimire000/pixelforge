"""Station registration, heartbeat, and event logging."""
import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from core.domains.station.model import Station
from core.repository import FacilityRepo, StationEventRepo, StationRepo


async def register_station(
    db: AsyncSession,
    name: str,
    public_key_ed25519: str,
    hardware_fingerprint: str,
    station_type: str = "single_arm",
    minio_endpoint: str | None = None,
) -> Station:
    """Register a new station via TOFU (trust on first use).

    If *minio_endpoint* is provided, attempt to auto-assign the station
    to the facility whose internal or external endpoint matches.
    """
    # Auto-resolve facility from minio endpoint
    facility_id: str | None = None
    if minio_endpoint:
        facility = await FacilityRepo.find_by_minio_endpoint(db, minio_endpoint)
        if facility:
            facility_id = facility.id

    station = await StationRepo.create(
        db,
        id=str(uuid.uuid4()),
        name=name,
        station_type=station_type,
        status="offline",
        approval_status="pending",
        public_key_ed25519=public_key_ed25519,
        hardware_fingerprint=hardware_fingerprint,
        facility_id=facility_id,
        registered_at=datetime.now(timezone.utc),
    )

    await StationEventRepo.create(
        db,
        station_id=station.id,
        event_type="registered",
        payload={
            "hardware_fingerprint": hardware_fingerprint,
            **({"facility_id": facility_id} if facility_id else {}),
        },
    )

    await db.commit()
    await db.refresh(station)
    return station


async def process_heartbeat(
    db: AsyncSession,
    station: Station,
    payload: dict,
) -> "StationEvent":
    """Process a heartbeat: update station snapshot and log event."""
    now = datetime.now(timezone.utc)
    station.last_heartbeat = now
    station.status = payload.get("status", "active")

    # Persist GPU static info when present (sent on first heartbeat after startup)
    gpu_status = payload.get("gpu_status")
    if gpu_status and "static" in gpu_status:
        station.gpu_info = gpu_status["static"]

    # Persist live operational data
    station.recording_status = payload.get("recording_status")

    upload_queue = payload.get("upload_queue")
    if upload_queue and isinstance(upload_queue, dict):
        station.upload_queue_depth = upload_queue.get("pending_count")
    else:
        station.upload_queue_depth = None

    if gpu_status and "live" in gpu_status:
        station.gpu_live_stats = gpu_status["live"]

    # Only update hardware/operator/task/version/session when present (full snapshot heartbeats)
    if "connected_hardware" in payload:
        station.connected_hardware = payload["connected_hardware"]

    if "operator" in payload:
        operator_info = payload["operator"]
        station.current_operator = operator_info
        if operator_info and isinstance(operator_info, dict):
            station.current_operator_id = operator_info.get("id")
        else:
            station.current_operator_id = None

    if "current_task_context" in payload:
        station.current_task_context = payload["current_task_context"]

    if "app_version" in payload:
        station.app_version = payload["app_version"]

    if "dora_session" in payload:
        station.dora_session = payload["dora_session"]

    event = await StationEventRepo.create(
        db,
        station_id=station.id,
        event_type="heartbeat",
        payload=payload,
    )
    await db.commit()
    await db.refresh(station)
    return event


async def log_station_event(
    db: AsyncSession,
    station_id: str,
    event_type: str,
    payload: dict | None = None,
    operator_id: str | None = None,
) -> "StationEvent":
    """Append a station event."""
    event = await StationEventRepo.create(
        db,
        station_id=station_id,
        operator_id=operator_id,
        event_type=event_type,
        payload=payload,
    )
    await db.commit()
    await db.refresh(event)
    return event


async def approve_station(
    db: AsyncSession,
    station: Station,
    approval_status: str,
) -> Station:
    """Set a station's approval status (approved or rejected)."""
    if approval_status not in ("approved", "rejected"):
        raise ValueError(f"Invalid approval_status: {approval_status}")
    station.approval_status = approval_status
    await StationEventRepo.create(
        db,
        station_id=station.id,
        event_type=f"approval_{approval_status}",
        payload={"approval_status": approval_status},
    )
    await db.commit()
    await db.refresh(station)
    return station


async def rotate_station_key(
    db: AsyncSession,
    station: Station,
    new_public_key: str,
) -> Station:
    """Rotate a station's Ed25519 public key."""
    station.public_key_ed25519 = new_public_key

    await StationEventRepo.create(
        db,
        station_id=station.id,
        event_type="key_rotated",
    )

    await db.commit()
    await db.refresh(station)
    return station
