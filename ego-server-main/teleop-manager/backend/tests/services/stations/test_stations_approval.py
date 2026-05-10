"""Station approval workflow tests: pending on register, admin approve/reject."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _register_station(client: AsyncClient, ed25519_keypair: dict, name: str = "Approval-Station") -> dict:
    """Helper: register a station and return response JSON."""
    resp = await client.post("/api/v1/stations/register", json={
        "name": name,
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": f"fp-{name.lower()}",
        "station_type": "single_arm",
    })
    assert resp.status_code == 201
    return resp.json()


async def test_register_sets_approval_status_pending(client: AsyncClient, ed25519_keypair: dict):
    data = await _register_station(client, ed25519_keypair, "Pending-Check")
    assert data["approval_status"] == "pending"


async def test_admin_can_approve_station(client: AsyncClient, ed25519_keypair: dict, seeded_users: dict):
    data = await _register_station(client, ed25519_keypair, "To-Approve")
    station_id = data["id"]
    assert data["approval_status"] == "pending"

    token = seeded_users["admin"]["token"]
    resp = await client.patch(
        f"/api/v1/stations/{station_id}/approve",
        json={"approval_status": "approved"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["approval_status"] == "approved"


async def test_admin_can_reject_station(client: AsyncClient, ed25519_keypair: dict, seeded_users: dict):
    data = await _register_station(client, ed25519_keypair, "To-Reject")
    station_id = data["id"]

    token = seeded_users["admin"]["token"]
    resp = await client.patch(
        f"/api/v1/stations/{station_id}/approve",
        json={"approval_status": "rejected"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["approval_status"] == "rejected"


async def test_non_admin_cannot_approve(client: AsyncClient, ed25519_keypair: dict, seeded_users: dict):
    data = await _register_station(client, ed25519_keypair, "No-Perm")
    station_id = data["id"]

    token = seeded_users["operator"]["token"]
    resp = await client.patch(
        f"/api/v1/stations/{station_id}/approve",
        json={"approval_status": "approved"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


async def test_station_response_includes_approval_status(client: AsyncClient, ed25519_keypair: dict, seeded_users: dict):
    data = await _register_station(client, ed25519_keypair, "Schema-Check")
    station_id = data["id"]

    token = seeded_users["admin"]["token"]
    resp = await client.get(
        f"/api/v1/stations/{station_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "approval_status" in body
    assert body["approval_status"] == "pending"


async def test_approve_nonexistent_station_returns_404(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.patch(
        "/api/v1/stations/nonexistent-id/approve",
        json={"approval_status": "approved"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404
