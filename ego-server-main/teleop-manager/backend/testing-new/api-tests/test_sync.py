"""Sync push endpoint tests: batch operations, idempotency, auth errors."""
import json
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _setup_station_and_prereqs(
    client: AsyncClient, token: str, ed25519_keypair: dict,
) -> dict:
    """Register a station and create a task + collection for sync operations.

    Returns dict with station_id, collection_id, task_id.
    """
    # Register station (TOFU -- no JWT needed)
    reg_resp = await client.post("/api/v1/stations/register", json={
        "name": f"Sync-Station-{uuid.uuid4().hex[:6]}",
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": f"sync-fp-{uuid.uuid4().hex[:6]}",
        "station_type": "single_arm",
    })
    assert reg_resp.status_code == 201
    station_id = reg_resp.json()["id"]

    # Approve station to allow sync operations
    approve_resp = await client.patch(
        f"/api/v1/stations/{station_id}/approve",
        json={"approval_status": "approved"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert approve_resp.status_code == 200

    # Create task (requires manager/admin JWT)
    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": f"Sync-Task-{uuid.uuid4().hex[:6]}"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert task_resp.status_code == 201
    task_id = task_resp.json()["id"]

    # Create collection
    coll_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "name": "Sync-Collection", "target_episodes": 10},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert coll_resp.status_code == 201
    collection_id = coll_resp.json()["id"]

    return {
        "station_id": station_id,
        "collection_id": collection_id,
        "task_id": task_id,
    }


def _signed_post(
    client: AsyncClient, url: str, body_dict: dict, ed25519_keypair: dict,
):
    """Build a signed POST request for station-authenticated endpoints.

    Returns an awaitable coroutine (call with await).
    """
    body_bytes = json.dumps(body_dict).encode()
    signature = ed25519_keypair["sign"](body_bytes)
    return client.post(
        url,
        content=body_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": signature,
        },
    )


