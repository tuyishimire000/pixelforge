"""QC assignment distribution and review tests."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _setup_qc_review_task(client: AsyncClient, manager_token: str, operator_id: str) -> dict:
    """Create a data collection task with episodes + QC results, and a QC review task."""
    # 1. Create source task
    resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Source Task", "task_type": "data_collection"},
        headers={"Authorization": f"Bearer {manager_token}"},
    )
    source_task_id = resp.json()["id"]

    # 2. Create collection
    resp = await client.post(
        "/api/v1/collections",
        json={"task_id": source_task_id, "target_episodes": 5},
        headers={"Authorization": f"Bearer {manager_token}"},
    )
    source_coll_id = resp.json()["id"]

    # 3. Assign operator to collection
    await client.post(
        f"/api/v1/collections/{source_coll_id}/operators",
        json={"operator_ids": [operator_id]},
        headers={"Authorization": f"Bearer {manager_token}"},
    )

    # 4. Create episodes with operator_id and QC results
    episode_ids = []
    qc_ids = []
    for i in range(3):
        resp = await client.post(
            "/api/v1/episodes",
            json={"collection_id": source_coll_id, "episode_index": i, "operator_id": operator_id},
            headers={"Authorization": f"Bearer {manager_token}"},
        )
        ep_id = resp.json()["id"]
        episode_ids.append(ep_id)

        resp = await client.post(
            "/api/v1/qc",
            json={"episode_id": ep_id, "status": "pending"},
            headers={"Authorization": f"Bearer {manager_token}"},
        )
        qc_id = resp.json()["id"]
        # Move to needs_review
        await client.patch(
            f"/api/v1/qc/{qc_id}",
            json={"status": "needs_review"},
            headers={"Authorization": f"Bearer {manager_token}"},
        )
        qc_ids.append(qc_id)

    # 5. Create QC review task
    resp = await client.post(
        "/api/v1/tasks",
        json={
            "name": "QC Review Task",
            "task_type": "qc_review",
            "qc_config": {
                "source_task_ids": [source_task_id],
                "qc_filter": "unreviewed",
            },
        },
        headers={"Authorization": f"Bearer {manager_token}"},
    )
    qc_task_id = resp.json()["id"]

    return {
        "source_task_id": source_task_id,
        "source_coll_id": source_coll_id,
        "qc_task_id": qc_task_id,
        "episode_ids": episode_ids,
        "qc_ids": qc_ids,
    }


# ---- Reviewer management tests ----


async def test_get_reviewers_empty(client: AsyncClient, seeded_users: dict):
    """GET /reviewers returns empty list for a new QC task with no reviewers."""
    manager = seeded_users["manager"]

    # Create a bare QC review task
    resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Empty QC Task", "task_type": "qc_review"},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    task_id = resp.json()["id"]

    resp = await client.get(
        f"/api/v1/tasks/{task_id}/reviewers",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200
    assert resp.json()["reviewers"] == []


async def test_set_reviewers(client: AsyncClient, seeded_users: dict):
    """PUT /reviewers sets reviewers, GET /reviewers returns them."""
    manager = seeded_users["manager"]
    operator = seeded_users["operator"]

    resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Set Reviewers QC", "task_type": "qc_review"},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    task_id = resp.json()["id"]

    # Set reviewers
    resp = await client.put(
        f"/api/v1/tasks/{task_id}/reviewers",
        json={"reviewer_ids": [manager["id"], operator["id"]]},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200

    # Verify
    resp = await client.get(
        f"/api/v1/tasks/{task_id}/reviewers",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200
    reviewers = resp.json()["reviewers"]
    assert len(reviewers) == 2
    reviewer_ids = {r["id"] for r in reviewers}
    assert manager["id"] in reviewer_ids
    assert operator["id"] in reviewer_ids
    # Check stats fields exist
    for r in reviewers:
        assert "assigned_count" in r
        assert "reviewed_count" in r
        assert "display_name" in r
        assert "email" in r


async def test_remove_reviewer(client: AsyncClient, seeded_users: dict):
    """DELETE /reviewers/{user_id} removes one reviewer."""
    manager = seeded_users["manager"]
    operator = seeded_users["operator"]

    resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Remove Reviewer QC", "task_type": "qc_review"},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    task_id = resp.json()["id"]

    # Set two reviewers
    await client.put(
        f"/api/v1/tasks/{task_id}/reviewers",
        json={"reviewer_ids": [manager["id"], operator["id"]]},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )

    # Remove operator
    resp = await client.delete(
        f"/api/v1/tasks/{task_id}/reviewers/{operator['id']}",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 204

    # Verify only manager remains
    resp = await client.get(
        f"/api/v1/tasks/{task_id}/reviewers",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    reviewers = resp.json()["reviewers"]
    assert len(reviewers) == 1
    assert reviewers[0]["id"] == manager["id"]


async def test_reviewers_rejects_non_qc_task(client: AsyncClient, seeded_users: dict):
    """Reviewer endpoints reject non-qc_review tasks."""
    manager = seeded_users["manager"]

    resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Data Task", "task_type": "data_collection"},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    task_id = resp.json()["id"]

    resp = await client.get(
        f"/api/v1/tasks/{task_id}/reviewers",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 400

    resp = await client.put(
        f"/api/v1/tasks/{task_id}/reviewers",
        json={"reviewer_ids": [manager["id"]]},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 400


# ---- Distribution tests (updated to use reviewer endpoints) ----


async def test_distribute_qc_happy_path(client: AsyncClient, seeded_users: dict):
    """Test distributing QC results to reviewers."""
    manager = seeded_users["manager"]
    operator = seeded_users["operator"]

    setup = await _setup_qc_review_task(client, manager["token"], operator["id"])

    # Set manager as reviewer via new endpoint
    resp = await client.put(
        f"/api/v1/tasks/{setup['qc_task_id']}/reviewers",
        json={"reviewer_ids": [manager["id"]]},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200

    # Distribute
    resp = await client.post(
        f"/api/v1/tasks/{setup['qc_task_id']}/distribute-qc",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200, f"distribute failed: {resp.status_code} {resp.json()}"
    data = resp.json()
    assert data["total_distributed"] == 3
    assert len(data["reviewers"]) == 1
    assert data["reviewers"][0]["assigned_count"] == 3


async def test_distribute_qc_self_review_exclusion(client: AsyncClient, seeded_users: dict):
    """Test that operators can't review their own episodes."""
    manager = seeded_users["manager"]
    operator = seeded_users["operator"]

    setup = await _setup_qc_review_task(client, manager["token"], operator["id"])

    # Set ONLY the operator as reviewer (should skip all due to self-review)
    await client.put(
        f"/api/v1/tasks/{setup['qc_task_id']}/reviewers",
        json={"reviewer_ids": [operator["id"]]},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )

    resp = await client.post(
        f"/api/v1/tasks/{setup['qc_task_id']}/distribute-qc",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_distributed"] == 0
    assert data["total_unassignable"] == 3


async def test_distribute_after_set_reviewers(client: AsyncClient, seeded_users: dict):
    """End-to-end: set reviewers → distribute → verify assignments."""
    manager = seeded_users["manager"]
    operator = seeded_users["operator"]

    setup = await _setup_qc_review_task(client, manager["token"], operator["id"])

    # Set reviewers
    resp = await client.put(
        f"/api/v1/tasks/{setup['qc_task_id']}/reviewers",
        json={"reviewer_ids": [manager["id"]]},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200

    # Distribute
    resp = await client.post(
        f"/api/v1/tasks/{setup['qc_task_id']}/distribute-qc",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_distributed"] == 3

    # Verify reviewer stats updated
    resp = await client.get(
        f"/api/v1/tasks/{setup['qc_task_id']}/reviewers",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    reviewers = resp.json()["reviewers"]
    assert len(reviewers) == 1
    assert reviewers[0]["assigned_count"] == 3
    assert reviewers[0]["reviewed_count"] == 0


async def test_qc_assignment_auto_update_on_review(client: AsyncClient, seeded_users: dict):
    """Test that QcAssignment is updated when QC result is approved/rejected."""
    manager = seeded_users["manager"]
    operator = seeded_users["operator"]

    setup = await _setup_qc_review_task(client, manager["token"], operator["id"])

    # Set manager as reviewer
    await client.put(
        f"/api/v1/tasks/{setup['qc_task_id']}/reviewers",
        json={"reviewer_ids": [manager["id"]]},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )

    # Distribute
    await client.post(
        f"/api/v1/tasks/{setup['qc_task_id']}/distribute-qc",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )

    # Check my assignments
    resp = await client.get(
        "/api/v1/qc/my-assignments",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200
    assignments = resp.json()
    # Filter to this task's assignments (avoid cross-test leakage)
    task_assignments = [a for a in assignments if a["qc_result_id"] in setup["qc_ids"]]
    assert len(task_assignments) == 3
    assert all(a["status"] == "pending" for a in task_assignments)

    # Approve one QC result
    qc_id = setup["qc_ids"][0]
    resp = await client.patch(
        f"/api/v1/qc/{qc_id}",
        json={"status": "approved", "reviewer_id": manager["id"]},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200

    # Check assignments again — one should be "reviewed"
    resp = await client.get(
        "/api/v1/qc/my-assignments",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assignments = resp.json()
    task_assignments = [a for a in assignments if a["qc_result_id"] in setup["qc_ids"]]
    reviewed = [a for a in task_assignments if a["status"] == "reviewed"]
    pending = [a for a in task_assignments if a["status"] == "pending"]
    assert len(reviewed) == 1
    assert len(pending) == 2


async def test_assigned_to_me_filter(client: AsyncClient, seeded_users: dict):
    """Test that assigned_to_me filter works on the queue endpoint."""
    manager = seeded_users["manager"]
    operator = seeded_users["operator"]

    setup = await _setup_qc_review_task(client, manager["token"], operator["id"])

    # Set manager as reviewer
    await client.put(
        f"/api/v1/tasks/{setup['qc_task_id']}/reviewers",
        json={"reviewer_ids": [manager["id"]]},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )

    # Distribute
    await client.post(
        f"/api/v1/tasks/{setup['qc_task_id']}/distribute-qc",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )

    # Queue without filter should include these
    resp = await client.get(
        "/api/v1/qc/queue",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200

    # Queue with assigned_to_me should return only assigned ones (scoped to source task)
    resp = await client.get(
        f"/api/v1/qc/queue?assigned_to_me=true&task_id={setup['source_task_id']}",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 3

    # Operator should have 0 assigned
    resp = await client.get(
        "/api/v1/qc/queue?assigned_to_me=true",
        headers={"Authorization": f"Bearer {operator['token']}"},
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 0


async def test_distribute_no_reviewers_error(client: AsyncClient, seeded_users: dict):
    """Distributing without reviewers gives a clear error message."""
    manager = seeded_users["manager"]
    operator = seeded_users["operator"]

    setup = await _setup_qc_review_task(client, manager["token"], operator["id"])

    # Don't set any reviewers — distribute should fail
    resp = await client.post(
        f"/api/v1/tasks/{setup['qc_task_id']}/distribute-qc",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 400
    assert "Add reviewers" in resp.json()["detail"]


async def test_qc_config_validation(client: AsyncClient, seeded_users: dict):
    """Invalid qc_filter is rejected on task create."""
    manager = seeded_users["manager"]

    resp = await client.post(
        "/api/v1/tasks",
        json={
            "name": "Bad QC Config",
            "task_type": "qc_review",
            "qc_config": {
                "source_task_ids": [],
                "qc_filter": "invalid_filter",
            },
        },
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 422


async def test_sentinel_hidden_from_collections_list(client: AsyncClient, seeded_users: dict):
    """The __qc_reviewers__ sentinel collection shouldn't appear in collection listings."""
    manager = seeded_users["manager"]

    # Create QC task and set reviewers (creates sentinel)
    resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Sentinel Test QC", "task_type": "qc_review"},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    task_id = resp.json()["id"]

    await client.put(
        f"/api/v1/tasks/{task_id}/reviewers",
        json={"reviewer_ids": [manager["id"]]},
        headers={"Authorization": f"Bearer {manager['token']}"},
    )

    # List collections — sentinel should be hidden
    resp = await client.get(
        "/api/v1/collections",
        headers={"Authorization": f"Bearer {manager['token']}"},
    )
    assert resp.status_code == 200
    names = [c["name"] for c in resp.json()]
    assert "__qc_reviewers__" not in names
