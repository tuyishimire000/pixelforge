"""Users CRUD tests with approval workflow and email verification."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

_VALID_USER_BODY = {
    "email": "newuser@test.com",
    "display_name": "New User",
    "password": "password123",
    "role": "operator",
}


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _create_user(
    client: AsyncClient,
    token: str,
    email: str = "newuser@test.com",
    role: str = "operator",
) -> dict:
    """Helper: create a user and return its JSON."""
    body = {**_VALID_USER_BODY, "email": email, "role": role}
    resp = await client.post("/api/v1/users", json=body, headers=_auth(token))
    assert resp.status_code == 201, f"create_user failed: {resp.text}"
    return resp.json()


# ---------------------------------------------------------------------------
# POST /api/v1/users (manager/admin only)
# ---------------------------------------------------------------------------


async def test_create_user_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.post("/api/v1/users", json=_VALID_USER_BODY, headers=_auth(token))
    assert resp.status_code == 201
    data = resp.json()
    assert data["email"] == "newuser@test.com"
    assert data["display_name"] == "New User"
    assert data["role"] == "operator"
    assert data["is_active"] is True
    assert data["approval_status"] == "approved"
    assert data["id"]


async def test_create_user_manager_can_create(client: AsyncClient, seeded_users: dict):
    """Managers should also be able to create users."""
    token = seeded_users["manager"]["token"]
    body = {**_VALID_USER_BODY, "email": "mgr-created@test.com"}
    resp = await client.post("/api/v1/users", json=body, headers=_auth(token))
    assert resp.status_code == 201
    assert resp.json()["email"] == "mgr-created@test.com"


async def test_create_user_operator_forbidden(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.post("/api/v1/users", json=_VALID_USER_BODY, headers=_auth(token))
    assert resp.status_code == 403


async def test_create_user_unauthenticated(client: AsyncClient):
    resp = await client.post("/api/v1/users", json=_VALID_USER_BODY)
    assert resp.status_code in (401, 403)


async def test_create_user_invalid_body(client: AsyncClient, seeded_users: dict):
    """Empty body or missing required fields should return 422."""
    token = seeded_users["admin"]["token"]
    resp = await client.post("/api/v1/users", json={}, headers=_auth(token))
    assert resp.status_code == 422


async def test_create_user_short_password(client: AsyncClient, seeded_users: dict):
    """Password shorter than 8 chars should return 422."""
    token = seeded_users["admin"]["token"]
    body = {**_VALID_USER_BODY, "email": "short-pw@test.com", "password": "short"}
    resp = await client.post("/api/v1/users", json=body, headers=_auth(token))
    assert resp.status_code == 422


async def test_create_user_duplicate_email(client: AsyncClient, seeded_users: dict):
    """Duplicate email should return 409."""
    token = seeded_users["admin"]["token"]
    await _create_user(client, token, email="dupe@test.com")
    body = {**_VALID_USER_BODY, "email": "dupe@test.com"}
    resp = await client.post("/api/v1/users", json=body, headers=_auth(token))
    assert resp.status_code == 409


# ---------------------------------------------------------------------------
# GET /api/v1/users (manager/admin only)
# ---------------------------------------------------------------------------


async def test_list_users_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.get("/api/v1/users", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    # At least the seeded users should exist
    assert len(data) >= 3


async def test_list_users_with_role_filter(client: AsyncClient, seeded_users: dict):
    """Filter by role query param."""
    token = seeded_users["admin"]["token"]
    resp = await client.get("/api/v1/users?role=admin", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert all(u["role"] == "admin" for u in data)


async def test_list_users_operator_forbidden(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get("/api/v1/users", headers=_auth(token))
    assert resp.status_code == 403


async def test_list_users_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/users")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# GET /api/v1/users/{user_id} (manager/admin only)
# ---------------------------------------------------------------------------


async def test_get_user_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    user = await _create_user(client, token, email="get-user@test.com")
    resp = await client.get(f"/api/v1/users/{user['id']}", headers=_auth(token))
    assert resp.status_code == 200
    assert resp.json()["email"] == "get-user@test.com"


async def test_get_user_operator_forbidden(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get(
        f"/api/v1/users/{seeded_users['admin']['id']}", headers=_auth(token)
    )
    assert resp.status_code == 403


async def test_get_user_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.get("/api/v1/users/nonexistent-id", headers=_auth(token))
    assert resp.status_code == 404


async def test_get_user_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/users/any-id")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# PATCH /api/v1/users/{user_id} (manager/admin only)
# ---------------------------------------------------------------------------


async def test_update_user_change_role(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    user = await _create_user(client, token, email="role-change@test.com")
    resp = await client.patch(
        f"/api/v1/users/{user['id']}",
        json={"role": "manager"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "manager"


async def test_update_user_approval_approved(client: AsyncClient, seeded_users: dict):
    """Approving a user sets is_active=True and triggers approval email."""
    token = seeded_users["admin"]["token"]
    user = await _create_user(client, token, email="approve-me@test.com")
    resp = await client.patch(
        f"/api/v1/users/{user['id']}",
        json={"approval_status": "approved"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["approval_status"] == "approved"
    assert data["is_active"] is True


async def test_update_user_approval_rejected(client: AsyncClient, seeded_users: dict):
    """Rejecting a user sets is_active=False and triggers rejection email."""
    token = seeded_users["admin"]["token"]
    user = await _create_user(client, token, email="reject-me@test.com")
    resp = await client.patch(
        f"/api/v1/users/{user['id']}",
        json={"approval_status": "rejected"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["approval_status"] == "rejected"
    assert data["is_active"] is False


async def test_update_user_operator_forbidden(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    user = await _create_user(client, token, email="no-op-update@test.com")
    resp = await client.patch(
        f"/api/v1/users/{user['id']}",
        json={"role": "admin"},
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_update_user_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.patch(
        "/api/v1/users/nonexistent-id",
        json={"role": "manager"},
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_update_user_unauthenticated(client: AsyncClient):
    resp = await client.patch("/api/v1/users/any-id", json={"role": "admin"})
    assert resp.status_code in (401, 403)
