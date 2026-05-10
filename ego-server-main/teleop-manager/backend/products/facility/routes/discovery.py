"""Discovery endpoint — unauthenticated facility info."""

from fastapi import APIRouter, Request

from products.facility.models import FacilityInfo

router = APIRouter()


@router.get("/facility/info", response_model=FacilityInfo)
async def get_facility_info(request: Request) -> FacilityInfo:
    """Return facility metadata for station discovery.

    No authentication required — this is the first endpoint a station
    hits after mDNS or manual URL entry to confirm it found a facility.
    """
    settings = request.app.state.settings
    return FacilityInfo(
        facility_id=settings.ensure_facility_id(),
        facility_name=settings.facility_name,
        minio_endpoint=settings.minio_external_endpoint or settings.minio_endpoint,
        bucket=settings.minio_bucket,
        region=settings.minio_region,
    )
