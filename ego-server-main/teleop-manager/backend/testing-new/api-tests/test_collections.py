"""Collection CRUD + state transition tests."""
import pytest
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _create_task(client: AsyncClient, token: str) -> str:
    resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Collection test task"},
        headers={"Authorization": f"Bearer {token}"},
    )
    return resp.json()["id"]


async def _create_collection(client: AsyncClient, token: str, task_id: str) -> dict:
    resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 50},
        headers={"Authorization": f"Bearer {token}"},
    )
    return resp.json()


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Existing tests (preserved)
# ---------------------------------------------------------------------------


async def test_create_collection(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    task_id = await _create_task(client, token)
    resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 50},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["status"] == "draft"
    assert data["target_episodes"] == 50


async def test_valid_transition_draft_to_assigned(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    task_id = await _create_task(client, token)
    col = await _create_collection(client, token, task_id)

    resp = await client.patch(
        f"/api/v1/collections/{col['id']}",
        json={"status": "assigned"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "assigned"


@patch("core.domains.episode.lifecycle.trigger_collection_qc", new_callable=AsyncMock)
async def test_valid_transition_chain(mock_qc, client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    task_id = await _create_task(client, token)
    col = await _create_collection(client, token, task_id)
    col_id = col["id"]

    # draft -> assigned -> in_progress -> paused -> in_progress -> completed
    for target in ["assigned", "in_progress", "paused", "in_progress", "completed"]:
        resp = await client.patch(
            f"/api/v1/collections/{col_id}",
            json={"status": target},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == target


async def test_invalid_transition_returns_409(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    task_id = await _create_task(client, token)
    col = await _create_collection(client, token, task_id)

    # draft -> completed is not allowed
    resp = await client.patch(
        f"/api/v1/collections/{col['id']}",
        json={"status": "completed"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 409


@patch("core.domains.episode.lifecycle.trigger_collection_qc", new_callable=AsyncMock)
async def test_invalid_transition_from_completed(mock_qc, client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    task_id = await _create_task(client, token)
    col = await _create_collection(client, token, task_id)
    col_id = col["id"]

    # Move to completed
    for target in ["assigned", "in_progress", "completed"]:
        await client.patch(
            f"/api/v1/collections/{col_id}",
            json={"status": target},
            headers={"Authorization": f"Bearer {token}"},
        )

    # completed -> draft is not allowed
    resp = await client.patch(
        f"/api/v1/collections/{col_id}",
        json={"status": "draft"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 409


async def test_my_collections(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get(
        "/api/v1/my/collections",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


# ---------------------------------------------------------------------------
# GET /collections (4 tests)
# ---------------------------------------------------------------------------


async def test_list_collections_success(client: AsyncClient, seeded_users: dict, task_factory):
    token = seeded_users["manager"]["token"]
    task = await task_factory()
    await _create_collection(client, token, task["id"])

    resp = await client.get("/api/v1/collections", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 1


async def test_list_collections_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/collections")
    assert resp.status_code in (401, 403)


async def test_list_collections_filter_by_task(client: AsyncClient, seeded_users: dict, task_factory):
    """Create 2 tasks with 1 collection each, verify listing returns collections from both."""
    token = seeded_users["manager"]["token"]
    task1 = await task_factory(name="Filter Task 1")
    task2 = await task_factory(name="Filter Task 2")
    col1 = await _create_collection(client, token, task1["id"])
    col2 = await _create_collection(client, token, task2["id"])

    # The /collections endpoint does not support task_id filtering, so we verify
    # both collections appear in the full listing
    resp = await client.get("/api/v1/collections", headers=_auth(token))
    assert resp.status_code == 200
    ids = [c["id"] for c in resp.json()]
    assert col1["id"] in ids
    assert col2["id"] in ids


async def test_list_collections_filter_by_operator(
    client: AsyncClient, seeded_users: dict, task_factory,
):
    """Batch-create collections for 2 operators, verify /my/collections filters correctly (RDEP-02)."""
    mgr_token = seeded_users["manager"]["token"]
    op_id = seeded_users["operator"]["id"]
    mgr_id = seeded_users["manager"]["id"]

    task = await task_factory(name="Operator Filter Task")

    # Batch create with 2 operators
    resp = await client.post(
        "/api/v1/collections/batch",
        json={
            "task_id": task["id"],
            "target_episodes": 10,
            "operator_ids": [op_id, mgr_id],
        },
        headers=_auth(mgr_token),
    )
    assert resp.status_code == 201
    batch = resp.json()
    assert len(batch) == 2

    # /my/collections with operator token — should only see operator's collection
    op_token = seeded_users["operator"]["token"]
    resp = await client.get("/api/v1/my/collections", headers=_auth(op_token))
    assert resp.status_code == 200
    my_cols = resp.json()
    for col in my_cols:
        assert col["assigned_operator_id"] == op_id


# ---------------------------------------------------------------------------
# POST /collections/batch (3 tests)
# ---------------------------------------------------------------------------


async def test_batch_create_collections_success(
    client: AsyncClient, seeded_users: dict, task_factory,
):
    token = seeded_users["manager"]["token"]
    op_id = seeded_users["operator"]["id"]
    task = await task_factory(name="Batch Task")

    resp = await client.post(
        "/api/v1/collections/batch",
        json={
            "task_id": task["id"],
            "target_episodes": 10,
            "operator_ids": [op_id],
        },
        headers=_auth(token),
    )
    assert resp.status_code == 201
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) == 1
    assert data[0]["status"] == "assigned"
    assert data[0]["target_episodes"] == 10


async def test_batch_create_collections_unauthenticated(client: AsyncClient):
    resp = await client.post(
        "/api/v1/collections/batch",
        json={"task_id": "fake", "target_episodes": 5, "operator_ids": ["x"]},
    )
    assert resp.status_code in (401, 403)


async def test_batch_create_collections_wrong_role(
    client: AsyncClient, seeded_users: dict, task_factory,
):
    op_token = seeded_users["operator"]["token"]
    task = await task_factory(name="Role Test Task")

    resp = await client.post(
        "/api/v1/collections/batch",
        json={
            "task_id": task["id"],
            "target_episodes": 5,
            "operator_ids": [seeded_users["operator"]["id"]],
        },
        headers=_auth(op_token),
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# GET /collections/{id} (3 tests)
# ---------------------------------------------------------------------------


async def test_get_collection_success(
    client: AsyncClient, seeded_users: dict, collection_factory,
):
    token = seeded_users["manager"]["token"]
    col = await collection_factory()

    resp = await client.get(f"/api/v1/collections/{col['id']}", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == col["id"]
    assert "status" in data
    assert "task_id" in data


async def test_get_collection_unauthenticated(client: AsyncClient, collection_factory):
    col = await collection_factory()
    resp = await client.get(f"/api/v1/collections/{col['id']}")
    assert resp.status_code in (401, 403)


async def test_get_collection_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.get(
        "/api/v1/collections/00000000-0000-0000-0000-000000000000",
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# DELETE /collections/{id} — soft archive (3 tests)
# ---------------------------------------------------------------------------


async def test_archive_collection_success(
    client: AsyncClient, seeded_users: dict, collection_factory,
):
    token = seeded_users["manager"]["token"]
    col = await collection_factory()

    resp = await client.delete(f"/api/v1/collections/{col['id']}", headers=_auth(token))
    assert resp.status_code == 204

    # Archived collection should not appear in default listing (is_archived=True filtered out)
    resp2 = await client.get(f"/api/v1/collections/{col['id']}", headers=_auth(token))
    # GET single collection returns it even if archived (no archive filter on single get)
    assert resp2.status_code == 200
    assert resp2.json()["is_archived"] is True


async def test_archive_collection_unauthenticated(client: AsyncClient, collection_factory):
    col = await collection_factory()
    resp = await client.delete(f"/api/v1/collections/{col['id']}")
    assert resp.status_code in (401, 403)


async def test_archive_collection_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.delete(
        "/api/v1/collections/00000000-0000-0000-0000-000000000000",
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# POST /collections/{id}/restore (2 tests)
# ---------------------------------------------------------------------------


async def test_restore_collection_success(
    client: AsyncClient, seeded_users: dict, collection_factory,
):
    token = seeded_users["manager"]["token"]
    col = await collection_factory()

    # Archive first
    resp = await client.delete(f"/api/v1/collections/{col['id']}", headers=_auth(token))
    assert resp.status_code == 204

    # Restore
    resp = await client.post(
        f"/api/v1/collections/{col['id']}/restore", headers=_auth(token),
    )
    assert resp.status_code == 204

    # Verify restored
    resp = await client.get(f"/api/v1/collections/{col['id']}", headers=_auth(token))
    assert resp.status_code == 200
    assert resp.json()["is_archived"] is False


async def test_restore_collection_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.post(
        "/api/v1/collections/00000000-0000-0000-0000-000000000000/restore",
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# DELETE /collections/{id}/permanent (3 tests)
# ---------------------------------------------------------------------------


async def test_permanent_delete_success(
    client: AsyncClient, seeded_users: dict, collection_factory,
):
    token = seeded_users["manager"]["token"]
    col = await collection_factory()

    resp = await client.delete(
        f"/api/v1/collections/{col['id']}/permanent", headers=_auth(token),
    )
    assert resp.status_code == 204

    # Should be gone
    resp = await client.get(f"/api/v1/collections/{col['id']}", headers=_auth(token))
    assert resp.status_code == 404


async def test_permanent_delete_with_episodes_fails(
    client: AsyncClient, seeded_users: dict, collection_factory, episode_factory,
):
    token = seeded_users["manager"]["token"]
    col = await collection_factory()
    await episode_factory(collection_id=col["id"])

    resp = await client.delete(
        f"/api/v1/collections/{col['id']}/permanent", headers=_auth(token),
    )
    assert resp.status_code == 409


async def test_permanent_delete_unauthenticated(client: AsyncClient, collection_factory):
    col = await collection_factory()
    resp = await client.delete(f"/api/v1/collections/{col['id']}/permanent")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# GET /collections/{id}/operators (2 tests)
# ---------------------------------------------------------------------------


async def test_list_collection_operators_success(
    client: AsyncClient, seeded_users: dict, collection_factory,
):
    token = seeded_users["manager"]["token"]
    op_id = seeded_users["operator"]["id"]
    col = await collection_factory()

    # Assign an operator
    resp = await client.post(
        f"/api/v1/collections/{col['id']}/operators",
        json={"operator_ids": [op_id]},
        headers=_auth(token),
    )
    assert resp.status_code == 200

    # List operators
    resp = await client.get(
        f"/api/v1/collections/{col['id']}/operators", headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert op_id in data["operator_ids"]


async def test_list_collection_operators_unauthenticated(
    client: AsyncClient, collection_factory,
):
    col = await collection_factory()
    resp = await client.get(f"/api/v1/collections/{col['id']}/operators")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# State machine transition tests (3 tests)
# ---------------------------------------------------------------------------


async def test_collection_valid_transition_assigned_to_in_progress(
    client: AsyncClient, seeded_users: dict, collection_factory,
):
    token = seeded_users["manager"]["token"]
    col = await collection_factory()

    # draft -> assigned
    resp = await client.patch(
        f"/api/v1/collections/{col['id']}",
        json={"status": "assigned"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "assigned"

    # assigned -> in_progress
    resp = await client.patch(
        f"/api/v1/collections/{col['id']}",
        json={"status": "in_progress"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "in_progress"


async def test_collection_invalid_transition_draft_to_completed(
    client: AsyncClient, seeded_users: dict, collection_factory,
):
    """draft -> completed is not allowed per state machine."""
    token = seeded_users["manager"]["token"]
    col = await collection_factory()
    assert col["status"] == "draft"

    resp = await client.patch(
        f"/api/v1/collections/{col['id']}",
        json={"status": "completed"},
        headers=_auth(token),
    )
    assert resp.status_code == 409


@patch("core.domains.episode.lifecycle.trigger_collection_qc", new_callable=AsyncMock)
async def test_collection_completion_triggers_qc(
    mock_qc, client: AsyncClient, seeded_users: dict, collection_factory,
):
    """Transitioning to completed should call trigger_collection_qc."""
    token = seeded_users["manager"]["token"]
    col = await collection_factory()

    # Walk the state machine: draft -> assigned -> in_progress -> completed
    for target in ["assigned", "in_progress", "completed"]:
        resp = await client.patch(
            f"/api/v1/collections/{col['id']}",
            json={"status": target},
            headers=_auth(token),
        )
        assert resp.status_code == 200

    mock_qc.assert_called_once()
