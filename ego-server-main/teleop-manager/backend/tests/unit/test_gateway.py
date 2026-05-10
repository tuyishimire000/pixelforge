"""Gateway tests: health endpoints, service registry, middleware."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def test_health_endpoint(client: AsyncClient):
    resp = await client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "services" in data
    assert isinstance(data["services"], dict)
    assert len(data["services"]) > 0


async def test_health_all_services_ok(client: AsyncClient):
    resp = await client.get("/health")
    data = resp.json()
    for name, status in data["services"].items():
        assert status == "ok", f"Service {name} is {status}"


async def test_service_registry_completeness():
    """All canonical service names are mounted in the gateway."""
    from gateway.main import SERVICE_NAMES, SERVICE_REGISTRY
    mounted = {name for name, _, _ in SERVICE_REGISTRY}
    for name in SERVICE_NAMES:
        assert name in mounted, f"Service '{name}' not mounted in gateway"


async def test_cors_headers(client: AsyncClient):
    resp = await client.options(
        "/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" in resp.headers


async def test_404_for_unknown_route(client: AsyncClient):
    resp = await client.get("/api/v1/nonexistent-route-xyz")
    assert resp.status_code == 404