def _make_op(op: str, payload: dict, idempotency_key: str | None = None):
    """Convenience: build a SyncOperation dict."""
    return {
        "op": op,
        "idempotency_key": idempotency_key or str(uuid.uuid4()),
        "payload": payload,
        "queued_at": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


async def test_sync_push_create_episode(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Push a single create_episode operation. Expect applied=1."""
    token = seeded_users["admin"]["token"]
    prereqs = await _setup_station_and_prereqs(client, token, ed25519_keypair)

    body = {
        "station_id": prereqs["station_id"],
        "operations": [
            _make_op("create_episode", {
                "collection_id": prereqs["collection_id"],
                "episode_index": 0,
                "status": "recording",
                "frame_count": 100,
                "duration_secs": 10.5,
            }),
        ],
    }

    resp = await _signed_post(client, "/api/v1/sync/push", body, ed25519_keypair)
    assert resp.status_code == 200
    data = resp.json()
    assert data["applied"] == 1
    assert data["skipped"] == 0
    assert data["errors"] == []


async def test_sync_push_create_upload(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Create an episode first, then push create_upload referencing it."""
    token = seeded_users["admin"]["token"]
    prereqs = await _setup_station_and_prereqs(client, token, ed25519_keypair)

    # Create an episode via regular API (JWT-authenticated)
    ep_resp = await client.post(
        "/api/v1/episodes",
        json={
            "collection_id": prereqs["collection_id"],
            "station_id": prereqs["station_id"],
            "episode_index": 0,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert ep_resp.status_code == 201
    episode_id = ep_resp.json()["id"]

    idem_key = str(uuid.uuid4())
    body = {
        "station_id": prereqs["station_id"],
        "operations": [
            _make_op("create_upload", {
                "episode_id": episode_id,
                "local_directory": "/data/ep0",
                "total_bytes": 1024000,
            }, idempotency_key=idem_key),
        ],
    }

    resp = await _signed_post(client, "/api/v1/sync/push", body, ed25519_keypair)
    assert resp.status_code == 200
    data = resp.json()
    assert data["applied"] == 1
    assert data["skipped"] == 0
    assert data["errors"] == []


async def test_sync_push_idempotent_upload(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Push same create_upload twice -- second should be skipped."""
    token = seeded_users["admin"]["token"]
    prereqs = await _setup_station_and_prereqs(client, token, ed25519_keypair)

    # Create episode
    ep_resp = await client.post(
        "/api/v1/episodes",
        json={
            "collection_id": prereqs["collection_id"],
            "station_id": prereqs["station_id"],
            "episode_index": 0,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert ep_resp.status_code == 201
    episode_id = ep_resp.json()["id"]

    idem_key = str(uuid.uuid4())
    op = _make_op("create_upload", {
        "episode_id": episode_id,
        "local_directory": "/data/ep0",
        "total_bytes": 2048000,
    }, idempotency_key=idem_key)

    # First push
    body = {
        "station_id": prereqs["station_id"],
        "operations": [op],
    }
    resp1 = await _signed_post(client, "/api/v1/sync/push", body, ed25519_keypair)
    assert resp1.status_code == 200
    assert resp1.json()["applied"] == 1

    # Second push -- same idempotency_key
    resp2 = await _signed_post(client, "/api/v1/sync/push", body, ed25519_keypair)
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["applied"] == 0
    assert data2["skipped"] == 1
    assert data2["errors"] == []


async def test_sync_push_update_episode(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Create episode via API, then update via sync push."""
    token = seeded_users["admin"]["token"]
    prereqs = await _setup_station_and_prereqs(client, token, ed25519_keypair)

    # Create episode
    ep_resp = await client.post(
        "/api/v1/episodes",
        json={
            "collection_id": prereqs["collection_id"],
            "station_id": prereqs["station_id"],
            "episode_index": 0,
            "frame_count": 50,
            "duration_secs": 5.0,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert ep_resp.status_code == 201
    episode_id = ep_resp.json()["id"]

    body = {
        "station_id": prereqs["station_id"],
        "operations": [
            _make_op("update_episode", {
                "episode_id": episode_id,
                "frame_count": 200,
                "duration_secs": 20.0,
            }),
        ],
    }

    resp = await _signed_post(client, "/api/v1/sync/push", body, ed25519_keypair)
    assert resp.status_code == 200
    data = resp.json()
    assert data["applied"] == 1
    assert data["skipped"] == 0
    assert data["errors"] == []

    # Verify update via regular API
    get_resp = await client.get(
        f"/api/v1/episodes/{episode_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert get_resp.status_code == 200
    ep_data = get_resp.json()
    assert ep_data["frame_count"] == 200
    assert ep_data["duration_secs"] == 20.0


async def test_sync_push_batch_multiple_ops(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Push multiple operations in one request."""
    token = seeded_users["admin"]["token"]
    prereqs = await _setup_station_and_prereqs(client, token, ed25519_keypair)

    # Create an episode via regular API so we can reference it for create_upload
    ep_resp = await client.post(
        "/api/v1/episodes",
        json={
            "collection_id": prereqs["collection_id"],
            "station_id": prereqs["station_id"],
            "episode_index": 99,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert ep_resp.status_code == 201
    existing_episode_id = ep_resp.json()["id"]

    body = {
        "station_id": prereqs["station_id"],
        "operations": [
            # Op 0: create a new episode
            _make_op("create_episode", {
                "collection_id": prereqs["collection_id"],
                "episode_index": 1,
                "status": "recording",
                "frame_count": 50,
            }),
            # Op 1: create another episode
            _make_op("create_episode", {
                "collection_id": prereqs["collection_id"],
                "episode_index": 2,
                "status": "recording",
            }),
            # Op 2: create upload for the pre-existing episode
            _make_op("create_upload", {
                "episode_id": existing_episode_id,
                "local_directory": "/data/batch",
                "total_bytes": 512000,
            }),
        ],
    }

    resp = await _signed_post(client, "/api/v1/sync/push", body, ed25519_keypair)
    assert resp.status_code == 200
    data = resp.json()
    assert data["applied"] == 3
    assert data["skipped"] == 0
    assert data["errors"] == []


async def test_sync_push_missing_signature_403(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """POST without X-Station-Signature header should return 403."""
    token = seeded_users["admin"]["token"]
    prereqs = await _setup_station_and_prereqs(client, token, ed25519_keypair)

    body = {
        "station_id": prereqs["station_id"],
        "operations": [],
    }

    # POST without signature header
    resp = await client.post(
        "/api/v1/sync/push",
        json=body,
    )
    assert resp.status_code == 403


async def test_sync_push_invalid_station_404(
    client: AsyncClient, ed25519_keypair: dict,
):
    """POST with a non-existent station_id should return 404."""
    fake_station_id = str(uuid.uuid4())
    body = {
        "station_id": fake_station_id,
        "operations": [],
    }

    resp = await _signed_post(client, "/api/v1/sync/push", body, ed25519_keypair)
    assert resp.status_code == 404


async def test_sync_push_unapproved_station_403(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """POST with an unapproved station should return 403."""
    token = seeded_users["admin"]["token"]
    
    # Register station but don't approve it (approval_status defaults to "pending")
    reg_resp = await client.post("/api/v1/stations/register", json={
        "name": f"Unapproved-Station-{uuid.uuid4().hex[:6]}",
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": f"unapproved-fp-{uuid.uuid4().hex[:6]}",
        "station_type": "single_arm",
    })
    assert reg_resp.status_code == 201
    station_id = reg_resp.json()["id"]

    # Create task and collection for the test
    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": f"Sync-Task-{uuid.uuid4().hex[:6]}"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert task_resp.status_code == 201
    task_id = task_resp.json()["id"]

    coll_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "name": "Sync-Collection", "target_episodes": 10},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert coll_resp.status_code == 201
    collection_id = coll_resp.json()["id"]

    # Try to sync with the unapproved station
    body = {
        "station_id": station_id,
        "operations": [
            _make_op("create_episode", {
                "collection_id": collection_id,
                "episode_index": 0,
                "status": "recording",
                "frame_count": 100,
                "duration_secs": 10.5,
            }),
        ],
    }

    resp = await _signed_post(client, "/api/v1/sync/push", body, ed25519_keypair)
    assert resp.status_code == 403
    assert "Station not approved for data operations" in resp.json()["detail"]
