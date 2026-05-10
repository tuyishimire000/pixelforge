"""Integration test: full episode lifecycle (create → record → complete → upload → QC).

Tests the complete workflow that a station goes through when collecting data,
using the sync/push endpoint to simulate a station's offline queue draining.
"""
import json
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Helpers (same patterns as test_sync.py)
# ---------------------------------------------------------------------------


async def _setup_approved_station(
    client: AsyncClient, token: str, ed25519_keypair: dict,
) -> dict:
    """Register and approve a station, create a task + collection."""
    reg_resp = await client.post("/api/v1/stations/register", json={
        "name": f"Integration-Station-{uuid.uuid4().hex[:6]}",
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": f"integ-fp-{uuid.uuid4().hex[:6]}",
        "station_type": "single_arm",
    })
    assert reg_resp.status_code == 201
    station_id = reg_resp.json()["id"]

    approve_resp = await client.patch(
        f"/api/v1/stations/{station_id}/approve",
        json={"approval_status": "approved"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert approve_resp.status_code == 200

    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": f"Integration-Task-{uuid.uuid4().hex[:6]}"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert task_resp.status_code == 201
    task_id = task_resp.json()["id"]

    coll_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "name": "Integration-Collection", "target_episodes": 5},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert coll_resp.status_code == 201

    return {
        "station_id": station_id,
        "collection_id": coll_resp.json()["id"],
        "task_id": task_id,
    }


def _signed_post(client, url, body_dict, ed25519_keypair):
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


def _make_op(op, payload, idempotency_key=None):
    return {
        "op": op,
        "idempotency_key": idempotency_key or str(uuid.uuid4()),
        "payload": payload,
        "queued_at": datetime.now(timezone.utc).isoformat(),
    }


async def _get_episodes_for_collection(client, token, collection_id):
    """Fetch episodes for a collection via the episodes list endpoint."""
    resp = await client.get(
        "/api/v1/episodes",
        params={"collection_id": collection_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    return resp.json()


# ---------------------------------------------------------------------------
# Integration tests
# ---------------------------------------------------------------------------


async def test_full_episode_lifecycle(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Test complete episode flow: create → recording → completed → upload.

    This simulates the real station workflow where episodes are created,
    transition through states, and uploads are registered — all via sync/push.
    """
    token = seeded_users["admin"]["token"]
    setup = await _setup_approved_station(client, token, ed25519_keypair)
    station_id = setup["station_id"]
    collection_id = setup["collection_id"]

    # --- Step 1: Create episode (status=recording) via sync/push ---
    resp = await _signed_post(client, "/api/v1/sync/push", {
        "station_id": station_id,
        "operations": [
            _make_op("create_episode", {
                "collection_id": collection_id,
                "episode_index": 0,
                "status": "recording",
                "frame_count": 0,
                "duration_secs": 0.0,
            }),
        ],
    }, ed25519_keypair)
    assert resp.status_code == 200
    data = resp.json()
    assert data["applied"] == 1
    assert data["errors"] == []

    # --- Step 2: Find the episode via episodes list ---
    episodes = await _get_episodes_for_collection(client, token, collection_id)
    assert len(episodes) >= 1
    episode = [e for e in episodes if e["episode_index"] == 0][0]
    episode_id = episode["id"]
    assert episode["status"] == "recording"

    # --- Step 3: Transition recording → finalizing → completed ---
    # (state machine requires: recording → finalizing → completed)
    resp = await _signed_post(client, "/api/v1/sync/push", {
        "station_id": station_id,
        "operations": [
            _make_op("update_episode", {
                "episode_id": episode_id,
                "status": "finalizing",
                "frame_count": 500,
                "duration_secs": 16.7,
            }),
        ],
    }, ed25519_keypair)
    assert resp.status_code == 200
    assert resp.json()["applied"] == 1

    resp = await _signed_post(client, "/api/v1/sync/push", {
        "station_id": station_id,
        "operations": [
            _make_op("update_episode", {
                "episode_id": episode_id,
                "status": "completed",
                "frame_count": 500,
                "duration_secs": 16.7,
            }),
        ],
    }, ed25519_keypair)
    assert resp.status_code == 200
    assert resp.json()["applied"] == 1

    # Verify completed state
    ep_resp = await client.get(
        f"/api/v1/episodes/{episode_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert ep_resp.status_code == 200
    ep_data = ep_resp.json()
    assert ep_data["status"] == "completed"
    assert ep_data["frame_count"] == 500
    assert ep_data["duration_secs"] == pytest.approx(16.7)

    # --- Step 4: Create upload record ---
    resp = await _signed_post(client, "/api/v1/sync/push", {
        "station_id": station_id,
        "operations": [
            _make_op("create_upload", {
                "episode_id": episode_id,
                "s3_bucket": "teleop-staging",
                "s3_prefix": "datasets/integration-test/episode_000000",
                "status": "pending",
            }),
        ],
    }, ed25519_keypair)
    assert resp.status_code == 200
    assert resp.json()["applied"] == 1

    # --- Step 5: Verify episode shows in collection ---
    episodes = await _get_episodes_for_collection(client, token, collection_id)
    completed = [e for e in episodes if e["status"] == "completed"]
    assert len(completed) == 1


async def test_episode_discard_workflow(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Test discard flow: create → recording → discarded."""
    token = seeded_users["admin"]["token"]
    setup = await _setup_approved_station(client, token, ed25519_keypair)
    station_id = setup["station_id"]
    collection_id = setup["collection_id"]

    # Create episode
    resp = await _signed_post(client, "/api/v1/sync/push", {
        "station_id": station_id,
        "operations": [
            _make_op("create_episode", {
                "collection_id": collection_id,
                "episode_index": 0,
                "status": "recording",
                "frame_count": 0,
                "duration_secs": 0.0,
            }),
        ],
    }, ed25519_keypair)
    assert resp.status_code == 200

    episodes = await _get_episodes_for_collection(client, token, collection_id)
    episode_id = episodes[0]["id"]

    # Discard episode
    resp = await _signed_post(client, "/api/v1/sync/push", {
        "station_id": station_id,
        "operations": [
            _make_op("update_episode", {
                "episode_id": episode_id,
                "status": "discarded",
                "frame_count": 50,
                "duration_secs": 1.5,
            }),
        ],
    }, ed25519_keypair)
    assert resp.status_code == 200
    assert resp.json()["applied"] == 1

    # Verify discarded
    ep_resp = await client.get(
        f"/api/v1/episodes/{episode_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert ep_resp.status_code == 200
    assert ep_resp.json()["status"] == "discarded"


async def test_invalid_state_transition_rejected(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Test that invalid state transitions produce errors in the batch response."""
    token = seeded_users["admin"]["token"]
    setup = await _setup_approved_station(client, token, ed25519_keypair)
    station_id = setup["station_id"]
    collection_id = setup["collection_id"]

    # Create episode in recording state
    resp = await _signed_post(client, "/api/v1/sync/push", {
        "station_id": station_id,
        "operations": [
            _make_op("create_episode", {
                "collection_id": collection_id,
                "episode_index": 0,
                "status": "recording",
                "frame_count": 0,
                "duration_secs": 0.0,
            }),
        ],
    }, ed25519_keypair)
    assert resp.status_code == 200

    episodes = await _get_episodes_for_collection(client, token, collection_id)
    episode_id = episodes[0]["id"]

    # Try invalid transition: recording → completed (must go through finalizing)
    resp = await _signed_post(client, "/api/v1/sync/push", {
        "station_id": station_id,
        "operations": [
            _make_op("update_episode", {
                "episode_id": episode_id,
                "status": "completed",
                "frame_count": 100,
                "duration_secs": 3.0,
            }),
        ],
    }, ed25519_keypair)
    assert resp.status_code == 200
    data = resp.json()
    # Invalid transitions should be reported as errors, not crash the batch
    assert len(data["errors"]) == 1
    assert data["applied"] == 0


async def test_batch_create_multiple_episodes(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Test creating multiple episodes in a single sync/push batch."""
    token = seeded_users["admin"]["token"]
    setup = await _setup_approved_station(client, token, ed25519_keypair)
    station_id = setup["station_id"]
    collection_id = setup["collection_id"]

    # Create 3 episodes in one batch
    ops = [
        _make_op("create_episode", {
            "collection_id": collection_id,
            "episode_index": i,
            "status": "recording",
            "frame_count": 0,
            "duration_secs": 0.0,
        })
        for i in range(3)
    ]

    resp = await _signed_post(client, "/api/v1/sync/push", {
        "station_id": station_id,
        "operations": ops,
    }, ed25519_keypair)
    assert resp.status_code == 200
    data = resp.json()
    assert data["applied"] == 3
    assert data["errors"] == []

    # Verify all 3 episodes exist
    episodes = await _get_episodes_for_collection(client, token, collection_id)
    assert len(episodes) == 3
    indices = sorted(e["episode_index"] for e in episodes)
    assert indices == [0, 1, 2]


async def test_full_workflow_with_qc_review(
    client: AsyncClient, seeded_users: dict, ed25519_keypair: dict,
):
    """Test complete workflow: task -> collection -> episodes -> QC result -> QC review.

    Extends the basic lifecycle to include QC creation and approval,
    proving the full cross-router workflow through the QC subsystem.
    """
    token = seeded_users["admin"]["token"]
    setup = await _setup_approved_station(client, token, ed25519_keypair)
    station_id = setup["station_id"]
    collection_id = setup["collection_id"]

    # --- Step 1: Create episode via sync/push ---
    resp = await _signed_post(client, "/api/v1/sync/push", {
        "station_id": station_id,
        "operations": [
            _make_op("create_episode", {
                "collection_id": collection_id,
                "episode_index": 0,
                "status": "recording",
                "frame_count": 0,
                "duration_secs": 0.0,
            }),
        ],
    }, ed25519_keypair)
    assert resp.status_code == 200
    assert resp.json()["applied"] == 1

    episodes = await _get_episodes_for_collection(client, token, collection_id)
    episode_id = [e for e in episodes if e["episode_index"] == 0][0]["id"]

    # --- Step 2: Transition recording -> finalizing -> completed ---
    for next_status in ("finalizing", "completed"):
        resp = await _signed_post(client, "/api/v1/sync/push", {
            "station_id": station_id,
            "operations": [
                _make_op("update_episode", {
                    "episode_id": episode_id,
                    "status": next_status,
                    "frame_count": 500,
                    "duration_secs": 16.7,
                }),
            ],
        }, ed25519_keypair)
        assert resp.status_code == 200
        assert resp.json()["applied"] == 1

    # --- Step 3: Create upload record ---
    resp = await _signed_post(client, "/api/v1/sync/push", {
        "station_id": station_id,
        "operations": [
            _make_op("create_upload", {
                "episode_id": episode_id,
                "s3_bucket": "teleop-staging",
                "s3_prefix": "datasets/integration-test/episode_000000",
                "status": "pending",
            }),
        ],
    }, ed25519_keypair)
    assert resp.status_code == 200
    assert resp.json()["applied"] == 1

    # --- Step 4: Create QC result for the episode ---
    qc_resp = await client.post(
        "/api/v1/qc",
        json={
            "episode_id": episode_id,
            "status": "pending",
            "hz_variance": 0.02,
            "alignment_score": 0.95,
            "mean_jerk": 1.2,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert qc_resp.status_code == 201
    qc_data = qc_resp.json()
    qc_id = qc_data["id"]
    assert qc_data["status"] == "pending"
    assert qc_data["episode_id"] == episode_id

    # --- Step 5: Transition QC pending -> needs_review ---
    patch_resp = await client.patch(
        f"/api/v1/qc/{qc_id}",
        json={"status": "needs_review"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "needs_review"

    # --- Step 6: Approve the QC result (needs_review -> approved) ---
    approve_resp = await client.patch(
        f"/api/v1/qc/{qc_id}",
        json={"status": "approved"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "approved"

    # --- Step 7: Verify via GET ---
    get_resp = await client.get(
        f"/api/v1/qc/{qc_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert get_resp.status_code == 200
    final_qc = get_resp.json()
    assert final_qc["status"] == "approved"
    assert final_qc["episode_id"] == episode_id
