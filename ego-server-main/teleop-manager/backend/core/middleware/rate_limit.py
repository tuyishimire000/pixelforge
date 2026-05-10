"""Shared rate limiter instances for the teleop API."""
from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from core.infrastructure.config import settings

# Use Redis for distributed rate limiting across workers when available.
_storage_uri = settings.redis_url if settings.redis_url else None

# Main limiter (IP-based)
limiter = Limiter(
    key_func=get_remote_address,
    enabled=settings.rate_limit_enabled,
    storage_uri=_storage_uri,
)


def station_key_func(request: Request) -> str:
    """Extract station_id from path for station-specific rate limiting."""
    if hasattr(request, "path_params") and "station_id" in request.path_params:
        return request.path_params["station_id"]
    return get_remote_address(request)


station_limiter = Limiter(
    key_func=station_key_func,
    enabled=settings.rate_limit_enabled,
    storage_uri=_storage_uri,
)


def sync_key_func(request: Request) -> str:
    """Extract station_id from request state for sync-specific rate limiting."""
    if hasattr(request.state, "station_id"):
        return request.state.station_id
    return get_remote_address(request)


sync_limiter = Limiter(
    key_func=sync_key_func,
    enabled=settings.rate_limit_enabled,
    storage_uri=_storage_uri,
)
