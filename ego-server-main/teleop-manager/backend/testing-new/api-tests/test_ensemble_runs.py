"""Ensemble runs router tests -- batch trigger, retry, list, summaries."""
import pytest
from unittest.mock import AsyncMock, Mock, patch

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

async def _make_completed_episode(episode_factory, db_session) -> dict:
    """Create an episode and set its status to 'completed' for batch trigger."""
    ep = await episode_factory()
    from sqlalchemy import update
    from core.models import Episode
    await db_session.execute(
        update(Episode).where(Episode.id == ep["id"]).values(status="completed")
    )
    await db_session.flush()
    return ep


# ---------------------------------------------------------------------------
# POST /api/v1/ensemble-runs/batch  (manager/admin only)
# ---------------------------------------------------------------------------


async def test_trigger_batch_success(
    client: AsyncClient, seeded_users: dict, episode_factory, db_session,
):
    ep = await _make_completed_episode(episode_factory, db_session)

    with patch(
        "core.ensemble.adapters.registry.get_enabled_adapters",
        return_value=[Mock(), Mock(), Mock()],
    ):
        with patch(
            "core.workflows.tasks.process_batch_task",
        ) as mock_task:
            mock_task.kiq = AsyncMock(return_value=Mock())
            resp = await client.post(
                "/api/v1/ensemble-runs/batch",
                json={"episode_ids": [ep["id"]]},
                headers=_auth(seeded_users["manager"]["token"]),
            )

    assert resp.status_code == 202
    data = resp.json()
    assert data["episode_count"] == 1
    assert len(data["run_ids"]) == 1
    assert "message" in data


async def test_trigger_batch_multiple_episodes(
    client: AsyncClient, seeded_users: dict, episode_factory, db_session,
):
    ep1 = await _make_completed_episode(episode_factory, db_session)
    ep2 = await _make_completed_episode(episode_factory, db_session)

    with patch(
        "core.ensemble.adapters.registry.get_enabled_adapters",
        return_value=[Mock(), Mock(), Mock()],
    ):
        with patch(
            "core.workflows.tasks.process_batch_task",
        ) as mock_task:
            mock_task.kiq = AsyncMock(return_value=Mock())
            resp = await client.post(
                "/api/v1/ensemble-runs/batch",
                json={"episode_ids": [ep1["id"], ep2["id"]]},
                headers=_auth(seeded_users["manager"]["token"]),
            )

    assert resp.status_code == 202
    data = resp.json()
    assert data["episode_count"] == 2
    assert len(data["run_ids"]) == 2


async def test_trigger_batch_admin_allowed(
    client: AsyncClient, seeded_users: dict, episode_factory, db_session,
):
    ep = await _make_completed_episode(episode_factory, db_session)

    with patch(
        "core.ensemble.adapters.registry.get_enabled_adapters",
        return_value=[Mock(), Mock(), Mock()],
    ):
        with patch(
            "core.workflows.tasks.process_batch_task",
        ) as mock_task:
            mock_task.kiq = AsyncMock(return_value=Mock())
            resp = await client.post(
                "/api/v1/ensemble-runs/batch",
                json={"episode_ids": [ep["id"]]},
                headers=_auth(seeded_users["admin"]["token"]),
            )

    assert resp.status_code == 202


