"""Dashboard router tests: overview, activity, admin-summary endpoints."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# GET /api/v1/dashboard/overview
# ---------------------------------------------------------------------------


async def test_overview_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.get("/api/v1/dashboard/overview", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    # Verify top-level keys with nested structure
    assert "stations" in data
    assert "total" in data["stations"]
    assert "active" in data["stations"]
    assert "tasks" in data
    assert "total" in data["tasks"]
    assert "collections" in data
    assert "total" in data["collections"]
    assert "in_progress" in data["collections"]
    assert "episodes" in data
    assert "total" in data["episodes"]
    assert "completed" in data["episodes"]
    assert "today" in data["episodes"]
    assert "uploads" in data
    assert "pending" in data["uploads"]
    assert "failed" in data["uploads"]
    assert "users" in data
    assert "pending" in data["users"]


async def test_overview_operator_can_access(client: AsyncClient, seeded_users: dict):
    """Dashboard overview is accessible to any authenticated user, including operators."""
    token = seeded_users["operator"]["token"]
    resp = await client.get("/api/v1/dashboard/overview", headers=_auth(token))
    assert resp.status_code == 200
    assert "stations" in resp.json()


async def test_overview_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/dashboard/overview")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# GET /api/v1/dashboard/activity
# ---------------------------------------------------------------------------


async def test_activity_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.get("/api/v1/dashboard/activity", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)


async def test_activity_with_query_params(client: AsyncClient, seeded_users: dict):
    """Activity endpoint accepts limit and offset query params."""
    token = seeded_users["admin"]["token"]
    resp = await client.get(
        "/api/v1/dashboard/activity?limit=5&offset=0", headers=_auth(token)
    )
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) <= 5


async def test_activity_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/dashboard/activity")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# GET /api/v1/dashboard/admin-summary
# ---------------------------------------------------------------------------


async def test_admin_summary_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.get("/api/v1/dashboard/admin-summary", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert "qc_summary" in data
    assert "needs_review" in data["qc_summary"]
    assert "flagged" in data["qc_summary"]
    assert "human_reviewed" in data["qc_summary"]
    assert "pass_rate" in data["qc_summary"]
    assert "top_collections" in data
    assert "station_health" in data
    assert "episodes_this_week" in data
    assert "operator_leaderboard" in data
    assert "alerts" in data
    assert "recently_completed" in data


async def test_admin_summary_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/dashboard/admin-summary")
    assert resp.status_code in (401, 403)
