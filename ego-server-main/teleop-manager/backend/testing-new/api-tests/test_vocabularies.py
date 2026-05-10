"""Vocabularies router CRUD + task-vocabulary linking tests.

Covers all 9 vocabulary endpoints:
  Core CRUD: create, list, get, update, archive (delete)
  Task linking: link vocab to task, list task vocabs, unlink, merged labels
"""
import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


VALID_VOCAB_BODY = {
    "name": "Actions",
    "labels": [
        {"id": "pick", "name": "Pick"},
        {"id": "place", "name": "Place"},
    ],
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _create_vocab(
    client: AsyncClient, token: str, *, name: str | None = None
) -> dict:
    """Create a vocabulary via API and return the response dict."""
    body = {**VALID_VOCAB_BODY}
    if name:
        body["name"] = name
    resp = await client.post("/api/v1/vocabularies", json=body, headers=_auth(token))
    assert resp.status_code == 201, f"_create_vocab failed: {resp.text}"
    return resp.json()


# ===================================================================
# POST /api/v1/vocabularies
# ===================================================================


async def test_create_vocabulary_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    resp = await client.post(
        "/api/v1/vocabularies", json=VALID_VOCAB_BODY, headers=_auth(token)
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Actions"
    assert data["version"] == 1
    assert data["is_archived"] is False
    assert data["id"]
    # Labels should have auto-assigned colors
    assert len(data["labels"]) == 2
    assert data["labels"][0]["id"] == "pick"
    assert data["labels"][0]["name"] == "Pick"
    assert data["labels"][0]["color"]  # auto-assigned, non-empty


async def test_create_vocabulary_operator_forbidden(
    client: AsyncClient, seeded_users: dict
):
    resp = await client.post(
        "/api/v1/vocabularies",
        json=VALID_VOCAB_BODY,
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_create_vocabulary_unauthenticated(client: AsyncClient):
    resp = await client.post("/api/v1/vocabularies", json=VALID_VOCAB_BODY)
    assert resp.status_code in (401, 403)


async def test_create_vocabulary_invalid_body(
    client: AsyncClient, seeded_users: dict
):
    """Missing required name field should return 422."""
    token = seeded_users["manager"]["token"]
    resp = await client.post(
        "/api/v1/vocabularies", json={}, headers=_auth(token)
    )
    assert resp.status_code == 422


# ===================================================================
# GET /api/v1/vocabularies
# ===================================================================


async def test_list_vocabularies_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    await _create_vocab(client, token, name="list-test-vocab")

    resp = await client.get("/api/v1/vocabularies", headers=_auth(token))
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert any(v["name"] == "list-test-vocab" for v in data)


async def test_list_vocabularies_unauthenticated(client: AsyncClient):
    resp = await client.get("/api/v1/vocabularies")
    assert resp.status_code in (401, 403)


async def test_list_vocabularies_include_archived(
    client: AsyncClient, seeded_users: dict
):
    """Archived vocabularies should only appear when include_archived=true."""
    token = seeded_users["manager"]["token"]
    vocab = await _create_vocab(client, token, name="archive-filter-test")
    vocab_id = vocab["id"]

    # Archive it
    del_resp = await client.delete(
        f"/api/v1/vocabularies/{vocab_id}", headers=_auth(token)
    )
    assert del_resp.status_code == 204

    # Default list should NOT include it
    resp = await client.get("/api/v1/vocabularies", headers=_auth(token))
    assert resp.status_code == 200
    ids = [v["id"] for v in resp.json()]
    assert vocab_id not in ids

    # With include_archived=true it should appear
    resp = await client.get(
        "/api/v1/vocabularies?include_archived=true", headers=_auth(token)
    )
    assert resp.status_code == 200
    ids = [v["id"] for v in resp.json()]
    assert vocab_id in ids


# ===================================================================
# GET /api/v1/vocabularies/{vocabulary_id}
# ===================================================================


async def test_get_vocabulary_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    vocab = await _create_vocab(client, token, name="get-test-vocab")
    vocab_id = vocab["id"]

    resp = await client.get(
        f"/api/v1/vocabularies/{vocab_id}", headers=_auth(token)
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == vocab_id
    assert data["name"] == "get-test-vocab"
    assert data["version"] == 1


async def test_get_vocabulary_unauthenticated(
    client: AsyncClient, seeded_users: dict
):
    vocab = await _create_vocab(
        client, seeded_users["manager"]["token"], name="get-noauth"
    )
    resp = await client.get(f"/api/v1/vocabularies/{vocab['id']}")
    assert resp.status_code in (401, 403)


async def test_get_vocabulary_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    fake_id = str(uuid.uuid4())
    resp = await client.get(
        f"/api/v1/vocabularies/{fake_id}", headers=_auth(token)
    )
    assert resp.status_code == 404


# ===================================================================
# PATCH /api/v1/vocabularies/{vocabulary_id}
# ===================================================================


async def test_update_vocabulary_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    vocab = await _create_vocab(client, token, name="update-before")
    vocab_id = vocab["id"]
    original_version = vocab["version"]

    resp = await client.patch(
        f"/api/v1/vocabularies/{vocab_id}",
        json={"name": "update-after"},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "update-after"
    assert data["version"] == original_version + 1


async def test_update_vocabulary_labels_version_increments(
    client: AsyncClient, seeded_users: dict
):
    """Updating labels should also increment version and auto-assign colors."""
    token = seeded_users["manager"]["token"]
    vocab = await _create_vocab(client, token, name="label-update")
    vocab_id = vocab["id"]

    new_labels = [
        {"id": "grasp", "name": "Grasp"},
        {"id": "release", "name": "Release"},
        {"id": "move", "name": "Move"},
    ]
    resp = await client.patch(
        f"/api/v1/vocabularies/{vocab_id}",
        json={"labels": new_labels},
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["version"] == 2
    assert len(data["labels"]) == 3
    # Verify auto-assigned colors
    for label in data["labels"]:
        assert label["color"]  # each label should have a color


async def test_update_vocabulary_operator_forbidden(
    client: AsyncClient, seeded_users: dict
):
    vocab = await _create_vocab(
        client, seeded_users["manager"]["token"], name="update-forbidden"
    )
    resp = await client.patch(
        f"/api/v1/vocabularies/{vocab['id']}",
        json={"name": "nope"},
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_update_vocabulary_unauthenticated(
    client: AsyncClient, seeded_users: dict
):
    vocab = await _create_vocab(
        client, seeded_users["manager"]["token"], name="update-noauth"
    )
    resp = await client.patch(
        f"/api/v1/vocabularies/{vocab['id']}", json={"name": "nope"}
    )
    assert resp.status_code in (401, 403)


async def test_update_vocabulary_not_found(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    fake_id = str(uuid.uuid4())
    resp = await client.patch(
        f"/api/v1/vocabularies/{fake_id}",
        json={"name": "ghost"},
        headers=_auth(token),
    )
    assert resp.status_code == 404


# ===================================================================
# DELETE /api/v1/vocabularies/{vocabulary_id} (archive)
# ===================================================================


async def test_archive_vocabulary_success(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    vocab = await _create_vocab(client, token, name="archive-me")
    vocab_id = vocab["id"]

    resp = await client.delete(
        f"/api/v1/vocabularies/{vocab_id}", headers=_auth(token)
    )
    assert resp.status_code == 204

    # Verify it's archived
    get_resp = await client.get(
        f"/api/v1/vocabularies/{vocab_id}", headers=_auth(token)
    )
    assert get_resp.status_code == 200
    assert get_resp.json()["is_archived"] is True


async def test_archive_vocabulary_operator_forbidden(
    client: AsyncClient, seeded_users: dict
):
    vocab = await _create_vocab(
        client, seeded_users["manager"]["token"], name="archive-forbidden"
    )
    resp = await client.delete(
        f"/api/v1/vocabularies/{vocab['id']}",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_archive_vocabulary_unauthenticated(
    client: AsyncClient, seeded_users: dict
):
    vocab = await _create_vocab(
        client, seeded_users["manager"]["token"], name="archive-noauth"
    )
    resp = await client.delete(f"/api/v1/vocabularies/{vocab['id']}")
    assert resp.status_code in (401, 403)


async def test_archive_vocabulary_not_found(
    client: AsyncClient, seeded_users: dict
):
    token = seeded_users["manager"]["token"]
    fake_id = str(uuid.uuid4())
    resp = await client.delete(
        f"/api/v1/vocabularies/{fake_id}", headers=_auth(token)
    )
    assert resp.status_code == 404


# ===================================================================
# POST /api/v1/vocabularies/tasks/{task_id}/vocabularies (link)
# ===================================================================


async def test_link_vocabulary_to_task_success(
    client: AsyncClient, seeded_users: dict, task_factory
):
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="Link Test Task")
    vocab = await _create_vocab(client, token, name="link-test-vocab")

    resp = await client.post(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies",
        json={"task_id": task["id"], "vocabulary_id": vocab["id"]},
        headers=_auth(token),
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["task_id"] == task["id"]
    assert data["vocabulary_id"] == vocab["id"]
    assert data["vocabulary"]["name"] == "link-test-vocab"


async def test_link_vocabulary_to_task_operator_forbidden(
    client: AsyncClient, seeded_users: dict, task_factory
):
    task = await task_factory(name="Link Forbidden Task")
    vocab = await _create_vocab(
        client, seeded_users["manager"]["token"], name="link-forbidden-vocab"
    )

    resp = await client.post(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies",
        json={"task_id": task["id"], "vocabulary_id": vocab["id"]},
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


async def test_link_vocabulary_duplicate_conflict(
    client: AsyncClient, seeded_users: dict, task_factory
):
    """Linking the same vocabulary to the same task twice should return 409."""
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="Duplicate Link Task")
    vocab = await _create_vocab(client, token, name="dup-link-vocab")

    link_body = {"task_id": task["id"], "vocabulary_id": vocab["id"]}

    # First link should succeed
    resp1 = await client.post(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies",
        json=link_body,
        headers=_auth(token),
    )
    assert resp1.status_code == 201

    # Second link should conflict
    resp2 = await client.post(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies",
        json=link_body,
        headers=_auth(token),
    )
    assert resp2.status_code == 409


async def test_link_vocabulary_unauthenticated(
    client: AsyncClient, seeded_users: dict, task_factory
):
    task = await task_factory(name="Link Noauth Task")
    vocab = await _create_vocab(
        client, seeded_users["manager"]["token"], name="link-noauth-vocab"
    )

    resp = await client.post(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies",
        json={"task_id": task["id"], "vocabulary_id": vocab["id"]},
    )
    assert resp.status_code in (401, 403)


# ===================================================================
# GET /api/v1/vocabularies/tasks/{task_id}/vocabularies
# ===================================================================


async def test_list_task_vocabularies_success(
    client: AsyncClient, seeded_users: dict, task_factory
):
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="List Vocabs Task")
    vocab = await _create_vocab(client, token, name="listed-vocab")

    # Link vocab to task
    await client.post(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies",
        json={"task_id": task["id"], "vocabulary_id": vocab["id"]},
        headers=_auth(token),
    )

    resp = await client.get(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert len(data) >= 1
    assert any(tv["vocabulary_id"] == vocab["id"] for tv in data)
    # Should include full vocabulary data
    linked = [tv for tv in data if tv["vocabulary_id"] == vocab["id"]][0]
    assert linked["vocabulary"]["name"] == "listed-vocab"


async def test_list_task_vocabularies_unauthenticated(
    client: AsyncClient, seeded_users: dict, task_factory
):
    task = await task_factory(name="List Vocabs Noauth Task")
    resp = await client.get(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies"
    )
    assert resp.status_code in (401, 403)


# ===================================================================
# DELETE /api/v1/vocabularies/tasks/{task_id}/vocabularies/{vocabulary_id}
# ===================================================================


async def test_unlink_vocabulary_from_task_success(
    client: AsyncClient, seeded_users: dict, task_factory
):
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="Unlink Test Task")
    vocab = await _create_vocab(client, token, name="unlink-vocab")

    # Link first
    await client.post(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies",
        json={"task_id": task["id"], "vocabulary_id": vocab["id"]},
        headers=_auth(token),
    )

    # Unlink
    resp = await client.delete(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies/{vocab['id']}",
        headers=_auth(token),
    )
    assert resp.status_code == 204

    # Verify unlinked
    list_resp = await client.get(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies",
        headers=_auth(token),
    )
    assert resp.status_code == 204
    linked_ids = [tv["vocabulary_id"] for tv in list_resp.json()]
    assert vocab["id"] not in linked_ids


async def test_unlink_vocabulary_operator_forbidden(
    client: AsyncClient, seeded_users: dict, task_factory
):
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="Unlink Forbidden Task")
    vocab = await _create_vocab(client, token, name="unlink-forbidden-vocab")

    # Link first
    await client.post(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies",
        json={"task_id": task["id"], "vocabulary_id": vocab["id"]},
        headers=_auth(token),
    )

    # Operator tries to unlink
    resp = await client.delete(
        f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies/{vocab['id']}",
        headers=_auth(seeded_users["operator"]["token"]),
    )
    assert resp.status_code == 403


# ===================================================================
# GET /api/v1/vocabularies/tasks/{task_id}/labels (merged)
# ===================================================================


async def test_get_merged_task_labels_success(
    client: AsyncClient, seeded_users: dict, task_factory
):
    """Merged labels should contain labels from all linked vocabularies."""
    token = seeded_users["manager"]["token"]
    task = await task_factory(name="Merged Labels Task")

    # Create two vocabularies with different labels
    vocab1 = await _create_vocab(client, token, name="merged-vocab-1")
    resp2 = await client.post(
        "/api/v1/vocabularies",
        json={
            "name": "merged-vocab-2",
            "labels": [
                {"id": "open", "name": "Open"},
                {"id": "close", "name": "Close"},
            ],
        },
        headers=_auth(token),
    )
    assert resp2.status_code == 201
    vocab2 = resp2.json()

    # Link both vocabs to the task
    for vocab in (vocab1, vocab2):
        link_resp = await client.post(
            f"/api/v1/vocabularies/tasks/{task['id']}/vocabularies",
            json={"task_id": task["id"], "vocabulary_id": vocab["id"]},
            headers=_auth(token),
        )
        assert link_resp.status_code == 201

    # Get merged labels
    resp = await client.get(
        f"/api/v1/vocabularies/tasks/{task['id']}/labels",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    labels = resp.json()
    assert isinstance(labels, list)
    label_ids = {l["id"] for l in labels}
    # Should have labels from both vocabularies
    assert "pick" in label_ids
    assert "place" in label_ids
    assert "open" in label_ids
    assert "close" in label_ids


async def test_get_merged_task_labels_empty(
    client: AsyncClient, seeded_users: dict, task_factory
):
    """Task with no linked vocabularies should return empty label list."""
    token = seeded_users["operator"]["token"]
    task = await task_factory(name="Empty Labels Task")

    resp = await client.get(
        f"/api/v1/vocabularies/tasks/{task['id']}/labels",
        headers=_auth(token),
    )
    assert resp.status_code == 200
    assert resp.json() == []


async def test_get_merged_task_labels_unauthenticated(
    client: AsyncClient, seeded_users: dict, task_factory
):
    task = await task_factory(name="Labels Noauth Task")
    resp = await client.get(
        f"/api/v1/vocabularies/tasks/{task['id']}/labels"
    )
    assert resp.status_code in (401, 403)


# ---------------------------------------------------------------------------
# POST /api/v1/vocabularies/tasks/{task_id}/generate (vocabulary generation)
# ---------------------------------------------------------------------------


async def test_generate_vocabulary_success(
    client: AsyncClient, seeded_users: dict, task_factory, monkeypatch,
):
    """Successful generation (mock LLM) creates a vocabulary and links it."""
    from unittest.mock import AsyncMock

    task = await task_factory(name="Gen Vocab Task")
    token = seeded_users["manager"]["token"]

    fake_groups = [{"id": "g1", "name": "Contact", "order": 0}]
    fake_labels = [
        {"id": "l1", "name": "grasp", "color": "#FF0000", "order": 0},
        {"id": "l2", "name": "other", "color": "#00FF00", "order": 1},
    ]
    mock_gen = AsyncMock(return_value=(fake_groups, fake_labels))
    monkeypatch.setattr(
        "services.vocabularies.workflows.generate_task_vocabulary",
        mock_gen,
    )

    resp = await client.post(
        f"/api/v1/vocabularies/tasks/{task['id']}/generate",
        json={"max_labels": 10},
        headers=_auth(token),
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["task_id"] == task["id"]
    assert data["vocabulary_id"]
    assert data["vocabulary"]["labels"] is not None


async def test_generate_vocabulary_unauthenticated(
    client: AsyncClient, task_factory, seeded_users: dict,
):
    """Unauthenticated request gets 401/403."""
    task = await task_factory(name="Gen Vocab Noauth")
    resp = await client.post(
        f"/api/v1/vocabularies/tasks/{task['id']}/generate",
        json={},
    )
    assert resp.status_code in (401, 403)


async def test_generate_vocabulary_operator_forbidden(
    client: AsyncClient, seeded_users: dict, task_factory,
):
    """Operators cannot generate vocabularies (requires manager/admin)."""
    task = await task_factory(name="Gen Vocab OpForbid")
    token = seeded_users["operator"]["token"]
    resp = await client.post(
        f"/api/v1/vocabularies/tasks/{task['id']}/generate",
        json={},
        headers=_auth(token),
    )
    assert resp.status_code == 403
