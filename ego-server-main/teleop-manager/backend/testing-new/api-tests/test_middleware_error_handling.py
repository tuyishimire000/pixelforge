"""Error handling middleware tests: production vs debug mode sanitization."""
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from gateway.main import app

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Client that does NOT re-raise server exceptions
#
# Starlette's ServerErrorMiddleware always re-raises after sending the 500
# response. The standard ASGITransport (raise_app_exceptions=True) treats
# this as a test failure. Setting raise_app_exceptions=False lets the
# transport return the already-sent 500 response instead.
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def error_client():
    """AsyncClient that swallows server exceptions and returns the 500 response."""
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


# ---------------------------------------------------------------------------
# Temporary route that triggers an unhandled exception
# ---------------------------------------------------------------------------


@pytest.fixture
def _error_route():
    """Add a temporary /test-error route that raises RuntimeError."""
    from fastapi import Request

    @app.get("/test-error")
    async def _trigger_error(request: Request):
        raise RuntimeError("sensitive details leaked from DB")

    yield

    # Remove the temporary route after the test
    app.routes[:] = [r for r in app.routes if getattr(r, "path", None) != "/test-error"]


# ---------------------------------------------------------------------------
# Integration tests: global_exception_handler via real HTTP requests
# ---------------------------------------------------------------------------


async def test_500_returns_generic_message_in_production_mode(
    error_client: AsyncClient,
    monkeypatch,
    _error_route,
):
    """In production (debug=False), unhandled exception returns generic 'Internal server error'."""
    monkeypatch.setattr("core.infrastructure.config.settings.debug", False)

    resp = await error_client.get("/test-error")
    assert resp.status_code == 500
    data = resp.json()
    assert data["detail"] == "Internal server error"
    assert "sensitive" not in resp.text.lower()


async def test_500_exposes_detail_in_debug_mode(
    error_client: AsyncClient,
    monkeypatch,
    _error_route,
):
    """In debug mode, unhandled exception returns actual error details."""
    monkeypatch.setattr("core.infrastructure.config.settings.debug", True)

    resp = await error_client.get("/test-error")
    assert resp.status_code == 500
    data = resp.json()
    assert "sensitive details" in data["detail"]


async def test_error_response_json_format(
    error_client: AsyncClient,
    monkeypatch,
    _error_route,
):
    """Error responses in both modes are JSON with {"detail": <string>}."""
    for debug_val in (True, False):
        monkeypatch.setattr("core.infrastructure.config.settings.debug", debug_val)

        resp = await error_client.get("/test-error")
        assert resp.status_code == 500
        assert resp.headers["content-type"] == "application/json"
        data = resp.json()
        assert "detail" in data
        assert isinstance(data["detail"], str)
