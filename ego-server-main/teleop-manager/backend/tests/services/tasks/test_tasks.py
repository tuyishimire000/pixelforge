"""Task CRUD tests."""
import pytest
from httpx import AsyncClient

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
