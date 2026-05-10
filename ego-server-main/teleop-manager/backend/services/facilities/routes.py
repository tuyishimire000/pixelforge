"""Facilities service routes: CRUD for facility management."""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, require_role
from core.models import User
from core.domains.facility.schema import FacilityCreate, FacilityUpdate, FacilityResponse
from core.repository import FacilityRepo
from core.middleware.rate_limit import limiter

router = APIRouter(tags=["facilities"])


def _to_response(row: dict) -> FacilityResponse:
    """Convert a {facility, station_count} dict to FacilityResponse."""
    facility = row["facility"]
    return FacilityResponse(
        id=facility.id,
        name=facility.name,
        tailscale_ip=facility.tailscale_ip,
        minio_internal_endpoint=facility.minio_internal_endpoint,
        minio_external_endpoint=facility.minio_external_endpoint,
        minio_access_key=facility.minio_access_key,
        minio_secret_key=facility.minio_secret_key,
        minio_bucket=facility.minio_bucket,
        minio_region=facility.minio_region,
        station_count=row["station_count"],
        created_at=facility.created_at,
        updated_at=facility.updated_at,
    )


@router.get("", response_model=list[FacilityResponse])
@limiter.limit("200/minute")
async def list_facilities(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    rows = await FacilityRepo.list_with_station_counts(db)
    return [_to_response(row) for row in rows]


@router.get("/{facility_id}", response_model=FacilityResponse)
async def get_facility(
    facility_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("admin")),
):
    row = await FacilityRepo.get_with_station_count(db, facility_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility not found")
    return _to_response(row)


@router.post("", response_model=FacilityResponse, status_code=status.HTTP_201_CREATED)
async def create_facility(
    body: FacilityCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("admin")),
):
    facility = await FacilityRepo.create(db, **body.model_dump())
    await db.commit()
    await db.refresh(facility)
    return FacilityResponse(
        id=facility.id,
        name=facility.name,
        tailscale_ip=facility.tailscale_ip,
        minio_internal_endpoint=facility.minio_internal_endpoint,
        minio_external_endpoint=facility.minio_external_endpoint,
        minio_access_key=facility.minio_access_key,
        minio_secret_key=facility.minio_secret_key,
        minio_bucket=facility.minio_bucket,
        minio_region=facility.minio_region,
        station_count=0,
        created_at=facility.created_at,
        updated_at=facility.updated_at,
    )


@router.patch("/{facility_id}", response_model=FacilityResponse)
async def update_facility(
    facility_id: str,
    body: FacilityUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("admin")),
):
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields to update")

    updated = await FacilityRepo.update(db, facility_id, **updates)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility not found")
    await db.commit()

    row = await FacilityRepo.get_with_station_count(db, facility_id)
    return _to_response(row)


@router.delete("/{facility_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_facility(
    facility_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("admin")),
):
    row = await FacilityRepo.get_with_station_count(db, facility_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility not found")
    if row["station_count"] > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete facility with {row['station_count']} assigned station(s). Reassign them first.",
        )
    await FacilityRepo.delete(db, facility_id)
    await db.commit()
