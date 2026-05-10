"""QC result CRUD + state transition tests."""
import uuid

import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock, MagicMock, patch

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _create_qc_prereqs(client: AsyncClient, token: str) -> str:
    """Create a task, collection, and episode; return episode_id."""
    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": "QC test task"},
        headers={"Authorization": f"Bearer {token}"},
    )
    task_id = task_resp.json()["id"]

    col_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 5},
        headers={"Authorization": f"Bearer {token}"},
    )
    col_id = col_resp.json()["id"]

    ep_resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_id, "episode_index": 0},
        headers={"Authorization": f"Bearer {token}"},
    )
    return ep_resp.json()["id"]


async def _create_qc_prereqs_full(client: AsyncClient, token: str) -> dict:
    """Create task, collection, episode; return dict with all ids."""
    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": "QC full test task"},
        headers={"Authorization": f"Bearer {token}"},
    )
    task_id = task_resp.json()["id"]

    col_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 10},
        headers={"Authorization": f"Bearer {token}"},
    )
    col_id = col_resp.json()["id"]

    ep_resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_id, "episode_index": 0},
        headers={"Authorization": f"Bearer {token}"},
    )
    return {
        "task_id": task_id,
        "collection_id": col_id,
        "episode_id": ep_resp.json()["id"],
    }


