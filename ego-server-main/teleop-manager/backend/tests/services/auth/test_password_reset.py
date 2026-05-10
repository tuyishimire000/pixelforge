"""Tests for password reset and profile update flows."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# -- Forgot password -------------------------------------------------------------

async def test_forgot_password_existing_user(client: AsyncClient, seeded_users: dict):
    """Always returns 200 regardless of whether email exists (no enumeration)."""
    resp = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "admin@test.com"},
    )
    assert resp.status_code == 200


async def test_forgot_password_nonexistent_email(client: AsyncClient):
    """Returns 200 even for non-existent emails to prevent enumeration."""
    resp = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "nobody@doesnotexist.com"},
    )
    assert resp.status_code == 200


# -- Reset password ---------------------------------------------------------------

async def test_reset_password_invalid_token(client: AsyncClient):
    resp = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": "fake-reset-token", "password": "newpassword123"},
    )
    assert resp.status_code == 404


# -- Update profile (PATCH /auth/me) ---------------------------------------------

async def test_update_display_name(client: AsyncClient, seeded_users: dict):
    """Can update display name without current password."""
    token = seeded_users["operator"]["token"]
    resp = await client.patch(
        "/api/v1/auth/me",
        json={"display_name": "Updated Operator"},
        headers=auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["display_name"] == "Updated Operator"

    # Revert
    await client.patch(
        "/api/v1/auth/me",
        json={"display_name": "Test Operator"},
        headers=auth(token),
    )


async def test_update_email_requires_current_password(client: AsyncClient, seeded_users: dict):
    """Changing email requires current_password."""
    token = seeded_users["operator"]["token"]
    resp = await client.patch(
        "/api/v1/auth/me",
        json={"email": "newemail@test.com"},
        headers=auth(token),
    )
    assert resp.status_code == 400
    assert "current password" in resp.json()["detail"].lower()


async def test_update_email_wrong_current_password(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.patch(
        "/api/v1/auth/me",
        json={"email": "newemail@test.com", "current_password": "wrongpassword"},
        headers=auth(token),
    )
    assert resp.status_code == 401


async def test_update_email_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.patch(
        "/api/v1/auth/me",
        json={"email": "updated-manager@test.com", "current_password": "password123"},
        headers=auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["email"] == "updated-manager@test.com"

    # Revert
    await client.patch(
        "/api/v1/auth/me",
        json={"email": "manager@test.com", "current_password": "password123"},
        headers=auth(token),
    )


async def test_update_password_requires_current_password(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.patch(
        "/api/v1/auth/me",
        json={"password": "newsecurepass123"},
        headers=auth(token),
    )
    assert resp.status_code == 400


async def test_update_password_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.patch(
        "/api/v1/auth/me",
        json={"password": "newsecurepass123", "current_password": "password123"},
        headers=auth(token),
    )
    assert resp.status_code == 200

    # Verify new password works for login
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "operator@test.com", "password": "newsecurepass123"},
    )
    assert login_resp.status_code == 200

    # Revert password
    await client.patch(
        "/api/v1/auth/me",
        json={"password": "password123", "current_password": "newsecurepass123"},
        headers=auth(token),
    )


async def test_update_email_conflict(client: AsyncClient, seeded_users: dict):
    """Can't change email to one that's already taken."""
    token = seeded_users["operator"]["token"]
    resp = await client.patch(
        "/api/v1/auth/me",
        json={"email": "admin@test.com", "current_password": "password123"},
        headers=auth(token),
    )
    assert resp.status_code == 409


async def test_update_profile_unauthenticated(client: AsyncClient):
    resp = await client.patch(
        "/api/v1/auth/me",
        json={"display_name": "Hacker"},
    )
    assert resp.status_code in (401, 403)
