"""Station signature verification middleware."""
from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.models import Station
from core.integrations.crypto import verify_ed25519_signature
from core.repository import StationRepo


async def verify_station_signature(
    station_id: str,
    request: Request,
    db: AsyncSession,
) -> Station:
    """Verify the X-Station-Signature header against the station's registered public key.

    This is a plain async function (not a FastAPI Depends) -- callers pass the db session
    to avoid creating a second connection that conflicts with asyncpg.
    """
    signature_b64 = request.headers.get("X-Station-Signature")
    if not signature_b64:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing X-Station-Signature header",
        )

    station = await StationRepo.get(db, station_id)
    if station is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")

    if not station.public_key_ed25519:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Station has no registered public key",
        )

    body = await request.body()
    if not verify_ed25519_signature(station.public_key_ed25519, body, signature_b64):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid station signature",
        )

    return station


async def require_approved_station(
    station_id: str,
    request: Request,
    db: AsyncSession,
) -> Station:
    """Verify station signature AND require approved status.

    Use this for data operations (sync/push, uploads) where only approved
    stations should be allowed. Heartbeats, registration, approval-status
    checks, and events should use verify_station_signature directly.
    """
    station = await verify_station_signature(station_id, request, db)
    if station.approval_status != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Station not approved for data operations (status: {station.approval_status})",
        )
    return station
