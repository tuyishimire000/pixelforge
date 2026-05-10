"""Simple in-process async event bus.

Provides a lightweight publish/subscribe mechanism for domain events.
Handlers are registered per event type and called in order when an
event is emitted. All handlers run in the same asyncio event loop.

This is a stepping-stone toward a distributed event bus (e.g., Redis
Streams, NATS) — the API surface will stay the same.
"""
import logging
from collections import defaultdict
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar

from core.events.types import DomainEvent

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=DomainEvent)
Handler = Callable[[Any], Coroutine[Any, Any, None]]


class EventBus:
    """In-process async event dispatcher."""

    def __init__(self) -> None:
        self._handlers: dict[type, list[Handler]] = defaultdict(list)

    def subscribe(self, event_type: type[T], handler: Handler) -> None:
        """Register a handler for an event type."""
        self._handlers[event_type].append(handler)

    def unsubscribe(self, event_type: type[T], handler: Handler) -> None:
        """Remove a handler for an event type."""
        self._handlers[event_type] = [
            h for h in self._handlers[event_type] if h is not handler
        ]

    async def emit(self, event: DomainEvent) -> None:
        """Emit an event to all registered handlers.

        Handlers are awaited sequentially. A failing handler logs the
        error but does not prevent subsequent handlers from running.
        """
        handlers = self._handlers.get(type(event), [])
        for handler in handlers:
            try:
                await handler(event)
            except Exception:
                logger.exception(
                    "Event handler %s failed for %s",
                    handler.__qualname__,
                    type(event).__name__,
                )


# Module-level singleton
event_bus = EventBus()
