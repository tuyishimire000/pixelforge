"""Dashboard endpoint tests."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def test_overview_requires_auth(client: AsyncClient):
    resp = await client.get("/api/v1/dashboard/overview")
    assert resp.status_code == 401


async def test_overview_authenticated(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        "/api/v1/dashboard/overview",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, dict)


async def test_activity_requires_auth(client: AsyncClient):
    resp = await client.get("/api/v1/dashboard/activity")
    assert resp.status_code == 401


async def test_activity_authenticated(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get(
        "/api/v1/dashboard/activity",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200


async def test_activity_pagination(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        "/api/v1/dashboard/activity?limit=5&offset=0",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200


async def test_admin_summary_requires_auth(client: AsyncClient):
    resp = await client.get("/api/v1/dashboard/admin-summary")
    assert resp.status_code == 401


async def test_admin_summary_authenticated(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.get(
        "/api/v1/dashboard/admin-summary",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, dict)
