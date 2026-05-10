"""Auth tests: login, refresh, register, me, accept-invite, password reset, role enforcement."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from core.models import Invitation
from core.models import PasswordReset
from core.models import Session, User
from core.domains.user.auth import hash_password

pytestmark = pytest.mark.asyncio


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Existing tests (preserved)
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# POST /auth/register (4 tests)
# ---------------------------------------------------------------------------


async def test_register_success(client: AsyncClient, seeded_users: dict):
    unique_email = f"reg-{uuid.uuid4().hex[:8]}@test.com"
    resp = await client.post("/api/v1/auth/register", json={
        "email": unique_email,
        "display_name": "New User",
        "password": "securepass123",
    })
    assert resp.status_code == 201
    data = resp.json()
    assert "user_id" in data
    assert "message" in data


async def test_register_duplicate_email(client: AsyncClient, seeded_users: dict):
    unique_email = f"dup-{uuid.uuid4().hex[:8]}@test.com"
    # First registration
    await client.post("/api/v1/auth/register", json={
        "email": unique_email,
        "display_name": "First User",
        "password": "securepass123",
    })
    # Second with same email
    resp = await client.post("/api/v1/auth/register", json={
        "email": unique_email,
        "display_name": "Second User",
        "password": "securepass123",
    })
    assert resp.status_code == 409


async def test_register_invalid_body(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/register", json={
        "email": "incomplete@test.com",
        # missing display_name and password
    })
    assert resp.status_code == 422


async def test_register_short_password(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/register", json={
        "email": f"short-{uuid.uuid4().hex[:8]}@test.com",
        "display_name": "Short Pass User",
        "password": "short",  # < 8 chars
    })
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# POST /auth/accept-invite (3 tests)
# ---------------------------------------------------------------------------


async def test_accept_invite_success(
    client: AsyncClient, seeded_users: dict, db_session: AsyncSession,
):
    invite_email = f"invite-{uuid.uuid4().hex[:8]}@test.com"
    invite_token = f"tok-{uuid.uuid4().hex}"
    invitation = Invitation(
        email=invite_email,
        role="operator",
        token=invite_token,
        invited_by=seeded_users["admin"]["id"],
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    )
    db_session.add(invitation)
    await db_session.commit()

    resp = await client.post("/api/v1/auth/accept-invite", json={
        "token": invite_token,
        "display_name": "Invited User",
        "password": "securepass123",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert "access_token" in data
    assert "refresh_token" in data


async def test_accept_invite_invalid_token(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/accept-invite", json={
        "token": "nonexistent-token-12345",
        "display_name": "Nobody",
        "password": "securepass123",
    })
    assert resp.status_code == 404


async def test_accept_invite_expired(
    client: AsyncClient, seeded_users: dict, db_session: AsyncSession,
):
    invite_email = f"expired-{uuid.uuid4().hex[:8]}@test.com"
    invite_token = f"exp-{uuid.uuid4().hex}"
    invitation = Invitation(
        email=invite_email,
        role="operator",
        token=invite_token,
        invited_by=seeded_users["admin"]["id"],
        expires_at=datetime.now(timezone.utc) - timedelta(hours=1),  # expired
    )
    db_session.add(invitation)
    await db_session.commit()

    resp = await client.post("/api/v1/auth/accept-invite", json={
        "token": invite_token,
        "display_name": "Expired User",
        "password": "securepass123",
    })
    assert resp.status_code == 410


# ---------------------------------------------------------------------------
# POST /auth/forgot-password (2 tests)
# ---------------------------------------------------------------------------


async def test_forgot_password_success(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/forgot-password", json={
        "email": "admin@test.com",
    })
    assert resp.status_code == 200


async def test_forgot_password_nonexistent_email(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/forgot-password", json={
        "email": "nobody@example.com",
    })
    # Should return 200 to prevent email enumeration (security best practice)
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# POST /auth/reset-password (3 tests)
# ---------------------------------------------------------------------------


async def test_reset_password_success(
    client: AsyncClient, seeded_users: dict, db_session: AsyncSession,
):
    # Create a user with known password to reset
    user_id = str(uuid.uuid4())
    user = User(
        id=user_id,
        email=f"reset-{uuid.uuid4().hex[:8]}@test.com",
        display_name="Reset User",
        password_hash=hash_password("oldpassword123"),
        role="operator",
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()

    # Create reset token
    reset_token = f"rst-{uuid.uuid4().hex}"
    pr = PasswordReset(
        user_id=user_id,
        token=reset_token,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    )
    db_session.add(pr)
    await db_session.commit()

    resp = await client.post("/api/v1/auth/reset-password", json={
        "token": reset_token,
        "password": "newpassword123",
    })
    assert resp.status_code == 200


async def test_reset_password_invalid_token(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/reset-password", json={
        "token": "fake-reset-token-12345",
        "password": "newpassword123",
    })
    assert resp.status_code == 404


async def test_reset_password_expired_token(
    client: AsyncClient, seeded_users: dict, db_session: AsyncSession,
):
    # Create a user
    user_id = str(uuid.uuid4())
    user = User(
        id=user_id,
        email=f"exp-reset-{uuid.uuid4().hex[:8]}@test.com",
        display_name="Expired Reset User",
        password_hash=hash_password("oldpassword123"),
        role="operator",
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()

    # Create expired reset token
    reset_token = f"exprst-{uuid.uuid4().hex}"
    pr = PasswordReset(
        user_id=user_id,
        token=reset_token,
        expires_at=datetime.now(timezone.utc) - timedelta(hours=1),  # expired
    )
    db_session.add(pr)
    await db_session.commit()

    resp = await client.post("/api/v1/auth/reset-password", json={
        "token": reset_token,
        "password": "newpassword123",
    })
    # Expired token treated the same as invalid (filtered out by query)
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# PATCH /auth/me (5 tests)
# ---------------------------------------------------------------------------


async def test_update_profile_success(client: AsyncClient, seeded_users: dict):
    # Login to get a fresh token (seeded tokens are access-only, no session)
    login_resp = await client.post("/api/v1/auth/login", json={
        "email": "manager@test.com",
        "password": "password123",
    })
    token = login_resp.json()["access_token"]

    resp = await client.patch(
        "/api/v1/auth/me",
        json={"display_name": "Updated Manager Name"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["display_name"] == "Updated Manager Name"


async def test_update_profile_unauthenticated(client: AsyncClient):
    resp = await client.patch("/api/v1/auth/me", json={"display_name": "Nope"})
    assert resp.status_code in (401, 403)


async def test_update_profile_password_change(
    client: AsyncClient, seeded_users: dict, db_session: AsyncSession,
):
    # Create a dedicated user for password change test
    user_id = str(uuid.uuid4())
    email = f"pwchange-{uuid.uuid4().hex[:8]}@test.com"
    user = User(
        id=user_id,
        email=email,
        display_name="Password Changer",
        password_hash=hash_password("oldpassword123"),
        role="operator",
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()

    # Login
    login_resp = await client.post("/api/v1/auth/login", json={
        "email": email,
        "password": "oldpassword123",
    })
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]

    # Change password
    resp = await client.patch(
        "/api/v1/auth/me",
        json={
            "current_password": "oldpassword123",
            "password": "newpassword123",
        },
        headers=_auth(token),
    )
    assert resp.status_code == 200

    # Verify new password works
    login_resp2 = await client.post("/api/v1/auth/login", json={
        "email": email,
        "password": "newpassword123",
    })
    assert login_resp2.status_code == 200


async def test_update_profile_wrong_current_password(
    client: AsyncClient, seeded_users: dict,
):
    # Login as admin
    login_resp = await client.post("/api/v1/auth/login", json={
        "email": "admin@test.com",
        "password": "password123",
    })
    token = login_resp.json()["access_token"]

    resp = await client.patch(
        "/api/v1/auth/me",
        json={
            "current_password": "wrong_password",
            "password": "newpassword123",
        },
        headers=_auth(token),
    )
    assert resp.status_code == 401


async def test_update_profile_role_escalation_forbidden(
    client: AsyncClient, seeded_users: dict,
):
    """Operator PATCH /me with role field -- should be ignored or rejected (RDEP-03).

    The UpdateProfileRequest schema only allows display_name, email, password,
    current_password. The 'role' field is not in the schema, so Pydantic either
    rejects it (422) or silently ignores it. Either way, role must remain 'operator'.
    """
    # Login as operator
    login_resp = await client.post("/api/v1/auth/login", json={
        "email": "operator@test.com",
        "password": "password123",
    })
    token = login_resp.json()["access_token"]

    resp = await client.patch(
        "/api/v1/auth/me",
        json={"role": "admin"},
        headers=_auth(token),
    )
    # Pydantic silently ignores extra fields by default (no model_config forbid)
    # So response is 200 but role is unchanged
    assert resp.status_code in (200, 422)

    # Verify role unchanged
    me_resp = await client.get("/api/v1/auth/me", headers=_auth(token))
    assert me_resp.status_code == 200
    assert me_resp.json()["role"] == "operator"


# ---------------------------------------------------------------------------
# Token refresh edge cases (4 tests)
# ---------------------------------------------------------------------------


async def test_refresh_with_expired_token(
    client: AsyncClient, seeded_users: dict, db_session: AsyncSession,
):
    """Create a Session with expired expires_at, assert refresh returns 401."""
    expired_token = f"expired-{uuid.uuid4().hex}"
    session = Session(
        user_id=seeded_users["operator"]["id"],
        refresh_token=expired_token,
        expires_at=datetime.now(timezone.utc) - timedelta(hours=1),  # expired
    )
    db_session.add(session)
    await db_session.commit()

    resp = await client.post("/api/v1/auth/refresh", json={
        "refresh_token": expired_token,
    })
    assert resp.status_code == 401


async def test_refresh_with_invalid_token(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/refresh", json={
        "refresh_token": "completely-random-invalid-token",
    })
    assert resp.status_code == 401


async def test_refresh_rotation(client: AsyncClient, seeded_users: dict):
    """After refresh, the old refresh token should be invalidated (rotation)."""
    login_resp = await client.post("/api/v1/auth/login", json={
        "email": "admin@test.com",
        "password": "password123",
    })
    old_refresh = login_resp.json()["refresh_token"]

    # Use the refresh token
    resp1 = await client.post("/api/v1/auth/refresh", json={
        "refresh_token": old_refresh,
    })
    assert resp1.status_code == 200
    new_refresh = resp1.json()["refresh_token"]
    assert new_refresh != old_refresh

    # Reuse the OLD refresh token -- should fail (deleted during rotation)
    resp2 = await client.post("/api/v1/auth/refresh", json={
        "refresh_token": old_refresh,
    })
    assert resp2.status_code == 401


async def test_concurrent_sessions(client: AsyncClient, seeded_users: dict):
    """Two logins for the same user produce independent sessions (RDEP-03).

    Both refresh tokens should work independently.
    """
    creds = {"email": "admin@test.com", "password": "password123"}

    login1 = await client.post("/api/v1/auth/login", json=creds)
    assert login1.status_code == 200
    refresh_1 = login1.json()["refresh_token"]

    login2 = await client.post("/api/v1/auth/login", json=creds)
    assert login2.status_code == 200
    refresh_2 = login2.json()["refresh_token"]

    assert refresh_1 != refresh_2

    # Both should refresh independently
    resp1 = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert resp1.status_code == 200

    resp2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_2})
    assert resp2.status_code == 200
