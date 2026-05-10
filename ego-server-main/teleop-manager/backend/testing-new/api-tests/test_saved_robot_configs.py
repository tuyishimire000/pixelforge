"""Saved robot configs CRUD tests with schema validation and soft delete."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

_VALID_CONFIG = {
    "name": "Test Config",
    "config": {
        "schema_version": 1,
        "robot_type": "single_arm",
        "camera_preset": "single_top_only",
        "cameras": [{"name": "top"}],
    },
}


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _create_config(
    client: AsyncClient, token: str, name: str = "Test Config"
) -> dict:
    """Helper: create a saved robot config and return its JSON."""
    body = {**_VALID_CONFIG, "name": name}
    resp = await client.post("/api/v1/robot-configs", json=body, headers=_auth(token))
    assert resp.status_code == 201, f"create_config failed: {resp.text}"
    return resp.json()


# ---------------------------------------------------------------------------
# POST /api/v1/robot-configs (admin/manager)
# ---------------------------------------------------------------------------


async def test_create_config_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.post(
        "/api/v1/robot-configs", json=_VALID_CONFIG, headers=_auth(token)
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Test Config"
    assert data["config"]["schema_version"] == 1
    assert data["config"]["robot_type"] == "single_arm"
    assert data["is_active"] is True
    assert data["id"]
    assert data["created_by"]


async def test_create_config_manager_can_create(client: AsyncClient, seeded_users: dict):
    """Managers should also be able to create configs."""
    token = seeded_users["manager"]["token"]
    body = {**_VALID_CONFIG, "name": "Manager Config"}
    resp = await client.post("/api/v1/robot-configs", json=body, headers=_auth(token))
    assert resp.status_code == 201
    assert resp.json()["name"] == "Manager Config"


async def test_create_config_operator_forbidden(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.post(
        "/api/v1/robot-configs", json=_VALID_CONFIG, headers=_auth(token)
    )
    assert resp.status_code == 403


async def test_create_config_unauthenticated(client: AsyncClient):
    resp = await client.post("/api/v1/robot-configs", json=_VALID_CONFIG)
    assert resp.status_code in (401, 403)


async def test_create_config_invalid_body_empty(client: AsyncClient, seeded_users: dict):
    """Empty body should return 422."""
    token = seeded_users["admin"]["token"]
    resp = await client.post("/api/v1/robot-configs", json={}, headers=_auth(token))
    assert resp.status_code == 422


async def test_create_config_invalid_robot_config(client: AsyncClient, seeded_users: dict):
    """Invalid config blob (empty dict) fails RobotConfig schema validation -> 422."""
    token = seeded_users["admin"]["token"]
    body = {"name": "Bad Config", "config": {}}
    resp = await client.post("/api/v1/robot-configs", json=body, headers=_auth(token))
    assert resp.status_code == 422


async def test_create_config_mismatched_preset(client: AsyncClient, seeded_users: dict):
    """Bimanual preset with single_arm robot_type fails validation -> 422."""
    token = seeded_users["admin"]["token"]
    body = {
        "name": "Mismatch Config",
        "config": {
            "schema_version": 1,
            "robot_type": "single_arm",
            "camera_preset": "aloha_4cam",
            "cameras": [
                {"name": "cam_left_wrist"},
                {"name": "cam_right_wrist"},
                {"name": "cam_high"},
                {"name": "cam_low"},
            ],
        },
    }
    resp = await client.post("/api/v1/robot-configs", json=body, headers=_auth(token))
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# GET /api/v1/robot-configs (any auth)
# ---------------------------------------------------------------------------


async def test_list_configs_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get("/api/v1/robot-configs", headers=_auth(token))
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


async def test_list_configs_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/robot-configs")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# PATCH /api/v1/robot-configs/{id} (admin/manager)
# ---------------------------------------------------------------------------


async def test_update_config_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    config = await _create_config(client, token, name="Original Name")
    resp = await client.patch(
        f"/api/v1/robot-configs/{config['id']}",
        json={"name": "Updated Name"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "Updated Name"


async def test_update_config_operator_forbidden(client: AsyncClient, seeded_users: dict):
    admin_token = seeded_users["admin"]["token"]
    config = await _create_config(client, admin_token, name="Op Update Config")
    resp = await client.patch(
        f"/api/v1/robot-configs/{config['id']}",
        json={"name": "Nope"},
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_update_config_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.patch(
        "/api/v1/robot-configs/nonexistent-id",
        json={"name": "Ghost"},
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_update_config_unauthenticated(client: AsyncClient):
    resp = await client.patch("/api/v1/robot-configs/any-id", json={"name": "Nope"})
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# DELETE /api/v1/robot-configs/{id} (admin/manager) -- soft delete
# ---------------------------------------------------------------------------


async def test_delete_config_success(client: AsyncClient, seeded_users: dict):
    """Soft delete: is_active set to False, no longer in list."""
    token = seeded_users["admin"]["token"]
    config = await _create_config(client, token, name="To Delete")
    resp = await client.delete(
        f"/api/v1/robot-configs/{config['id']}", headers=_auth(token)
    )
    assert resp.status_code == 204

    # Verify soft delete: list endpoint only returns active configs
    list_resp = await client.get("/api/v1/robot-configs", headers=_auth(token))
    ids = [c["id"] for c in list_resp.json()]
    assert config["id"] not in ids


async def test_delete_config_operator_forbidden(client: AsyncClient, seeded_users: dict):
    admin_token = seeded_users["admin"]["token"]
    config = await _create_config(client, admin_token, name="Op Del Config")
    resp = await client.delete(
        f"/api/v1/robot-configs/{config['id']}",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_delete_config_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.delete(
        "/api/v1/robot-configs/nonexistent-id", headers=_auth(token)
    )
    assert resp.status_code == 404


async def test_delete_config_unauthenticated(client: AsyncClient):
    resp = await client.delete("/api/v1/robot-configs/any-id")
    assert resp.status_code in (401, 403)
