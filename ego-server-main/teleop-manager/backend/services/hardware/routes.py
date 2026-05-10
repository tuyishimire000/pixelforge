"""Hardware service routes: camera modules, saved robot configs, ML models."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import get_current_user, require_role
from core.models import User, Station, Model
from core.domains.camera_module.schema import CameraModuleCreate, CameraModuleResponse, CameraModuleUpdate
from core.domains.saved_robot_config.schema import (
    SavedRobotConfigCreate,
    SavedRobotConfigResponse,
    SavedRobotConfigUpdate,
)
from core.schemas.model import ModelCreate, ModelResponse, ModelUpdate
from core.middleware.rate_limit import limiter
from core.repository import CameraModuleRepo, ModelRepo, SavedRobotConfigRepo

router = APIRouter(tags=["hardware"])


# ---- Camera Modules ----


@router.get("/camera-modules", response_model=list[CameraModuleResponse])
@limiter.limit("200/minute")
async def list_camera_modules(
    request: Request,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await CameraModuleRepo.list_active_ordered(db)


@router.post("/camera-modules", response_model=CameraModuleResponse, status_code=status.HTTP_201_CREATED)
async def create_camera_module(
    body: CameraModuleCreate,
    _user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    # Check slug uniqueness
    existing = await CameraModuleRepo.get_by_slug(db, body.slug)
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Camera module slug already exists")
    module = await CameraModuleRepo.create(db, **body.model_dump())
    await db.commit()
    return module


@router.patch("/camera-modules/{module_id}", response_model=CameraModuleResponse)
async def update_camera_module(
    module_id: str,
    body: CameraModuleUpdate,
    _user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    updated = await CameraModuleRepo.update(db, module_id, **body.model_dump(exclude_unset=True))
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera module not found")
    await db.commit()
    return updated


@router.delete("/camera-modules/{module_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_camera_module(
    module_id: str,
    _user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    module = await CameraModuleRepo.get(db, module_id)
    if module is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera module not found")
    await db.delete(module)
    await db.commit()


# ---- Saved Robot Configs ----


@router.get("/robot-configs", response_model=list[SavedRobotConfigResponse])
@limiter.limit("200/minute")
async def list_saved_robot_configs(
    request: Request,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await SavedRobotConfigRepo.list_active_ordered(db)


@router.post("/robot-configs", response_model=SavedRobotConfigResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_saved_robot_config(
    request: Request,
    body: SavedRobotConfigCreate,
    user: User = Depends(require_role("admin", "manager")),
    db: AsyncSession = Depends(get_db),
):
    obj = await SavedRobotConfigRepo.create(
        db,
        name=body.name,
        description=body.description,
        config=body.config,
        created_by=user.id,
    )
    await db.commit()
    return obj


@router.patch("/robot-configs/{config_id}", response_model=SavedRobotConfigResponse)
@limiter.limit("30/minute")
async def update_saved_robot_config(
    config_id: str,
    request: Request,
    body: SavedRobotConfigUpdate,
    _user: User = Depends(require_role("admin", "manager")),
    db: AsyncSession = Depends(get_db),
):
    update_data = body.model_dump(exclude_unset=True)
    update_data["updated_at"] = datetime.now(timezone.utc)
    updated = await SavedRobotConfigRepo.update(db, config_id, **update_data)
    if updated is None:
        raise HTTPException(status_code=404, detail="Saved robot config not found")
    await db.commit()
    return updated


@router.delete("/robot-configs/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/minute")
async def delete_saved_robot_config(
    config_id: str,
    request: Request,
    _user: User = Depends(require_role("admin", "manager")),
    db: AsyncSession = Depends(get_db),
):
    obj = await SavedRobotConfigRepo.get(db, config_id)
    if obj is None:
        raise HTTPException(status_code=404, detail="Saved robot config not found")

    obj.is_active = False
    obj.updated_at = datetime.now(timezone.utc)
    await db.commit()


# ---- ML Models ----


async def validate_station_gpu_for_model(station: Station, model: Model) -> None:
    """Raise HTTPException if station cannot run the model due to VRAM constraints."""
    if model.min_vram_mb is None:
        return
    gpu_info = station.gpu_info or {}
    if not gpu_info.get("available", False):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Station '{station.name}' has no GPU. "
                f"Model '{model.name}' requires a GPU with {model.min_vram_mb}MB VRAM."
            ),
        )
    station_vram = gpu_info.get("vram_total_mb", 0)
    if station_vram < model.min_vram_mb:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Station '{station.name}' has {station_vram}MB VRAM. "
                f"Model '{model.name}' requires {model.min_vram_mb}MB. "
                f"Assign to a station with sufficient GPU."
            ),
        )


@router.get("/models", response_model=list[ModelResponse])
async def list_models(
    include_inactive: bool = False,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """List models. Only active models returned by default."""
    return await ModelRepo.list_active(db, include_inactive=include_inactive)


@router.post("/models", response_model=ModelResponse, status_code=status.HTTP_201_CREATED)
async def create_model(
    body: ModelCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    model = await ModelRepo.create(db, **body.model_dump(), created_by=user.id)
    await db.commit()
    await db.refresh(model)
    return model


@router.get("/models/for-station/{station_id}", response_model=list[ModelResponse])
async def list_models_for_station(
    station_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """List active models compatible with a station's GPU VRAM."""
    station, compatible_models = await ModelRepo.list_for_station(db, station_id)
    if station is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")
    return compatible_models


@router.get("/models/{model_id}", response_model=ModelResponse)
async def get_model(
    model_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    model = await ModelRepo.get(db, model_id)
    if model is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model not found")
    return model


@router.patch("/models/{model_id}", response_model=ModelResponse)
async def update_model(
    model_id: str,
    body: ModelUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Update a model. Requires manager or admin role."""
    update_data = body.model_dump(exclude_unset=True)
    updated = await ModelRepo.update(db, model_id, **update_data)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model not found")
    await db.commit()
    return updated


@router.delete("/models/{model_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_model(
    model_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    """Soft-delete a model by setting is_active=False. Requires manager or admin role."""
    model = await ModelRepo.get(db, model_id)
    if model is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model not found")

    model.is_active = False
    await db.commit()
