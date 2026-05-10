"""Tests for the in-process async event bus."""
import pytest
from core.events.bus import EventBus
from core.events.types import (
    DomainEvent,
    EpisodeCompleted,
    EpisodeDiscarded,
    CollectionCompleted,
    UploadCompleted,
    QcResultCreated,
    StationRegistered,
    UserRegistered,
)

class TestDomainEvents:
    def test_base_event_has_timestamp(self):
        e = DomainEvent()
        assert e.occurred_at is not None

    def test_events_are_frozen(self):
        e = EpisodeCompleted(episode_id="ep1", collection_id="c1")
        with pytest.raises(AttributeError):
            e.episode_id = "changed"

    def test_episode_completed_fields(self):
        e = EpisodeCompleted(episode_id="ep1", collection_id="c1", operator_id="op1")
        assert e.episode_id == "ep1"
        assert e.collection_id == "c1"
        assert e.operator_id == "op1"

    def test_all_event_types_instantiate(self):
        events = [
            EpisodeCompleted(episode_id="e", collection_id="c"),
            EpisodeDiscarded(episode_id="e", collection_id="c"),
            CollectionCompleted(collection_id="c", task_id="t"),
            UploadCompleted(upload_id="u", episode_id="e"),
            QcResultCreated(qc_result_id="q", episode_id="e", status="pending"),
            StationRegistered(station_id="s", station_name="S1"),
            UserRegistered(user_id="u", email="a@b.com", role="operator"),
        ]
        for event in events:
            assert isinstance(event, DomainEvent)
            assert event.occurred_at is not None


@pytest.mark.asyncio
class TestEventBus:
    async def test_subscribe_and_emit(self):
        bus = EventBus()
        received = []

        async def handler(event):
            received.append(event)

        bus.subscribe(EpisodeCompleted, handler)
        event = EpisodeCompleted(episode_id="ep1", collection_id="c1")
        await bus.emit(event)

        assert len(received) == 1
        assert received[0] is event

    async def test_multiple_handlers(self):
        bus = EventBus()
        calls = []

        async def h1(event):
            calls.append("h1")

        async def h2(event):
            calls.append("h2")

        bus.subscribe(EpisodeCompleted, h1)
        bus.subscribe(EpisodeCompleted, h2)
        await bus.emit(EpisodeCompleted(episode_id="e", collection_id="c"))

        assert calls == ["h1", "h2"]

    async def test_unsubscribe(self):
        bus = EventBus()
        calls = []

        async def handler(event):
            calls.append(1)

        bus.subscribe(EpisodeCompleted, handler)
        bus.unsubscribe(EpisodeCompleted, handler)
        await bus.emit(EpisodeCompleted(episode_id="e", collection_id="c"))

        assert calls == []

    async def test_wrong_event_type_not_triggered(self):
        bus = EventBus()
        calls = []

        async def handler(event):
            calls.append(1)

        bus.subscribe(EpisodeCompleted, handler)
        await bus.emit(EpisodeDiscarded(episode_id="e", collection_id="c"))

        assert calls == []

    async def test_handler_exception_doesnt_block_others(self):
        bus = EventBus()
        calls = []

        async def failing_handler(event):
            raise RuntimeError("boom")

        async def good_handler(event):
            calls.append("ok")

        bus.subscribe(EpisodeCompleted, failing_handler)
        bus.subscribe(EpisodeCompleted, good_handler)
        await bus.emit(EpisodeCompleted(episode_id="e", collection_id="c"))

        assert calls == ["ok"]

    async def test_no_handlers_is_noop(self):
        bus = EventBus()
        await bus.emit(EpisodeCompleted(episode_id="e", collection_id="c"))
