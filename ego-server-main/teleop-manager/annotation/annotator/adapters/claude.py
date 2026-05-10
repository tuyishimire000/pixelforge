"""Claude Sonnet adapter with event-driven image sequences.

Sends grid frames plus visual context frames as base64 images.
Claude describes only the grid frames (context frames provide visual
neighbourhood without requiring description).  Uses GA ``output_config``
parameter for structured JSON output (NOT the beta ``output_format``).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

import anthropic

from annotator.adapters.base import VLMAdapter
from annotator.batch_limits import get_poll_semaphore, get_submit_semaphore
from annotator.cost import CLAUDE_MODEL_ID, compute_cost
from annotator.prompt_builder import (
    build_prompt,
    build_visual_frame_plan,
    detect_camera_roles,
    resolve_wrist_cameras,
    select_cameras,
)
from annotator.schemas import (
    AdapterResult,
    ArmConfig,
    FrameAnnotation,
    FrameSample,
    PipelineConfig,
)

logger = logging.getLogger(__name__)

MODEL_ID = CLAUDE_MODEL_ID


class ClaudeAdapter(VLMAdapter):
    """Claude Sonnet -- event-driven key frames, 1 third-person camera."""

    @property
    def name(self) -> str:
        return "claude"

    @property
    def supports_batch_mode(self) -> bool:
        return True

    def __init__(self, api_key: str) -> None:
        self.client = anthropic.AsyncAnthropic(api_key=api_key)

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
        video_fps_map: dict[str, float] | None = None,
    ) -> AdapterResult:
        config = config or PipelineConfig()
        use_batch = self._is_batch_mode_enabled(config)
        if use_batch:
            batch_state = await self.submit_batch_annotation(
                episode_video_paths=episode_video_paths,
                description_grid=description_grid,
                proprio_events_text=proprio_events_text,
                motion_summary_text=motion_summary_text,
                task_context=task_context,
                episode_fps=episode_fps,
                config=config,
                arm_config=arm_config,
                video_fps_map=video_fps_map,
            )
            timeout_secs = max(30, int(config.batch_timeout_secs))
            deadline = asyncio.get_running_loop().time() + timeout_secs
            while True:
                state, result, batch_state = await self.collect_batch_annotation(
                    batch_state=batch_state,
                    config=config,
                )
                if state == "completed" and result is not None:
                    return result
                if state == "failed":
                    raise RuntimeError(
                        str(batch_state.get("error") or "Claude batch request failed")
                    )
                if asyncio.get_running_loop().time() >= deadline:
                    raise RuntimeError(
                        f"Claude batch {batch_state.get('job_id', '<unknown>')} "
                        f"timed out after {timeout_secs}s"
                    )
                await asyncio.sleep(float(max(0.2, config.batch_poll_interval_secs)))

        system_prompt, user_content, output_config, is_bimanual = self._build_request_payload(
            episode_video_paths=episode_video_paths,
            description_grid=description_grid,
            proprio_events_text=proprio_events_text,
            motion_summary_text=motion_summary_text,
            task_context=task_context,
            episode_fps=episode_fps,
            config=config,
            arm_config=arm_config,
            video_fps_map=video_fps_map,
        )

        response = await self.client.messages.create(
            model=MODEL_ID,
            max_tokens=8192,
            temperature=0.0,
            system=system_prompt,
            messages=[{"role": "user", "content": user_content}],
            output_config=output_config,
        )
        raw_text = self._extract_text_from_message(response)
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            logger.error(
                "Claude: JSON parse failed. Raw response: %s",
                raw_text or "<no text>",
            )
            raise RuntimeError(f"Claude response JSON parse error: {exc}") from exc

        usage = getattr(response, "usage", None)
        input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        service_tier = getattr(usage, "service_tier", None)
        return self._build_result_from_payload(
            data=data,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            service_tier=service_tier,
            is_bimanual=is_bimanual,
            batch_mode=False,
        )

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
        video_fps_map: dict[str, float] | None = None,
    ) -> dict:
        """Submit Claude Messages batch request and return serializable state."""
        config = config or PipelineConfig()
        system_prompt, user_content, output_config, is_bimanual = self._build_request_payload(
            episode_video_paths=episode_video_paths,
            description_grid=description_grid,
            proprio_events_text=proprio_events_text,
            motion_summary_text=motion_summary_text,
            task_context=task_context,
            episode_fps=episode_fps,
            config=config,
            arm_config=arm_config,
            video_fps_map=video_fps_map,
        )
        custom_id = f"episode-annotation-{uuid.uuid4().hex[:12]}"
        async with get_submit_semaphore(self.name):
            batch = await self.client.messages.batches.create(
                requests=[
                    {
                        "custom_id": custom_id,
                        "params": {
                            "model": MODEL_ID,
                            "max_tokens": 8192,
                            "temperature": 0.0,
                            "system": system_prompt,
                            "messages": [{"role": "user", "content": user_content}],
                            "output_config": output_config,
                        },
                    }
                ]
            )

        now = datetime.now(timezone.utc)
        return {
            "provider": "anthropic",
            "job_id": str(getattr(batch, "id")),
            "custom_id": custom_id,
            "poll_attempt": 0,
            "submitted_at": now.isoformat(),
            "next_poll_at": now.isoformat(),
            "deadline_at": (now + timedelta(seconds=max(30, int(config.batch_timeout_secs)))).isoformat(),
            "last_provider_state": str(getattr(batch, "processing_status", "")),
            "meta": {
                "is_bimanual": bool(is_bimanual),
            },
        }

    async def collect_batch_annotation(
        self,
        *,
        batch_state: dict,
        config: PipelineConfig | None = None,
    ) -> tuple[str, AdapterResult | None, dict]:
        """Poll Claude batch once and return processing/completed/failed."""
        _ = config
        updated_state = dict(batch_state or {})
        job_id = str(updated_state.get("job_id") or "").strip()
        custom_id = str(updated_state.get("custom_id") or "").strip()
        if not job_id or not custom_id:
            updated_state["error"] = "Claude batch state missing job_id/custom_id"
            return "failed", None, updated_state

        async with get_poll_semaphore(self.name):
            batch = await self.client.messages.batches.retrieve(job_id)
        provider_state = str(getattr(batch, "processing_status", ""))
        updated_state["last_provider_state"] = provider_state
        updated_state["last_polled_at"] = datetime.now(timezone.utc).isoformat()
        if provider_state != "ended":
            return "processing", None, updated_state

        message = None
        async with get_poll_semaphore(self.name):
            async for row in self.client.messages.batches.results(job_id):
                if getattr(row, "custom_id", "") != custom_id:
                    continue
                result = getattr(row, "result", None)
                result_type = getattr(result, "type", "")
                if result_type == "succeeded":
                    message = getattr(result, "message", None)
                    break
                if result_type == "errored":
                    error = getattr(result, "error", None)
                    updated_state["error"] = f"Claude batch request errored: {error}"
                    return "failed", None, updated_state
                updated_state["error"] = f"Claude batch request ended with status={result_type}"
                return "failed", None, updated_state

        if message is None:
            updated_state["error"] = "Claude batch completed without a matching result row"
            return "failed", None, updated_state

        raw_text = self._extract_text_from_message(message)
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            updated_state["error"] = f"Claude batch response JSON parse error: {exc}"
            return "failed", None, updated_state

        usage = getattr(message, "usage", None)
        input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        service_tier = getattr(usage, "service_tier", None)
        is_bimanual = bool((updated_state.get("meta") or {}).get("is_bimanual", False))
        result = self._build_result_from_payload(
            data=data,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            service_tier=service_tier,
            is_bimanual=is_bimanual,
            batch_mode=True,
        )
        return "completed", result, updated_state

    def _build_request_payload(
        self,
        *,
        episode_video_paths: dict[str, str],
        description_grid: list[FrameSample],
        proprio_events_text: str,
        motion_summary_text: str,
        task_context: dict,
        episode_fps: float,
        config: PipelineConfig,
        arm_config: ArmConfig | None,
        video_fps_map: dict[str, float] | None = None,
    ) -> tuple[str, list[dict], dict, bool]:
        """Build Claude system prompt, user content, and output schema."""
        camera_names = list(episode_video_paths.keys())
        selected_cameras = select_cameras(
            camera_names,
            max_cameras=max(1, int(config.adapter_camera_count.get("claude", 1))),
            selection_mode=config.camera_selection_mode,
            allowlist=config.camera_allowlist,
            preferred_order=config.camera_preferred_order,
            strict=config.camera_strict,
        )
        if not selected_cameras:
            raise RuntimeError("Claude adapter: no cameras available")
        camera_roles = detect_camera_roles(selected_cameras)

        # Resolve wrist cameras for close-up injection
        wrist_info = resolve_wrist_cameras(
            camera_names,
            left_name=config.wrist_camera_left_name,
            right_name=config.wrist_camera_right_name,
            auto_detect=config.wrist_camera_auto_detect,
        )
        wrist_cameras = {"left": wrist_info["left"], "right": wrist_info["right"]}

        max_claude_images = 100
        plan = build_visual_frame_plan(
            description_grid=description_grid,
            proprio_events_text=proprio_events_text,
            episode_fps=episode_fps,
            visual_context_frames=config.claude_visual_context_frames,
            max_images=max_claude_images,
            camera_count=len(selected_cameras),
            wrist_cameras=wrist_cameras if config.wrist_camera_inject_in_vlm else None,
            wrist_context_frames=config.wrist_camera_vlm_context_frames,
            wrist_enabled=config.wrist_camera_inject_in_vlm and config.wrist_camera_enabled,
        )

        per_camera_frames: dict[str, dict[int, bytes]] = {}
        for cam_name in selected_cameras:
            video_path = episode_video_paths[cam_name]
            cam_vfps = (video_fps_map or {}).get(cam_name)
            frame_data = self._extract_frames_as_jpeg(
                video_path,
                plan.sorted_visual_frames,
                max_size=512,
                data_fps=episode_fps if cam_vfps else None,
                video_fps=cam_vfps,
            )
            per_camera_frames[cam_name] = {fi: data for fi, data in frame_data}

        # Extract wrist camera frames
        wrist_camera_frames: dict[str, dict[int, bytes]] = {}
        if plan.wrist_frame_set:
            wrist_cam_names: set[str] = set()
            for cams in plan.wrist_camera_for_frame.values():
                wrist_cam_names.update(cams)
            for cam_name in wrist_cam_names:
                video_path = episode_video_paths.get(cam_name)
                if not video_path:
                    continue
                wrist_indices = sorted(
                    fi for fi, cams in plan.wrist_camera_for_frame.items()
                    if cam_name in cams
                )
                cam_vfps = (video_fps_map or {}).get(cam_name)
                frame_data = self._extract_frames_as_jpeg(
                    video_path,
                    wrist_indices,
                    max_size=512,
                    data_fps=episode_fps if cam_vfps else None,
                    video_fps=cam_vfps,
                )
                wrist_camera_frames[cam_name] = {fi: data for fi, data in frame_data}

        dur_suffix = f"/{plan.episode_duration:.1f}s" if plan.episode_duration > 0 else ""

        content_array: list[dict] = []
        for fi in plan.sorted_visual_frames:
            seconds = fi / episode_fps
            if fi in plan.grid_frame_set:
                label = f"[Frame {fi}, {seconds:.1f}s{dur_suffix}] -- DESCRIBE THIS FRAME"
            else:
                label = f"[Frame {fi}, {seconds:.1f}s{dur_suffix} -- visual context]"
            content_array.append({"type": "text", "text": label})
            if fi in plan.inline_hints:
                for hint in plan.inline_hints[fi]:
                    content_array.append({"type": "text", "text": f"  {hint}"})
            for cam_name in selected_cameras:
                jpeg_bytes = per_camera_frames.get(cam_name, {}).get(fi)
                if jpeg_bytes is None:
                    continue
                cam_role = camera_roles.get(cam_name, "camera")
                content_array.append({"type": "text", "text": f"[Camera: {cam_role}]"})
                content_array.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/jpeg",
                            "data": base64.b64encode(jpeg_bytes).decode(),
                        },
                    }
                )
            # Wrist camera close-ups for gripper event context
            if fi in plan.wrist_frame_set:
                for wrist_cam in plan.wrist_camera_for_frame.get(fi, []):
                    jpeg_bytes = wrist_camera_frames.get(wrist_cam, {}).get(fi)
                    if jpeg_bytes is None:
                        continue
                    wrist_role = detect_camera_roles([wrist_cam]).get(wrist_cam, "wrist camera")
                    content_array.append(
                        {"type": "text", "text": f"[Camera: {wrist_role} \u2014 grasp closeup]"}
                    )
                    content_array.append(
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/jpeg",
                                "data": base64.b64encode(jpeg_bytes).decode(),
                            },
                        }
                    )

        system_prompt, user_preamble = build_prompt(
            task_context=task_context,
            arm_config=arm_config,
            proprio_preamble_notes=plan.proprio_preamble_notes,
            has_wrist_views=bool(plan.wrist_frame_set),
        )
        is_bimanual = arm_config is not None and arm_config.is_bimanual
        item_properties = {
            "frame_index": {"type": "integer"},
            "description": {"type": "string"},
        }
        required_fields = ["frame_index", "description"]
        if is_bimanual:
            item_properties["left_arm_description"] = {"type": "string"}
            item_properties["right_arm_description"] = {"type": "string"}
            required_fields.extend(["left_arm_description", "right_arm_description"])
        output_config = {
            "format": {
                "type": "json_schema",
                "schema": {
                    "type": "object",
                    "properties": {
                        "annotations": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": item_properties,
                                "required": required_fields,
                                "additionalProperties": False,
                            },
                        },
                        "episode_summary": {"type": "string"},
                    },
                    "required": ["annotations", "episode_summary"],
                    "additionalProperties": False,
                },
            }
        }
        user_content = [
            {"type": "text", "text": user_preamble},
            *content_array,
            {
                "type": "text",
                "text": (
                    "Output a JSON object with an 'annotations' array "
                    "containing one entry per DESCRIBE THIS FRAME image, "
                    "and an 'episode_summary' string."
                ),
            },
        ]
        return system_prompt, user_content, output_config, is_bimanual

    def _build_result_from_payload(
        self,
        *,
        data: dict,
        input_tokens: int,
        output_tokens: int,
        service_tier: str | None,
        is_bimanual: bool,
        batch_mode: bool,
    ) -> AdapterResult:
        """Convert Claude JSON payload + usage into normalized AdapterResult."""
        raw_annotations = data.get("annotations", [])
        episode_summary = str(data.get("episode_summary", "") or "")
        annotations: list[FrameAnnotation] = []
        for entry in raw_annotations:
            arm_actions: dict[str, str] = {}
            arm_descriptions: dict[str, str] = {}
            if is_bimanual:
                left_desc = entry.get("left_arm_description", "")
                right_desc = entry.get("right_arm_description", "")
                if left_desc:
                    arm_descriptions["left"] = left_desc
                if right_desc:
                    arm_descriptions["right"] = right_desc
            annotations.append(
                FrameAnnotation(
                    frame_index=entry.get("frame_index", 0),
                    action="",
                    description=entry.get("description", ""),
                    arm_actions=arm_actions,
                    arm_descriptions=arm_descriptions,
                )
            )
        cost_usd = compute_cost(
            MODEL_ID,
            input_tokens,
            output_tokens,
            service_tier=service_tier,
            batch_mode=batch_mode,
        )
        return AdapterResult(
            adapter_name="claude",
            annotations=annotations,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            model_id=MODEL_ID,
            raw_response=data,
            episode_summary=episode_summary,
        )

    @staticmethod
    def _extract_text_from_message(message: object) -> str:
        """Extract concatenated text blocks from a Claude Message object."""
        content = getattr(message, "content", None) or []
        text_parts: list[str] = []
        for block in content:
            if getattr(block, "type", None) == "text":
                text_val = getattr(block, "text", None)
                if text_val:
                    text_parts.append(str(text_val))
        text = "\n".join(text_parts).strip()
        if not text:
            raise RuntimeError("Claude batch response did not contain text content")
        return text
