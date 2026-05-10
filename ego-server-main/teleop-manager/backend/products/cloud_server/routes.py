"""Cloud Server product router.

Aggregates all service routers that belong to the cloud-server product
under the /api/cloud-server/v1 prefix.
"""
from fastapi import APIRouter

from services.ingestion.routes import router as ingestion_router

router = APIRouter()

router.include_router(ingestion_router)
