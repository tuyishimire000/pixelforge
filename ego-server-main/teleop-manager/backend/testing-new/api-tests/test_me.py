"""Me router tests -- stats, assignments, episodes, QC."""
import pytest
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Auth helper
# ---------------------------------------------------------------------------

def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _assign_operator_to_collection(
    client: AsyncClient, seeded_users: dict, collection_id: str,
) -> None:
    """Assign the seeded operator to a collection via the collections API."""
    operator_id = seeded_users["operator"]["id"]
    resp = await client.post(
        f"/api/v1/collections/{collection_id}/operators",
        json={"operator_ids": [operator_id]},
        headers=_auth(seeded_users["manager"]["token"]),
    )
    assert resp.status_code == 200, f"assign operator failed: {resp.text}"


async def _create_assigned_collection(
    client: AsyncClient, seeded_users: dict, collection_factory, db_session,
) -> dict:
    """Create a collection, assign the operator, and set status to 'assigned'."""
    col = await collection_factory()

    # Assign operator
    await _assign_operator_to_collection(client, seeded_users, col["id"])

    # Transition to assigned
    resp = await client.patch(
        f"/api/v1/collections/{col['id']}",
        json={"status": "assigned"},
        headers=_auth(seeded_users["manager"]["token"]),
    )
    assert resp.status_code == 200, f"transition to assigned failed: {resp.text}"

    return col


# ===========================================================================
# GET /api/v1/me/stats
# ===========================================================================


