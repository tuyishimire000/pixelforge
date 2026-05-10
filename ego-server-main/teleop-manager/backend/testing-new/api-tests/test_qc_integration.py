"""QC integration tests: reviewer pool replacement, distribution edge cases,
assignment config backward compatibility, and operator permission checks.

Supplements test_qc_assignments.py with non-overlapping scenarios.
"""
import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _setup_qc_review_task(client: AsyncClient, manager_token: str, operator_id: str) -> dict:
    """Create source + qc_review task with episodes and QC results."""
    # 1. Source task
    resp = await client.post(
        "/api/v1/tasks",
        json={"name": f"QCInt-Source-{uuid.uuid4().hex[:6]}", "task_type": "data_collection"},
        headers=_auth(manager_token),
    )
    assert resp.status_code == 201, resp.text
    source_task_id = resp.json()["id"]

    # 2. Collection
    resp = await client.post(
        "/api/v1/collections",
        json={"task_id": source_task_id, "target_episodes": 5},
        headers=_auth(manager_token),
    )
    assert resp.status_code == 201, resp.text
    source_coll_id = resp.json()["id"]

    # 3. Assign operator
    await client.post(
        f"/api/v1/collections/{source_coll_id}/operators",
        json={"operator_ids": [operator_id]},
        headers=_auth(manager_token),
    )

    # 4. Episodes + QC results
    episode_ids = []
    for i in range(3):
        resp = await client.post(
            "/api/v1/episodes",
            json={"collection_id": source_coll_id, "episode_index": i, "operator_id": operator_id},
            headers=_auth(manager_token),
        )
        assert resp.status_code == 201
        ep_id = resp.json()["id"]
        episode_ids.append(ep_id)

        resp = await client.post(
            "/api/v1/qc",
            json={"episode_id": ep_id, "status": "pending"},
            headers=_auth(manager_token),
        )
        qc_id = resp.json()["id"]
        await client.patch(
            f"/api/v1/qc/{qc_id}",
            json={"status": "needs_review"},
            headers=_auth(manager_token),
        )

    # 5. QC review task
    resp = await client.post(
        "/api/v1/tasks",
        json={
            "name": f"QCInt-Review-{uuid.uuid4().hex[:6]}",
            "task_type": "qc_review",
            "qc_config": {
                "source_task_ids": [source_task_id],
                "qc_filter": "unreviewed",
            },
        },
        headers=_auth(manager_token),
    )
    assert resp.status_code == 201
    qc_task_id = resp.json()["id"]

    return {
        "source_task_id": source_task_id,
        "qc_task_id": qc_task_id,
        "episode_ids": episode_ids,
    }


# ---------------------------------------------------------------------------
# Replace QC reviewers (PUT replaces the entire pool)
# ---------------------------------------------------------------------------


async def test_replace_qc_reviewers(client: AsyncClient, seeded_users: dict):
    """PUT /reviewers replaces the entire reviewer pool."""
    mgr = seeded_users["manager"]
    op = seeded_users["operator"]
    admin = seeded_users["admin"]

    setup = await _setup_qc_review_task(client, mgr["token"], op["id"])
    task_id = setup["qc_task_id"]

    # Set initial (two reviewers)
    await client.put(
        f"/api/v1/tasks/{task_id}/reviewers",
        json={"reviewer_ids": [op["id"], admin["id"]]},
        headers=_auth(mgr["token"]),
    )

    # Replace with just one
    await client.put(
        f"/api/v1/tasks/{task_id}/reviewers",
        json={"reviewer_ids": [admin["id"]]},
        headers=_auth(mgr["token"]),
    )

    resp = await client.get(
        f"/api/v1/tasks/{task_id}/reviewers",
        headers=_auth(mgr["token"]),
    )
    assert resp.status_code == 200
    reviewers = resp.json()["reviewers"]
    assert len(reviewers) == 1
    assert reviewers[0]["id"] == admin["id"]


# ---------------------------------------------------------------------------
# Distribute with reviewers but no unassigned results
# ---------------------------------------------------------------------------


async def test_distribute_qc_reviews_no_unassigned(client: AsyncClient, seeded_users: dict):
    """Distribute with reviewers but no unassigned QC results returns 0."""
    mgr = seeded_users["manager"]
    admin = seeded_users["admin"]
    op = seeded_users["operator"]

    setup = await _setup_qc_review_task(client, mgr["token"], op["id"])
    task_id = setup["qc_task_id"]

    # Add reviewer
    await client.put(
        f"/api/v1/tasks/{task_id}/reviewers",
        json={"reviewer_ids": [admin["id"]]},
        headers=_auth(mgr["token"]),
    )

    # Distribute once to assign everything
    await client.post(
        f"/api/v1/tasks/{task_id}/distribute-qc",
        headers=_auth(mgr["token"]),
    )

    # Distribute again — should have nothing left to distribute
    resp = await client.post(
        f"/api/v1/tasks/{task_id}/distribute-qc",
        headers=_auth(mgr["token"]),
    )
    assert resp.status_code == 200
    assert resp.json()["total_distributed"] == 0


# ---------------------------------------------------------------------------
# Operator permission checks
# ---------------------------------------------------------------------------


async def test_operator_cannot_set_qc_reviewers(client: AsyncClient, seeded_users: dict):
    """Operators can't modify the reviewer pool."""
    mgr = seeded_users["manager"]
    op = seeded_users["operator"]

    setup = await _setup_qc_review_task(client, mgr["token"], op["id"])
    task_id = setup["qc_task_id"]

    resp = await client.put(
        f"/api/v1/tasks/{task_id}/reviewers",
        json={"reviewer_ids": [op["id"]]},
        headers=_auth(op["token"]),
    )
    assert resp.status_code == 403


async def test_operator_cannot_distribute_qc(client: AsyncClient, seeded_users: dict):
    """Operators can't trigger QC distribution."""
    mgr = seeded_users["manager"]
    op = seeded_users["operator"]

    setup = await _setup_qc_review_task(client, mgr["token"], op["id"])
    task_id = setup["qc_task_id"]

    resp = await client.post(
        f"/api/v1/tasks/{task_id}/distribute-qc",
        headers=_auth(op["token"]),
    )
    assert resp.status_code == 403
