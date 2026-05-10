"""Tests for the ego showcase API — auth, catalog, presigning, admin CRUD."""

import hashlib
import os
import uuid

import pytest
from httpx import AsyncClient

os.environ.setdefault("WORKER_API_SECRET", "test-ego-worker-secret")

pytestmark = pytest.mark.asyncio

BASE = "/api/v1/ego/showcase"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Access-code auth
# ---------------------------------------------------------------------------


class TestShowcaseAuth:
    """POST /showcase/auth — access-code login → JWT."""

    async def test_auth_with_valid_code(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]

        # Create a code first
        resp = await client.post(
            f"{BASE}/access-codes",
            json={"customer_name": "Auth Test Customer", "code": "authtest123"},
            headers=_auth(token),
        )
        assert resp.status_code == 201

        # Authenticate with it
        resp = await client.post(
            f"{BASE}/auth", json={"code": "authtest123"}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "token" in data
        assert data["customer_name"] == "Auth Test Customer"
        assert data["expires_in"] == 86400

    async def test_auth_with_invalid_code(self, client: AsyncClient):
        resp = await client.post(
            f"{BASE}/auth", json={"code": "nonexistent_code_xyz"}
        )
        assert resp.status_code == 401

    async def test_auth_with_deactivated_code(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]

        # Create and deactivate
        resp = await client.post(
            f"{BASE}/access-codes",
            json={"customer_name": "Deactivated", "code": "deact_test_123"},
            headers=_auth(token),
        )
        access_id = resp.json()["id"]

        await client.patch(
            f"{BASE}/access-codes/{access_id}",
            params={"is_active": False},
            headers=_auth(token),
        )

        resp = await client.post(
            f"{BASE}/auth", json={"code": "deact_test_123"}
        )
        assert resp.status_code == 401

    async def test_showcase_token_grants_catalog_access(
        self, client: AsyncClient, seeded_users: dict, monkeypatch
    ):
        from core.infrastructure.r2 import R2Client

        def fake_proxy_url(self, key, expires_in=3600, bucket=None):
            return f"https://example.com/{key}"

        monkeypatch.setattr(R2Client, "proxy_url", fake_proxy_url)

        token = seeded_users["manager"]["token"]

        resp = await client.post(
            f"{BASE}/access-codes",
            json={"customer_name": "Catalog Access", "code": "catalog_test_1"},
            headers=_auth(token),
        )
        assert resp.status_code == 201

        auth_resp = await client.post(
            f"{BASE}/auth", json={"code": "catalog_test_1"}
        )
        showcase_token = auth_resp.json()["token"]

        # Use showcase token to hit catalog
        resp = await client.get(
            f"{BASE}/catalog", headers=_auth(showcase_token)
        )
        assert resp.status_code == 200

    async def test_catalog_rejects_missing_token(self, client: AsyncClient):
        resp = await client.get(f"{BASE}/catalog")
        assert resp.status_code == 401

    async def test_catalog_rejects_user_token(
        self, client: AsyncClient, seeded_users: dict
    ):
        """A regular user JWT should not work for showcase endpoints."""
        resp = await client.get(
            f"{BASE}/catalog",
            headers=_auth(seeded_users["manager"]["token"]),
        )
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Access-code CRUD (admin)
# ---------------------------------------------------------------------------


class TestAccessCodeCRUD:
    """Admin CRUD for showcase access codes."""

    async def test_create_code_with_custom_value(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]
        resp = await client.post(
            f"{BASE}/access-codes",
            json={
                "customer_name": "CRUD Customer",
                "code": "custom_code_val",
                "notes": "test note",
            },
            headers=_auth(token),
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["customer_name"] == "CRUD Customer"
        assert data["code"] == "custom_code_val"
        assert data["code_prefix"] == "custom_c"
        assert data["is_active"] is True
        assert data["notes"] == "test note"

    async def test_create_code_auto_generated(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]
        resp = await client.post(
            f"{BASE}/access-codes",
            json={"customer_name": "Auto Gen"},
            headers=_auth(token),
        )
        assert resp.status_code == 201
        data = resp.json()
        assert len(data["code"]) >= 6
        assert data["code_prefix"] == data["code"][:8]

    async def test_create_code_rejects_short_code(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]
        resp = await client.post(
            f"{BASE}/access-codes",
            json={"customer_name": "Short", "code": "abc"},
            headers=_auth(token),
        )
        assert resp.status_code == 400

    async def test_list_codes_active_only(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]
        resp = await client.get(
            f"{BASE}/access-codes", headers=_auth(token)
        )
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        # All returned should be active
        for item in data:
            assert item["is_active"] is True

    async def test_list_codes_include_inactive(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]
        resp = await client.get(
            f"{BASE}/access-codes",
            params={"include_inactive": True},
            headers=_auth(token),
        )
        assert resp.status_code == 200

    async def test_update_code_deactivate(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]

        # Create
        resp = await client.post(
            f"{BASE}/access-codes",
            json={"customer_name": "Toggle Me", "code": "toggle_test_1"},
            headers=_auth(token),
        )
        access_id = resp.json()["id"]

        # Deactivate
        resp = await client.patch(
            f"{BASE}/access-codes/{access_id}",
            params={"is_active": False},
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.json()["is_active"] is False

        # Reactivate
        resp = await client.patch(
            f"{BASE}/access-codes/{access_id}",
            params={"is_active": True},
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.json()["is_active"] is True

    async def test_update_code_notes(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]
        resp = await client.post(
            f"{BASE}/access-codes",
            json={"customer_name": "Notes Test", "code": "notes_test_1"},
            headers=_auth(token),
        )
        access_id = resp.json()["id"]

        resp = await client.patch(
            f"{BASE}/access-codes/{access_id}",
            params={"notes": "updated notes"},
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.json()["notes"] == "updated notes"

    async def test_update_nonexistent_code(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]
        fake_id = str(uuid.uuid4())
        resp = await client.patch(
            f"{BASE}/access-codes/{fake_id}",
            params={"is_active": False},
            headers=_auth(token),
        )
        assert resp.status_code == 404

    async def test_update_no_fields(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]
        resp = await client.post(
            f"{BASE}/access-codes",
            json={"customer_name": "No Update", "code": "noupdate_test1"},
            headers=_auth(token),
        )
        access_id = resp.json()["id"]

        resp = await client.patch(
            f"{BASE}/access-codes/{access_id}",
            headers=_auth(token),
        )
        assert resp.status_code == 400

    async def test_delete_code(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]
        resp = await client.post(
            f"{BASE}/access-codes",
            json={"customer_name": "Delete Me", "code": "delete_test_1"},
            headers=_auth(token),
        )
        access_id = resp.json()["id"]

        resp = await client.delete(
            f"{BASE}/access-codes/{access_id}",
            headers=_auth(token),
        )
        assert resp.status_code == 204

        # Verify gone
        resp = await client.get(
            f"{BASE}/access-codes",
            params={"include_inactive": True},
            headers=_auth(token),
        )
        ids = [c["id"] for c in resp.json()]
        assert access_id not in ids

    async def test_delete_nonexistent_code(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["manager"]["token"]
        fake_id = str(uuid.uuid4())
        resp = await client.delete(
            f"{BASE}/access-codes/{fake_id}",
            headers=_auth(token),
        )
        assert resp.status_code == 404

    async def test_operator_cannot_manage_codes(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["operator"]["token"]
        resp = await client.get(
            f"{BASE}/access-codes", headers=_auth(token)
        )
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Ego catalog
# ---------------------------------------------------------------------------


async def _create_showcase_token(
    client: AsyncClient, manager_token: str, code: str = "showcase_catalog_test"
) -> str:
    """Create an access code and authenticate, returning the showcase JWT."""
    await client.post(
        f"{BASE}/access-codes",
        json={"customer_name": "Catalog Test", "code": code},
        headers=_auth(manager_token),
    )
    resp = await client.post(f"{BASE}/auth", json={"code": code})
    return resp.json()["token"]


async def _seed_ego_segment(
    client: AsyncClient,
    *,
    category: str = "kitchen",
    subcategory: str = "pour",
    overlay_key: str | None = "ego/test/overlay.mp4",
    rrd_key: str | None = None,
    hand_coverage: float | None = 0.85,
) -> str:
    """Seed an EgoDataset → EgoEpisode → EgoSegment directly via the ORM.

    Returns the segment ID.
    """
    from tests.conftest import _session_factory
    from core.domains.ego_dataset.model import EgoDataset
    from core.domains.ego_episode.model import EgoEpisode
    from core.domains.ego_segment.model import EgoSegment

    dataset_id = str(uuid.uuid4())
    episode_id = str(uuid.uuid4())
    segment_id = str(uuid.uuid4())

    async with _session_factory() as db:
        ds = EgoDataset(id=dataset_id, name=f"Test Dataset {dataset_id[:6]}")
        db.add(ds)
        await db.flush()

        ep = EgoEpisode(
            id=episode_id,
            dataset_id=dataset_id,
            filename=f"session_{episode_id[:6]}.egorec",
            status="uploaded",
            frame_count=300,
            duration_s=10.0,
        )
        db.add(ep)
        await db.flush()

        seg = EgoSegment(
            id=segment_id,
            episode_id=episode_id,
            dataset_id=dataset_id,
            start_s=0.0,
            end_s=10.0,
            duration_s=10.0,
            status="completed",
            category=category,
            subcategory=subcategory,
            overlay_key=overlay_key,
            rrd_key=rrd_key,
            hand_coverage=hand_coverage,
            mean_hand_confidence=0.9 if hand_coverage else None,
        )
        db.add(seg)
        await db.commit()

    return segment_id


class TestEgoCatalog:
    """GET /showcase/catalog — showcase-ready ego segments."""

    async def test_catalog_returns_segments_with_overlay(
        self, client: AsyncClient, seeded_users: dict, monkeypatch
    ):
        from core.infrastructure.r2 import R2Client

        def fake_proxy_url(self, key, expires_in=3600, bucket=None):
            return f"https://example.com/{key}"

        monkeypatch.setattr(R2Client, "proxy_url", fake_proxy_url)

        seg_id = await _seed_ego_segment(
            client, category="test_cat", overlay_key="ego/test/ov.mp4"
        )
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="cat_overlay_test"
        )

        resp = await client.get(
            f"{BASE}/catalog", headers=_auth(showcase_token)
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 1
        ids = [s["id"] for s in data["segments"]]
        assert seg_id in ids

        # Overlay segments should have a presigned thumbnail_url
        seg = next(s for s in data["segments"] if s["id"] == seg_id)
        assert seg["thumbnail_url"] is not None
        assert "ego/test/ov.mp4" in seg["thumbnail_url"]

    async def test_catalog_returns_segments_with_rrd(
        self, client: AsyncClient, seeded_users: dict, monkeypatch
    ):
        from core.infrastructure.r2 import R2Client

        def fake_proxy_url(self, key, expires_in=3600, bucket=None):
            return f"https://example.com/{key}"

        monkeypatch.setattr(R2Client, "proxy_url", fake_proxy_url)

        seg_id = await _seed_ego_segment(
            client,
            category="rrd_cat",
            overlay_key=None,
            rrd_key="ego/test/rec.rrd",
        )
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="cat_rrd_test_1"
        )

        resp = await client.get(
            f"{BASE}/catalog", headers=_auth(showcase_token)
        )
        data = resp.json()
        ids = [s["id"] for s in data["segments"]]
        assert seg_id in ids

        # RRD-only segments should have no thumbnail_url
        seg = next(s for s in data["segments"] if s["id"] == seg_id)
        assert seg["thumbnail_url"] is None

    async def test_catalog_excludes_segments_without_outputs(
        self, client: AsyncClient, seeded_users: dict, monkeypatch
    ):
        from core.infrastructure.r2 import R2Client

        def fake_proxy_url(self, key, expires_in=3600, bucket=None):
            return f"https://example.com/{key}"

        monkeypatch.setattr(R2Client, "proxy_url", fake_proxy_url)

        seg_id = await _seed_ego_segment(
            client,
            category="no_output",
            overlay_key=None,
            rrd_key=None,
        )
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="cat_no_out_test"
        )

        resp = await client.get(
            f"{BASE}/catalog", headers=_auth(showcase_token)
        )
        ids = [s["id"] for s in resp.json()["segments"]]
        assert seg_id not in ids

    async def test_catalog_filter_by_category(
        self, client: AsyncClient, seeded_users: dict, monkeypatch
    ):
        from core.infrastructure.r2 import R2Client

        def fake_proxy_url(self, key, expires_in=3600, bucket=None):
            return f"https://example.com/{key}"

        monkeypatch.setattr(R2Client, "proxy_url", fake_proxy_url)

        await _seed_ego_segment(
            client, category="filter_cat_A", overlay_key="ego/a.mp4"
        )
        await _seed_ego_segment(
            client, category="filter_cat_B", overlay_key="ego/b.mp4"
        )

        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="cat_filter_test"
        )

        resp = await client.get(
            f"{BASE}/catalog",
            params={"category": "filter_cat_A"},
            headers=_auth(showcase_token),
        )
        data = resp.json()
        for seg in data["segments"]:
            assert seg["category"] == "filter_cat_A"

    async def test_catalog_includes_categories_list(
        self, client: AsyncClient, seeded_users: dict, monkeypatch
    ):
        from core.infrastructure.r2 import R2Client

        def fake_proxy_url(self, key, expires_in=3600, bucket=None):
            return f"https://example.com/{key}"

        monkeypatch.setattr(R2Client, "proxy_url", fake_proxy_url)

        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="cat_list_test_1"
        )
        resp = await client.get(
            f"{BASE}/catalog", headers=_auth(showcase_token)
        )
        data = resp.json()
        assert "categories" in data
        assert isinstance(data["categories"], list)


# ---------------------------------------------------------------------------
# Ego presigning
# ---------------------------------------------------------------------------


class TestEgoPresign:
    """GET /showcase/segments/{id}/presign — presigned URLs for ego assets."""

    async def test_presign_overlay(
        self, client: AsyncClient, seeded_users: dict, monkeypatch
    ):
        from core.infrastructure.r2 import R2Client

        seg_id = await _seed_ego_segment(
            client, overlay_key="ego/test/presign_overlay.mp4"
        )
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="presign_ov_test"
        )

        def fake_proxy_url(self, key, expires_in=3600, bucket=None):
            return f"https://example.com/{key}"

        monkeypatch.setattr(R2Client, "proxy_url", fake_proxy_url)

        resp = await client.get(
            f"{BASE}/segments/{seg_id}/presign",
            params={"asset": "overlay"},
            headers=_auth(showcase_token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["asset"] == "overlay"
        assert "presign_overlay.mp4" in data["url"]

    async def test_presign_missing_asset(
        self, client: AsyncClient, seeded_users: dict
    ):
        seg_id = await _seed_ego_segment(
            client, overlay_key=None, rrd_key=None
        )
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="presign_miss_test"
        )

        resp = await client.get(
            f"{BASE}/segments/{seg_id}/presign",
            params={"asset": "overlay"},
            headers=_auth(showcase_token),
        )
        assert resp.status_code == 404

    async def test_presign_nonexistent_segment(
        self, client: AsyncClient, seeded_users: dict
    ):
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="presign_404_test"
        )
        fake_id = str(uuid.uuid4())
        resp = await client.get(
            f"{BASE}/segments/{fake_id}/presign",
            params={"asset": "overlay"},
            headers=_auth(showcase_token),
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Teleop catalog
# ---------------------------------------------------------------------------


async def _seed_teleop_showcase_dataset(
    *, is_showcase: bool = True, status: str = "ready"
) -> dict:
    """Seed Task → TaskCollection → Episode + TaskDataset. Returns IDs."""
    from tests.conftest import _session_factory
    from core.models import Task, TaskDataset
    from core.domains.collection.model import TaskCollection
    from core.domains.episode.model import Episode

    task_id = str(uuid.uuid4())
    col_id = str(uuid.uuid4())
    dataset_id = str(uuid.uuid4())
    ep_id = str(uuid.uuid4())

    async with _session_factory() as db:
        task = Task(
            id=task_id,
            name=f"Showcase Task {task_id[:6]}",
            description="A test showcase task",
        )
        db.add(task)
        await db.flush()

        col = TaskCollection(
            id=col_id,
            task_id=task_id,
            name="col1",
            target_episodes=10,
        )
        db.add(col)
        await db.flush()

        ep = Episode(
            id=ep_id,
            collection_id=col_id,
            episode_index=0,
            status="completed",
            frame_count=500,
            duration_secs=15.0,
            video_paths={"cam_left": "videos/left.mp4", "cam_right": "videos/right.mp4"},
        )
        db.add(ep)
        await db.flush()

        td = TaskDataset(
            id=dataset_id,
            task_id=task_id,
            status=status,
            is_showcase=is_showcase,
            total_episodes=1,
            total_frames=500,
            total_duration_secs=15.0,
            total_bytes=1024000,
            source_collection_ids=[col_id],
            s3_prefix=f"datasets/{dataset_id}/",
            s3_bucket="test-bucket",
        )
        db.add(td)
        await db.commit()

    return {
        "task_id": task_id,
        "dataset_id": dataset_id,
        "collection_id": col_id,
        "episode_id": ep_id,
    }


class TestTeleopCatalog:
    """GET /showcase/teleop/catalog — showcase-ready teleop datasets."""

    async def test_catalog_includes_showcase_ready(
        self, client: AsyncClient, seeded_users: dict
    ):
        ids = await _seed_teleop_showcase_dataset(is_showcase=True, status="ready")
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="teleop_cat_test"
        )

        resp = await client.get(
            f"{BASE}/teleop/catalog", headers=_auth(showcase_token)
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 1
        ds_ids = [d["id"] for d in data["datasets"]]
        assert ids["dataset_id"] in ds_ids

    async def test_catalog_excludes_non_showcase(
        self, client: AsyncClient, seeded_users: dict
    ):
        ids = await _seed_teleop_showcase_dataset(is_showcase=False, status="ready")
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="teleop_noshow_test"
        )

        resp = await client.get(
            f"{BASE}/teleop/catalog", headers=_auth(showcase_token)
        )
        ds_ids = [d["id"] for d in resp.json()["datasets"]]
        assert ids["dataset_id"] not in ds_ids

    async def test_catalog_excludes_non_ready(
        self, client: AsyncClient, seeded_users: dict
    ):
        ids = await _seed_teleop_showcase_dataset(is_showcase=True, status="building")
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="teleop_build_test"
        )

        resp = await client.get(
            f"{BASE}/teleop/catalog", headers=_auth(showcase_token)
        )
        ds_ids = [d["id"] for d in resp.json()["datasets"]]
        assert ids["dataset_id"] not in ds_ids


# ---------------------------------------------------------------------------
# Teleop dataset detail
# ---------------------------------------------------------------------------


class TestTeleopDatasetDetail:
    """GET /showcase/teleop/datasets/{id} — dataset with episodes."""

    async def test_detail_returns_episodes_and_cameras(
        self, client: AsyncClient, seeded_users: dict
    ):
        ids = await _seed_teleop_showcase_dataset()
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="teleop_det_test"
        )

        resp = await client.get(
            f"{BASE}/teleop/datasets/{ids['dataset_id']}",
            headers=_auth(showcase_token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["dataset"]["id"] == ids["dataset_id"]
        assert len(data["episodes"]) >= 1
        assert "cam_left" in data["camera_names"]
        assert "cam_right" in data["camera_names"]

    async def test_detail_404_for_non_showcase(
        self, client: AsyncClient, seeded_users: dict
    ):
        ids = await _seed_teleop_showcase_dataset(is_showcase=False)
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="teleop_det_nosho"
        )

        resp = await client.get(
            f"{BASE}/teleop/datasets/{ids['dataset_id']}",
            headers=_auth(showcase_token),
        )
        assert resp.status_code == 404

    async def test_detail_404_for_nonexistent(
        self, client: AsyncClient, seeded_users: dict
    ):
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="teleop_det_fake"
        )
        fake_id = str(uuid.uuid4())
        resp = await client.get(
            f"{BASE}/teleop/datasets/{fake_id}",
            headers=_auth(showcase_token),
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Teleop file listing
# ---------------------------------------------------------------------------


class TestTeleopFiles:
    """GET /showcase/teleop/datasets/{id}/files — R2 key listing."""

    async def test_files_returns_keys(
        self, client: AsyncClient, seeded_users: dict, monkeypatch
    ):
        from core.infrastructure.r2 import R2Client

        ids = await _seed_teleop_showcase_dataset()
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="teleop_files_test"
        )

        async def fake_list(self, prefix=None, bucket=None):
            return [f"{prefix}meta/info.json", f"{prefix}data/ep0.parquet"]

        monkeypatch.setattr(R2Client, "list_object_keys", fake_list)

        resp = await client.get(
            f"{BASE}/teleop/datasets/{ids['dataset_id']}/files",
            headers=_auth(showcase_token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["keys"]) == 2
        assert data["prefix"] is not None

    async def test_files_404_non_showcase(
        self, client: AsyncClient, seeded_users: dict
    ):
        ids = await _seed_teleop_showcase_dataset(is_showcase=False)
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="teleop_files_no"
        )

        resp = await client.get(
            f"{BASE}/teleop/datasets/{ids['dataset_id']}/files",
            headers=_auth(showcase_token),
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Teleop presigning
# ---------------------------------------------------------------------------


class TestTeleopPresign:
    """GET /showcase/teleop/presign-file — presign a file within dataset prefix."""

    async def test_presign_valid_key(
        self, client: AsyncClient, seeded_users: dict, monkeypatch
    ):
        from core.infrastructure.r2 import R2Client

        ids = await _seed_teleop_showcase_dataset()
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="teleop_pre_test"
        )

        ds_prefix = f"datasets/{ids['dataset_id']}/"
        key = f"{ds_prefix}videos/cam_left/ep0.mp4"

        def fake_proxy_url(self, key, expires_in=3600, bucket=None):
            return f"https://example.com/{key}"

        monkeypatch.setattr(R2Client, "proxy_url", fake_proxy_url)

        resp = await client.get(
            f"{BASE}/teleop/presign-file",
            params={"dataset_id": ids["dataset_id"], "key": key},
            headers=_auth(showcase_token),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["key"] == key
        assert "example.com" in data["url"]

    async def test_presign_rejects_key_outside_prefix(
        self, client: AsyncClient, seeded_users: dict
    ):
        ids = await _seed_teleop_showcase_dataset()
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="teleop_pre_bad"
        )

        resp = await client.get(
            f"{BASE}/teleop/presign-file",
            params={
                "dataset_id": ids["dataset_id"],
                "key": "other/prefix/secret.mp4",
            },
            headers=_auth(showcase_token),
        )
        assert resp.status_code == 400

    async def test_presign_404_non_showcase(
        self, client: AsyncClient, seeded_users: dict
    ):
        ids = await _seed_teleop_showcase_dataset(is_showcase=False)
        showcase_token = await _create_showcase_token(
            client, seeded_users["manager"]["token"], code="teleop_pre_nosh"
        )

        resp = await client.get(
            f"{BASE}/teleop/presign-file",
            params={
                "dataset_id": ids["dataset_id"],
                "key": "datasets/x/file.mp4",
            },
            headers=_auth(showcase_token),
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Admin endpoints
# ---------------------------------------------------------------------------


class TestAdminEndpoints:
    """Admin-only showcase management endpoints."""

    async def test_admin_teleop_datasets(
        self, client: AsyncClient, seeded_users: dict
    ):
        await _seed_teleop_showcase_dataset(is_showcase=True, status="ready")
        token = seeded_users["manager"]["token"]

        resp = await client.get(
            f"{BASE}/admin/teleop-datasets", headers=_auth(token)
        )
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        assert len(data) >= 1
        # Each item has is_showcase field
        for item in data:
            assert "is_showcase" in item
            assert "task_name" in item

    async def test_admin_ego_summary(
        self, client: AsyncClient, seeded_users: dict
    ):
        await _seed_ego_segment(
            client, category="admin_summary_cat", overlay_key="ego/admin.mp4"
        )
        token = seeded_users["manager"]["token"]

        resp = await client.get(
            f"{BASE}/admin/ego-summary", headers=_auth(token)
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "total_segments" in data
        assert data["total_segments"] >= 1
        assert isinstance(data["categories"], list)

    async def test_admin_endpoints_reject_operator(
        self, client: AsyncClient, seeded_users: dict
    ):
        token = seeded_users["operator"]["token"]

        resp = await client.get(
            f"{BASE}/admin/teleop-datasets", headers=_auth(token)
        )
        assert resp.status_code == 403

        resp = await client.get(
            f"{BASE}/admin/ego-summary", headers=_auth(token)
        )
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Toggle is_showcase on task dataset
# ---------------------------------------------------------------------------


class TestToggleShowcase:
    """PATCH /tasks/{task_id}/dataset/{dataset_id} — toggle is_showcase."""

    async def test_toggle_showcase_on(
        self, client: AsyncClient, seeded_users: dict
    ):
        ids = await _seed_teleop_showcase_dataset(is_showcase=False, status="ready")
        token = seeded_users["manager"]["token"]

        resp = await client.patch(
            f"/api/v1/tasks/{ids['task_id']}/dataset/{ids['dataset_id']}",
            json={"is_showcase": True},
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.json()["is_showcase"] is True

    async def test_toggle_showcase_off(
        self, client: AsyncClient, seeded_users: dict
    ):
        ids = await _seed_teleop_showcase_dataset(is_showcase=True, status="ready")
        token = seeded_users["manager"]["token"]

        resp = await client.patch(
            f"/api/v1/tasks/{ids['task_id']}/dataset/{ids['dataset_id']}",
            json={"is_showcase": False},
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.json()["is_showcase"] is False
