"""Facility schemas."""
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field, model_validator

# Strip ANSI escape codes from terminal output
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

# Env var → schema field (explicit vars take priority)
_ENV_FIELD_MAP = {
    "MINIO_INTERNAL_ENDPOINT": "minio_internal_endpoint",
    "MINIO_EXTERNAL_ENDPOINT": "minio_external_endpoint",
    "MINIO_ACCESS_KEY": "minio_access_key",
    "MINIO_SECRET_KEY": "minio_secret_key",
    "MINIO_BUCKET": "minio_bucket",
    "MINIO_REGION": "minio_region",
}


def _parse_facility_text(text: str) -> dict[str, str]:
    """Parse facility-setup.sh output into schema fields.

    Handles KEY=VALUE env lines and "Label: value" summary lines.
    """
    text = _ANSI_RE.sub("", text)
    env_vars: dict[str, str] = {}
    labels: dict[str, str] = {}

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue

        # KEY=VALUE env-style lines
        if "=" in line:
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            if key.isupper() and "_" in key:
                env_vars[key] = value
                continue

        # "Label:  value" style from summary output
        if ":" in line:
            label, _, value = line.partition(":")
            label = label.strip().lower()
            value = value.strip()
            if value:
                labels[label] = value

    result: dict[str, str] = {}

    # Explicit env vars (highest priority)
    for env_key, field in _ENV_FIELD_MAP.items():
        if env_key in env_vars:
            result[field] = env_vars[env_key]

    # MINIO_ENDPOINT as fallback for both internal/external
    if "MINIO_ENDPOINT" in env_vars:
        result.setdefault("minio_internal_endpoint", env_vars["MINIO_ENDPOINT"])
        result.setdefault("minio_external_endpoint", env_vars["MINIO_ENDPOINT"])

    # Label-style values as further fallback
    if "tailscale endpoint" in labels:
        ts_url = labels["tailscale endpoint"]
        result.setdefault("minio_internal_endpoint", ts_url)
        result.setdefault("minio_external_endpoint", ts_url)
    if "service key" in labels:
        result.setdefault("minio_access_key", labels["service key"])
    if "service secret" in labels:
        result.setdefault("minio_secret_key", labels["service secret"])
    if "bucket" in labels:
        result.setdefault("minio_bucket", labels["bucket"])

    # Extract tailscale_ip from any 100.x.x.x endpoint
    for field in ("minio_internal_endpoint", "minio_external_endpoint"):
        if field in result and "tailscale_ip" not in result:
            parsed = urlparse(result[field])
            if parsed.hostname and parsed.hostname.startswith("100."):
                result["tailscale_ip"] = parsed.hostname

    return result


class FacilityCreate(BaseModel):
    name: str
    raw: str | None = Field(
        default=None,
        exclude=True,
        description="Paste facility-setup.sh output to auto-fill fields below",
    )
    tailscale_ip: str | None = None
    minio_internal_endpoint: str = "http://localhost:9000"
    minio_external_endpoint: str = "http://localhost:9000"
    minio_access_key: str = "teleop-admin"
    minio_secret_key: str = "changeme-in-production"
    minio_bucket: str = "teleop-staging"
    minio_region: str = "us-east-1"

    @model_validator(mode="before")
    @classmethod
    def parse_raw_text(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        raw = data.get("raw")
        if not raw:
            return data
        parsed = _parse_facility_text(raw)
        # Parsed values are defaults; explicit fields override
        for key, value in parsed.items():
            data.setdefault(key, value)
        return data


class FacilityUpdate(BaseModel):
    name: str | None = None
    tailscale_ip: str | None = None
    minio_internal_endpoint: str | None = None
    minio_external_endpoint: str | None = None
    minio_access_key: str | None = None
    minio_secret_key: str | None = None
    minio_bucket: str | None = None
    minio_region: str | None = None


class FacilityResponse(BaseModel):
    id: str
    name: str
    tailscale_ip: str | None = None
    minio_internal_endpoint: str
    minio_external_endpoint: str
    minio_access_key: str
    minio_secret_key: str
    minio_bucket: str
    minio_region: str
    station_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
