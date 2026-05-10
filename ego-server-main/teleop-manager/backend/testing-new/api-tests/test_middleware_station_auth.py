"""Station auth middleware edge-case tests: signature verification and approval_status gating."""
import base64
import json
import os
import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _register_station(
    client: AsyncClient,
    ed25519_keypair: dict,
    name_suffix: str = "",
) -> str:
    """Register a station (pending by default). Returns station_id."""
    resp = await client.post("/api/v1/stations/register", json={
        "name": f"Auth-Test-Station-{name_suffix or uuid.uuid4().hex[:6]}",
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": f"auth-fp-{uuid.uuid4().hex[:6]}",
        "station_type": "single_arm",
    })
    assert resp.status_code == 201, f"Station registration failed: {resp.text}"
    return resp.json()["id"]


async def _set_approval_status(
    client: AsyncClient,
    token: str,
    station_id: str,
    status_val: str,
) -> None:
    """Set a station's approval_status via the admin approve endpoint."""
    resp = await client.patch(
        f"/api/v1/stations/{station_id}/approve",
        json={"approval_status": status_val},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, f"Approval update failed: {resp.text}"


def _signed_heartbeat(
    client: AsyncClient,
    station_id: str,
    body_dict: dict,
    ed25519_keypair: dict,
):
    """Send a signed POST to heartbeat endpoint. Returns awaitable."""
    body_bytes = json.dumps(body_dict).encode()
    signature = ed25519_keypair["sign"](body_bytes)
    return client.post(
        f"/api/v1/stations/{station_id}/heartbeat",
        content=body_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": signature,
        },
    )


def _signed_event(
    client: AsyncClient,
    station_id: str,
    body_dict: dict,
    ed25519_keypair: dict,
):
    """Send a signed POST to events endpoint. Returns awaitable."""
    body_bytes = json.dumps(body_dict).encode()
    signature = ed25519_keypair["sign"](body_bytes)
    return client.post(
        f"/api/v1/stations/{station_id}/events",
        content=body_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": signature,
        },
    )


def _signed_sync_push(
    client: AsyncClient,
    station_id: str,
    body_dict: dict,
    ed25519_keypair: dict,
):
    """Send a signed POST to sync/push endpoint. Returns awaitable."""
    body_bytes = json.dumps(body_dict).encode()
    signature = ed25519_keypair["sign"](body_bytes)
    return client.post(
        "/api/v1/sync/push",
        content=body_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": signature,
        },
    )


# ---------------------------------------------------------------------------
# Tests: verify_station_signature (RMID-01)
# ---------------------------------------------------------------------------


async def test_valid_signature_accepted(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Valid Ed25519 signature on heartbeat is accepted (200)."""
    station_id = await _register_station(client, ed25519_keypair, "valid-sig")
    resp = await _signed_heartbeat(client, station_id, {"status": "active"}, ed25519_keypair)
    assert resp.status_code == 200


async def test_missing_signature_header_rejected(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """POST heartbeat without X-Station-Signature header returns 403."""
    station_id = await _register_station(client, ed25519_keypair, "missing-sig")
    resp = await client.post(
        f"/api/v1/stations/{station_id}/heartbeat",
        json={"status": "active"},
    )
    assert resp.status_code == 403
    assert "Missing X-Station-Signature header" in resp.json()["detail"]


async def test_invalid_signature_rejected(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """POST heartbeat with wrong signature bytes (signed different body) returns 403."""
    station_id = await _register_station(client, ed25519_keypair, "invalid-sig")
    # Sign a DIFFERENT body than the one we actually send
    wrong_sig = ed25519_keypair["sign"](b'{"completely": "different body"}')
    body = json.dumps({"status": "active"}).encode()
    resp = await client.post(
        f"/api/v1/stations/{station_id}/heartbeat",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": wrong_sig,
        },
    )
    assert resp.status_code == 403
    assert "Invalid station signature" in resp.json()["detail"]


async def test_malformed_signature_not_base64(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """POST heartbeat with non-base64 X-Station-Signature returns 403."""
    station_id = await _register_station(client, ed25519_keypair, "bad-b64")
    body = json.dumps({"status": "active"}).encode()
    resp = await client.post(
        f"/api/v1/stations/{station_id}/heartbeat",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": "not-valid-base64!!!",
        },
    )
    assert resp.status_code == 403


async def test_malformed_signature_wrong_length(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """POST heartbeat with base64 signature of wrong length (10 bytes, not 64) returns 403."""
    station_id = await _register_station(client, ed25519_keypair, "wrong-len")
    body = json.dumps({"status": "active"}).encode()
    # Ed25519 signatures must be 64 bytes; send 10 random bytes
    short_sig = base64.b64encode(os.urandom(10)).decode()
    resp = await client.post(
        f"/api/v1/stations/{station_id}/heartbeat",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": short_sig,
        },
    )
    assert resp.status_code == 403


async def test_station_no_public_key(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict, db_session,
):
    """Station with public_key_ed25519=None rejects heartbeat with 403 'no registered public key'."""
    station_id = await _register_station(client, ed25519_keypair, "no-pubkey")

    # Directly null out the public key in the DB
    from core.models import Station
    from sqlalchemy import update

    await db_session.execute(
        update(Station).where(Station.id == station_id).values(public_key_ed25519=None)
    )
    await db_session.flush()

    body = json.dumps({"status": "active"}).encode()
    sig = ed25519_keypair["sign"](body)
    resp = await client.post(
        f"/api/v1/stations/{station_id}/heartbeat",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": sig,
        },
    )
    assert resp.status_code == 403
    assert "no registered public key" in resp.json()["detail"]


async def test_nonexistent_station_id(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """POST heartbeat to a random UUID station_id returns 404."""
    fake_id = str(uuid.uuid4())
    body = json.dumps({"status": "active"}).encode()
    sig = ed25519_keypair["sign"](body)
    resp = await client.post(
        f"/api/v1/stations/{fake_id}/heartbeat",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": sig,
        },
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Tests: require_approved_station (RMID-01 approval_status gating)
# ---------------------------------------------------------------------------


async def test_approved_station_allowed_for_sync(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Approved station can POST to sync/push (signature + approval pass)."""
    token = seeded_users["admin"]["token"]
    station_id = await _register_station(client, ed25519_keypair, "approved-sync")
    await _set_approval_status(client, token, station_id, "approved")

    body = {"station_id": station_id, "operations": []}
    resp = await _signed_sync_push(client, station_id, body, ed25519_keypair)
    assert resp.status_code == 200
    data = resp.json()
    assert data["applied"] == 0
    assert data["errors"] == []


async def test_pending_station_rejected_for_sync(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Pending station (default after registration) is rejected on sync/push with 403."""
    station_id = await _register_station(client, ed25519_keypair, "pending-sync")
    body = {"station_id": station_id, "operations": []}
    resp = await _signed_sync_push(client, station_id, body, ed25519_keypair)
    assert resp.status_code == 403
    assert "not approved" in resp.json()["detail"].lower()


async def test_rejected_station_rejected_for_sync(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Rejected station is denied sync/push with 403."""
    token = seeded_users["admin"]["token"]
    station_id = await _register_station(client, ed25519_keypair, "rejected-sync")
    await _set_approval_status(client, token, station_id, "rejected")

    body = {"station_id": station_id, "operations": []}
    resp = await _signed_sync_push(client, station_id, body, ed25519_keypair)
    assert resp.status_code == 403
    assert "not approved" in resp.json()["detail"].lower()
