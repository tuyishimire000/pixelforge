"""Application configuration via pydantic-settings."""
from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from core.domains.facility.model import Facility
    from core.domains.upload.model import DatasetUpload

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve env file paths: prefer repo root .env (single source of truth),
# then backend/.env for local overrides. Works when running from backend/ or repo root.
_CONFIG_DIR = Path(__file__).resolve().parents[2]  # backend/
_ROOT_ENV = _CONFIG_DIR.parent / ".env"
_BACKEND_ENV = _CONFIG_DIR / ".env"
_ENV_FILES = [str(p) for p in (_ROOT_ENV, _BACKEND_ENV) if p.exists()]


def _default_ego_video_helper_path() -> str:
    deploy_helper = Path("/usr/local/bin/egorec-mp4")
    if deploy_helper.exists():
        return str(deploy_helper)
    return str(_CONFIG_DIR.parent / "ego-recorder" / "rust" / "target" / "release" / "egorec-mp4")


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/teleop"
    test_database_url: str = "sqlite+aiosqlite:///./test.db"
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_recycle: int = 300
    db_external_pooler: bool = False

    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:1420"]

    # Debug mode - when False, sanitizes error details in API responses
    debug: bool = True

    # Environment identifier — used by Sentry, /health/version, and conditional behavior
    environment: str = "development"  # development | staging | production

    # Sentry error tracking (set DSN to enable)
    sentry_dsn: str = ""

    # Rate limiting - disable in tests via TELEOP_RATE_LIMIT_ENABLED=false
    rate_limit_enabled: bool = True

    # Cloudflare R2 (cloud server ingestion pipeline)
    # Accept TELEOP_R2_* or R2_* (root .env uses R2_* for minio-r2-sync)
    r2_access_key_id: str = Field(
        default="",
        validation_alias=AliasChoices("TELEOP_R2_ACCESS_KEY_ID", "R2_ACCESS_KEY_ID"),
    )
    r2_secret_access_key: str = Field(
        default="",
        validation_alias=AliasChoices("TELEOP_R2_SECRET_ACCESS_KEY", "R2_SECRET_ACCESS_KEY"),
    )
    r2_endpoint_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "TELEOP_R2_ENDPOINT_URL",
            "R2_ENDPOINT_URL",
            "R2_ENDPOINT",  # root .env / minio-r2-sync uses R2_ENDPOINT
        ),
    )
    r2_bucket_name: str = Field(
        default="robotics-datasets",
        validation_alias=AliasChoices("TELEOP_R2_BUCKET_NAME", "R2_BUCKET_NAME"),
    )
    r2_ego_bucket_name: str = "ego-data-verlet"
    r2_ego_output_bucket_name: str = ""

    # Ego worker scratch dir (network volume on RunPod)
    ego_scratch_dir: str = "/mnt/scratch"

    # Redis (arq worker queue)
    redis_url: str = "redis://localhost:6379/0"

    # RunPod (pod deployment)
    runpod_api_key: str = ""
    runpod_volume_name: str = "enchanting_amethyst_rook"
    runpod_datacenter: str = "EU-RO-1"
    runpod_cpu_docker_image: str = "docker.io/verletrobotics/ego-worker-v2:latest"
    runpod_gpu_docker_image: str = "docker.io/verletrobotics/ego-worker-gpu-v2:latest"
    runpod_default_workers_per_pod: int = 6

    # R2 proxy worker (Cloudflare Worker for zero-egress R2 streaming)
    # Default to workers.dev — resolves from RunPod; use custom domain (e.g. r2-proxy.verlet.co) to override.
    r2_proxy_base_url: str = "https://r2-proxy.verletrobotics.workers.dev"
    r2_proxy_hmac_secret: str = ""
    r2_proxy_token_ttl_seconds: int = 3600

    # Ego direct video streaming cache/helper
    ego_video_cache_dir: str = "/tmp/ego-video-cache"
    ego_video_cache_max_bytes: int = 10 * 1024 * 1024 * 1024
    ego_video_cache_ttl_seconds: int = 24 * 3600
    ego_video_helper_path: str = Field(default_factory=_default_ego_video_helper_path)

    # Facility timezone — IANA timezone for shift windows (e.g. "America/New_York")
    facility_timezone: str = "Africa/Kigali"

    # Session management
    max_sessions_per_user: int = 5

    # User management
    resend_api_key: str = ""
    app_url: str = "http://localhost:3000"
    invite_token_expire_hours: int = 72
    reset_token_expire_hours: int = 24

    model_config = SettingsConfigDict(
        env_prefix="TELEOP_",
        env_file=_ENV_FILES if _ENV_FILES else ".env",
        extra="ignore",
    )


settings = Settings()


# ---------------------------------------------------------------------------
# MinIO / S3 configuration
# ---------------------------------------------------------------------------
# Root .env uses MINIO_* vars (no TELEOP_ prefix) since they are shared with
# Docker Compose and the Tauri station app. Read them directly from os.environ.

