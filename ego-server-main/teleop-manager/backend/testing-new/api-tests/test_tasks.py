"""Task CRUD tests."""
import uuid

import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock

pytestmark = pytest.mark.asyncio


async def test_create_task(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Pick red cup", "task_type": "data_collection"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Pick red cup"
    assert data["task_type"] == "data_collection"
    assert data["id"]


async def test_list_tasks(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get("/api/v1/tasks", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


async def test_get_task(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    # Create first
    create_resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Get test task"},
        headers={"Authorization": f"Bearer {token}"},
    )
    task_id = create_resp.json()["id"]

    resp = await client.get(f"/api/v1/tasks/{task_id}", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json()["name"] == "Get test task"


async def test_update_task(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    create_resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Old name"},
        headers={"Authorization": f"Bearer {token}"},
    )
    task_id = create_resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"name": "New name"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "New name"


async def test_get_nonexistent_task(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get(
        "/api/v1/tasks/nonexistent-id",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Archive & Restore
# ---------------------------------------------------------------------------


async def _create_task(client: AsyncClient, token: str, name: str = "Archive test") -> str:
    """Helper: create a task and return its ID."""
    resp = await client.post(
        "/api/v1/tasks",
        json={"name": name, "task_type": "data_collection"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


async def test_archive_task(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    task_id = await _create_task(client, token, "To be archived")

    # Archive
    resp = await client.delete(f"/api/v1/tasks/{task_id}", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 204

    # Verify archived
    resp = await client.get(f"/api/v1/tasks/{task_id}", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json()["is_archived"] is True


async def test_restore_task(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    task_id = await _create_task(client, token, "To be restored")

    # Archive first
    await client.delete(f"/api/v1/tasks/{task_id}", headers={"Authorization": f"Bearer {token}"})

    # Restore
    resp = await client.post(f"/api/v1/tasks/{task_id}/restore", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 204

    # Verify restored
    resp = await client.get(f"/api/v1/tasks/{task_id}", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json()["is_archived"] is False


async def test_restore_non_archived_returns_409(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    task_id = await _create_task(client, token, "Not archived")

    resp = await client.post(f"/api/v1/tasks/{task_id}/restore", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 409


async def test_list_excludes_archived(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    task_id = await _create_task(client, token, "Will hide")

    # Archive it
    await client.delete(f"/api/v1/tasks/{task_id}", headers={"Authorization": f"Bearer {token}"})

    # Default list should NOT include it
    resp = await client.get("/api/v1/tasks", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    ids = [t["id"] for t in resp.json()]
    assert task_id not in ids

    # With include_archived=true it should appear
    resp = await client.get("/api/v1/tasks?include_archived=true", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    ids = [t["id"] for t in resp.json()]
    assert task_id in ids


async def test_update_archived_returns_422(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    task_id = await _create_task(client, token, "Frozen task")

    # Archive
    await client.delete(f"/api/v1/tasks/{task_id}", headers={"Authorization": f"Bearer {token}"})

    # Attempt update
    resp = await client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"name": "Should fail"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422


async def test_archive_requires_manager(client: AsyncClient, seeded_users: dict):
    manager_token = seeded_users["manager"]["token"]
    operator_token = seeded_users["operator"]["token"]
    task_id = await _create_task(client, manager_token, "Operator cannot archive")

    resp = await client.delete(f"/api/v1/tasks/{task_id}", headers={"Authorization": f"Bearer {operator_token}"})
    assert resp.status_code == 403


async def test_restore_requires_manager(client: AsyncClient, seeded_users: dict):
    manager_token = seeded_users["manager"]["token"]
    operator_token = seeded_users["operator"]["token"]
    task_id = await _create_task(client, manager_token, "Operator cannot restore")

    # Archive as manager
    await client.delete(f"/api/v1/tasks/{task_id}", headers={"Authorization": f"Bearer {manager_token}"})

    # Operator tries to restore
    resp = await client.post(f"/api/v1/tasks/{task_id}/restore", headers={"Authorization": f"Bearer {operator_token}"})
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


_NONEXISTENT_UUID = "00000000-0000-0000-0000-000000000000"

_VALID_ROBOT_CONFIG = {
    "schema_version": 1,
    "robot_type": "single_arm",
    "camera_preset": "single_top_only",
    "cameras": [{"name": "top", "type": "generic"}],
}

_VALID_ROBOT_CONFIG_V2 = {
    "schema_version": 1,
    "robot_type": "single_arm",
    "camera_preset": "single_wrist_top",
    "cameras": [
        {"name": "wrist", "type": "generic"},
        {"name": "top", "type": "generic"},
    ],
}


# ---------------------------------------------------------------------------
# GET /{task_id}/stats
# ---------------------------------------------------------------------------


async def test_get_task_stats_success(
    client: AsyncClient,
    seeded_users: dict,
    task_factory,
    collection_factory,
    episode_factory,
):
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="Stats Task")
    col = await collection_factory(task_id=task["id"], target_episodes=10)
    await episode_factory(collection_id=col["id"])

    resp = await client.get(
        f"/api/v1/tasks/{task['id']}/stats", headers=_auth(token)
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "collections" in data
    assert "episodes" in data
    assert "qc" in data
    assert data["collections"]["total"] >= 1


async def test_get_task_stats_unauthenticated(client: AsyncClient, seeded_users: dict, task_factory):
    task = await task_factory(name="Stats no auth")
    resp = await client.get(f"/api/v1/tasks/{task['id']}/stats")
    assert resp.status_code in (401, 403)


async def test_get_task_stats_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get(
        f"/api/v1/tasks/{_NONEXISTENT_UUID}/stats", headers=_auth(token)
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /{task_id}/config-history
# ---------------------------------------------------------------------------


async def test_get_config_history_success(
    client: AsyncClient, seeded_users: dict, task_factory
):
    token = seeded_users["manager"]["token"]
    # Create task with initial robot_config so it's non-None
    task = await task_factory(name="Config history")

    # First PATCH: set robot_config (None -> dict creates an audit record)
    patch1 = await client.patch(
        f"/api/v1/tasks/{task['id']}",
        json={"robot_config": _VALID_ROBOT_CONFIG},
        headers=_auth(token),
    )
    assert patch1.status_code == 200

    # Second PATCH: change robot_config so there's a clear diff
    patch2 = await client.patch(
        f"/api/v1/tasks/{task['id']}",
        json={"robot_config": _VALID_ROBOT_CONFIG_V2},
        headers=_auth(token),
    )
    assert patch2.status_code == 200

    resp = await client.get(
        f"/api/v1/tasks/{task['id']}/config-history", headers=_auth(token)
    )
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    # At least one config change should be recorded
    assert len(data) >= 1
    assert "change_summary" in data[0]


async def test_get_config_history_unauthenticated(client: AsyncClient, seeded_users: dict, task_factory):
    task = await task_factory(name="Config no auth")
    resp = await client.get(f"/api/v1/tasks/{task['id']}/config-history")
    assert resp.status_code in (401, 403)


async def test_get_config_history_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get(
        f"/api/v1/tasks/{_NONEXISTENT_UUID}/config-history", headers=_auth(token)
    )
    # config-history does not 404 on missing task -- it returns empty list
    # (no ConfigChange rows match). This is valid router behavior.
    assert resp.status_code == 200
    assert resp.json() == []


# ---------------------------------------------------------------------------
# GET /{task_id}/compatibility/{station_id}
# ---------------------------------------------------------------------------


async def test_check_compatibility_not_found_task(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get(
        f"/api/v1/tasks/{_NONEXISTENT_UUID}/compatibility/{_NONEXISTENT_UUID}",
        headers=_auth(token),
    )
    assert resp.status_code == 404


async def test_check_compatibility_unauthenticated(client: AsyncClient, seeded_users: dict, task_factory):
    task = await task_factory(name="Compat no auth")
    resp = await client.get(
        f"/api/v1/tasks/{task['id']}/compatibility/{_NONEXISTENT_UUID}"
    )
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# POST /{task_id}/aggregate
# ---------------------------------------------------------------------------


async def test_aggregate_dataset_success(
    client: AsyncClient,
    seeded_users: dict,
    task_factory,
    collection_factory,
    mocker,
):
    mocker.patch("services.tasks.workflows.run_sync", new_callable=AsyncMock)
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="Aggregate task")
    await collection_factory(task_id=task["id"])

    resp = await client.post(
        f"/api/v1/tasks/{task['id']}/aggregate", headers=_auth(token)
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["task_id"] == task["id"]
    assert data["status"] in ("building", "queued")


async def test_aggregate_dataset_unauthenticated(client: AsyncClient, seeded_users: dict, task_factory):
    task = await task_factory(name="Aggregate no auth")
    resp = await client.post(f"/api/v1/tasks/{task['id']}/aggregate")
    assert resp.status_code in (401, 403)


async def test_aggregate_dataset_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.post(
        f"/api/v1/tasks/{_NONEXISTENT_UUID}/aggregate", headers=_auth(token)
    )
    assert resp.status_code == 404


async def test_aggregate_dataset_wrong_role(client: AsyncClient, seeded_users: dict, task_factory):
    task = await task_factory(name="Aggregate wrong role")
    operator_token = seeded_users["operator"]["token"]
    resp = await client.post(
        f"/api/v1/tasks/{task['id']}/aggregate", headers=_auth(operator_token)
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# GET /{task_id}/dataset
# ---------------------------------------------------------------------------


async def test_get_task_dataset_success(
    client: AsyncClient,
    seeded_users: dict,
    task_factory,
    collection_factory,
    mocker,
):
    mocker.patch("services.tasks.workflows.run_sync", new_callable=AsyncMock)
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="Dataset task")
    await collection_factory(task_id=task["id"])

    # Trigger aggregate to create a TaskDataset record
    agg_resp = await client.post(
        f"/api/v1/tasks/{task['id']}/aggregate", headers=_auth(token)
    )
    assert agg_resp.status_code == 201

    resp = await client.get(
        f"/api/v1/tasks/{task['id']}/dataset", headers=_auth(token)
    )
    assert resp.status_code == 200
    assert resp.json()["task_id"] == task["id"]


async def test_get_task_dataset_unauthenticated(client: AsyncClient, seeded_users: dict, task_factory):
    task = await task_factory(name="Dataset no auth")
    resp = await client.get(f"/api/v1/tasks/{task['id']}/dataset")
    assert resp.status_code in (401, 403)


async def test_get_task_dataset_not_found(client: AsyncClient, seeded_users: dict, task_factory):
    """Task exists but no dataset has been created -> 404."""
    token = seeded_users["operator"]["token"]
    task = await task_factory(name="Dataset missing")
    resp = await client.get(
        f"/api/v1/tasks/{task['id']}/dataset", headers=_auth(token)
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /{task_id}/dataset/{dataset_id}
# ---------------------------------------------------------------------------


async def test_get_dataset_by_id_unauthenticated(client: AsyncClient, seeded_users: dict, task_factory):
    task = await task_factory(name="Dataset by id no auth")
    fake_ds_id = str(uuid.uuid4())
    resp = await client.get(f"/api/v1/tasks/{task['id']}/dataset/{fake_ds_id}")
    assert resp.status_code in (401, 403)


async def test_get_dataset_by_id_not_found(client: AsyncClient, seeded_users: dict, task_factory):
    token = seeded_users["operator"]["token"]
    task = await task_factory(name="Dataset by id missing")
    fake_ds_id = str(uuid.uuid4())
    resp = await client.get(
        f"/api/v1/tasks/{task['id']}/dataset/{fake_ds_id}",
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /internal/aggregation-jobs
# ---------------------------------------------------------------------------


def _worker_auth(secret: str) -> dict:
    return {"X-Worker-Secret": secret}


async def test_list_aggregation_jobs_success(client: AsyncClient, monkeypatch):
    monkeypatch.setenv("WORKER_API_SECRET", "test-secret")
    resp = await client.get(
        "/api/v1/tasks/internal/aggregation-jobs",
        headers=_worker_auth("test-secret"),
    )
    assert resp.status_code == 200
    assert "jobs" in resp.json()


async def test_list_aggregation_jobs_wrong_secret(client: AsyncClient, monkeypatch):
    monkeypatch.setenv("WORKER_API_SECRET", "correct-secret")
    resp = await client.get(
        "/api/v1/tasks/internal/aggregation-jobs",
        headers=_worker_auth("wrong-secret"),
    )
    assert resp.status_code == 401


async def test_list_aggregation_jobs_no_header(client: AsyncClient, monkeypatch):
    monkeypatch.setenv("WORKER_API_SECRET", "test-secret")
    resp = await client.get("/api/v1/tasks/internal/aggregation-jobs")
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# PATCH /internal/aggregation-jobs/{td_id}
# ---------------------------------------------------------------------------


async def test_update_aggregation_job_success(
    client: AsyncClient,
    seeded_users: dict,
    task_factory,
    collection_factory,
    mocker,
    monkeypatch,
):
    mocker.patch("services.tasks.workflows.run_sync", new_callable=AsyncMock)
    monkeypatch.setenv("WORKER_API_SECRET", "test-secret")
    token = seeded_users["manager"]["token"]

    task = await task_factory(name="Worker update task")
    await collection_factory(task_id=task["id"])

    # Create a TaskDataset via aggregate endpoint
    agg_resp = await client.post(
        f"/api/v1/tasks/{task['id']}/aggregate", headers=_auth(token)
    )
    assert agg_resp.status_code == 201
    td_id = agg_resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/tasks/internal/aggregation-jobs/{td_id}",
        json={"status": "completed"},
        headers=_worker_auth("test-secret"),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "completed"


async def test_update_aggregation_job_wrong_secret(client: AsyncClient, monkeypatch):
    monkeypatch.setenv("WORKER_API_SECRET", "correct-secret")
    resp = await client.patch(
        f"/api/v1/tasks/internal/aggregation-jobs/{_NONEXISTENT_UUID}",
        json={"status": "completed"},
        headers=_worker_auth("wrong-secret"),
    )
    assert resp.status_code == 401


async def test_update_aggregation_job_not_found(client: AsyncClient, monkeypatch):
    monkeypatch.setenv("WORKER_API_SECRET", "test-secret")
    resp = await client.patch(
        f"/api/v1/tasks/internal/aggregation-jobs/{_NONEXISTENT_UUID}",
        json={"status": "completed"},
        headers=_worker_auth("test-secret"),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /{task_id}/assignment-config
# ---------------------------------------------------------------------------


async def test_get_assignment_config_success(
    client: AsyncClient, seeded_users: dict, task_factory
):
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="Assignment config task")
    resp = await client.get(
        f"/api/v1/tasks/{task['id']}/assignment-config", headers=_auth(token)
    )
    assert resp.status_code == 200
    data = resp.json()
    # Should return defaults (strategy, auto_distribute, etc.)
    assert "strategy" in data


async def test_get_assignment_config_unauthenticated(
    client: AsyncClient, seeded_users: dict, task_factory
):
    task = await task_factory(name="Assign config no auth")
    resp = await client.get(f"/api/v1/tasks/{task['id']}/assignment-config")
    assert resp.status_code in (401, 403)


async def test_get_assignment_config_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.get(
        f"/api/v1/tasks/{_NONEXISTENT_UUID}/assignment-config",
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# PATCH /{task_id}/assignment-config
# ---------------------------------------------------------------------------


async def test_update_assignment_config_success(
    client: AsyncClient, seeded_users: dict, task_factory
):
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="Update assign config")
    resp = await client.patch(
        f"/api/v1/tasks/{task['id']}/assignment-config",
        json={"auto_distribute": True},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json()["auto_distribute"] is True


async def test_update_assignment_config_unauthenticated(
    client: AsyncClient, seeded_users: dict, task_factory
):
    task = await task_factory(name="Update assign no auth")
    resp = await client.patch(
        f"/api/v1/tasks/{task['id']}/assignment-config",
        json={"auto_distribute": True},
    )
    assert resp.status_code in (401, 403)


async def test_update_assignment_config_wrong_role(
    client: AsyncClient, seeded_users: dict, task_factory
):
    task = await task_factory(name="Update assign wrong role")
    operator_token = seeded_users["operator"]["token"]
    resp = await client.patch(
        f"/api/v1/tasks/{task['id']}/assignment-config",
        json={"auto_distribute": True},
        headers=_auth(operator_token),
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# GET /{task_id}/assignees
# ---------------------------------------------------------------------------


async def test_get_task_assignees_success(
    client: AsyncClient, seeded_users: dict, task_factory
):
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="Assignees task")
    resp = await client.get(
        f"/api/v1/tasks/{task['id']}/assignees", headers=_auth(token)
    )
    assert resp.status_code == 200
    assert "assignees" in resp.json()


async def test_get_task_assignees_unauthenticated(
    client: AsyncClient, seeded_users: dict, task_factory
):
    task = await task_factory(name="Assignees no auth")
    resp = await client.get(f"/api/v1/tasks/{task['id']}/assignees")
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# PUT /{task_id}/assignees
# ---------------------------------------------------------------------------


async def test_set_task_assignees_success(
    client: AsyncClient, seeded_users: dict, task_factory
):
    token = seeded_users["manager"]["token"]
    operator_id = seeded_users["operator"]["id"]
    task = await task_factory(name="Set assignees task")
    resp = await client.put(
        f"/api/v1/tasks/{task['id']}/assignees",
        json={"assignee_ids": [operator_id]},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert "detail" in resp.json()


async def test_set_task_assignees_unauthenticated(
    client: AsyncClient, seeded_users: dict, task_factory
):
    task = await task_factory(name="Set assignees no auth")
    resp = await client.put(
        f"/api/v1/tasks/{task['id']}/assignees",
        json={"assignee_ids": []},
    )
    assert resp.status_code in (401, 403)


async def test_set_task_assignees_wrong_role(
    client: AsyncClient, seeded_users: dict, task_factory
):
    task = await task_factory(name="Set assignees wrong role")
    operator_token = seeded_users["operator"]["token"]
    resp = await client.put(
        f"/api/v1/tasks/{task['id']}/assignees",
        json={"assignee_ids": []},
        headers=_auth(operator_token),
    )
    assert resp.status_code == 403
