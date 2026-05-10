"""Dataset upload CRUD + state transition tests."""
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def _create_upload_prereqs(client: AsyncClient, token: str) -> str:
    """Create a task, collection, and episode; return episode_id."""
    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Upload test task"},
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


async def test_create_upload(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_upload_prereqs(client, token)

    resp = await client.post(
        "/api/v1/dataset-uploads",
        json={"episode_id": episode_id, "s3_bucket": "test-bucket"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["status"] == "pending"
    assert data["episode_id"] == episode_id
    assert data["s3_bucket"] == "test-bucket"


async def test_list_uploads(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_upload_prereqs(client, token)

    await client.post(
        "/api/v1/dataset-uploads",
        json={"episode_id": episode_id},
        headers={"Authorization": f"Bearer {token}"},
    )

    resp = await client.get(
        "/api/v1/dataset-uploads",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert len(resp.json()) >= 1


async def test_upload_status_transition(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_upload_prereqs(client, token)

    create_resp = await client.post(
        "/api/v1/dataset-uploads",
        json={"episode_id": episode_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    upload_id = create_resp.json()["id"]

    # pending -> uploading (valid)
    resp = await client.patch(
        f"/api/v1/dataset-uploads/{upload_id}",
        json={"status": "uploading"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "uploading"


async def test_upload_invalid_transition_409(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_upload_prereqs(client, token)

    create_resp = await client.post(
        "/api/v1/dataset-uploads",
        json={"episode_id": episode_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    upload_id = create_resp.json()["id"]

    # pending -> completed is not allowed (must go through uploading)
    resp = await client.patch(
        f"/api/v1/dataset-uploads/{upload_id}",
        json={"status": "completed"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 409


async def test_upload_summary(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = await _create_upload_prereqs(client, token)

    await client.post(
        "/api/v1/dataset-uploads",
        json={"episode_id": episode_id},
        headers={"Authorization": f"Bearer {token}"},
    )

    resp = await client.get(
        "/api/v1/dataset-uploads/summary",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "counts" in data
    assert isinstance(data["counts"], dict)


async def test_get_upload_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]

    resp = await client.get(
        "/api/v1/dataset-uploads/nonexistent-id",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404