async def test_trigger_batch_operator_forbidden(
    client: AsyncClient, seeded_users: dict, episode_factory, db_session,
):
    ep = await _make_completed_episode(episode_factory, db_session)
    resp = await client.post(
        "/api/v1/ensemble-runs/batch",
        json={"episode_ids": [ep["id"]]},
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_trigger_batch_unauthenticated(client: AsyncClient):
    resp = await client.post(
        "/api/v1/ensemble-runs/batch",
        json={"episode_ids": ["some-id"]},
    )
    assert resp.status_code == 401


async def test_trigger_batch_empty_episode_ids(
    client: AsyncClient, seeded_users: dict,
):
    resp = await client.post(
        "/api/v1/ensemble-runs/batch",
        json={"episode_ids": []},
        headers=_auth(seeded_users["manager"]["token"]),
    )
    assert resp.status_code == 422


async def test_trigger_batch_nonexistent_episode(
    client: AsyncClient, seeded_users: dict,
):
    with patch(
        "core.ensemble.adapters.registry.get_enabled_adapters",
        return_value=[Mock(), Mock(), Mock()],
    ):
        resp = await client.post(
            "/api/v1/ensemble-runs/batch",
            json={"episode_ids": ["nonexistent-id"]},
            headers=_auth(seeded_users["manager"]["token"]),
        )
    assert resp.status_code == 422
    assert "not found" in resp.json()["detail"].lower()


async def test_trigger_batch_not_completed_episode(
    client: AsyncClient, seeded_users: dict, episode_factory,
):
    """Episode exists but is not in 'completed' status."""
    ep = await episode_factory()  # default status is "recording"
    with patch(
        "core.ensemble.adapters.registry.get_enabled_adapters",
        return_value=[Mock(), Mock(), Mock()],
    ):
        resp = await client.post(
            "/api/v1/ensemble-runs/batch",
            json={"episode_ids": [ep["id"]]},
            headers=_auth(seeded_users["manager"]["token"]),
        )
    assert resp.status_code == 422
    assert "completed" in resp.json()["detail"].lower()


async def test_trigger_batch_insufficient_adapters(
    client: AsyncClient, seeded_users: dict, episode_factory, db_session,
):
    """Fewer than MIN_REQUIRED_ADAPTERS (2) configured returns 503."""
    ep = await _make_completed_episode(episode_factory, db_session)

    with patch(
        "core.ensemble.adapters.registry.get_enabled_adapters",
        return_value=[Mock()],  # only 1, need at least 2
    ):
        resp = await client.post(
            "/api/v1/ensemble-runs/batch",
            json={"episode_ids": [ep["id"]]},
            headers=_auth(seeded_users["manager"]["token"]),
        )

    assert resp.status_code == 503
    assert "2 VLM adapters" in resp.json()["detail"]


async def test_trigger_batch_dispatch_failure_still_creates_runs(
    client: AsyncClient, seeded_users: dict, episode_factory, db_session,
):
    """If taskiq dispatch fails, runs are still created with warning."""
    ep = await _make_completed_episode(episode_factory, db_session)

    with patch(
        "core.ensemble.adapters.registry.get_enabled_adapters",
        return_value=[Mock(), Mock(), Mock()],
    ):
        with patch(
            "core.workflows.tasks.process_batch_task",
        ) as mock_task:
            mock_task.kiq = AsyncMock(side_effect=RuntimeError("Redis down"))
            resp = await client.post(
                "/api/v1/ensemble-runs/batch",
                json={"episode_ids": [ep["id"]]},
                headers=_auth(seeded_users["manager"]["token"]),
            )

    assert resp.status_code == 202
    data = resp.json()
    assert len(data["run_ids"]) == 1
    assert "WARNING" in data["message"]


# ---------------------------------------------------------------------------
# POST /api/v1/ensemble-runs/{episode_id}/retry  (manager/admin only)
# ---------------------------------------------------------------------------


async def test_retry_unauthenticated(client: AsyncClient):
    resp = await client.post("/api/v1/ensemble-runs/some-ep-id/retry")
    assert resp.status_code == 401


async def test_retry_operator_forbidden(
    client: AsyncClient, seeded_users: dict,
):
    resp = await client.post(
        "/api/v1/ensemble-runs/some-ep-id/retry",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_retry_no_failed_run(
    client: AsyncClient, seeded_users: dict,
):
    resp = await client.post(
        "/api/v1/ensemble-runs/nonexistent-ep-id/retry",
        headers=_auth(seeded_users["manager"]["token"]),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /api/v1/ensemble-runs  (any auth)
# ---------------------------------------------------------------------------


async def test_list_runs_success(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/ensemble-runs",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


async def test_list_runs_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/ensemble-runs")
    assert resp.status_code == 401


async def test_list_runs_with_query_params(
    client: AsyncClient, seeded_users: dict,
):
    resp = await client.get(
        "/api/v1/ensemble-runs",
        params={"status": "pending", "limit": 10, "offset": 0},
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


# ---------------------------------------------------------------------------
# GET /api/v1/ensemble-runs/cost-summary  (any auth)
# ---------------------------------------------------------------------------


async def test_cost_summary_success(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/ensemble-runs/cost-summary",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "total_cost" in data
    assert "run_count" in data
    assert "per_adapter" in data
    assert "avg_cost_per_episode" in data


async def test_cost_summary_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/ensemble-runs/cost-summary")
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# GET /api/v1/ensemble-runs/status-summary  (any auth)
# ---------------------------------------------------------------------------


async def test_status_summary_success(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/ensemble-runs/status-summary",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "pending" in data
    assert "running" in data
    assert "completed" in data
    assert "failed" in data
    assert "total" in data


async def test_status_summary_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/ensemble-runs/status-summary")
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# GET /api/v1/ensemble-runs/episode/{episode_id}  (any auth)
# ---------------------------------------------------------------------------


async def test_runs_for_episode_success(
    client: AsyncClient, seeded_users: dict, episode_factory,
):
    ep = await episode_factory()
    resp = await client.get(
        f"/api/v1/ensemble-runs/episode/{ep['id']}",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


async def test_runs_for_episode_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/ensemble-runs/episode/some-id")
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# GET /api/v1/ensemble-runs/{run_id}  (any auth)
# ---------------------------------------------------------------------------


async def test_get_run_not_found(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/ensemble-runs/nonexistent-run-id",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 404


async def test_get_run_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/ensemble-runs/some-run-id")
    assert resp.status_code == 401


async def test_get_run_after_batch(
    client: AsyncClient, seeded_users: dict, episode_factory, db_session,
):
    """Create a run via batch trigger, then GET it by run_id."""
    ep = await _make_completed_episode(episode_factory, db_session)

    with patch(
        "core.ensemble.adapters.registry.get_enabled_adapters",
        return_value=[Mock(), Mock(), Mock()],
    ):
        with patch(
            "core.workflows.tasks.process_batch_task",
        ) as mock_task:
            mock_task.kiq = AsyncMock(return_value=Mock())
            batch_resp = await client.post(
                "/api/v1/ensemble-runs/batch",
                json={"episode_ids": [ep["id"]]},
                headers=_auth(seeded_users["manager"]["token"]),
            )

    assert batch_resp.status_code == 202
    run_id = batch_resp.json()["run_ids"][0]

    resp = await client.get(
        f"/api/v1/ensemble-runs/{run_id}",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == run_id
    assert data["episode_id"] == ep["id"]
    assert data["status"] == "pending"
