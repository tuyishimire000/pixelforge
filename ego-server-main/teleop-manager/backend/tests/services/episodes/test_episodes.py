"""Episode CRUD + state transition tests."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _create_prereqs(client: AsyncClient, token: str) -> str:
    """Create a task and collection, return collection_id."""
    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Episode test task"},
        headers={"Authorization": f"Bearer {token}"},
    )
    task_id = task_resp.json()["id"]

    col_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 10},
        headers={"Authorization": f"Bearer {token}"},
    )
    return col_resp.json()["id"]


async def test_create_episode(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    col_id = await _create_prereqs(client, token)

    resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_id, "episode_index": 0},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "recording"


async def test_valid_episode_transitions(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    col_id = await _create_prereqs(client, token)

    ep_resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_id, "episode_index": 1},
        headers={"Authorization": f"Bearer {token}"},
    )
    ep_id = ep_resp.json()["id"]

    # recording -> finalizing -> completed
    for target in ["finalizing", "completed"]:
        resp = await client.patch(
            f"/api/v1/episodes/{ep_id}",
            json={"status": target},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == target


async def test_invalid_episode_transition_returns_409(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    col_id = await _create_prereqs(client, token)

    ep_resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_id, "episode_index": 2},
        headers={"Authorization": f"Bearer {token}"},
    )
    ep_id = ep_resp.json()["id"]

    # recording -> completed is not allowed (must go through finalizing)
    resp = await client.patch(
        f"/api/v1/episodes/{ep_id}",
        json={"status": "completed"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 409


async def test_episode_discard(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    col_id = await _create_prereqs(client, token)

    ep_resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_id, "episode_index": 3},
        headers={"Authorization": f"Bearer {token}"},
    )
    ep_id = ep_resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/episodes/{ep_id}",
        json={"status": "discarded"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "discarded"


async def test_episode_flag_and_recover(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    col_id = await _create_prereqs(client, token)

    ep_resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_id, "episode_index": 4},
        headers={"Authorization": f"Bearer {token}"},
    )
    ep_id = ep_resp.json()["id"]

    # recording -> finalizing -> completed -> flagged -> completed
    for target in ["finalizing", "completed", "flagged", "completed"]:
        resp = await client.patch(
            f"/api/v1/episodes/{ep_id}",
            json={"status": target},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200


async def test_list_episodes_by_collection(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    col_id = await _create_prereqs(client, token)

    await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_id, "episode_index": 5},
        headers={"Authorization": f"Bearer {token}"},
    )

    resp = await client.get(
        f"/api/v1/episodes?collection_id={col_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert len(resp.json()) >= 1
