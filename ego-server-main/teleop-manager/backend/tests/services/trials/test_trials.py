"""Trial endpoint tests -- condition-based scoring."""
import json
import pytest
from httpx import AsyncClient
from pathlib import Path

pytestmark = pytest.mark.asyncio

# Navigate from tests/services/trials/ up to backend/, then into scripts/seed/
TEMPLATES_PATH = Path(__file__).resolve().parent.parent.parent.parent / "scripts" / "seed" / "eval_templates.json"


def _load_template(name: str) -> dict:
    return json.loads(TEMPLATES_PATH.read_text())[name]


async def _create_trial_prereqs(client: AsyncClient, token: str) -> str:
    """Create a task and collection; return collection_id."""
    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Trial test task"},
        headers={"Authorization": f"Bearer {token}"},
    )
    task_id = task_resp.json()["id"]

    col_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 5},
        headers={"Authorization": f"Bearer {token}"},
    )
    return col_resp.json()["id"]


async def _create_eval_task_and_collection(
    client: AsyncClient, token: str, template_name: str = "pick_and_place"
) -> tuple[str, str]:
    """Create a model_eval task with eval_criteria and a collection. Return (task_id, collection_id)."""
    template = _load_template(template_name)
    task_resp = await client.post(
        "/api/v1/tasks",
        json={
            "name": f"Eval test -- {template_name}",
            "task_type": "model_eval",
            "eval_criteria": template,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert task_resp.status_code == 201, task_resp.text
    task_id = task_resp.json()["id"]

    col_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 10},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert col_resp.status_code == 201, col_resp.text
    return task_id, col_resp.json()["id"]


async def test_patch_trial_result(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    col_id = await _create_trial_prereqs(client, token)

    create_resp = await client.post(
        "/api/v1/trials",
        json={"collection_id": col_id, "trial_index": 0},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert create_resp.status_code == 201
    trial_id = create_resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/trials/{trial_id}",
        json={"result": "success", "duration_secs": 120.5},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["result"] == "success"
    assert data["duration_secs"] == 120.5


async def test_patch_trial_intervention_data(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    col_id = await _create_trial_prereqs(client, token)

    create_resp = await client.post(
        "/api/v1/trials",
        json={"collection_id": col_id, "trial_index": 1},
        headers={"Authorization": f"Bearer {token}"},
    )
    trial_id = create_resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/trials/{trial_id}",
        json={
            "intervention_count": 3,
            "intervention_events": {"events": [{"t": 1.0}, {"t": 2.5}, {"t": 4.0}]},
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["intervention_count"] == 3
    assert data["intervention_events"]["events"][0]["t"] == 1.0


async def test_patch_trial_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]

    resp = await client.patch(
        "/api/v1/trials/nonexistent-id",
        json={"result": "success"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


async def test_patch_trial_partial_update(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    col_id = await _create_trial_prereqs(client, token)

    create_resp = await client.post(
        "/api/v1/trials",
        json={"collection_id": col_id, "trial_index": 2, "notes": "initial"},
        headers={"Authorization": f"Bearer {token}"},
    )
    trial_id = create_resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/trials/{trial_id}",
        json={"notes": "updated"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["notes"] == "updated"
    assert data["trial_index"] == 2
    assert data["collection_id"] == col_id


# --------------------------------------------------------------------------
# Condition-based scoring tests
# --------------------------------------------------------------------------


async def test_auto_derive_all_pass(client: AsyncClient, seeded_users: dict):
    """All required conditions pass -> success, progress 1.0."""
    token = seeded_users["manager"]["token"]
    _task_id, col_id = await _create_eval_task_and_collection(client, token)

    create_resp = await client.post(
        "/api/v1/trials",
        json={"collection_id": col_id, "trial_index": 1},
        headers={"Authorization": f"Bearer {token}"},
    )
    trial_id = create_resp.json()["id"]

    # All 3 required conditions pass (grasp, lift, place)
    resp = await client.patch(
        f"/api/v1/trials/{trial_id}",
        json={
            "metrics": {
                "conditions": {
                    "grasp": {"value": True, "label": "Object grasped"},
                    "lift": {"value": True, "label": "Object lifted"},
                    "place": {"value": True, "label": "Object placed in target zone"},
                    "failure_mode": {"value": "none", "label": "Failure mode"},
                    "grasp_attempts": {"value": 1, "label": "Grasp attempts"},
                }
            },
            "duration_secs": 25.0,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["result"] == "success"
    assert data["progress"] == 1.0


async def test_auto_derive_partial_pass(client: AsyncClient, seeded_users: dict):
    """2/3 required conditions pass -> failure, progress ~0.667."""
    token = seeded_users["manager"]["token"]
    _task_id, col_id = await _create_eval_task_and_collection(client, token)

    create_resp = await client.post(
        "/api/v1/trials",
        json={"collection_id": col_id, "trial_index": 1},
        headers={"Authorization": f"Bearer {token}"},
    )
    trial_id = create_resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/trials/{trial_id}",
        json={
            "metrics": {
                "conditions": {
                    "grasp": {"value": True, "label": "Object grasped"},
                    "lift": {"value": True, "label": "Object lifted"},
                    "place": {"value": False, "label": "Object placed in target zone"},
                    "failure_mode": {"value": "dropped_object", "label": "Failure mode"},
                }
            },
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["result"] == "failure"
    assert abs(data["progress"] - 2.0 / 3.0) < 0.01


async def test_auto_derive_zero_pass(client: AsyncClient, seeded_users: dict):
    """0/3 required conditions pass -> failure, progress 0.0."""
    token = seeded_users["manager"]["token"]
    _task_id, col_id = await _create_eval_task_and_collection(client, token)

    create_resp = await client.post(
        "/api/v1/trials",
        json={"collection_id": col_id, "trial_index": 1},
        headers={"Authorization": f"Bearer {token}"},
    )
    trial_id = create_resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/trials/{trial_id}",
        json={
            "metrics": {
                "conditions": {
                    "grasp": {"value": False},
                    "lift": {"value": False},
                    "place": {"value": False},
                }
            },
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["result"] == "failure"
    assert data["progress"] == 0.0


async def test_no_auto_derive_without_eval_criteria(client: AsyncClient, seeded_users: dict):
    """data_collection task -- no auto-derive, result stays as sent."""
    token = seeded_users["manager"]["token"]
    col_id = await _create_trial_prereqs(client, token)  # data_collection task

    create_resp = await client.post(
        "/api/v1/trials",
        json={"collection_id": col_id, "trial_index": 1},
        headers={"Authorization": f"Bearer {token}"},
    )
    trial_id = create_resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/trials/{trial_id}",
        json={
            "result": "failure",
            "metrics": {"conditions": {"some_key": {"value": True}}},
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    # Result stays as sent (failure), not overridden
    assert data["result"] == "failure"
    assert data["progress"] is None


async def test_eval_criteria_validation_on_task(client: AsyncClient, seeded_users: dict):
    """model_eval task with invalid eval_criteria returns 422."""
    token = seeded_users["manager"]["token"]

    # Missing conditions
    resp = await client.post(
        "/api/v1/tasks",
        json={
            "name": "Bad eval task",
            "task_type": "model_eval",
            "eval_criteria": {"schema_version": 2, "conditions": []},
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422


async def test_eval_criteria_validation_accepts_valid(client: AsyncClient, seeded_users: dict):
    """model_eval task with valid template eval_criteria returns 201."""
    token = seeded_users["manager"]["token"]
    template = _load_template("insertion")

    resp = await client.post(
        "/api/v1/tasks",
        json={
            "name": "Good eval task",
            "task_type": "model_eval",
            "eval_criteria": template,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["eval_criteria"]["schema_version"] == 2
    assert len(data["eval_criteria"]["conditions"]) == 6