def get_s3_config() -> dict:
    """Return boto3 client kwargs for internal MinIO/S3 access (server-side ops).

    Used by aggregation, QC auto-analysis, and any API code that reads/writes
    S3 objects directly. In split-plane deployments this points to the facility
    MinIO via tunnel or LAN.
    """
    return {
        "endpoint_url": os.environ.get(
            "MINIO_INTERNAL_ENDPOINT",
            os.environ.get("MINIO_ENDPOINT", "http://localhost:9002"),
        ),
        "aws_access_key_id": os.environ.get("MINIO_ACCESS_KEY", "teleop-admin"),
        "aws_secret_access_key": os.environ.get("MINIO_SECRET_KEY", "changeme-in-production"),
        "region_name": os.environ.get("MINIO_REGION", "us-east-1"),
    }


def get_s3_presign_config() -> dict:
    """Return boto3 client kwargs for generating presigned URLs.

    Presigned URLs must be reachable by clients/stations, so in split-plane
    deployments this points to the externally-accessible MinIO (e.g. via
    Cloudflare Tunnel or LAN IP). Falls back to MINIO_ENDPOINT for
    single-machine setups.
    """
    return {
        "endpoint_url": os.environ.get(
            "MINIO_EXTERNAL_ENDPOINT",
            os.environ.get("MINIO_ENDPOINT", "http://localhost:9002"),
        ),
        "aws_access_key_id": os.environ.get("MINIO_ACCESS_KEY", "teleop-admin"),
        "aws_secret_access_key": os.environ.get("MINIO_SECRET_KEY", "changeme-in-production"),
        "region_name": os.environ.get("MINIO_REGION", "us-east-1"),
    }


MINIO_BUCKET = os.environ.get("MINIO_BUCKET", "teleop-staging")


# ---------------------------------------------------------------------------
# Cloudflare R2 configuration
# ---------------------------------------------------------------------------

def get_r2_s3_config() -> dict:
    """Return boto3 client kwargs for direct Cloudflare R2 access.

    Used by QC analysis, aggregation, and any server-side code that reads/writes
    objects uploaded directly to R2 by stations.
    """
    return {
        "endpoint_url": settings.r2_endpoint_url,
        "aws_access_key_id": settings.r2_access_key_id,
        "aws_secret_access_key": settings.r2_secret_access_key,
        "region_name": "auto",
    }


# ---------------------------------------------------------------------------
# Facility-aware S3 configuration (legacy — for pre-migration uploads)
# ---------------------------------------------------------------------------

def get_s3_config_for_facility(facility: Facility) -> dict:
    """Return boto3 client kwargs using facility-specific MinIO config."""
    return {
        "endpoint_url": facility.minio_internal_endpoint,
        "aws_access_key_id": facility.minio_access_key,
        "aws_secret_access_key": facility.minio_secret_key,
        "region_name": facility.minio_region,
    }


def get_s3_presign_config_for_facility(facility: Facility) -> dict:
    """Return boto3 client kwargs for presigned URLs using facility config."""
    return {
        "endpoint_url": facility.minio_external_endpoint,
        "aws_access_key_id": facility.minio_access_key,
        "aws_secret_access_key": facility.minio_secret_key,
        "region_name": facility.minio_region,
    }


async def get_facility_for_upload(db: AsyncSession, upload: DatasetUpload) -> Facility | None:
    """Load the Facility associated with a DatasetUpload, if any."""
    if upload.facility_id:
        from core.models import Facility
        return await db.get(Facility, upload.facility_id)
    return None


# ---------------------------------------------------------------------------
# Unified S3 resolution — single source of truth for R2 vs MinIO
# ---------------------------------------------------------------------------

async def resolve_s3_for_upload(
    db: AsyncSession,
    upload: DatasetUpload,
) -> tuple[dict, str]:
    """Resolve the correct S3 config and bucket for a given upload.

    Returns (s3_config, bucket) based on cloud_sync_status:
      - "direct"  → R2 (station uploaded straight to Cloudflare)
      - "synced"  → R2 (data was synced from facility MinIO to R2)
      - otherwise → facility MinIO or default MinIO

    Every route/workflow that reads objects for an upload should call this
    instead of manually switching on cloud_sync_status.
    """
    if upload.cloud_sync_status in ("direct", "synced"):
        return get_r2_s3_config(), upload.s3_bucket or settings.r2_bucket_name

    facility = await get_facility_for_upload(db, upload)
    if facility:
        return get_s3_config_for_facility(facility), upload.s3_bucket or facility.minio_bucket
    return get_s3_config(), upload.s3_bucket or MINIO_BUCKET


async def resolve_s3_presign_for_upload(
    db: AsyncSession,
    upload: DatasetUpload,
) -> tuple[dict, str]:
    """Like resolve_s3_for_upload but returns presign-capable config.

    Presigned URLs need the externally-reachable endpoint so clients can
    fetch the objects directly.
    """
    if upload.cloud_sync_status in ("direct", "synced"):
        return get_r2_s3_config(), upload.s3_bucket or settings.r2_bucket_name

    facility = await get_facility_for_upload(db, upload)
    if facility:
        return get_s3_presign_config_for_facility(facility), upload.s3_bucket or facility.minio_bucket
    return get_s3_presign_config(), upload.s3_bucket or MINIO_BUCKET
