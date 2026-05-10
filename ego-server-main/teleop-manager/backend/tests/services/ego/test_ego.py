"""Ego data service: dataset + episode CRUD, segments, QC review, stats, pipeline."""
import os
import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

BASE = "/api/v1/ego"

# Set worker secret so internal sync endpoints work in tests
_TEST_WORKER_SECRET = "test-ego-worker-secret"
os.environ.setdefault("WORKER_API_SECRET", _TEST_WORKER_SECRET)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _worker_auth() -> dict:
    return {"X-Worker-Secret": _TEST_WORKER_SECRET}


async def _create_dataset(client: AsyncClient, token: str, name: str | None = None, **overrides) -> dict:
    name = name or f"ego-ds-{uuid.uuid4().hex[:8]}"
    payload = {"name": name, "description": "test", "tags": ["kitchen"]}
    payload.update(overrides)
    resp = await client.post(
        f"{BASE}/datasets",
        json=payload,
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _create_episode_via_sync(client: AsyncClient, dataset_id: str, **overrides) -> dict:
    """Create an episode via internal sync (simulates facility push)."""
    payload = {
        "dataset_id": dataset_id,
        "filename": f"session_{uuid.uuid4().hex[:6]}.egorec",
        "session_name": "session_001",
        "status": "uploaded",
        "frame_count": 900,
        "duration_s": 30.0,
        "resolution_w": 1280,
        "resolution_h": 720,
        "fps": 30.0,
        "file_size_bytes": 50_000_000,
        "has_depth": True,
        "has_imu": False,
        "s3_key": f"ego/test/{dataset_id}/{uuid.uuid4().hex[:8]}.egorec",
    }
    payload.update(overrides)
    resp = await client.post(
        f"{BASE}/internal/episode-sync",
        json=payload,
        headers=_worker_auth(),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _approve_dataset(client: AsyncClient, token: str, dataset_id: str):
    """Set dataset status to 'approved' (required for segment extraction)."""
    resp = await client.patch(
        f"{BASE}/datasets/{dataset_id}",
        json={"status": "approved"},
        headers=_auth(token),
    )
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Dataset CRUD
# ---------------------------------------------------------------------------


async def test_create_dataset(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    data = await _create_dataset(client, token, "ego-create-test")
    assert data["name"] == "ego-create-test"
    assert data["status"] == "active"
    assert data["episode_count"] == 0
    assert data["tags"] == ["kitchen"]


async def test_list_datasets(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    name = f"ego-list-{uuid.uuid4().hex[:6]}"
    await _create_dataset(client, token, name)

    resp = await client.get(f"{BASE}/datasets", headers=_auth(token))
    assert resp.status_code == 200
    datasets = resp.json()
    assert isinstance(datasets, list)
    assert any(d["name"] == name for d in datasets)


async def test_get_dataset(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)

    resp = await client.get(f"{BASE}/datasets/{ds['id']}", headers=_auth(token))
    assert resp.status_code == 200
    assert resp.json()["id"] == ds["id"]


async def test_get_dataset_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.get(f"{BASE}/datasets/nonexistent", headers=_auth(token))
    assert resp.status_code == 404


async def test_update_dataset(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)

    resp = await client.patch(
        f"{BASE}/datasets/{ds['id']}",
        json={"description": "updated desc", "status": "archived"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["description"] == "updated desc"
    assert resp.json()["status"] == "archived"


async def test_update_dataset_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.patch(
        f"{BASE}/datasets/nonexistent",
        json={"description": "nope"},
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Episodes
# ---------------------------------------------------------------------------


async def test_internal_episode_sync(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    result = await _create_episode_via_sync(client, ds["id"])
    assert result["status"] == "created"
    assert "id" in result


async def test_list_episodes(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    await _create_episode_via_sync(client, ds["id"])

    resp = await client.get(
        f"{BASE}/datasets/{ds['id']}/episodes",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    episodes = resp.json()
    assert len(episodes) >= 1
    ep = episodes[0]
    assert ep["dataset_id"] == ds["id"]
    assert ep["frame_count"] == 900
    assert ep["duration_s"] == 30.0


async def test_list_episodes_dataset_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        f"{BASE}/datasets/nonexistent/episodes",
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_get_episode(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    result = await _create_episode_via_sync(client, ds["id"])

    resp = await client.get(
        f"{BASE}/episodes/{result['id']}",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["session_name"] == "session_001"
    assert resp.json()["proxy_status"] in ("pending", "generating")
    assert resp.json()["proxy_video_key"] is None


async def test_get_episode_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.get(f"{BASE}/episodes/nonexistent", headers=_auth(token))
    assert resp.status_code == 404


async def test_episode_updates_dataset_counts(client: AsyncClient, seeded_users: dict):
    """Adding an episode via sync should update dataset denormalized counts."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    await _create_episode_via_sync(client, ds["id"])

    resp = await client.get(f"{BASE}/datasets/{ds['id']}", headers=_auth(token))
    data = resp.json()
    assert data["episode_count"] >= 1
    assert data["total_duration_s"] >= 30.0
    assert data["total_size_bytes"] >= 50_000_000


# ---------------------------------------------------------------------------
# Reject episode (POST /episodes/{id}/reject)
# ---------------------------------------------------------------------------


async def test_reject_episode(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    result = await _create_episode_via_sync(client, ds["id"])

    resp = await client.post(
        f"{BASE}/episodes/{result['id']}/reject",
        json={"notes": "too blurry"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["qc_status"] == "rejected"
    assert data["qc_notes"] == "too blurry"
    assert data["qc_reviewer_id"] == seeded_users["manager"]["id"]


async def test_reject_episode_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.post(
        f"{BASE}/episodes/nonexistent/reject",
        json={"notes": "nope"},
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_reject_already_rejected_episode(client: AsyncClient, seeded_users: dict):
    """Rejecting an already-rejected episode should fail (rejected is terminal)."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    result = await _create_episode_via_sync(client, ds["id"])

    # First reject
    resp = await client.post(
        f"{BASE}/episodes/{result['id']}/reject",
        json={},
        headers=_auth(token),
    )
    assert resp.status_code == 200

    # Second reject should fail
    resp = await client.post(
        f"{BASE}/episodes/{result['id']}/reject",
        json={},
        headers=_auth(token),
    )
    assert resp.status_code == 409


async def test_reject_episode_requires_manager(client: AsyncClient, seeded_users: dict):
    """Operators cannot reject episodes."""
    manager_token = seeded_users["manager"]["token"]
    operator_token = seeded_users["operator"]["token"]

    ds = await _create_dataset(client, manager_token)
    result = await _create_episode_via_sync(client, ds["id"])

    resp = await client.post(
        f"{BASE}/episodes/{result['id']}/reject",
        json={},
        headers=_auth(operator_token),
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Segment extraction
# ---------------------------------------------------------------------------


async def test_extract_segments(client: AsyncClient, seeded_users: dict):
    """Extract segments from an episode in an approved dataset."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    await _approve_dataset(client, token, ds["id"])
    result = await _create_episode_via_sync(client, ds["id"])

    resp = await client.post(
        f"{BASE}/episodes/{result['id']}/extract-segments",
        json={"intervals": [
            {"start_s": 2.0, "end_s": 10.0},
            {"start_s": 15.0, "end_s": 25.0},
        ]},
        headers=_auth(token),
    )
    assert resp.status_code == 201
    segments = resp.json()
    assert len(segments) == 2
    assert segments[0]["start_s"] == 2.0
    assert segments[0]["end_s"] == 10.0
    assert segments[0]["duration_s"] == 8.0
    assert segments[0]["status"] == "pending"
    assert segments[0]["episode_id"] == result["id"]
    assert segments[0]["dataset_id"] == ds["id"]
    assert segments[1]["start_s"] == 15.0
    assert segments[1]["duration_s"] == 10.0


async def test_extract_segments_implicit_qc_pass(client: AsyncClient, seeded_users: dict):
    """Extracting segments implicitly sets qc_status to 'passed'."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    await _approve_dataset(client, token, ds["id"])
    result = await _create_episode_via_sync(client, ds["id"])

    await client.post(
        f"{BASE}/episodes/{result['id']}/extract-segments",
        json={"intervals": [{"start_s": 0.0, "end_s": 5.0}]},
        headers=_auth(token),
    )

    # Verify QC status changed
    ep_resp = await client.get(
        f"{BASE}/episodes/{result['id']}",
        headers=_auth(token),
    )
    assert ep_resp.json()["qc_status"] == "passed"
    assert ep_resp.json()["qc_reviewer_id"] == seeded_users["manager"]["id"]


async def test_extract_segments_requires_approved_dataset(client: AsyncClient, seeded_users: dict):
    """Segment extraction should fail if dataset is not approved."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)  # status = "active", not "approved"
    result = await _create_episode_via_sync(client, ds["id"])

    resp = await client.post(
        f"{BASE}/episodes/{result['id']}/extract-segments",
        json={"intervals": [{"start_s": 0.0, "end_s": 5.0}]},
        headers=_auth(token),
    )
    assert resp.status_code == 400
    assert "approved" in resp.json()["detail"].lower()


async def test_extract_segments_skips_invalid_intervals(client: AsyncClient, seeded_users: dict):
    """Intervals where end <= start are silently skipped."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    await _approve_dataset(client, token, ds["id"])
    result = await _create_episode_via_sync(client, ds["id"])

    resp = await client.post(
        f"{BASE}/episodes/{result['id']}/extract-segments",
        json={"intervals": [
            {"start_s": 10.0, "end_s": 5.0},  # invalid
            {"start_s": 5.0, "end_s": 5.0},   # invalid (equal)
            {"start_s": 1.0, "end_s": 3.0},   # valid
        ]},
        headers=_auth(token),
    )
    assert resp.status_code == 201
    assert len(resp.json()) == 1  # only the valid one
    assert resp.json()[0]["start_s"] == 1.0


async def test_extract_segments_episode_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.post(
        f"{BASE}/episodes/nonexistent/extract-segments",
        json={"intervals": [{"start_s": 0.0, "end_s": 5.0}]},
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_extract_segments_requires_manager(client: AsyncClient, seeded_users: dict):
    """Operators cannot extract segments."""
    manager_token = seeded_users["manager"]["token"]
    operator_token = seeded_users["operator"]["token"]
    ds = await _create_dataset(client, manager_token)
    await _approve_dataset(client, manager_token, ds["id"])
    result = await _create_episode_via_sync(client, ds["id"])

    resp = await client.post(
        f"{BASE}/episodes/{result['id']}/extract-segments",
        json={"intervals": [{"start_s": 0.0, "end_s": 5.0}]},
        headers=_auth(operator_token),
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Segment listing
# ---------------------------------------------------------------------------


async def test_list_episode_segments(client: AsyncClient, seeded_users: dict):
    """Segments should be listable after extraction."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    await _approve_dataset(client, token, ds["id"])
    result = await _create_episode_via_sync(client, ds["id"])

    # Extract two segments
    await client.post(
        f"{BASE}/episodes/{result['id']}/extract-segments",
        json={"intervals": [
            {"start_s": 0.0, "end_s": 5.0},
            {"start_s": 10.0, "end_s": 20.0},
        ]},
        headers=_auth(token),
    )

    resp = await client.get(
        f"{BASE}/episodes/{result['id']}/segments",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    segments = resp.json()
    assert len(segments) == 2
    # Ordered by start_s
    assert segments[0]["start_s"] == 0.0
    assert segments[1]["start_s"] == 10.0


async def test_list_segments_episode_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        f"{BASE}/episodes/nonexistent/segments",
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_list_segments_empty(client: AsyncClient, seeded_users: dict):
    """Episode with no segments returns empty list."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    result = await _create_episode_via_sync(client, ds["id"])

    resp = await client.get(
        f"{BASE}/episodes/{result['id']}/segments",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json() == []


# ---------------------------------------------------------------------------
# Global episodes listing
# ---------------------------------------------------------------------------


async def test_list_global_episodes(client: AsyncClient, seeded_users: dict):
    """GET /episodes returns paginated results with enrichment."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    await _create_episode_via_sync(client, ds["id"])

    resp = await client.get(f"{BASE}/episodes", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert "total" in data
    assert "page" in data
    assert "page_size" in data
    assert data["total"] >= 1
    # Items should include enriched fields
    item = data["items"][0]
    assert "dataset_name" in item
    assert "segment_count" in item


async def test_list_global_episodes_filter_by_dataset(client: AsyncClient, seeded_users: dict):
    """Global listing can filter by dataset_id."""
    token = seeded_users["manager"]["token"]
    ds1 = await _create_dataset(client, token)
    ds2 = await _create_dataset(client, token)
    await _create_episode_via_sync(client, ds1["id"])
    await _create_episode_via_sync(client, ds2["id"])

    resp = await client.get(
        f"{BASE}/episodes?dataset_id={ds1['id']}",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    for item in data["items"]:
        assert item["dataset_id"] == ds1["id"]


async def test_list_global_episodes_empty(client: AsyncClient, seeded_users: dict):
    """Global listing with impossible filter returns empty."""
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        f"{BASE}/episodes?dataset_id=nonexistent-id",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["items"] == []
    assert data["total"] == 0


# ---------------------------------------------------------------------------
# Review queue
# ---------------------------------------------------------------------------


async def test_review_queue(client: AsyncClient, seeded_users: dict):
    """Review queue returns episodes that are uploaded + proxy ready + no segments."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)

    # Create an episode with proxy_status set to simulate readiness
    # Note: episodes created via sync have proxy_status="pending" by default,
    # so they won't appear in review queue until proxy is ready.
    resp = await client.get(
        f"{BASE}/review/queue",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert "total" in data


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------


async def test_stats(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.get(f"{BASE}/stats", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert "total_datasets" in data
    assert "total_episodes" in data
    assert "total_hours" in data
    assert "episode_status_counts" in data
    assert "proxy_status_counts" in data


async def test_stats_reflect_created_data(client: AsyncClient, seeded_users: dict):
    """Stats endpoint should reflect datasets and episodes just created."""
    token = seeded_users["manager"]["token"]

    before = (await client.get(f"{BASE}/stats", headers=_auth(token))).json()

    ds = await _create_dataset(client, token)
    await _create_episode_via_sync(client, ds["id"])

    after = (await client.get(f"{BASE}/stats", headers=_auth(token))).json()
    assert after["total_datasets"] >= before["total_datasets"] + 1
    assert after["total_episodes"] >= before["total_episodes"] + 1


# ---------------------------------------------------------------------------
# Pipeline status
# ---------------------------------------------------------------------------


async def test_pipeline_status(client: AsyncClient, seeded_users: dict):
    """GET /pipeline/status returns segment stage distribution and output counts."""
    token = seeded_users["manager"]["token"]
    resp = await client.get(f"{BASE}/pipeline/status", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert "segment_stages" in data
    assert "segment_outputs" in data
    assert "has_clean" in data["segment_outputs"]
    assert "has_hamer" in data["segment_outputs"]
    assert "has_rrd" in data["segment_outputs"]
    assert "has_overlay" in data["segment_outputs"]


async def test_pipeline_status_reflects_segments(client: AsyncClient, seeded_users: dict):
    """After extracting segments, pipeline status should show pending count."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    await _approve_dataset(client, token, ds["id"])
    result = await _create_episode_via_sync(client, ds["id"])

    # Extract segments
    await client.post(
        f"{BASE}/episodes/{result['id']}/extract-segments",
        json={"intervals": [{"start_s": 0.0, "end_s": 5.0}]},
        headers=_auth(token),
    )

    resp = await client.get(f"{BASE}/pipeline/status", headers=_auth(token))
    data = resp.json()
    assert data["segment_stages"].get("pending", 0) >= 1


async def test_pipeline_status_requires_manager(client: AsyncClient, seeded_users: dict):
    """Pipeline status requires manager or admin role."""
    operator_token = seeded_users["operator"]["token"]
    resp = await client.get(f"{BASE}/pipeline/status", headers=_auth(operator_token))
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Auth checks
# ---------------------------------------------------------------------------


async def test_unauthenticated_returns_401(client: AsyncClient):
    resp = await client.get(f"{BASE}/datasets")
    assert resp.status_code == 401


async def test_operator_can_read_datasets(client: AsyncClient, seeded_users: dict):
    """Operators should be able to read ego data (get_current_user, not require_role)."""
    token = seeded_users["operator"]["token"]
    resp = await client.get(f"{BASE}/datasets", headers=_auth(token))
    assert resp.status_code == 200


async def test_operator_cannot_update_dataset(client: AsyncClient, seeded_users: dict):
    """PATCH /datasets/{id} requires manager or admin role."""
    manager_token = seeded_users["manager"]["token"]
    operator_token = seeded_users["operator"]["token"]

    ds = await _create_dataset(client, manager_token)
    resp = await client.patch(
        f"{BASE}/datasets/{ds['id']}",
        json={"description": "nope"},
        headers=_auth(operator_token),
    )
    assert resp.status_code == 403


async def test_admin_can_update_dataset(client: AsyncClient, seeded_users: dict):
    admin_token = seeded_users["admin"]["token"]
    ds = await _create_dataset(client, admin_token)

    resp = await client.patch(
        f"{BASE}/datasets/{ds['id']}",
        json={"description": "admin updated"},
        headers=_auth(admin_token),
    )
    assert resp.status_code == 200
    assert resp.json()["description"] == "admin updated"


# ---------------------------------------------------------------------------
# Internal sync — idempotency
# ---------------------------------------------------------------------------


async def test_internal_dataset_sync_idempotent(client: AsyncClient, seeded_users: dict):
    name = f"ego-idem-{uuid.uuid4().hex[:6]}"
    payload = {"name": name}

    resp1 = await client.post(
        f"{BASE}/internal/dataset-sync",
        json=payload,
        headers=_worker_auth(),
    )
    assert resp1.status_code == 201

    resp2 = await client.post(
        f"{BASE}/internal/dataset-sync",
        json=payload,
        headers=_worker_auth(),
    )
    assert resp2.status_code == 201
    assert resp2.json()["status"] == "already_exists"


async def test_internal_episode_sync_idempotent(client: AsyncClient, seeded_users: dict):
    """Episode sync with same s3_key should be idempotent."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    s3_key = f"ego/test/{ds['id']}/idem_{uuid.uuid4().hex[:6]}.egorec"

    payload = {
        "dataset_id": ds["id"],
        "filename": "idem.egorec",
        "status": "uploaded",
        "frame_count": 100,
        "duration_s": 10.0,
        "s3_key": s3_key,
    }

    resp1 = await client.post(
        f"{BASE}/internal/episode-sync",
        json=payload,
        headers=_worker_auth(),
    )
    assert resp1.status_code == 201
    assert resp1.json()["status"] == "created"

    resp2 = await client.post(
        f"{BASE}/internal/episode-sync",
        json=payload,
        headers=_worker_auth(),
    )
    assert resp2.status_code == 201
    assert resp2.json()["status"] == "already_exists"


# ---------------------------------------------------------------------------
# Internal sync — full payload
# ---------------------------------------------------------------------------


async def test_internal_dataset_sync_full_payload(client: AsyncClient):
    """Dataset sync with all fields (device_id, s3_bucket, etc.)."""
    name = f"ego-full-{uuid.uuid4().hex[:6]}"
    payload = {
        "name": name,
        "description": "Full payload test",
        "tags": ["office", "manipulation"],
        "device_id": "rpi-cam-007",
        "s3_bucket": "ego-data-verlet",
        "s3_prefix": f"ego/facility-01/{name}",
        "metadata": {"firmware": "2.1.0"},
    }

    resp = await client.post(
        f"{BASE}/internal/dataset-sync",
        json=payload,
        headers=_worker_auth(),
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "created"


async def test_internal_dataset_sync_normalizes_to_ego_r2_bucket(
    client: AsyncClient,
    seeded_users: dict,
):
    """Facility-side bucket names should normalize to the cloud ego R2 bucket."""
    from core.infrastructure.config import settings

    original_bucket = settings.r2_ego_bucket_name
    settings.r2_ego_bucket_name = "ego-data-verlet"
    try:
        name = f"ego-bucket-{uuid.uuid4().hex[:6]}"
        resp = await client.post(
            f"{BASE}/internal/dataset-sync",
            json={
                "name": name,
                "s3_bucket": "teleop-staging",
                "s3_prefix": f"ego/facility-01/{name}",
            },
            headers=_worker_auth(),
        )
        assert resp.status_code == 201
        dataset_id = resp.json()["id"]

        token = seeded_users["manager"]["token"]
        dataset_resp = await client.get(f"{BASE}/datasets/{dataset_id}", headers=_auth(token))
        assert dataset_resp.status_code == 200
        assert dataset_resp.json()["s3_bucket"] == "ego-data-verlet"
    finally:
        settings.r2_ego_bucket_name = original_bucket


async def test_internal_episode_sync_full_payload(client: AsyncClient, seeded_users: dict):
    """Episode sync with all metadata fields including intrinsics."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)

    intrinsics = {
        "color": {"width": 640, "height": 480, "fx": 615.0, "fy": 615.0, "ppx": 320.0, "ppy": 240.0},
        "depth": {"width": 640, "height": 480, "fx": 384.0, "fy": 384.0, "ppx": 320.0, "ppy": 240.0, "scale": 0.001},
        "extrinsics": {"rotation": [1, 0, 0, 0, 1, 0, 0, 0, 1], "translation": [0.015, 0, 0]},
    }

    resp = await client.post(
        f"{BASE}/internal/episode-sync",
        json={
            "dataset_id": ds["id"],
            "filename": "full_meta.egorec",
            "session_name": "full_meta_session",
            "status": "uploaded",
            "frame_count": 1800,
            "duration_s": 60.0,
            "resolution_w": 640,
            "resolution_h": 480,
            "fps": 30.0,
            "file_size_bytes": 250_000_000,
            "sha256": "abcdef1234567890" * 4,
            "s3_key": f"ego/test/{ds['id']}/full_meta.egorec",
            "camera_serial": "D435-ABC123",
            "has_depth": True,
            "has_imu": True,
            "intrinsics": intrinsics,
        },
        headers=_worker_auth(),
    )
    assert resp.status_code == 201

    ep_id = resp.json()["id"]
    ep_resp = await client.get(f"{BASE}/episodes/{ep_id}", headers=_auth(token))
    ep = ep_resp.json()
    assert ep["session_name"] == "full_meta_session"
    assert ep["camera_serial"] == "D435-ABC123"
    assert ep["has_imu"] is True
    assert ep["intrinsics"]["color"]["fx"] == 615.0
    assert ep["intrinsics"]["extrinsics"]["translation"] == [0.015, 0, 0]


async def test_internal_sync_requires_worker_secret(client: AsyncClient, seeded_users: dict):
    """Internal sync endpoints reject requests without X-Worker-Secret."""
    resp = await client.post(
        f"{BASE}/internal/dataset-sync",
        json={"name": "should-fail"},
    )
    assert resp.status_code == 422

    resp2 = await client.post(
        f"{BASE}/internal/episode-sync",
        json={"dataset_id": "x", "filename": "x.egorec", "s3_key": "x"},
        headers={"X-Worker-Secret": "wrong-secret"},
    )
    assert resp2.status_code == 401


async def test_internal_episode_sync_rejects_pipeline_prefixes(client: AsyncClient, seeded_users: dict):
    """Episode sync should reject s3_keys with pipeline output prefixes."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)

    for prefix in ("clean/", "hamer/", "previews/", "rrd/"):
        resp = await client.post(
            f"{BASE}/internal/episode-sync",
            json={
                "dataset_id": ds["id"],
                "filename": "bad.egorec",
                "s3_key": f"{prefix}test/bad.egorec",
            },
            headers=_worker_auth(),
        )
        assert resp.status_code == 422, f"Expected 422 for prefix {prefix}, got {resp.status_code}"


# ---------------------------------------------------------------------------
# Filtering and pagination
# ---------------------------------------------------------------------------


async def test_list_episodes_filter_by_status(client: AsyncClient, seeded_users: dict):
    """Episode list can be filtered by episode status."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    await _create_episode_via_sync(client, ds["id"])

    resp = await client.get(
        f"{BASE}/datasets/{ds['id']}/episodes?episode_status=uploaded",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert len(resp.json()) >= 1

    resp = await client.get(
        f"{BASE}/datasets/{ds['id']}/episodes?episode_status=archived",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 0


async def test_list_datasets_pagination(client: AsyncClient, seeded_users: dict):
    """Dataset list respects page_size."""
    token = seeded_users["manager"]["token"]

    for _ in range(3):
        await _create_dataset(client, token)

    resp = await client.get(
        f"{BASE}/datasets?page=1&page_size=2",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert len(resp.json()) <= 2

    resp = await client.get(
        f"{BASE}/datasets?page=1&page_size=1",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_list_datasets_filter_by_status(client: AsyncClient, seeded_users: dict):
    """Dataset list can be filtered by status."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)

    resp = await client.get(
        f"{BASE}/datasets?dataset_status=active",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert any(d["id"] == ds["id"] for d in resp.json())

    await client.patch(
        f"{BASE}/datasets/{ds['id']}",
        json={"status": "archived"},
        headers=_auth(token),
    )
    resp = await client.get(
        f"{BASE}/datasets?dataset_status=archived",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert any(d["id"] == ds["id"] for d in resp.json())


async def test_list_episodes_pagination(client: AsyncClient, seeded_users: dict):
    """Episode list respects page and page_size."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)

    for _ in range(3):
        await _create_episode_via_sync(client, ds["id"])

    resp = await client.get(
        f"{BASE}/datasets/{ds['id']}/episodes?page=1&page_size=2",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 2

    resp = await client.get(
        f"{BASE}/datasets/{ds['id']}/episodes?page=2&page_size=2",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_multiple_episodes_update_dataset_counts(client: AsyncClient, seeded_users: dict):
    """Adding multiple episodes accumulates denormalized counts correctly."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)

    await _create_episode_via_sync(client, ds["id"])  # 30s, 50MB
    await _create_episode_via_sync(client, ds["id"])  # 30s, 50MB

    resp = await client.get(f"{BASE}/datasets/{ds['id']}", headers=_auth(token))
    data = resp.json()
    assert data["episode_count"] >= 2
    assert data["total_duration_s"] >= 60.0
    assert data["total_size_bytes"] >= 100_000_000


# ---------------------------------------------------------------------------
# Presigned URL
# ---------------------------------------------------------------------------


async def test_presign_episode_not_found(client: AsyncClient, seeded_users: dict):
    """Presign for nonexistent episode returns 404."""
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        f"{BASE}/episodes/nonexistent/presign",
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_presign_no_video_key(client: AsyncClient, seeded_users: dict):
    """Presign for proxy video when no proxy_video_key set returns 404."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    result = await _create_episode_via_sync(client, ds["id"])

    resp = await client.get(
        f"{BASE}/episodes/{result['id']}/presign?video_type=proxy",
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_presign_uses_ego_r2_bucket(
    client: AsyncClient,
    seeded_users: dict,
    monkeypatch: pytest.MonkeyPatch,
):
    """Raw presign should resolve against the ego R2 bucket."""
    from core.infrastructure.config import settings
    from core.infrastructure.r2 import R2Client

    original_bucket = settings.r2_ego_bucket_name
    settings.r2_ego_bucket_name = "ego-data-verlet"

    captured: dict[str, str | int | None] = {}

    def fake_proxy_url(self, key: str, expires_in: int = 3600, bucket: str | None = None) -> str:
        captured["key"] = key
        captured["expires_in"] = expires_in
        captured["bucket"] = bucket
        return "https://example.com/presigned"

    monkeypatch.setattr(R2Client, "proxy_url", fake_proxy_url)

    try:
        token = seeded_users["manager"]["token"]
        ds = await _create_dataset(client, token)
        result = await _create_episode_via_sync(client, ds["id"])

        resp = await client.get(
            f"{BASE}/episodes/{result['id']}/presign?video_type=raw",
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.json()["url"] == "https://example.com/presigned"
        assert captured["bucket"] == "ego-data-verlet"
        assert captured["key"] == resp.json()["key"]
    finally:
        settings.r2_ego_bucket_name = original_bucket


async def test_segment_presign_not_found(client: AsyncClient, seeded_users: dict):
    """Presign for nonexistent segment returns 404."""
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        f"{BASE}/segments/nonexistent/presign?output_type=overlay",
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_segment_presign_invalid_output_type(client: AsyncClient, seeded_users: dict):
    """Presign with invalid output_type returns 400."""
    token = seeded_users["manager"]["token"]
    # Create a segment first
    ds = await _create_dataset(client, token)
    await _approve_dataset(client, token, ds["id"])
    result = await _create_episode_via_sync(client, ds["id"])
    seg_resp = await client.post(
        f"{BASE}/episodes/{result['id']}/extract-segments",
        json={"intervals": [{"start_s": 0.0, "end_s": 5.0}]},
        headers=_auth(token),
    )
    seg_id = seg_resp.json()[0]["id"]

    resp = await client.get(
        f"{BASE}/segments/{seg_id}/presign?output_type=bogus",
        headers=_auth(token),
    )
    assert resp.status_code == 400


async def test_segment_presign_no_output_key(client: AsyncClient, seeded_users: dict):
    """Presign for a segment that hasn't been processed yet returns 404."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    await _approve_dataset(client, token, ds["id"])
    result = await _create_episode_via_sync(client, ds["id"])
    seg_resp = await client.post(
        f"{BASE}/episodes/{result['id']}/extract-segments",
        json={"intervals": [{"start_s": 0.0, "end_s": 5.0}]},
        headers=_auth(token),
    )
    seg_id = seg_resp.json()[0]["id"]

    # Segment has no overlay_key yet (pending)
    resp = await client.get(
        f"{BASE}/segments/{seg_id}/presign?output_type=overlay",
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


async def test_episode_with_zero_duration(client: AsyncClient, seeded_users: dict):
    """Episodes with zero duration/frames should be accepted."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)

    resp = await client.post(
        f"{BASE}/internal/episode-sync",
        json={
            "dataset_id": ds["id"],
            "filename": "empty.egorec",
            "status": "uploaded",
            "frame_count": 0,
            "duration_s": 0.0,
            "s3_key": f"ego/test/{ds['id']}/empty.egorec",
        },
        headers=_worker_auth(),
    )
    assert resp.status_code == 201

    ep_id = resp.json()["id"]
    ep_resp = await client.get(f"{BASE}/episodes/{ep_id}", headers=_auth(token))
    assert ep_resp.status_code == 200
    assert ep_resp.json()["frame_count"] == 0
    assert ep_resp.json()["duration_s"] == 0.0


async def test_extract_segments_no_s3_key(client: AsyncClient, seeded_users: dict):
    """Extracting segments from episode without s3_key returns 400."""
    token = seeded_users["manager"]["token"]
    ds = await _create_dataset(client, token)
    await _approve_dataset(client, token, ds["id"])
    result = await _create_episode_via_sync(
        client, ds["id"], s3_key=None,
    )

    resp = await client.post(
        f"{BASE}/episodes/{result['id']}/extract-segments",
        json={"intervals": [{"start_s": 0.0, "end_s": 5.0}]},
        headers=_auth(token),
    )
    assert resp.status_code == 400
    assert "s3_key" in resp.json()["detail"].lower()
