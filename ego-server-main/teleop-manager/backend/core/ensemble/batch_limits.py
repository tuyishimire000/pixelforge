"""Global in-process throttles for provider batch submit/poll operations."""

from __future__ import annotations

import asyncio
import os


def _int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name, "") or "").strip()
    if not raw:
        return max(1, default)
    try:
        return max(1, int(raw))
    except ValueError:
        return max(1, default)


_GLOBAL_SUBMIT_LIMIT = _int_env("ENSEMBLE_BATCH_SUBMIT_CONCURRENCY", 4)
_GLOBAL_POLL_LIMIT = _int_env("ENSEMBLE_BATCH_POLL_CONCURRENCY", 12)

_submit_semaphores: dict[str, asyncio.Semaphore] = {}
_poll_semaphores: dict[str, asyncio.Semaphore] = {}


def get_submit_semaphore(provider: str) -> asyncio.Semaphore:
    """Return shared submit semaphore for a provider."""
    if provider not in _submit_semaphores:
        limit = _int_env(
            f"ENSEMBLE_BATCH_SUBMIT_CONCURRENCY_{provider.upper()}",
            _GLOBAL_SUBMIT_LIMIT,
        )
        _submit_semaphores[provider] = asyncio.Semaphore(limit)
    return _submit_semaphores[provider]


def get_poll_semaphore(provider: str) -> asyncio.Semaphore:
    """Return shared polling semaphore for a provider."""
    if provider not in _poll_semaphores:
        limit = _int_env(
            f"ENSEMBLE_BATCH_POLL_CONCURRENCY_{provider.upper()}",
            _GLOBAL_POLL_LIMIT,
        )
        _poll_semaphores[provider] = asyncio.Semaphore(limit)
    return _poll_semaphores[provider]
