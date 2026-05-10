"""Admin endpoints — enrollment token management and station listing."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, status

from products.facility.auth import verify_admin_token
from products.facility.models import (
    CreateEnrollmentTokenRequest,
    EnrolledStationSummary,
    EnrollmentTokenResponse,
)

router = APIRouter()


@router.post(
    "/facility/admin/enrollment-tokens",
    response_model=EnrollmentTokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_admin_token)],
)
async def create_enrollment_token(
    request: Request,
    body: CreateEnrollmentTokenRequest,
) -> EnrollmentTokenResponse:
    """Generate a new enrollment token for station provisioning."""
    store = request.app.state.store
    result = await store.run(
        store.create_enrollment_token,
        max_uses=body.max_uses,
        expires_in_hours=body.expires_in_hours,
    )
    return EnrollmentTokenResponse(**result)


@router.get(
    "/facility/admin/enrollment-tokens",
    response_model=list[EnrollmentTokenResponse],
    dependencies=[Depends(verify_admin_token)],
)
async def list_enrollment_tokens(request: Request) -> list[EnrollmentTokenResponse]:
    """List all enrollment tokens."""
    store = request.app.state.store
    tokens = await store.run(store.list_enrollment_tokens)
    return [
        EnrollmentTokenResponse(
            token=t["token"],
            expires_at=t["expires_at"],
            max_uses=t["max_uses"],
            use_count=t["use_count"],
            revoked=bool(t["revoked"]),
        )
        for t in tokens
    ]


@router.get(
    "/facility/admin/stations",
    response_model=list[EnrolledStationSummary],
    dependencies=[Depends(verify_admin_token)],
)
async def list_enrolled_stations(request: Request) -> list[EnrolledStationSummary]:
    """List all enrolled stations with credential status."""
    store = request.app.state.store
    stations = await store.run(store.list_stations)
    return [
        EnrolledStationSummary(
            station_id=s["station_id"],
            station_name=s["station_name"],
            station_type=s["station_type"],
            minio_access_key=s["minio_access_key"],
            credential_expires_at=s["credential_expires_at"],
            cloud_registered=bool(s["cloud_registered"]),
            enrolled_at=s["enrolled_at"],
            last_heartbeat_at=s.get("last_heartbeat_at"),
        )
        for s in stations
    ]


@router.delete(
    "/facility/admin/stations/{station_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_admin_token)],
)
async def revoke_station(request: Request, station_id: str) -> None:
    """Revoke a station's enrollment and delete its MinIO credentials."""
    registry = request.app.state.registry
    try:
        revoked = await asyncio.to_thread(registry.revoke_station, station_id)
        if not revoked:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Station not found",
            )
    except RuntimeError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e),
        )
