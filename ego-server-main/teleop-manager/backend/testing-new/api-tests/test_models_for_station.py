"""Tests for GET /api/v1/models/for-station/{station_id} VRAM filtering."""
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models import Station

pytestmark = pytest.mark.asyncio


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _create_station(
    client: AsyncClient,
    ed25519_keypair: dict,
    db_session: AsyncSession,
    *,
    gpu_info: dict | None = None,
) -> str:
    """Register a station and return its ID."""
    resp = await client.post("/api/v1/stations/register", json={
        "name": f"GPU-Test-{uuid.uuid4().hex[:6]}",
        "public_key_ed25519": ed25519_keypair["public_key_b64"],
        "hardware_fingerprint": uuid.uuid4().hex,
        "station_type": "single_arm",
    })
    assert resp.status_code == 201
    station_id = resp.json()["id"]

    # Set gpu_info directly via DB since there's no PATCH endpoint for it
    if gpu_info is not None:
        result = await db_session.execute(select(Station).where(Station.id == station_id))
        station = result.scalar_one()
        station.gpu_info = gpu_info
        await db_session.commit()

    return station_id


async def _create_model(client: AsyncClient, token: str, *, min_vram_mb: int | None = None, name: str | None = None) -> dict:
    """Create a model and return its response dict."""
    resp = await client.post("/api/v1/models", json={
        "name": name or f"model-{uuid.uuid4().hex[:6]}",
        "model_type": "openpi",
        "checkpoint_source": "huggingface",
        "hf_repo_id": f"test-org/{name or uuid.uuid4().hex[:6]}",
        "min_vram_mb": min_vram_mb,
    }, headers=_auth(token))
    assert resp.status_code == 201
    return resp.json()


# ── Station with GPU (16 GB VRAM) ──────────────────────────────────────

async def test_station_with_gpu_gets_compatible_models(client: AsyncClient, seeded_users: dict, ed25519_keypair: dict, db_session: AsyncSession):
    """Station with 16 GB VRAM should see models that require <=16 GB and GPU-agnostic models."""
    token = seeded_users["admin"]["token"]

    station_id = await _create_station(client, ed25519_keypair, db_session, gpu_info={
        "available": True,
        "vram_total_mb": 16384,  # 16 GB
        "gpu_name": "NVIDIA RTX 4080",
    })

    # Create models with various VRAM requirements
    m_no_vram = await _create_model(client, token, min_vram_mb=None, name="no-vram-req")
    m_8gb = await _create_model(client, token, min_vram_mb=8192, name="needs-8gb")
    m_16gb = await _create_model(client, token, min_vram_mb=16384, name="needs-16gb")
    m_24gb = await _create_model(client, token, min_vram_mb=24576, name="needs-24gb")

    resp = await client.get(f"/api/v1/models/for-station/{station_id}", headers=_auth(token))
    assert resp.status_code == 200

    returned_ids = {m["id"] for m in resp.json()}

    # Should include: no VRAM requirement, 8 GB, 16 GB (exactly fits)
    assert m_no_vram["id"] in returned_ids
    assert m_8gb["id"] in returned_ids
    assert m_16gb["id"] in returned_ids

    # Should exclude: 24 GB (exceeds station VRAM)
    assert m_24gb["id"] not in returned_ids


# ── Station without GPU ─────────────────────────────────────────────────

async def test_station_without_gpu_only_gets_gpu_agnostic_models(client: AsyncClient, seeded_users: dict, ed25519_keypair: dict, db_session: AsyncSession):
    """Station with no GPU should only see models that don't require VRAM."""
    token = seeded_users["admin"]["token"]

    station_id = await _create_station(client, ed25519_keypair, db_session, gpu_info={
        "available": False,
    })

    m_no_vram = await _create_model(client, token, min_vram_mb=None, name="agnostic-model")
    m_needs_gpu = await _create_model(client, token, min_vram_mb=4096, name="gpu-model")

    resp = await client.get(f"/api/v1/models/for-station/{station_id}", headers=_auth(token))
    assert resp.status_code == 200

    returned_ids = {m["id"] for m in resp.json()}

    assert m_no_vram["id"] in returned_ids
    assert m_needs_gpu["id"] not in returned_ids


# ── Station with no gpu_info at all (None) ──────────────────────────────

async def test_station_with_null_gpu_info_only_gets_agnostic_models(client: AsyncClient, seeded_users: dict, ed25519_keypair: dict, db_session: AsyncSession):
    """Station that has never reported GPU info should only get GPU-agnostic models."""
    token = seeded_users["admin"]["token"]

    # No gpu_info set at all (default None)
    station_id = await _create_station(client, ed25519_keypair, db_session, gpu_info=None)

    m_no_vram = await _create_model(client, token, min_vram_mb=None, name="null-gpu-agnostic")
    m_needs_gpu = await _create_model(client, token, min_vram_mb=8192, name="null-gpu-needs-vram")

    resp = await client.get(f"/api/v1/models/for-station/{station_id}", headers=_auth(token))
    assert resp.status_code == 200

    returned_ids = {m["id"] for m in resp.json()}

    assert m_no_vram["id"] in returned_ids
    assert m_needs_gpu["id"] not in returned_ids


# ── Edge: nonexistent station ───────────────────────────────────────────

async def test_nonexistent_station_returns_404(client: AsyncClient, seeded_users: dict):
    token = seeded_users["admin"]["token"]
    resp = await client.get(f"/api/v1/models/for-station/{uuid.uuid4()}", headers=_auth(token))
    assert resp.status_code == 404


# ── Edge: exact VRAM boundary ──────────────────────────────────────────

async def test_exact_vram_match_is_included(client: AsyncClient, seeded_users: dict, ed25519_keypair: dict, db_session: AsyncSession):
    """A model requiring exactly the station's VRAM should be included."""
    token = seeded_users["admin"]["token"]

    station_id = await _create_station(client, ed25519_keypair, db_session, gpu_info={
        "available": True,
        "vram_total_mb": 8192,
    })

    m_exact = await _create_model(client, token, min_vram_mb=8192, name="exact-match")
    m_over = await _create_model(client, token, min_vram_mb=8193, name="one-over")

    resp = await client.get(f"/api/v1/models/for-station/{station_id}", headers=_auth(token))
    assert resp.status_code == 200

    returned_ids = {m["id"] for m in resp.json()}

    assert m_exact["id"] in returned_ids
    assert m_over["id"] not in returned_ids
