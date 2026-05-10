"""QC result CRUD + state transition tests."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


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

    await client.post(
        "/api/v1/qc",
        json={"episode_id": episode_id},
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
