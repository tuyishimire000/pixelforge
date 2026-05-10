"""Episode reassignment tests: move episodes between tasks."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _create_task(client: AsyncClient, token: str, name: str = "Test task") -> str:
    resp = await client.post(
        "/api/v1/tasks",
        json={"name": name},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


async def _create_collection(client: AsyncClient, token: str, task_id: str) -> str:
    resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 10},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


async def _create_completed_episode(
    client: AsyncClient, token: str, collection_id: str, index: int = 0
) -> str:
    """Create an episode and transition it to completed."""
    resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": collection_id, "episode_index": index},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    ep_id = resp.json()["id"]

    for status in ["finalizing", "completed"]:
        resp = await client.patch(
            f"/api/v1/episodes/{ep_id}",
            json={"status": status},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200

    return ep_id


async def _reassign(
    client: AsyncClient, token: str, episode_id: str, target_task_id: str
):
    return await client.post(
        f"/api/v1/episodes/{episode_id}/reassign",
        json={"target_task_id": target_task_id},
        headers={"Authorization": f"Bearer {token}"},
    )


# ── Happy path ──────────────────────────────────────────────


async def test_reassign_completed_episode(client: AsyncClient, seeded_users: dict):
    """Completed episode moves to __reassigned__ sentinel on target task."""
    token = seeded_users["manager"]["token"]

    task_a = await _create_task(client, token, "Source task")
    task_b = await _create_task(client, token, "Target task")
    col_a = await _create_collection(client, token, task_a)
    ep_id = await _create_completed_episode(client, token, col_a)

    resp = await _reassign(client, token, ep_id, task_b)
    assert resp.status_code == 200

    data = resp.json()
    assert data["id"] == ep_id
    assert data["collection_id"] != col_a  # Moved to a new collection
    assert data["episode_index"] == 0  # First episode in the new collection
    assert data["status"] == "completed"  # Status preserved


async def test_reassign_flagged_episode(client: AsyncClient, seeded_users: dict):
    """Flagged episodes can also be reassigned."""
    token = seeded_users["manager"]["token"]

    task_a = await _create_task(client, token, "Source flagged")
    task_b = await _create_task(client, token, "Target flagged")
    col_a = await _create_collection(client, token, task_a)
    ep_id = await _create_completed_episode(client, token, col_a)

    # completed -> flagged
    resp = await client.patch(
        f"/api/v1/episodes/{ep_id}",
        json={"status": "flagged"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200

    resp = await _reassign(client, token, ep_id, task_b)
    assert resp.status_code == 200
    assert resp.json()["status"] == "flagged"


async def test_reassign_multiple_episodes_get_sequential_indices(
    client: AsyncClient, seeded_users: dict
):
    """Multiple reassigned episodes get incrementing episode_index values."""
    token = seeded_users["manager"]["token"]

    task_a = await _create_task(client, token, "Source multi")
    task_b = await _create_task(client, token, "Target multi")
    col_a = await _create_collection(client, token, task_a)

    ep1 = await _create_completed_episode(client, token, col_a, index=0)
    ep2 = await _create_completed_episode(client, token, col_a, index=1)

    resp1 = await _reassign(client, token, ep1, task_b)
    resp2 = await _reassign(client, token, ep2, task_b)

    assert resp1.status_code == 200
    assert resp2.status_code == 200
    assert resp1.json()["episode_index"] == 0
    assert resp2.json()["episode_index"] == 1
    # Both land in the same __reassigned__ collection
    assert resp1.json()["collection_id"] == resp2.json()["collection_id"]


async def test_reassign_updates_source_collection_counter(
    client: AsyncClient, seeded_users: dict
):
    """Source collection's completed_episodes count decrements after reassignment."""
    token = seeded_users["manager"]["token"]

    task_a = await _create_task(client, token, "Source counter")
    task_b = await _create_task(client, token, "Target counter")
    col_a = await _create_collection(client, token, task_a)

    ep1 = await _create_completed_episode(client, token, col_a, index=0)
    await _create_completed_episode(client, token, col_a, index=1)

    # Before: source collection has 2 completed episodes
    col_resp = await client.get(
        f"/api/v1/collections/{col_a}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert col_resp.json()["completed_episodes"] == 2

    # Reassign one
    await _reassign(client, token, ep1, task_b)

    # After: source collection has 1 completed episode
    col_resp = await client.get(
        f"/api/v1/collections/{col_a}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert col_resp.json()["completed_episodes"] == 1


# ── Sentinel collection behavior ────────────────────────────


async def test_reassigned_sentinel_hidden_from_collection_list(
    client: AsyncClient, seeded_users: dict
):
    """The __reassigned__ sentinel should not appear in normal collection listings."""
    token = seeded_users["manager"]["token"]

    task_a = await _create_task(client, token, "Source sentinel")
    task_b = await _create_task(client, token, "Target sentinel")
    col_a = await _create_collection(client, token, task_a)
    ep_id = await _create_completed_episode(client, token, col_a)

    await _reassign(client, token, ep_id, task_b)

    # List collections for target task — __reassigned__ should be hidden
    resp = await client.get(
        f"/api/v1/collections?task_id={task_b}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    names = [c.get("name") for c in resp.json()]
    assert "__reassigned__" not in names


# ── Error cases ─────────────────────────────────────────────


async def test_reassign_recording_episode_returns_422(
    client: AsyncClient, seeded_users: dict
):
    """Cannot reassign an episode that is still recording."""
    token = seeded_users["manager"]["token"]

    task_a = await _create_task(client, token, "Source recording")
    task_b = await _create_task(client, token, "Target recording")
    col_a = await _create_collection(client, token, task_a)

    ep_resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_a, "episode_index": 0},
        headers={"Authorization": f"Bearer {token}"},
    )
    ep_id = ep_resp.json()["id"]

    resp = await _reassign(client, token, ep_id, task_b)
    assert resp.status_code == 422
    assert "recording" in resp.json()["detail"]


async def test_reassign_discarded_episode_returns_422(
    client: AsyncClient, seeded_users: dict
):
    """Cannot reassign a discarded episode."""
    token = seeded_users["manager"]["token"]

    task_a = await _create_task(client, token, "Source discarded")
    task_b = await _create_task(client, token, "Target discarded")
    col_a = await _create_collection(client, token, task_a)

    ep_resp = await client.post(
        "/api/v1/episodes",
        json={"collection_id": col_a, "episode_index": 0},
        headers={"Authorization": f"Bearer {token}"},
    )
    ep_id = ep_resp.json()["id"]

    await client.patch(
        f"/api/v1/episodes/{ep_id}",
        json={"status": "discarded"},
        headers={"Authorization": f"Bearer {token}"},
    )

    resp = await _reassign(client, token, ep_id, task_b)
    assert resp.status_code == 422
    assert "discarded" in resp.json()["detail"]


async def test_reassign_to_same_task_returns_422(
    client: AsyncClient, seeded_users: dict
):
    """Cannot reassign an episode to the same task it already belongs to."""
    token = seeded_users["manager"]["token"]

    task_a = await _create_task(client, token, "Same task")
    col_a = await _create_collection(client, token, task_a)
    ep_id = await _create_completed_episode(client, token, col_a)

    resp = await _reassign(client, token, ep_id, task_a)
    assert resp.status_code == 422
    assert "already belongs" in resp.json()["detail"]


async def test_reassign_to_nonexistent_task_returns_404(
    client: AsyncClient, seeded_users: dict
):
    """Cannot reassign to a task that doesn't exist."""
    token = seeded_users["manager"]["token"]

    task_a = await _create_task(client, token, "Source missing")
    col_a = await _create_collection(client, token, task_a)
    ep_id = await _create_completed_episode(client, token, col_a)

    resp = await _reassign(client, token, ep_id, "nonexistent-task-id")
    assert resp.status_code == 404
    assert "Target task not found" in resp.json()["detail"]


async def test_reassign_nonexistent_episode_returns_404(
    client: AsyncClient, seeded_users: dict
):
    """Cannot reassign an episode that doesn't exist."""
    token = seeded_users["manager"]["token"]
    task_b = await _create_task(client, token, "Target no-ep")

    resp = await _reassign(client, token, "nonexistent-episode-id", task_b)
    assert resp.status_code == 404
    assert "Episode not found" in resp.json()["detail"]


async def test_reassign_to_archived_task_returns_422(
    client: AsyncClient, seeded_users: dict
):
    """Cannot reassign to an archived task."""
    token = seeded_users["manager"]["token"]

    task_a = await _create_task(client, token, "Source archived")
    task_b = await _create_task(client, token, "Archived target")
    col_a = await _create_collection(client, token, task_a)
    ep_id = await _create_completed_episode(client, token, col_a)

    # Archive the target task (DELETE archives, doesn't hard-delete)
    archive_resp = await client.delete(
        f"/api/v1/tasks/{task_b}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert archive_resp.status_code == 204

    resp = await _reassign(client, token, ep_id, task_b)
    assert resp.status_code == 422
    assert "archived" in resp.json()["detail"]


async def test_reassign_requires_manager_role(
    client: AsyncClient, seeded_users: dict
):
    """Operators cannot reassign episodes."""
    manager_token = seeded_users["manager"]["token"]
    operator_token = seeded_users["operator"]["token"]

    task_a = await _create_task(client, manager_token, "Source auth")
    task_b = await _create_task(client, manager_token, "Target auth")
    col_a = await _create_collection(client, manager_token, task_a)
    ep_id = await _create_completed_episode(client, manager_token, col_a)

    resp = await _reassign(client, operator_token, ep_id, task_b)
    assert resp.status_code == 403
