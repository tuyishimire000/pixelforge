"""Collection CRUD + state transition tests."""
import pytest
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


async def test_valid_transition_chain(client: AsyncClient, seeded_users: dict):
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


async def test_invalid_transition_from_completed(client: AsyncClient, seeded_users: dict):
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
