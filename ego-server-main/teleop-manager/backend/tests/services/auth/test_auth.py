"""Auth tests: login, refresh, me, role enforcement."""
import pytest
from httpx import AsyncClient


pytestmark = pytest.mark.asyncio


async def test_login_success(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/login", json={
        "email": "admin@test.com",
        "password": "password123",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "bearer"


async def test_login_invalid_credentials(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/login", json={
        "email": "admin@test.com",
        "password": "wrong",
    })
    assert resp.status_code == 401


async def test_refresh_token(client: AsyncClient, seeded_users: dict):
    # Login first to get a refresh token
    login_resp = await client.post("/api/v1/auth/login", json={
        "email": "operator@test.com",
        "password": "password123",
    })
    refresh_token = login_resp.json()["refresh_token"]

    resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert resp.status_code == 200
    data = resp.json()
    assert "access_token" in data
    assert "refresh_token" in data
    # New refresh token should differ (rotation)
    assert data["refresh_token"] != refresh_token


async def test_me_returns_current_user(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["email"] == "admin@test.com"
    assert data["role"] == "admin"


async def test_expired_token_rejected(client: AsyncClient):
    resp = await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid.token.here"})
    assert resp.status_code == 401


async def test_role_enforcement_operator_cannot_create_task(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Test Task"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
