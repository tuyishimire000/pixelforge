"""Teleop Manager product router.

Aggregates all service routers that belong to the teleop-manager product
under the /api/teleop-manager/v1 prefix.

Services will be assigned here once the split is decided.
"""
from fastapi import APIRouter

router = APIRouter()

# TODO: Mount service routers here once product split is decided.
# Example:
#   from services.tasks.routes import router as tasks_router
#   router.include_router(tasks_router, prefix="/tasks")
