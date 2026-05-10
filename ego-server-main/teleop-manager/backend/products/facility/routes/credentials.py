"""Credential lifecycle endpoints — refresh and status check."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, status

from products.facility.auth import verify_station_signature
from products.facility.models import (
    CredentialRefreshRequest,
    CredentialRefreshResponse,
    CredentialStatus,
    StationAuth,
)

router = APIRouter()


@router.post(
    "/facility/credentials/refresh",
    response_model=CredentialRefreshResponse,
)
async def refresh_credentials(
    request: Request,
    body: CredentialRefreshRequest,
    station: StationAuth = Depends(verify_station_signature),
) -> CredentialRefreshResponse:
    """Rotate MinIO credentials for the authenticated station.

    Station should call this when credentials are within the refresh window
    (default: 7 days before expiry).
    """
    if body.station_id != station.station_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Station ID mismatch",
        )

    registry = request.app.state.registry
    try:
        result = await asyncio.to_thread(registry.refresh_credentials, station.station_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    return CredentialRefreshResponse(**result)


@router.get(
    "/facility/credentials/status",
    response_model=CredentialStatus,
)
async def credential_status(
    request: Request,
    station: StationAuth = Depends(verify_station_signature),
) -> CredentialStatus:
    """Check credential expiry and facility health."""
    registry = request.app.state.registry
    try:
        result = await asyncio.to_thread(registry.get_credential_status, station.station_id)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    return CredentialStatus(**result)
