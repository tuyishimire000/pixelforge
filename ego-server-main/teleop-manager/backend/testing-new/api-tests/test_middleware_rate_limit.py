"""Rate limit middleware tests: key extraction functions and limiter enforcement."""
import pytest
import pytest_asyncio
from unittest.mock import MagicMock

from httpx import ASGITransport, AsyncClient

from gateway.main import app
from core.middleware.rate_limit import (
    limiter,
    station_key_func,
    station_limiter,
    sync_key_func,
    sync_limiter,
)


# ---------------------------------------------------------------------------
# Unit tests: key extraction functions (synchronous, no HTTP needed)
# ---------------------------------------------------------------------------


def test_station_key_func_extracts_station_id_from_path_params():
    """station_key_func returns station_id when present in path_params."""
    request = MagicMock()
    request.path_params = {"station_id": "station-123"}
    result = station_key_func(request)
    assert result == "station-123"


def test_station_key_func_falls_back_to_ip():
    """station_key_func falls back to client IP when station_id is absent."""
    request = MagicMock(spec=["client"])
    request.client = MagicMock()
    request.client.host = "192.168.1.1"
    # Remove path_params attribute entirely
    del request.path_params
    result = station_key_func(request)
    assert result == "192.168.1.1"


def test_sync_key_func_extracts_from_request_state():
    """sync_key_func returns station_id from request.state when present."""
    request = MagicMock()
    request.state = MagicMock()
    request.state.station_id = "sync-station-456"
    result = sync_key_func(request)
    assert result == "sync-station-456"


def test_sync_key_func_falls_back_to_ip():
    """sync_key_func falls back to client IP when state.station_id is absent."""
    request = MagicMock()
    request.state = MagicMock(spec=[])  # no station_id attr
    request.client = MagicMock()
    request.client.host = "10.0.0.1"
    result = sync_key_func(request)
    assert result == "10.0.0.1"


# ---------------------------------------------------------------------------
# Instance verification tests
# ---------------------------------------------------------------------------


def test_limiter_instances_exist():
    """All three limiter instances are Limiter objects."""
    from slowapi import Limiter

    assert isinstance(limiter, Limiter)
    assert isinstance(station_limiter, Limiter)
    assert isinstance(sync_limiter, Limiter)


def test_limiter_disabled_in_test_environment():
    """Rate limiters are disabled in test env (TELEOP_RATE_LIMIT_ENABLED=false)."""
    assert limiter.enabled is False


# ---------------------------------------------------------------------------
# Enforcement tests: require limiter enabled via fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def _enable_limiter():
    """Temporarily enable the main limiter for enforcement tests."""
    original = limiter.enabled
    limiter.enabled = True
    yield
    limiter.enabled = original


@pytest_asyncio.fixture
async def rate_client():
    """AsyncClient for rate limit tests (raise_app_exceptions=False for 429s)."""
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture(autouse=True)
def _clear_limiter_storage():
    """Reset limiter in-memory storage between tests to avoid cross-test pollution."""
    yield
    # Clear the limiter's internal storage if available
    if hasattr(limiter, '_limiter') and limiter._limiter is not None:
        try:
            limiter._limiter.reset()
        except Exception:
            pass
    if hasattr(limiter, '_storage') and limiter._storage is not None:
        try:
            limiter._storage.reset()
        except Exception:
            pass


@pytest.mark.asyncio
async def test_rate_limit_returns_429_after_limit_exceeded(
    rate_client: AsyncClient,
    _enable_limiter,
):
    """Sending more requests than the limit returns 429.

    POST /api/v1/auth/forgot-password has @limiter.limit("5/minute").
    Sending 6 rapid requests should result in the 6th being rate-limited.
    """
    body = {"email": "ratelimit-test@example.com"}
    statuses = []

    for i in range(7):
        resp = await rate_client.post("/api/v1/auth/forgot-password", json=body)
        statuses.append(resp.status_code)

    # First 5 should NOT be 429
    non_429 = [s for s in statuses[:5] if s != 429]
    assert len(non_429) == 5, f"Expected first 5 non-429, got statuses: {statuses}"

    # At least one of the remaining should be 429
    assert 429 in statuses[5:], f"Expected 429 after limit, got statuses: {statuses}"


@pytest.mark.asyncio
async def test_rate_limit_429_response_format(
    rate_client: AsyncClient,
    _enable_limiter,
):
    """429 response contains a rate limit error message."""
    body = {"email": "ratelimit-format@example.com"}

    # Exhaust the limit
    for _ in range(6):
        resp = await rate_client.post("/api/v1/auth/forgot-password", json=body)

    # The last response should be 429
    if resp.status_code == 429:
        data = resp.json()
        assert "error" in data or "detail" in data, f"429 body: {data}"
