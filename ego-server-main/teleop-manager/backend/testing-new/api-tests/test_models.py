"""Models router CRUD tests (create, list, get, update, delete).

Covers the 5 general-purpose endpoints. The 6th endpoint
(GET /api/v1/models/for-station/{station_id}) is already covered
by test_models_for_station.py.
"""
import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


VALID_MODEL_BODY = {
    "name": "SmolVLA-v1",
    "model_type": "smolvla",
    "checkpoint_source": "huggingface",
    "hf_repo_id": "test-org/smolvla-v1",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _create_model(
    client: AsyncClient, token: str, *, name: str | None = None
) -> dict:
    """Create a model via API and return the response dict."""
    body = {**VALID_MODEL_BODY}
    if name:
        body["name"] = name
        body["hf_repo_id"] = f"test-org/{name}"
    resp = await client.post("/api/v1/models", json=body, headers=_auth(token))
    assert resp.status_code == 201, f"_create_model failed: {resp.text}"
    return resp.json()


# ===================================================================
# POST /api/v1/models
# ===================================================================


async def test_create_model_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.post(
        "/api/v1/models", json=VALID_MODEL_BODY, headers=_auth(token)
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "SmolVLA-v1"
    assert data["model_type"] == "smolvla"
    assert data["checkpoint_source"] == "huggingface"
    assert data["hf_repo_id"] == "test-org/smolvla-v1"
    assert data["id"]
    assert data["is_active"] is True


async def test_create_model_unauthenticated(client: AsyncClient):
    resp = await client.post("/api/v1/models", json=VALID_MODEL_BODY)
    assert resp.status_code in (401, 403)


async def test_create_model_invalid_body_empty(
    client: AsyncClient, seeded_users: dict
):
    token = seeded_users["manager"]["token"]
    resp = await client.post("/api/v1/models", json={}, headers=_auth(token))
    assert resp.status_code == 422


async def test_create_model_invalid_hf_without_repo(
    client: AsyncClient, seeded_users: dict
):
    """checkpoint_source=huggingface without hf_repo_id should fail validation."""
    token = seeded_users["manager"]["token"]
    resp = await client.post(
        "/api/v1/models",
        json={
            "name": "Bad Model",
            "model_type": "smolvla",
            "checkpoint_source": "huggingface",
            # hf_repo_id missing
        },
        headers=_auth(token),
    )
    assert resp.status_code == 422


# ===================================================================
# GET /api/v1/models
# ===================================================================


async def test_list_models_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    # Create a model first
    await _create_model(client, seeded_users["manager"]["token"], name="list-test")

    resp = await client.get("/api/v1/models", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert any(m["name"] == "list-test" for m in data)


async def test_list_models_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/models")
    assert resp.status_code in (401, 403)


async def test_list_models_include_inactive(
    client: AsyncClient, seeded_users: dict
):
    """Soft-deleted models should only appear when include_inactive=true."""
    token = seeded_users["manager"]["token"]
    model = await _create_model(client, token, name="inactive-filter-test")
    model_id = model["id"]

    # Soft-delete the model
    del_resp = await client.delete(
        f"/api/v1/models/{model_id}", headers=_auth(token)
    )
    assert del_resp.status_code == 204

    # Default list should NOT include it
    resp = await client.get("/api/v1/models", headers=_auth(token))
    assert resp.status_code == 200
    ids = [m["id"] for m in resp.json()]
    assert model_id not in ids

    # With include_inactive=true it should appear
    resp = await client.get(
        "/api/v1/models?include_inactive=true", headers=_auth(token)
    )
    assert resp.status_code == 200
    ids = [m["id"] for m in resp.json()]
    assert model_id in ids


# ===================================================================
# GET /api/v1/models/{model_id}
# ===================================================================


async def test_get_model_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    model = await _create_model(
        client, seeded_users["manager"]["token"], name="get-test"
    )
    model_id = model["id"]

    resp = await client.get(f"/api/v1/models/{model_id}", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == model_id
    assert data["name"] == "get-test"
    assert data["model_type"] == "smolvla"


async def test_get_model_unauthenticated(client: AsyncClient, seeded_users: dict):
    model = await _create_model(
        client, seeded_users["manager"]["token"], name="get-noauth"
    )
    resp = await client.get(f"/api/v1/models/{model['id']}")
    assert resp.status_code in (401, 403)


async def test_get_model_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    fake_id = str(uuid.uuid4())
    resp = await client.get(f"/api/v1/models/{fake_id}", headers=_auth(token))
    assert resp.status_code == 404


# ===================================================================
# PATCH /api/v1/models/{model_id}
# ===================================================================


async def test_update_model_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    model = await _create_model(client, token, name="update-before")
    model_id = model["id"]

    resp = await client.patch(
        f"/api/v1/models/{model_id}",
        json={"name": "update-after"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "update-after"
    assert data["id"] == model_id


async def test_update_model_operator_forbidden(
    client: AsyncClient, seeded_users: dict
):
    model = await _create_model(
        client, seeded_users["manager"]["token"], name="update-forbidden"
    )
    resp = await client.patch(
        f"/api/v1/models/{model['id']}",
        json={"name": "nope"},
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_update_model_unauthenticated(
    client: AsyncClient, seeded_users: dict
):
    model = await _create_model(
        client, seeded_users["manager"]["token"], name="update-noauth"
    )
    resp = await client.patch(
        f"/api/v1/models/{model['id']}", json={"name": "nope"}
    )
    assert resp.status_code in (401, 403)


async def test_update_model_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    fake_id = str(uuid.uuid4())
    resp = await client.patch(
        f"/api/v1/models/{fake_id}",
        json={"name": "ghost"},
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ===================================================================
# DELETE /api/v1/models/{model_id}
# ===================================================================


async def test_delete_model_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    model = await _create_model(client, token, name="delete-me")
    model_id = model["id"]

    resp = await client.delete(f"/api/v1/models/{model_id}", headers=_auth(token))
    assert resp.status_code == 204

    # Verify it no longer appears in default list
    list_resp = await client.get("/api/v1/models", headers=_auth(token))
    ids = [m["id"] for m in list_resp.json()]
    assert model_id not in ids

    # But does appear with include_inactive
    list_resp = await client.get(
        "/api/v1/models?include_inactive=true", headers=_auth(token)
    )
    found = [m for m in list_resp.json() if m["id"] == model_id]
    assert len(found) == 1
    assert found[0]["is_active"] is False


async def test_delete_model_operator_forbidden(
    client: AsyncClient, seeded_users: dict
):
    model = await _create_model(
        client, seeded_users["manager"]["token"], name="delete-forbidden"
    )
    resp = await client.delete(
        f"/api/v1/models/{model['id']}",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_delete_model_unauthenticated(
    client: AsyncClient, seeded_users: dict
):
    model = await _create_model(
        client, seeded_users["manager"]["token"], name="delete-noauth"
    )
    resp = await client.delete(f"/api/v1/models/{model['id']}")
    assert resp.status_code in (401, 403)


async def test_delete_model_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    fake_id = str(uuid.uuid4())
    resp = await client.delete(f"/api/v1/models/{fake_id}", headers=_auth(token))
    assert resp.status_code == 404
