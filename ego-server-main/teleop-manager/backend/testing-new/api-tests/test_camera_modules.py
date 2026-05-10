"""Camera modules CRUD tests with admin-only enforcement."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

_VALID_BODY = {
    "slug": "test-cam",
    "name": "Test Cam",
    "manufacturer": "Test",
    "camera_type": "usb",
    "default_width": 640,
    "default_height": 480,
    "default_fps": 30,
}


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _create_module(client: AsyncClient, token: str, slug: str = "test-cam") -> dict:
    """Helper: create a camera module and return its JSON."""
    body = {**_VALID_BODY, "slug": slug}
    resp = await client.post("/api/v1/camera-modules", json=body, headers=_auth(token))
    assert resp.status_code == 201, f"create_module failed: {resp.text}"
    return resp.json()


# ---------------------------------------------------------------------------
# POST /api/v1/camera-modules (admin only)
# ---------------------------------------------------------------------------


async def test_create_camera_module_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.post("/api/v1/camera-modules", json=_VALID_BODY, headers=_auth(token))
    assert resp.status_code == 201
    data = resp.json()
    assert data["slug"] == "test-cam"
    assert data["name"] == "Test Cam"
    assert data["manufacturer"] == "Test"
    assert data["camera_type"] == "usb"
    assert data["default_width"] == 640
    assert data["default_height"] == 480
    assert data["default_fps"] == 30
    assert data["id"]
    assert data["is_active"] is True


async def test_create_camera_module_operator_forbidden(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.post("/api/v1/camera-modules", json=_VALID_BODY, headers=_auth(token))
    assert resp.status_code == 403


async def test_create_camera_module_manager_forbidden(client: AsyncClient, seeded_users: dict):
    """Camera module CUD is admin-only -- manager should also be forbidden."""
    token = seeded_users["manager"]["token"]
    resp = await client.post("/api/v1/camera-modules", json=_VALID_BODY, headers=_auth(token))
    assert resp.status_code == 403


async def test_create_camera_module_unauthenticated(client: AsyncClient):
    resp = await client.post("/api/v1/camera-modules", json=_VALID_BODY)
    assert resp.status_code in (401, 403)


async def test_create_camera_module_invalid_body(client: AsyncClient, seeded_users: dict):
    """Missing required fields should return 422."""
    token = seeded_users["admin"]["token"]
    resp = await client.post(
        "/api/v1/camera-modules", json={"slug": "incomplete"}, headers=_auth(token)
    )
    assert resp.status_code == 422


async def test_create_camera_module_duplicate_slug(client: AsyncClient, seeded_users: dict):
    """Duplicate slug should return 409."""
    token = seeded_users["admin"]["token"]
    await _create_module(client, token, slug="dupe-cam")
    resp = await client.post(
        "/api/v1/camera-modules",
        json={**_VALID_BODY, "slug": "dupe-cam"},
        headers=_auth(token),
    )
    assert resp.status_code == 409


# ---------------------------------------------------------------------------
# GET /api/v1/camera-modules (any auth)
# ---------------------------------------------------------------------------


async def test_list_camera_modules_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get("/api/v1/camera-modules", headers=_auth(token))
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


async def test_list_camera_modules_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/camera-modules")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# PATCH /api/v1/camera-modules/{id} (admin only)
# ---------------------------------------------------------------------------


async def test_update_camera_module_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    module = await _create_module(client, token, slug="update-cam")
    resp = await client.patch(
        f"/api/v1/camera-modules/{module['id']}",
        json={"name": "Updated Cam"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "Updated Cam"


async def test_update_camera_module_operator_forbidden(client: AsyncClient, seeded_users: dict):
    admin_token = seeded_users["admin"]["token"]
    module = await _create_module(client, admin_token, slug="op-update-cam")
    resp = await client.patch(
        f"/api/v1/camera-modules/{module['id']}",
        json={"name": "Nope"},
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_update_camera_module_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.patch(
        "/api/v1/camera-modules/nonexistent-id",
        json={"name": "Ghost"},
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_update_camera_module_unauthenticated(client: AsyncClient):
    resp = await client.patch(
        "/api/v1/camera-modules/any-id", json={"name": "Nope"}
    )
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# DELETE /api/v1/camera-modules/{id} (admin only) -- HARD delete
# ---------------------------------------------------------------------------


async def test_delete_camera_module_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    module = await _create_module(client, token, slug="del-cam")
    resp = await client.delete(
        f"/api/v1/camera-modules/{module['id']}", headers=_auth(token)
    )
    assert resp.status_code == 204

    # Verify hard delete: list should not include deleted module
    list_resp = await client.get("/api/v1/camera-modules", headers=_auth(token))
    ids = [m["id"] for m in list_resp.json()]
    assert module["id"] not in ids


async def test_delete_camera_module_operator_forbidden(client: AsyncClient, seeded_users: dict):
    admin_token = seeded_users["admin"]["token"]
    module = await _create_module(client, admin_token, slug="op-del-cam")
    resp = await client.delete(
        f"/api/v1/camera-modules/{module['id']}",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_delete_camera_module_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.delete(
        "/api/v1/camera-modules/nonexistent-id", headers=_auth(token)
    )
    assert resp.status_code == 404


async def test_delete_camera_module_unauthenticated(client: AsyncClient):
    resp = await client.delete("/api/v1/camera-modules/any-id")
    assert resp.status_code in (401, 403)