async def _create_qc(
    client: AsyncClient,
    token: str,
    episode_id: str,
    *,
    status: str = "pending",
    mean_jerk: float | None = None,
) -> dict:
    """Create a QC result, optionally transition to a given status."""
    body: dict = {"episode_id": episode_id}
    if mean_jerk is not None:
        body["mean_jerk"] = mean_jerk
    resp = await client.post(
        "/api/v1/qc",
        json=body,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201, f"QC create failed: {resp.text}"
    qc = resp.json()

    if status != "pending":
        # Walk the state machine to reach desired status
        transitions = {
            "needs_review": ["needs_review"],
            "flagged": ["flagged"],
            "approved": ["needs_review", "approved"],
            "rejected": ["needs_review", "rejected"],
        }
        for target in transitions.get(status, []):
            patch_resp = await client.patch(
                f"/api/v1/qc/{qc['id']}",
                json={"status": target},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert patch_resp.status_code == 200, f"QC transition to {target} failed: {patch_resp.text}"
            qc = patch_resp.json()

    return qc


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ===========================================================================
# EXISTING TESTS (preserved)
# ===========================================================================


async def test_create_qc_result(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_qc_prereqs(client, token)

    resp = await client.post(
        "/api/v1/qc",
        json={"episode_id": episode_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["status"] == "pending"
    assert data["episode_id"] == episode_id


async def test_qc_transition_to_needs_review(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_qc_prereqs(client, token)

    create_resp = await client.post(
        "/api/v1/qc",
        json={"episode_id": episode_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    qc_id = create_resp.json()["id"]

    # pending -> needs_review (valid)
    resp = await client.patch(
        f"/api/v1/qc/{qc_id}",
        json={"status": "needs_review"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "needs_review"


async def test_qc_invalid_transition_409(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_qc_prereqs(client, token)

    create_resp = await client.post(
        "/api/v1/qc",
        json={"episode_id": episode_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    qc_id = create_resp.json()["id"]

    # pending -> approved is not allowed (must go through needs_review or flagged)
    resp = await client.patch(
        f"/api/v1/qc/{qc_id}",
        json={"status": "approved"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 409


async def test_qc_queue(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_qc_prereqs(client, token)

    create_resp = await client.post(
        "/api/v1/qc",
        json={"episode_id": episode_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    qc_id = create_resp.json()["id"]

    # Transition to needs_review so it appears in the default queue
    # (the queue excludes 'pending' status by default)
    await client.patch(
        f"/api/v1/qc/{qc_id}",
        json={"status": "needs_review"},
        headers={"Authorization": f"Bearer {token}"},
    )

    resp = await client.get(
        "/api/v1/qc/queue",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert len(resp.json()) >= 1


async def test_qc_flag_and_approve(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_qc_prereqs(client, token)

    create_resp = await client.post(
        "/api/v1/qc",
        json={"episode_id": episode_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    qc_id = create_resp.json()["id"]

    # pending -> flagged -> approved
    for target in ["flagged", "approved"]:
        resp = await client.patch(
            f"/api/v1/qc/{qc_id}",
            json={"status": target},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == target


# ===========================================================================
# NEW TESTS: GET /qc/tasks/summary
# ===========================================================================


async def test_qc_task_summary_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    prereqs = await _create_qc_prereqs_full(client, token)
    await _create_qc(client, token, prereqs["episode_id"], status="needs_review")

    resp = await client.get("/api/v1/qc/tasks/summary", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 1
    # Find our task in the summary
    match = [s for s in data if s["task_id"] == prereqs["task_id"]]
    assert len(match) == 1
    assert match[0]["total_episodes"] >= 1


async def test_qc_task_summary_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/qc/tasks/summary")
    assert resp.status_code in (401, 403)


async def test_qc_task_summary_empty(client: AsyncClient, seeded_users: dict):
    """With no QC data at all, the endpoint returns 200 with a list (possibly empty)."""
    token = seeded_users["manager"]["token"]
    resp = await client.get("/api/v1/qc/tasks/summary", headers=_auth(token))
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


# ===========================================================================
# NEW TESTS: GET /qc/collection/{id}/stats
# ===========================================================================


async def test_qc_collection_stats_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    prereqs = await _create_qc_prereqs_full(client, token)
    # Create QC in needs_review (so it's included in stats -- stats filter: needs_review/flagged/approved)
    await _create_qc(client, token, prereqs["episode_id"], status="needs_review")

    resp = await client.get(
        f"/api/v1/qc/collection/{prereqs['collection_id']}/stats",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["collection_id"] == prereqs["collection_id"]
    assert data["episode_count"] >= 1


async def test_qc_collection_stats_unauthenticated(client: AsyncClient):
    resp = await client.get(f"/api/v1/qc/collection/{uuid.uuid4()}/stats")
    assert resp.status_code in (401, 403)


async def test_qc_collection_stats_not_found(client: AsyncClient, seeded_users: dict):
    """Nonexistent collection returns 200 with zero episode_count (no 404)."""
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        f"/api/v1/qc/collection/{uuid.uuid4()}/stats",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["episode_count"] == 0


# ===========================================================================
# NEW TESTS: GET /qc/{id}
# ===========================================================================


async def test_get_qc_result_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    prereqs = await _create_qc_prereqs_full(client, token)
    qc = await _create_qc(client, token, prereqs["episode_id"])

    resp = await client.get(f"/api/v1/qc/{qc['id']}", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == qc["id"]
    assert data["episode_id"] == prereqs["episode_id"]
    assert data["status"] == "pending"


async def test_get_qc_result_unauthenticated(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_qc_prereqs(client, token)
    qc = await _create_qc(client, token, episode_id)

    resp = await client.get(f"/api/v1/qc/{qc['id']}")
    assert resp.status_code in (401, 403)


async def test_get_qc_result_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.get(f"/api/v1/qc/{uuid.uuid4()}", headers=_auth(token))
    assert resp.status_code == 404


# ===========================================================================
# NEW TESTS: GET /qc/{id}/proxy-video-url
# ===========================================================================


async def test_proxy_video_url_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_qc_prereqs(client, token)
    # Create QC with a proxy_video_key set
    resp = await client.post(
        "/api/v1/qc",
        json={"episode_id": episode_id, "proxy_video_key": "test/proxy.mp4"},
        headers=_auth(token),
    )
    assert resp.status_code == 201
    qc_id = resp.json()["id"]

    with patch("services.qc.routes.async_presign_url", new_callable=AsyncMock, return_value="https://fake-presign-url"):
        resp = await client.get(
            f"/api/v1/qc/{qc_id}/proxy-video-url",
            headers=_auth(token),
        )
    assert resp.status_code == 200
    data = resp.json()
    assert "url" in data
    assert data["url"] == "https://fake-presign-url"
    assert data["expires_in"] == 3600


async def test_proxy_video_url_unauthenticated(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_qc_prereqs(client, token)
    qc = await _create_qc(client, token, episode_id)

    resp = await client.get(f"/api/v1/qc/{qc['id']}/proxy-video-url")
    assert resp.status_code in (401, 403)


async def test_proxy_video_url_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        f"/api/v1/qc/{uuid.uuid4()}/proxy-video-url",
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ===========================================================================
# NEW TESTS: GET /qc/{id}/camera-videos
# ===========================================================================


async def test_camera_videos_success(client: AsyncClient, seeded_users: dict):
    """Camera-videos returns presigned URLs for discovered camera video files."""
    token = seeded_users["manager"]["token"]
    prereqs = await _create_qc_prereqs_full(client, token)
    qc = await _create_qc(client, token, prereqs["episode_id"])

    # We need an upload with s3_prefix + completed status for camera-videos to find data
    upload_resp = await client.post(
        "/api/v1/dataset-uploads",
        json={
            "episode_id": prereqs["episode_id"],
            "s3_prefix": "datasets/test-task/col-1",
            "s3_bucket": "test-bucket",
        },
        headers=_auth(token),
    )
    assert upload_resp.status_code == 201
    upload_id = upload_resp.json()["id"]

    # Transition upload to completed (pending -> uploading -> completed)
    # Patch ensure_qc_result to avoid S3 calls
    with patch("services.uploads.workflows.ensure_qc_result", new_callable=AsyncMock):
        await client.patch(
            f"/api/v1/dataset-uploads/{upload_id}",
            json={"status": "uploading"},
            headers=_auth(token),
        )
        await client.patch(
            f"/api/v1/dataset-uploads/{upload_id}",
            json={"status": "completed"},
            headers=_auth(token),
        )

    # Mock S3 list + presign used in camera-videos endpoint
    mock_objects = [
        {"Key": "datasets/test-task/col-1/videos/chunk-000/observation.images.wrist/episode_000000.mp4"},
        {"Key": "datasets/test-task/col-1/videos/chunk-000/observation.images.top/episode_000000.mp4"},
    ]

    with patch("services.qc.routes.async_list_objects", new_callable=AsyncMock, return_value=mock_objects), \
         patch("services.qc.routes.async_presign_url", new_callable=AsyncMock, return_value="https://fake-presign-url"):
        resp = await client.get(
            f"/api/v1/qc/{qc['id']}/camera-videos",
            headers=_auth(token),
        )
    assert resp.status_code == 200
    data = resp.json()
    assert "cameras" in data
    assert len(data["cameras"]) == 2
    names = [c["name"] for c in data["cameras"]]
    assert "top" in names
    assert "wrist" in names


async def test_camera_videos_unauthenticated(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_qc_prereqs(client, token)
    qc = await _create_qc(client, token, episode_id)

    resp = await client.get(f"/api/v1/qc/{qc['id']}/camera-videos")
    assert resp.status_code in (401, 403)


# ===========================================================================
# NEW TESTS: POST /qc/{id}/recheck
# ===========================================================================


async def test_recheck_qc_success(client: AsyncClient, seeded_users: dict):
    """Recheck re-runs QC analysis and updates metrics."""
    token = seeded_users["manager"]["token"]
    prereqs = await _create_qc_prereqs_full(client, token)
    qc = await _create_qc(client, token, prereqs["episode_id"], status="needs_review")

    # Need a completed upload for recheck to find S3 data
    upload_resp = await client.post(
        "/api/v1/dataset-uploads",
        json={
            "episode_id": prereqs["episode_id"],
            "s3_prefix": "datasets/recheck-test",
            "s3_bucket": "test-bucket",
        },
        headers=_auth(token),
    )
    upload_id = upload_resp.json()["id"]

    with patch("services.uploads.workflows.ensure_qc_result", new_callable=AsyncMock):
        await client.patch(
            f"/api/v1/dataset-uploads/{upload_id}",
            json={"status": "uploading"},
            headers=_auth(token),
        )
        await client.patch(
            f"/api/v1/dataset-uploads/{upload_id}",
            json={"status": "completed"},
            headers=_auth(token),
        )

    # Mock run_qc_analysis to return valid metrics
    from core.domains.qc.analysis import QcMetrics
    mock_metrics = QcMetrics(
        status="needs_review",
        manifest_verified=True,
        hz_variance=30.0,
        mean_jerk=1.5,
    )

    with patch("services.qc.workflows.boto3.client", return_value=MagicMock()), \
         patch("services.qc.workflows.run_qc_analysis", return_value=mock_metrics), \
         patch("services.qc.workflows.CollectionRepo.get", new_callable=AsyncMock, return_value=MagicMock(task_id="t1")), \
         patch("services.qc.workflows.QcResultRepo.get_jerk_action_stats_for_task", new_callable=AsyncMock, return_value={}):
        resp = await client.post(
            f"/api/v1/qc/{qc['id']}/recheck",
            headers=_auth(token),
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["manifest_verified"] is True


async def test_recheck_qc_unauthenticated(client: AsyncClient):
    resp = await client.post(f"/api/v1/qc/{uuid.uuid4()}/recheck")
    assert resp.status_code in (401, 403)


async def test_recheck_qc_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.post(
        f"/api/v1/qc/{uuid.uuid4()}/recheck",
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ===========================================================================
# NEW TESTS: QC state machine additional transitions
# ===========================================================================


async def test_qc_approve_success(client: AsyncClient, seeded_users: dict):
    """Manager can approve a needs_review QC for an episode they did NOT create."""
    token = seeded_users["manager"]["token"]
    # Create episode -- manager is not the operator since operator_id is not set to manager id
    episode_id = await _create_qc_prereqs(client, token)
    qc = await _create_qc(client, token, episode_id, status="needs_review")

    resp = await client.patch(
        f"/api/v1/qc/{qc['id']}",
        json={"status": "approved"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "approved"


async def test_qc_self_review_forbidden(client: AsyncClient, seeded_users: dict):
    """Operator cannot review their own episode (self-review prevention)."""
    mgr_token = seeded_users["manager"]["token"]
    op_token = seeded_users["operator"]["token"]
    op_id = seeded_users["operator"]["id"]

    # Create task + collection with manager
    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Self-review test task"},
        headers=_auth(mgr_token),
    )
    task_id = task_resp.json()["id"]

    col_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 5},
        headers=_auth(mgr_token),
    )
    col_id = col_resp.json()["id"]

    # Create episode with operator_id set to the operator
    ep_resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_id, "episode_index": 0, "operator_id": op_id},
        headers=_auth(mgr_token),
    )
    episode_id = ep_resp.json()["id"]

    # Create QC and transition to needs_review (using manager, not operator)
    qc = await _create_qc(client, mgr_token, episode_id, status="needs_review")

    # Operator tries to approve their own episode -- should be 403
    resp = await client.patch(
        f"/api/v1/qc/{qc['id']}",
        json={"status": "approved"},
        headers=_auth(op_token),
    )
    assert resp.status_code == 403
    assert "cannot review your own" in resp.json()["detail"].lower()


async def test_qc_invalid_transition_approved_to_needs_review(client: AsyncClient, seeded_users: dict):
    """Once approved, cannot go back to needs_review (invalid transition -> 409)."""
    token = seeded_users["manager"]["token"]
    episode_id = await _create_qc_prereqs(client, token)
    qc = await _create_qc(client, token, episode_id, status="approved")

    resp = await client.patch(
        f"/api/v1/qc/{qc['id']}",
        json={"status": "needs_review"},
        headers=_auth(token),
    )
    assert resp.status_code == 409


# ===========================================================================
# NEW TESTS: Batch approve workflow
# ===========================================================================


async def test_qc_batch_approve(client: AsyncClient, seeded_users: dict):
    """Approve 3 QC results sequentially -- validates batch approve workflow."""
    token = seeded_users["manager"]["token"]

    # Create a shared task + collection
    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Batch approve task"},
        headers=_auth(token),
    )
    task_id = task_resp.json()["id"]

    col_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 10},
        headers=_auth(token),
    )
    col_id = col_resp.json()["id"]

    qc_ids = []
    for i in range(3):
        ep_resp = await client.post(
            "/api/v1/episodes",
            json={"collection_id": col_id, "episode_index": i},
            headers=_auth(token),
        )
        episode_id = ep_resp.json()["id"]
        qc = await _create_qc(client, token, episode_id, status="needs_review")
        qc_ids.append(qc["id"])

    # Approve all 3 sequentially
    for qc_id in qc_ids:
        resp = await client.patch(
            f"/api/v1/qc/{qc_id}",
            json={"status": "approved"},
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "approved"


# ===========================================================================
# NEW TESTS: Z-score flagging
# ===========================================================================


async def test_qc_zscore_flagged_status(client: AsyncClient, seeded_users: dict):
    """Outlier mean_jerk triggers z-score flagging via recheck."""
    token = seeded_users["manager"]["token"]

    # Create task + collection + 5 episodes
    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Z-score test task"},
        headers=_auth(token),
    )
    task_id = task_resp.json()["id"]

    col_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 10},
        headers=_auth(token),
    )
    col_id = col_resp.json()["id"]

    # Create 5 episodes with QC results
    qc_ids = []
    for i in range(5):
        ep_resp = await client.post(
            "/api/v1/episodes",
            json={"collection_id": col_id, "episode_index": i},
            headers=_auth(token),
        )
        episode_id = ep_resp.json()["id"]
        # 4 normal (mean_jerk=1.0), 1 outlier (mean_jerk=100.0)
        jerk_val = 1.0 if i < 4 else 100.0
        qc = await _create_qc(client, token, episode_id, status="needs_review", mean_jerk=jerk_val)
        qc_ids.append(qc["id"])

    # The outlier is the 5th QC (index 4)
    outlier_qc_id = qc_ids[4]

    # Need a completed upload for the outlier episode
    ep5_resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_id, "episode_index": 99},
        headers=_auth(token),
    )
    # Actually, we need the upload on the OUTLIER episode, which is episode_index=4
    # Re-read: we already created episodes at index 0-4. The outlier is index 4.
    # We need to add a completed upload for the episode that backs qc_ids[4].
    # Instead, let's use a fresh approach: just create the upload for the outlier episode.

    # Get the episode_id from the outlier QC
    outlier_qc_resp = await client.get(f"/api/v1/qc/{outlier_qc_id}", headers=_auth(token))
    outlier_episode_id = outlier_qc_resp.json()["episode_id"]

    upload_resp = await client.post(
        "/api/v1/dataset-uploads",
        json={
            "episode_id": outlier_episode_id,
            "s3_prefix": "datasets/zscore-test",
            "s3_bucket": "test-bucket",
        },
        headers=_auth(token),
    )
    upload_id = upload_resp.json()["id"]

    with patch("services.uploads.workflows.ensure_qc_result", new_callable=AsyncMock):
        await client.patch(
            f"/api/v1/dataset-uploads/{upload_id}",
            json={"status": "uploading"},
            headers=_auth(token),
        )
        await client.patch(
            f"/api/v1/dataset-uploads/{upload_id}",
            json={"status": "completed"},
            headers=_auth(token),
        )

    # Mock run_qc_analysis to return outlier metrics
    from core.domains.qc.analysis import QcMetrics
    mock_metrics = QcMetrics(
        status="needs_review",
        manifest_verified=True,
        mean_jerk=100.0,
    )

    # Mock task-level z-score stats from the 4 normal episodes
    mock_task_stats = {
        "mean_jerk": (1.0, 0.5, 5),  # mean=1.0, std=0.5, count=5
    }

    with patch("services.qc.workflows.boto3.client", return_value=MagicMock()), \
         patch("services.qc.workflows.run_qc_analysis", return_value=mock_metrics), \
         patch("services.qc.workflows.CollectionRepo.get", new_callable=AsyncMock, return_value=MagicMock(task_id="t1")), \
         patch("services.qc.workflows.QcResultRepo.get_jerk_action_stats_for_task", new_callable=AsyncMock, return_value=mock_task_stats):
        resp = await client.post(
            f"/api/v1/qc/{outlier_qc_id}/recheck",
            headers=_auth(token),
        )

    assert resp.status_code == 200
    data = resp.json()
    # apply_zscore_flags should have flagged the outlier: z = (100 - 1) / 0.5 = 198
    assert data["status"] == "flagged"
    assert data["notes"] is not None
    assert "z=" in data["notes"] or "z=+" in data["notes"]
