"""Station enrollment endpoint."""

import asyncio
from functools import partial

from fastapi import APIRouter, HTTPException, Request, status

from products.facility.models import EnrollRequest, EnrollResponse

router = APIRouter()


@router.post(
    "/facility/enroll",
    response_model=EnrollResponse,
    status_code=status.HTTP_201_CREATED,
)
async def enroll_station(request: Request, body: EnrollRequest) -> EnrollResponse:
    """Enroll a station with an enrollment token.

    The station provides its Ed25519 public key (TOFU) and receives
    per-station MinIO credentials in return.
    """
    registry = request.app.state.registry

    try:
        result = await asyncio.to_thread(
            partial(
                registry.enroll,
                enrollment_token=body.enrollment_token,
                station_name=body.station_name,
                public_key=body.public_key_ed25519,
                hardware_fingerprint=body.hardware_fingerprint,
                station_type=body.station_type,
            )
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    return EnrollResponse(**result)
