"""Abstract base class for VLM adapters in the ensemble pipeline.

Each concrete adapter (Gemini, Claude, GPT-5-mini) handles its own API auth,
frame extraction, prompt formatting, rate limiting, and structured output
parsing behind a common interface.  Retry with exponential backoff is
implemented once here and shared by all adapters.
"""

from __future__ import annotations

import asyncio
import io
import logging
from abc import ABC, abstractmethod

import av
from PIL import Image

from core.ensemble.schemas import AdapterResult, ArmConfig, FrameSample, PipelineConfig

logger = logging.getLogger(__name__)


class VLMAdapter(ABC):
    """Abstract base for VLM adapters."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Adapter identifier (e.g. 'gemini', 'claude', 'gpt')."""
        ...

    @property
    def supports_batch_mode(self) -> bool:
        """Whether this adapter has provider batch execution implemented."""
        return False

    async def submit_batch_annotation(
        self,
        *,
        episode_video_paths: dict[str, str],
        description_grid: list[FrameSample],
        proprio_events_text: str,
        motion_summary_text: str,
        task_context: dict,
        episode_fps: float,
        config: PipelineConfig | None = None,
        arm_config: ArmConfig | None = None,
    ) -> dict:
        """Submit provider batch job and return submission metadata."""
        raise NotImplementedError(f"{self.name} does not implement batch submission")

    async def collect_batch_annotation(
        self,
        *,
        batch_state: dict,
        config: PipelineConfig | None = None,
    ) -> tuple[str, AdapterResult | None, dict]:
        """Poll provider batch job once.

        Returns ``(state, result, updated_batch_state)`` where ``state`` is one of
        ``"processing"``, ``"completed"``, or ``"failed"``.
        """
        raise NotImplementedError(f"{self.name} does not implement batch polling")

    @abstractmethod
    async def annotate_episode(
        self,
        episode_video_paths: dict[str, str],
        description_grid: list[FrameSample],
        proprio_events_text: str,
        motion_summary_text: str,
        task_context: dict,
        episode_fps: float,
        config: PipelineConfig | None = None,
        arm_config: ArmConfig | None = None,
    ) -> AdapterResult:
        """Run VLM annotation for an episode.

        Parameters
        ----------
        episode_video_paths:
            ``{camera_name: local_file_path}`` mapping to MP4 files.
        description_grid:
            The common description grid -- ALL VLMs describe these exact
            frame indices.  ``FrameSample.trigger`` values include
            ``"transition_zone"``, ``"sparse"``, ``"gripper_event"``,
            ``"velocity_event"``.
        proprio_events_text:
            Pre-formatted proprioception event string.
        motion_summary_text:
            Pre-formatted motion summary string.
        task_context:
            ``{"description": str, "objects": list[str]}``.
        episode_fps:
            Frames per second of the episode video.
        arm_config:
            Arm topology.  When bimanual, VLMs label each arm separately.

        Returns
        -------
        AdapterResult
        """
        ...

    async def annotate_with_retry(
        self,
        episode_video_paths: dict[str, str],
        description_grid: list[FrameSample],
        proprio_events_text: str,
        motion_summary_text: str,
        task_context: dict,
        episode_fps: float,
        max_retries: int = 3,
        config: PipelineConfig | None = None,
        arm_config: ArmConfig | None = None,
    ) -> AdapterResult:
        """Wrap :meth:`annotate_episode` with exponential backoff retry.

        Catches transient errors (HTTP 429, 500, 502, 503, connection
        errors) and retries up to *max_retries* times with delays of
        1s, 2s, 4s.  Non-transient errors (400, 401, 403) are re-raised
        immediately.
        """
        last_exc: Exception | None = None
        effective_retries = max_retries
        if self._is_batch_mode_enabled(config):
            # Batch jobs are asynchronous and provider-billed once submitted.
            # Avoid duplicate submissions from wrapper-level retries.
            effective_retries = 0

        for attempt in range(effective_retries + 1):
            try:
                return await self.annotate_episode(
                    episode_video_paths=episode_video_paths,
                    description_grid=description_grid,
                    proprio_events_text=proprio_events_text,
                    motion_summary_text=motion_summary_text,
                    task_context=task_context,
                    episode_fps=episode_fps,
                    config=config,
                    arm_config=arm_config,
                )
            except Exception as exc:
                if _is_non_transient(exc):
                    raise

                last_exc = exc
                if attempt < effective_retries:
                    delay = 2**attempt  # 1, 2, 4
                    logger.warning(
                        "%s adapter retry %d/%d after error: %s (backoff %.0fs)",
                        self.name,
                        attempt + 1,
                        effective_retries,
                        exc,
                        delay,
                    )
                    await asyncio.sleep(delay)

        # All retries exhausted
        raise RuntimeError(
            f"{self.name} adapter failed after {effective_retries} retries"
        ) from last_exc

    def _is_batch_mode_enabled(self, config: PipelineConfig | None) -> bool:
        """Return whether provider batch mode is enabled for this adapter."""
        if not self.supports_batch_mode:
            return False
        if config is None:
            return False
        adapter_flags = getattr(config, "adapter_batch_mode", {}) or {}
        if not isinstance(adapter_flags, dict):
            return False
        return bool(adapter_flags.get(self.name, False))

    # ------------------------------------------------------------------
    # Shared helper: extract frames as JPEG bytes using PyAV
    # ------------------------------------------------------------------

    def _extract_frames_as_jpeg(
        self,
        video_path: str,
        frame_indices: list[int],
        max_size: int = 512,
    ) -> list[tuple[int, bytes]]:
        """Extract specific frames from a video file as JPEG bytes.

        Uses the ``av`` library to decode only the requested frames.
        Frames larger than *max_size* px (longest edge) are resized
        while maintaining aspect ratio.

        Parameters
        ----------
        video_path:
            Path to the MP4 video file.
        frame_indices:
            Sorted list of 0-based frame indices to extract.
        max_size:
            Maximum dimension (width or height) in pixels.

        Returns
        -------
        list[tuple[int, bytes]]
            ``(frame_index, jpeg_bytes)`` tuples in the same order as
            *frame_indices*.
        """
        results: list[tuple[int, bytes]] = []
        target_set = set(frame_indices)
        sorted_targets = sorted(frame_indices)

        container = av.open(video_path)
        stream = container.streams.video[0]

        frame_counter = 0
        target_idx = 0

        for frame in container.decode(stream):
            if target_idx >= len(sorted_targets):
                break

            if frame_counter == sorted_targets[target_idx]:
                # Convert to PIL Image
                pil_img = frame.to_image()

                # Resize if necessary
                w, h = pil_img.size
                longest = max(w, h)
                if longest > max_size:
                    scale = max_size / longest
                    new_w = int(w * scale)
                    new_h = int(h * scale)
                    pil_img = pil_img.resize((new_w, new_h), Image.LANCZOS)

                # Encode as JPEG
                buf = io.BytesIO()
                pil_img.save(buf, format="JPEG", quality=85)
                results.append((frame_counter, buf.getvalue()))

                target_idx += 1

                # Skip to next unique target (handles duplicates)
                while (
                    target_idx < len(sorted_targets)
                    and sorted_targets[target_idx] == frame_counter
                ):
                    target_idx += 1

            frame_counter += 1

        container.close()
        return results


# ======================================================================
# Transient error detection
# ======================================================================


_TRANSIENT_STATUS_CODES = {429, 500, 502, 503}


def _is_non_transient(exc: Exception) -> bool:
    """Return *True* if the error should NOT be retried."""
    # Check for HTTP status codes exposed by the provider SDKs
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    if status is not None:
        try:
            code = int(status)
        except (TypeError, ValueError):
            return False
        # Non-transient client errors
        if code in (400, 401, 403, 404):
            return True
        # Transient server errors
        if code in _TRANSIENT_STATUS_CODES:
            return False

    # Connection-level errors are transient
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return False

    # Default: treat unknown errors as non-transient (fail fast)
    return False
