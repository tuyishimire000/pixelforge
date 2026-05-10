"""Tests for adapter retry behavior when provider batch mode is enabled."""

from __future__ import annotations

import pytest

from core.ensemble.adapters.base import VLMAdapter
from core.ensemble.schemas import PipelineConfig


class _DummyAdapter(VLMAdapter):
    def __init__(self) -> None:
        self.calls = 0

    @property
    def name(self) -> str:
        return "dummy"

    @property
    def supports_batch_mode(self) -> bool:
        return True

    async def annotate_episode(self, *args, **kwargs):  # type: ignore[override]
        self.calls += 1
        raise RuntimeError("boom")


@pytest.mark.asyncio
async def test_batch_mode_disables_wrapper_retries() -> None:
    adapter = _DummyAdapter()
    cfg = PipelineConfig(adapter_batch_mode={"dummy": True})

    with pytest.raises(RuntimeError, match="failed after 0 retries"):
        await adapter.annotate_with_retry(
            episode_video_paths={},
            description_grid=[],
            proprio_events_text="",
            motion_summary_text="",
            task_context={},
            episode_fps=30.0,
            max_retries=3,
            config=cfg,
            arm_config=None,
        )

    assert adapter.calls == 1
