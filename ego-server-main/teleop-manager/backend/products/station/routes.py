"""Station product router.

Aggregates all service routers that belong to the station product
under the /api/station/v1 prefix.

Services will be assigned here once the split is decided.
"""
from fastapi import APIRouter

router = APIRouter()

# TODO: Mount service routers here once product split is decided.
# Example:
#   from services.sync.routes import router as sync_router
#   router.include_router(sync_router, prefix="/sync")
