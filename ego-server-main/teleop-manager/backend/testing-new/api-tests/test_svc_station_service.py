"""Unit tests for station_service lifecycle functions (DB-dependent)."""
import pytest
from sqlalchemy import select

from core.models import StationEvent
from services.stations.workflows import (
    register_station,
    process_heartbeat,
    log_station_event,
    approve_station,
    rotate_station_key,
)

pytestmark = pytest.mark.asyncio


class TestRegisterStation:
    async def test_creates_station_with_correct_fields(self, db_session):
        station = await register_station(
            db_session,
            name="Test Station",
            public_key_ed25519="pubkey123",
            hardware_fingerprint="fp456",
        )
        assert station.id is not None
        assert station.name == "Test Station"
        assert station.status == "offline"
        assert station.approval_status == "pending"
        assert station.public_key_ed25519 == "pubkey123"
        assert station.hardware_fingerprint == "fp456"

    async def test_logs_registered_event(self, db_session):
        station = await register_station(
            db_session,
            name="Event Station",
            public_key_ed25519="key1",
            hardware_fingerprint="fp1",
        )
        result = await db_session.execute(
            select(StationEvent).where(
                StationEvent.station_id == station.id,
                StationEvent.event_type == "registered",
            )
        )
        event = result.scalar_one()
        assert event.payload["hardware_fingerprint"] == "fp1"

    async def test_default_station_type(self, db_session):
        station = await register_station(
            db_session,
            name="Default Type",
            public_key_ed25519="k",
            hardware_fingerprint="f",
        )
        assert station.station_type == "single_arm"

    async def test_custom_station_type(self, db_session):
        station = await register_station(
            db_session,
            name="Bimanual",
            public_key_ed25519="k",
            hardware_fingerprint="f",
            station_type="bimanual",
        )
        assert station.station_type == "bimanual"


class TestProcessHeartbeat:
    async def _create_station(self, db_session):
        return await register_station(
            db_session,
            name="HB Station",
            public_key_ed25519="hbkey",
            hardware_fingerprint="hbfp",
        )

    async def test_updates_last_heartbeat(self, db_session):
        station = await self._create_station(db_session)
        await process_heartbeat(db_session, station, {"status": "active"})
        assert station.last_heartbeat is not None

    async def test_sets_status_from_payload(self, db_session):
        station = await self._create_station(db_session)
        await process_heartbeat(db_session, station, {"status": "recording"})
        assert station.status == "recording"

    async def test_persists_gpu_info(self, db_session):
        station = await self._create_station(db_session)
        payload = {
            "status": "active",
            "gpu_status": {"static": {"vendor": "NVIDIA", "model": "RTX 4090"}},
        }
        await process_heartbeat(db_session, station, payload)
        assert station.gpu_info == {"vendor": "NVIDIA", "model": "RTX 4090"}

    async def test_no_gpu_status_leaves_gpu_info_unchanged(self, db_session):
        station = await self._create_station(db_session)
        assert station.gpu_info is None
        await process_heartbeat(db_session, station, {"status": "idle"})
        assert station.gpu_info is None


class TestLogStationEvent:
    async def _create_station(self, db_session):
        return await register_station(
            db_session,
            name="Log Station",
            public_key_ed25519="lk",
            hardware_fingerprint="lf",
        )

    async def test_creates_event(self, db_session):
        station = await self._create_station(db_session)
        event = await log_station_event(
            db_session,
            station_id=station.id,
            event_type="custom_event",
            payload={"detail": "test"},
        )
        assert event.station_id == station.id
        assert event.event_type == "custom_event"
        assert event.payload == {"detail": "test"}

    async def test_event_with_operator_id(self, db_session, seeded_users):
        station = await self._create_station(db_session)
        operator_id = seeded_users["operator"]["id"]
        event = await log_station_event(
            db_session,
            station_id=station.id,
            event_type="operator_action",
            payload={"action": "start"},
            operator_id=operator_id,
        )
        assert event.operator_id == operator_id

    async def test_event_without_payload(self, db_session):
        station = await self._create_station(db_session)
        event = await log_station_event(
            db_session,
            station_id=station.id,
            event_type="no_payload",
            payload=None,
        )
        assert event.payload is None


class TestApproveStation:
    async def _create_station(self, db_session):
        return await register_station(
            db_session,
            name="Approve Station",
            public_key_ed25519="ak",
            hardware_fingerprint="af",
        )

    async def test_approve_sets_approved(self, db_session):
        station = await self._create_station(db_session)
        station = await approve_station(db_session, station, "approved")
        assert station.approval_status == "approved"

    async def test_reject_sets_rejected(self, db_session):
        station = await self._create_station(db_session)
        station = await approve_station(db_session, station, "rejected")
        assert station.approval_status == "rejected"

    async def test_invalid_status_raises(self, db_session):
        station = await self._create_station(db_session)
        with pytest.raises(ValueError, match="Invalid approval_status"):
            await approve_station(db_session, station, "invalid")


class TestRotateStationKey:
    async def _create_station(self, db_session):
        return await register_station(
            db_session,
            name="Rotate Station",
            public_key_ed25519="old_key",
            hardware_fingerprint="rf",
        )

    async def test_updates_key(self, db_session):
        station = await self._create_station(db_session)
        station = await rotate_station_key(db_session, station, "new_key")
        assert station.public_key_ed25519 == "new_key"

    async def test_logs_key_rotated_event(self, db_session):
        station = await self._create_station(db_session)
        await rotate_station_key(db_session, station, "rotated_key")
        result = await db_session.execute(
            select(StationEvent).where(
                StationEvent.station_id == station.id,
                StationEvent.event_type == "key_rotated",
            )
        )
        event = result.scalar_one()
        assert event is not None
