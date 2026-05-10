"""Facility API configuration — reads from environment variables."""

import uuid
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings


class FacilitySettings(BaseSettings):
    """Settings for the on-site Facility API."""

    # Facility identity
    facility_id: str = ""
    facility_name: str = "Default Facility"

    # Network
    host: str = "0.0.0.0"
    port: int = 8100
    lan_ip: str = ""  # Auto-detected or from FACILITY_LAN_IP

    # MinIO (root credentials for admin operations)
    minio_endpoint: str = "http://localhost:9000"
    minio_external_endpoint: str = ""  # LAN-reachable endpoint given to stations
    minio_root_user: str = ""
    minio_root_password: str = ""
    minio_bucket: str = "teleop-staging"
    minio_region: str = "us-east-1"

    # Cloud API
    cloud_api_url: str = "https://api.verlet.co"
    cloud_api_secret: str = ""  # Shared secret for facility→cloud auth

    # Credential lifecycle
    credential_ttl_days: int = 30
    credential_refresh_window_days: int = 7

    # Sync
    sync_interval_secs: int = 60
    task_cache_ttl_secs: int = 300  # 5 minutes

    # mDNS
    mdns_enabled: bool = True

    # Data directory (SQLite + state)
    data_dir: str = "/data/facility"

    # Admin token (for facility management endpoints)
    admin_token: str = ""

    model_config = {"env_prefix": "FACILITY_", "env_file": ".env", "extra": "ignore"}

    @property
    def sqlite_path(self) -> Path:
        return Path(self.data_dir) / "facility.db"

    def ensure_facility_id(self) -> str:
        """Return facility_id, generating one if not set."""
        if not self.facility_id:
            self.facility_id = f"fac-{uuid.uuid4().hex[:12]}"
        return self.facility_id


@lru_cache
def get_settings() -> FacilitySettings:
    return FacilitySettings()
