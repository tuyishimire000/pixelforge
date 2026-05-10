"""Annotation assignments router tests -- distribute, CRUD, queue, status, reassign, stats, review."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _create_annotation(
    client: AsyncClient, token: str, episode_id: str,
) -> dict:
    """Helper: create an annotation for an episode and return its JSON."""
    resp = await client.post(
        "/api/v1/annotations",
        json={"episode_id": episode_id},
        headers=_auth(token),
    )
    assert resp.status_code == 201, f"create annotation failed: {resp.text}"
    return resp.json()


async def _create_assignment(
    client: AsyncClient,
    token: str,
    episode_id: str,
    annotator_id: str,
    task_id: str,
) -> dict:
    """Helper: create a single assignment and return its JSON."""
    resp = await client.post(
        "/api/v1/annotation-assignments",
        json={
            "episode_id": episode_id,
            "task_id": task_id,
            "annotator_id": annotator_id,
        },
        headers=_auth(token),
    )
    assert resp.status_code == 201, f"create assignment failed: {resp.text}"
    return resp.json()


async def _distribute_episodes(
    client: AsyncClient,
    token: str,
    episode_ids: list[str],
    annotator_ids: list[str],
) -> dict:
    """Helper: distribute episodes to annotators and return response JSON."""
    resp = await client.post(
        "/api/v1/annotation-assignments/distribute",
        json={
            "episode_ids": episode_ids,
            "annotator_ids": annotator_ids,
        },
        headers=_auth(token),
    )
    return resp.json()


# ---------------------------------------------------------------------------
# POST /api/v1/annotation-assignments/distribute (round-robin, manager/admin)
# ---------------------------------------------------------------------------


async def test_distribute_success(
    client: AsyncClient, seeded_users: dict, episode_factory,
):
    ep1 = await episode_factory()
    ep2 = await episode_factory()
    token = seeded_users["manager"]["token"]

    resp = await client.post(
        "/api/v1/annotation-assignments/distribute",
        json={
            "episode_ids": [ep1["id"], ep2["id"]],
            "annotator_ids": [seeded_users["operator"]["id"]],
        },
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_distributed"] == 2
    assert len(data["assignments"]) == 1
    assert data["assignments"][0]["assigned_count"] == 2


async def test_distribute_operator_forbidden(
    client: AsyncClient, seeded_users: dict, episode_factory,
):
    ep = await episode_factory()
    resp = await client.post(
        "/api/v1/annotation-assignments/distribute",
        json={
            "episode_ids": [ep["id"]],
            "annotator_ids": [seeded_users["operator"]["id"]],
        },
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_distribute_unauthenticated(client: AsyncClient):
    resp = await client.post(
        "/api/v1/annotation-assignments/distribute",
        json={"episode_ids": ["some-id"], "annotator_ids": ["some-annotator"]},
    )
    assert resp.status_code in (401, 403)


async def test_distribute_no_annotators(
    client: AsyncClient, seeded_users: dict,
):
    """No annotator_ids and no task_id -> 400."""
    token = seeded_users["manager"]["token"]
    resp = await client.post(
        "/api/v1/annotation-assignments/distribute",
        json={"episode_ids": ["some-id"], "annotator_ids": []},
        headers=_auth(token),
    )
    assert resp.status_code == 400


async def test_distribute_already_assigned_skipped(
    client: AsyncClient, seeded_users: dict, episode_factory,
):
    """Distributing the same episodes again should skip already-assigned ones."""
    ep = await episode_factory()
    token = seeded_users["manager"]["token"]
    annotator_ids = [seeded_users["operator"]["id"]]

    # First distribute
    resp1 = await client.post(
        "/api/v1/annotation-assignments/distribute",
        json={"episode_ids": [ep["id"]], "annotator_ids": annotator_ids},
        headers=_auth(token),
    )
    assert resp1.status_code == 200
    assert resp1.json()["total_distributed"] == 1

    # Second distribute -- same episodes, should be skipped
    resp2 = await client.post(
        "/api/v1/annotation-assignments/distribute",
        json={"episode_ids": [ep["id"]], "annotator_ids": annotator_ids},
        headers=_auth(token),
    )
    assert resp2.status_code == 200
    assert resp2.json()["total_distributed"] == 0


# ---------------------------------------------------------------------------
# POST /api/v1/annotation-assignments (create single, manager/admin only)
# ---------------------------------------------------------------------------


async def test_create_assignment_success(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    token = seeded_users["manager"]["token"]

    resp = await client.post(
        "/api/v1/annotation-assignments",
        json={
            "episode_id": ep["id"],
            "task_id": col["task_id"],
            "annotator_id": seeded_users["operator"]["id"],
        },
        headers=_auth(token),
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["episode_id"] == ep["id"]
    assert data["task_id"] == col["task_id"]
    assert data["annotator_id"] == seeded_users["operator"]["id"]
    assert data["status"] == "assigned"
    assert data["assigned_by"] == seeded_users["manager"]["id"]


async def test_create_assignment_operator_forbidden(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    resp = await client.post(
        "/api/v1/annotation-assignments",
        json={
            "episode_id": ep["id"],
            "task_id": col["task_id"],
            "annotator_id": seeded_users["operator"]["id"],
        },
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_create_assignment_unauthenticated(client: AsyncClient):
    resp = await client.post(
        "/api/v1/annotation-assignments",
        json={"episode_id": "x", "task_id": "y", "annotator_id": "z"},
    )
    assert resp.status_code in (401, 403)


async def test_create_assignment_duplicate_active(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    """Duplicate active assignment for same episode returns 409."""
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    token = seeded_users["manager"]["token"]
    annotator_id = seeded_users["operator"]["id"]

    await _create_assignment(client, token, ep["id"], annotator_id, col["task_id"])

    resp = await client.post(
        "/api/v1/annotation-assignments",
        json={
            "episode_id": ep["id"],
            "task_id": col["task_id"],
            "annotator_id": annotator_id,
        },
        headers=_auth(token),
    )
    assert resp.status_code == 409


# ---------------------------------------------------------------------------
# GET /api/v1/annotation-assignments (list with filters, manager/admin only)
# ---------------------------------------------------------------------------


async def test_list_assignments_success(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    token = seeded_users["manager"]["token"]
    await _create_assignment(
        client, token, ep["id"], seeded_users["operator"]["id"], col["task_id"],
    )

    resp = await client.get(
        "/api/v1/annotation-assignments",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 1


async def test_list_assignments_operator_forbidden(
    client: AsyncClient, seeded_users: dict,
):
    resp = await client.get(
        "/api/v1/annotation-assignments",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_list_assignments_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/annotation-assignments")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# GET /api/v1/annotation-assignments/my/queue (annotator's personal queue)
# ---------------------------------------------------------------------------


async def test_my_queue_success(
    client: AsyncClient, seeded_users: dict, episode_factory,
):
    """Distribute episode to operator, then check queue."""
    ep = await episode_factory()
    mgr_token = seeded_users["manager"]["token"]
    op_token = seeded_users["operator"]["token"]

    await _distribute_episodes(
        client, mgr_token, [ep["id"]], [seeded_users["operator"]["id"]],
    )

    resp = await client.get(
        "/api/v1/annotation-assignments/my/queue",
        headers=_auth(op_token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 1
    # Each group should have task_id, task_name, items
    group = data[0]
    assert "task_id" in group
    assert "task_name" in group
    assert "items" in group
    assert len(group["items"]) >= 1


async def test_my_queue_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/annotation-assignments/my/queue")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# GET /api/v1/annotation-assignments/my/next/{task_id} (next unfinished)
# ---------------------------------------------------------------------------


async def test_my_next_success(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    """Distribute episode to operator, then fetch next assignment."""
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    mgr_token = seeded_users["manager"]["token"]
    op_token = seeded_users["operator"]["token"]

    await _distribute_episodes(
        client, mgr_token, [ep["id"]], [seeded_users["operator"]["id"]],
    )

    resp = await client.get(
        f"/api/v1/annotation-assignments/my/next/{col['task_id']}",
        headers=_auth(op_token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["episode_id"] == ep["id"]
    assert data["status"] in ("assigned", "in_progress")


async def test_my_next_queue_exhausted(
    client: AsyncClient, seeded_users: dict,
):
    """No assignments for this task -> 404."""
    token = seeded_users["operator"]["token"]
    resp = await client.get(
        "/api/v1/annotation-assignments/my/next/nonexistent-task-id",
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_my_next_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/annotation-assignments/my/next/any-task")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# PATCH /api/v1/annotation-assignments/{id} (update status, role-dependent)
# ---------------------------------------------------------------------------


async def test_update_status_start(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    """assigned -> in_progress by the assigned annotator (operator)."""
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    mgr_token = seeded_users["manager"]["token"]
    op_token = seeded_users["operator"]["token"]
    annotator_id = seeded_users["operator"]["id"]

    assignment = await _create_assignment(
        client, mgr_token, ep["id"], annotator_id, col["task_id"],
    )

    resp = await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        json={"status": "in_progress"},
        headers=_auth(op_token),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "in_progress"


async def test_update_status_submit(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    """in_progress -> submitted by the assigned annotator."""
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    mgr_token = seeded_users["manager"]["token"]
    op_token = seeded_users["operator"]["token"]
    annotator_id = seeded_users["operator"]["id"]

    assignment = await _create_assignment(
        client, mgr_token, ep["id"], annotator_id, col["task_id"],
    )

    # assigned -> in_progress
    await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        json={"status": "in_progress"},
        headers=_auth(op_token),
    )
    # in_progress -> submitted
    resp = await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        json={"status": "submitted"},
        headers=_auth(op_token),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "submitted"


async def test_update_status_verify_manager_only(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    """submitted -> verified requires manager role."""
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    mgr_token = seeded_users["manager"]["token"]
    op_token = seeded_users["operator"]["token"]
    annotator_id = seeded_users["operator"]["id"]

    assignment = await _create_assignment(
        client, mgr_token, ep["id"], annotator_id, col["task_id"],
    )

    # Progress through: assigned -> in_progress -> submitted
    await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        json={"status": "in_progress"},
        headers=_auth(op_token),
    )
    await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        json={"status": "submitted"},
        headers=_auth(op_token),
    )

    # Now verify with manager token
    resp = await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        json={"status": "verified"},
        headers=_auth(mgr_token),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "verified"


async def test_update_status_verify_operator_forbidden(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    """Operator cannot verify -- submitted -> verified is manager-only."""
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    mgr_token = seeded_users["manager"]["token"]
    op_token = seeded_users["operator"]["token"]
    annotator_id = seeded_users["operator"]["id"]

    assignment = await _create_assignment(
        client, mgr_token, ep["id"], annotator_id, col["task_id"],
    )

    # Progress through: assigned -> in_progress -> submitted
    await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        json={"status": "in_progress"},
        headers=_auth(op_token),
    )
    await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        json={"status": "submitted"},
        headers=_auth(op_token),
    )

    # Operator tries to verify -> forbidden
    resp = await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        json={"status": "verified"},
        headers=_auth(op_token),
    )
    assert resp.status_code == 403


async def test_update_status_invalid_transition(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    """assigned -> submitted is not a valid transition (must go through in_progress)."""
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    mgr_token = seeded_users["manager"]["token"]
    annotator_id = seeded_users["operator"]["id"]

    assignment = await _create_assignment(
        client, mgr_token, ep["id"], annotator_id, col["task_id"],
    )

    resp = await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        json={"status": "submitted"},
        headers=_auth(mgr_token),
    )
    # State machine rejects: assigned -> submitted not allowed
    assert resp.status_code == 400


async def test_update_status_not_found(
    client: AsyncClient, seeded_users: dict,
):
    token = seeded_users["manager"]["token"]
    resp = await client.patch(
        "/api/v1/annotation-assignments/nonexistent-id",
        json={"status": "in_progress"},
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_update_status_unauthenticated(client: AsyncClient):
    resp = await client.patch(
        "/api/v1/annotation-assignments/any-id",
        json={"status": "in_progress"},
    )
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# PATCH /api/v1/annotation-assignments/{id}/reassign (manager/admin only)
# ---------------------------------------------------------------------------


async def test_reassign_success(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    mgr_token = seeded_users["manager"]["token"]
    annotator_id = seeded_users["operator"]["id"]

    assignment = await _create_assignment(
        client, mgr_token, ep["id"], annotator_id, col["task_id"],
    )

    # Reassign to admin user
    resp = await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}/reassign",
        json={"annotator_id": seeded_users["admin"]["id"]},
        headers=_auth(mgr_token),
    )
    assert resp.status_code == 200
    assert resp.json()["annotator_id"] == seeded_users["admin"]["id"]


async def test_reassign_operator_forbidden(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    mgr_token = seeded_users["manager"]["token"]
    annotator_id = seeded_users["operator"]["id"]

    assignment = await _create_assignment(
        client, mgr_token, ep["id"], annotator_id, col["task_id"],
    )

    resp = await client.patch(
        f"/api/v1/annotation-assignments/{assignment['id']}/reassign",
        json={"annotator_id": seeded_users["admin"]["id"]},
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_reassign_not_found(
    client: AsyncClient, seeded_users: dict,
):
    token = seeded_users["manager"]["token"]
    resp = await client.patch(
        "/api/v1/annotation-assignments/nonexistent-id/reassign",
        json={"annotator_id": seeded_users["admin"]["id"]},
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_reassign_unauthenticated(client: AsyncClient):
    resp = await client.patch(
        "/api/v1/annotation-assignments/any-id/reassign",
        json={"annotator_id": "someone"},
    )
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# DELETE /api/v1/annotation-assignments/{id} (manager/admin only)
# ---------------------------------------------------------------------------


async def test_delete_assignment_success(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    mgr_token = seeded_users["manager"]["token"]
    annotator_id = seeded_users["operator"]["id"]

    assignment = await _create_assignment(
        client, mgr_token, ep["id"], annotator_id, col["task_id"],
    )

    resp = await client.delete(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        headers=_auth(mgr_token),
    )
    assert resp.status_code in (200, 204)


async def test_delete_assignment_operator_forbidden(
    client: AsyncClient, seeded_users: dict, episode_factory, collection_factory,
):
    col = await collection_factory()
    ep = await episode_factory(collection_id=col["id"])
    mgr_token = seeded_users["manager"]["token"]
    annotator_id = seeded_users["operator"]["id"]

    assignment = await _create_assignment(
        client, mgr_token, ep["id"], annotator_id, col["task_id"],
    )

    resp = await client.delete(
        f"/api/v1/annotation-assignments/{assignment['id']}",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_delete_assignment_not_found(
    client: AsyncClient, seeded_users: dict,
):
    token = seeded_users["manager"]["token"]
    resp = await client.delete(
        "/api/v1/annotation-assignments/nonexistent-id",
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_delete_assignment_unauthenticated(client: AsyncClient):
    resp = await client.delete("/api/v1/annotation-assignments/any-id")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# GET /api/v1/annotation-assignments/stats/annotators (manager/admin only)
# ---------------------------------------------------------------------------


async def test_annotator_stats_success(
    client: AsyncClient, seeded_users: dict,
):
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        "/api/v1/annotation-assignments/stats/annotators",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


async def test_annotator_stats_operator_forbidden(
    client: AsyncClient, seeded_users: dict,
):
    resp = await client.get(
        "/api/v1/annotation-assignments/stats/annotators",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_annotator_stats_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/annotation-assignments/stats/annotators")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# GET /api/v1/annotation-assignments/review/queue (manager/admin only)
# ---------------------------------------------------------------------------


async def test_review_queue_success(
    client: AsyncClient, seeded_users: dict,
):
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        "/api/v1/annotation-assignments/review/queue",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


async def test_review_queue_operator_forbidden(
    client: AsyncClient, seeded_users: dict,
):
    resp = await client.get(
        "/api/v1/annotation-assignments/review/queue",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_review_queue_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/annotation-assignments/review/queue")
    assert resp.status_code in (401, 403)
