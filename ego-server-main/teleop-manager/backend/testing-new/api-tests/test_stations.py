"""Station tests: register (TOFU), heartbeat (sig verify), events, key rotation."""
import json

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def test_register_station(client: AsyncClient, ed25519_keypair: dict):
    resp = await client.post("/api/v1/stations/register", json={
        "name": "Station-01",
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": "abc123def456",
        "station_type": "single_arm",
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Station-01"
    assert data["public_key_ed25519"] == ed25519_keypair["public_key_b64"]
    assert data["status"] == "offline"


async def test_heartbeat_valid_signature(client: AsyncClient, ed25519_keypair: dict):
    # Register first
    reg_resp = await client.post("/api/v1/stations/register", json={
        "name": "Heartbeat-Station",
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": "hb-fingerprint",
    })
    station_id = reg_resp.json()["id"]

    body = json.dumps({"status": "active"}).encode()
    signature = ed25519_keypair["sign"](body)

    resp = await client.post(
        f"/api/v1/stations/{station_id}/heartbeat",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": signature,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


async def test_heartbeat_invalid_signature_rejected(client: AsyncClient, ed25519_keypair: dict):
    reg_resp = await client.post("/api/v1/stations/register", json={
        "name": "Bad-Sig-Station",
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": "bad-sig-fp",
    })
    station_id = reg_resp.json()["id"]

    body = json.dumps({"status": "active"}).encode()

    resp = await client.post(
        f"/api/v1/stations/{station_id}/heartbeat",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": "aW52YWxpZHNpZ25hdHVyZQ==",  # invalid sig
        },
    )
    assert resp.status_code == 403


async def test_heartbeat_missing_signature(client: AsyncClient, ed25519_keypair: dict):
    reg_resp = await client.post("/api/v1/stations/register", json={
        "name": "No-Sig-Station",
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": "no-sig-fp",
    })
    station_id = reg_resp.json()["id"]

    resp = await client.post(
        f"/api/v1/stations/{station_id}/heartbeat",
        json={"status": "active"},
    )
    assert resp.status_code == 403


async def test_station_event(client: AsyncClient, ed25519_keypair: dict):
    reg_resp = await client.post("/api/v1/stations/register", json={
        "name": "Event-Station",
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": "event-fp",
    })
    station_id = reg_resp.json()["id"]

    body = json.dumps({"event_type": "recording_started", "payload": {"episode": 1}}).encode()
    signature = ed25519_keypair["sign"](body)

    resp = await client.post(
        f"/api/v1/stations/{station_id}/events",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": signature,
        },
    )
    assert resp.status_code == 200


async def test_key_rotation(client: AsyncClient, ed25519_keypair: dict):
    from nacl.signing import SigningKey
    import base64

    reg_resp = await client.post("/api/v1/stations/register", json={
        "name": "Rotate-Station",
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": "rotate-fp",
    })
    station_id = reg_resp.json()["id"]

    # Generate new key
    new_key = SigningKey.generate()
    new_pub_b64 = base64.b64encode(bytes(new_key.verify_key)).decode()

    body = json.dumps({"new_public_key": new_pub_b64}).encode()
    signature = ed25519_keypair["sign"](body)

    resp = await client.post(
        f"/api/v1/stations/{station_id}/rotate-key",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": signature,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["public_key_ed25519"] == new_pub_b64


async def test_list_stations_requires_auth(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get("/api/v1/stations", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