async def test_stats_success(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/me/stats",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "episodes" in data
    assert "duration" in data
    assert "qc" in data
    assert "assignments" in data
    # Keys within episodes
    assert "total" in data["episodes"]
    assert "today" in data["episodes"]
    assert "this_week" in data["episodes"]


async def test_stats_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/me/stats")
    assert resp.status_code == 401


# ===========================================================================
# GET /api/v1/me/assignments
# ===========================================================================


async def test_assignments_empty(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/me/assignments",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


async def test_assignments_with_collection(
    client: AsyncClient, seeded_users: dict, collection_factory, db_session,
):
    col = await _create_assigned_collection(
        client, seeded_users, collection_factory, db_session,
    )
    resp = await client.get(
        "/api/v1/me/assignments",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    ids = [a["id"] for a in data]
    assert col["id"] in ids


async def test_assignments_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/me/assignments")
    assert resp.status_code == 401


# ===========================================================================
# GET /api/v1/me/episodes
# ===========================================================================


async def test_episodes_empty(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/me/episodes",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


async def test_episodes_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/me/episodes")
    assert resp.status_code == 401


async def test_episodes_with_limit_offset(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/me/episodes",
        params={"limit": 10, "offset": 0},
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


# ===========================================================================
# GET /api/v1/me/episodes/{episode_id}/qc
# ===========================================================================


async def test_episode_qc_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/me/episodes/nonexistent-id/qc")
    assert resp.status_code == 401


async def test_episode_qc_not_found(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/me/episodes/nonexistent-id/qc",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 404


# ===========================================================================
# GET /api/v1/me/qc-assignments
# ===========================================================================


async def test_qc_assignments_empty(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/me/qc-assignments",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


async def test_qc_assignments_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/me/qc-assignments")
    assert resp.status_code == 401


# ===========================================================================
# GET /api/v1/me/qc-feedback
# ===========================================================================


async def test_qc_feedback_empty(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/me/qc-feedback",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "summary" in data
    assert "feedback" in data


async def test_qc_feedback_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/me/qc-feedback")
    assert resp.status_code == 401


async def test_qc_feedback_with_limit(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/me/qc-feedback",
        params={"limit": 5},
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "summary" in data
    assert "feedback" in data


# ===========================================================================
# Assignment Lifecycle: start -> pause -> resume -> complete
# ===========================================================================


async def test_assignment_start_success(
    client: AsyncClient, seeded_users: dict, collection_factory, db_session,
):
    col = await _create_assigned_collection(
        client, seeded_users, collection_factory, db_session,
    )
    resp = await client.post(
        f"/api/v1/me/assignments/{col['id']}/start",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "in_progress"


async def test_assignment_start_unauthenticated(client: AsyncClient):
    resp = await client.post("/api/v1/me/assignments/some-id/start")
    assert resp.status_code == 401


async def test_assignment_start_not_found(client: AsyncClient, seeded_users: dict):
    resp = await client.post(
        "/api/v1/me/assignments/nonexistent-id/start",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 404


async def test_assignment_pause_success(
    client: AsyncClient, seeded_users: dict, collection_factory, db_session,
):
    col = await _create_assigned_collection(
        client, seeded_users, collection_factory, db_session,
    )
    # Start first
    resp = await client.post(
        f"/api/v1/me/assignments/{col['id']}/start",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200

    # Now pause
    resp = await client.post(
        f"/api/v1/me/assignments/{col['id']}/pause",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "paused"


async def test_assignment_pause_unauthenticated(client: AsyncClient):
    resp = await client.post("/api/v1/me/assignments/some-id/pause")
    assert resp.status_code == 401


async def test_assignment_resume_success(
    client: AsyncClient, seeded_users: dict, collection_factory, db_session,
):
    col = await _create_assigned_collection(
        client, seeded_users, collection_factory, db_session,
    )
    # Start -> Pause
    await client.post(
        f"/api/v1/me/assignments/{col['id']}/start",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    await client.post(
        f"/api/v1/me/assignments/{col['id']}/pause",
        headers=_auth(seeded_users["operator"]["token"]),
    )

    # Resume
    resp = await client.post(
        f"/api/v1/me/assignments/{col['id']}/resume",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "in_progress"


async def test_assignment_resume_unauthenticated(client: AsyncClient):
    resp = await client.post("/api/v1/me/assignments/some-id/resume")
    assert resp.status_code == 401


async def test_assignment_complete_success(
    client: AsyncClient, seeded_users: dict, collection_factory, db_session,
):
    col = await _create_assigned_collection(
        client, seeded_users, collection_factory, db_session,
    )
    # Start
    await client.post(
        f"/api/v1/me/assignments/{col['id']}/start",
        headers=_auth(seeded_users["operator"]["token"]),
    )

    # Complete -- mock trigger_collection_qc to avoid S3 calls
    with patch(
        "core.domains.episode.lifecycle.trigger_collection_qc",
        new_callable=AsyncMock,
    ):
        resp = await client.post(
            f"/api/v1/me/assignments/{col['id']}/complete",
            headers=_auth(seeded_users["operator"]["token"]),
        )
    assert resp.status_code == 200
    assert resp.json()["status"] == "completed"


async def test_assignment_complete_unauthenticated(client: AsyncClient):
    resp = await client.post("/api/v1/me/assignments/some-id/complete")
    assert resp.status_code == 401


async def test_assignment_full_lifecycle(
    client: AsyncClient, seeded_users: dict, collection_factory, db_session,
):
    """Full lifecycle: start -> pause -> resume -> complete."""
    col = await _create_assigned_collection(
        client, seeded_users, collection_factory, db_session,
    )
    op_token = seeded_users["operator"]["token"]

    # Start
    resp = await client.post(
        f"/api/v1/me/assignments/{col['id']}/start",
        headers=_auth(op_token),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "in_progress"

    # Pause
    resp = await client.post(
        f"/api/v1/me/assignments/{col['id']}/pause",
        headers=_auth(op_token),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "paused"

    # Resume
    resp = await client.post(
        f"/api/v1/me/assignments/{col['id']}/resume",
        headers=_auth(op_token),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "in_progress"

    # Complete
    with patch(
        "core.domains.episode.lifecycle.trigger_collection_qc",
        new_callable=AsyncMock,
    ):
        resp = await client.post(
            f"/api/v1/me/assignments/{col['id']}/complete",
            headers=_auth(op_token),
        )
    assert resp.status_code == 200
    assert resp.json()["status"] == "completed"


async def test_assignment_start_wrong_status_returns_409(
    client: AsyncClient, seeded_users: dict, collection_factory, db_session,
):
    """Cannot start a collection that is not in 'assigned' status."""
    col = await _create_assigned_collection(
        client, seeded_users, collection_factory, db_session,
    )
    op_token = seeded_users["operator"]["token"]

    # Start once (now in_progress)
    resp = await client.post(
        f"/api/v1/me/assignments/{col['id']}/start",
        headers=_auth(op_token),
    )
    assert resp.status_code == 200

    # Start again should 409 (already in_progress, not assigned)
    resp = await client.post(
        f"/api/v1/me/assignments/{col['id']}/start",
        headers=_auth(op_token),
    )
    assert resp.status_code == 409


