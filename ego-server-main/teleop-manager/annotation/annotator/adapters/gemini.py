"""Gemini 2.5 Pro adapter with frame-by-frame image input.

Sends grid frames as inline JPEG images from a single third-person camera,
matching the approach used by the Claude and GPT-5-mini adapters.  Each frame
is labeled with its exact frame index and timestamp so the model can return
precise frame-level annotations without timestamp rounding issues.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

from google import genai
from google.genai import types

from annotator.adapters.base import VLMAdapter
from annotator.batch_limits import get_poll_semaphore, get_submit_semaphore
from annotator.cost import GEMINI_MODEL_ID, compute_cost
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

MODEL_ID = GEMINI_MODEL_ID


class GeminiAdapter(VLMAdapter):
    """Gemini 2.5 Pro -- frame-by-frame images, 1 third-person camera."""

    @property
    def name(self) -> str:
        return "gemini"

    @property
    def supports_batch_mode(self) -> bool:
        return True

    def __init__(self, api_key: str) -> None:
        self.client = genai.Client(api_key=api_key)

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
                        str(batch_state.get("error") or "Gemini batch request failed")
                    )
                if asyncio.get_running_loop().time() >= deadline:
                    raise RuntimeError(
                        f"Gemini batch {batch_state.get('job_id', '<unknown>')} "
                        f"timed out after {timeout_secs}s"
                    )
                await asyncio.sleep(float(max(0.2, config.batch_poll_interval_secs)))

        content_parts, generate_config, is_bimanual, valid_frame_indices = self._build_request_payload(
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
        response = await self.client.aio.models.generate_content(
            model=MODEL_ID,
            contents=content_parts,
            config=generate_config,
        )
        return self._build_result_from_response(
            response=response,
            valid_frame_indices=valid_frame_indices,
            description_grid_len=len(description_grid),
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
        """Submit Gemini batch request and return serializable batch state."""
        config = config or PipelineConfig()
        content_parts, generate_config, is_bimanual, valid_frame_indices = self._build_request_payload(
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
            batch_job = await self.client.aio.batches.create(
                model=MODEL_ID,
                src=[
                    types.InlinedRequest(
                        model=MODEL_ID,
                        contents=content_parts,
                        metadata={"custom_id": custom_id},
                        config=generate_config,
                    )
                ],
            )
        now = datetime.now(timezone.utc)
        return {
            "provider": "google",
            "job_id": str(getattr(batch_job, "name", "")),
            "custom_id": custom_id,
            "poll_attempt": 0,
            "submitted_at": now.isoformat(),
            "next_poll_at": now.isoformat(),
            "deadline_at": (now + timedelta(seconds=max(30, int(config.batch_timeout_secs)))).isoformat(),
            "last_provider_state": self._normalize_batch_state(getattr(batch_job, "state", None)),
            "meta": {
                "is_bimanual": bool(is_bimanual),
                "frame_indices": sorted(int(x) for x in valid_frame_indices),
            },
        }

    async def collect_batch_annotation(
        self,
        *,
        batch_state: dict,
        config: PipelineConfig | None = None,
    ) -> tuple[str, AdapterResult | None, dict]:
        """Poll Gemini batch once and return processing/completed/failed."""
        _ = config
        updated_state = dict(batch_state or {})
        job_name = str(updated_state.get("job_id") or "").strip()
        custom_id = str(updated_state.get("custom_id") or "").strip()
        if not job_name or not custom_id:
            updated_state["error"] = "Gemini batch state missing job_id/custom_id"
            return "failed", None, updated_state

        async with get_poll_semaphore(self.name):
            batch_job = await self.client.aio.batches.get(name=job_name)
        state = self._normalize_batch_state(getattr(batch_job, "state", None))
        updated_state["last_provider_state"] = state
        updated_state["last_polled_at"] = datetime.now(timezone.utc).isoformat()
        if state in {"JOB_STATE_SUCCEEDED", "JOB_STATE_PARTIALLY_SUCCEEDED"}:
            pass
        elif state in {
            "JOB_STATE_FAILED",
            "JOB_STATE_CANCELLED",
            "JOB_STATE_CANCELLING",
            "JOB_STATE_EXPIRED",
        }:
            updated_state["error"] = (
                f"Gemini batch {getattr(batch_job, 'name', '<unknown>')} ended with state={state}"
            )
            return "failed", None, updated_state
        else:
            return "processing", None, updated_state

        dest = getattr(batch_job, "dest", None)
        inlined_responses = getattr(dest, "inlined_responses", None) or []
        if not inlined_responses:
            updated_state["error"] = "Gemini batch succeeded but returned no inline responses"
            return "failed", None, updated_state

        response = None
        for row in inlined_responses:
            metadata = getattr(row, "metadata", None) or {}
            if metadata.get("custom_id") != custom_id:
                continue
            error = getattr(row, "error", None)
            if error is not None:
                updated_state["error"] = f"Gemini batch request errored: {error}"
                return "failed", None, updated_state
            response = getattr(row, "response", None)
            break
        if response is None:
            updated_state["error"] = "Gemini batch completed without a matching response row"
            return "failed", None, updated_state

        meta = updated_state.get("meta") or {}
        valid_frame_indices = {int(x) for x in (meta.get("frame_indices") or [])}
        is_bimanual = bool(meta.get("is_bimanual", False))
        result = self._build_result_from_response(
            response=response,
            valid_frame_indices=valid_frame_indices,
            description_grid_len=len(valid_frame_indices),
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
    ) -> tuple[list[types.Part], types.GenerateContentConfig, bool, set[int]]:
        """Build Gemini request payload and schema."""
        camera_names = list(episode_video_paths.keys())
        selected_cameras = select_cameras(
            camera_names,
            max_cameras=max(1, int(config.adapter_camera_count.get("gemini", 1))),
            selection_mode=config.camera_selection_mode,
            allowlist=config.camera_allowlist,
            preferred_order=config.camera_preferred_order,
            strict=config.camera_strict,
        )
        if not selected_cameras:
            raise RuntimeError("Gemini adapter: no cameras available")
        camera_roles = detect_camera_roles(selected_cameras)

        # Resolve wrist cameras for close-up injection
        wrist_info = resolve_wrist_cameras(
            camera_names,
            left_name=config.wrist_camera_left_name,
            right_name=config.wrist_camera_right_name,
            auto_detect=config.wrist_camera_auto_detect,
        )
        wrist_cameras = {"left": wrist_info["left"], "right": wrist_info["right"]}

        valid_frame_indices = {fs.frame_index for fs in description_grid}

        max_gemini_images = 100
        plan = build_visual_frame_plan(
            description_grid=description_grid,
            proprio_events_text=proprio_events_text,
            episode_fps=episode_fps,
            visual_context_frames=config.claude_visual_context_frames,
            max_images=max_gemini_images,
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

        system_instruction, user_preamble = build_prompt(
            task_context=task_context,
            arm_config=arm_config,
            proprio_preamble_notes=plan.proprio_preamble_notes,
            has_wrist_views=bool(plan.wrist_frame_set),
        )
        dur_suffix = f"/{plan.episode_duration:.1f}s" if plan.episode_duration > 0 else ""

        content_parts: list[types.Part] = [types.Part.from_text(text=user_preamble)]
        for fi in plan.sorted_visual_frames:
            seconds = fi / episode_fps
            if fi in plan.grid_frame_set:
                label = f"[Frame {fi}, {seconds:.1f}s{dur_suffix}] -- DESCRIBE THIS FRAME"
            else:
                label = f"[Frame {fi}, {seconds:.1f}s{dur_suffix} -- visual context]"
            content_parts.append(types.Part.from_text(text=label))
            if fi in plan.inline_hints:
                for hint in plan.inline_hints[fi]:
                    content_parts.append(types.Part.from_text(text=f"  {hint}"))
            for cam_name in selected_cameras:
                jpeg_bytes = per_camera_frames.get(cam_name, {}).get(fi)
                if jpeg_bytes is None:
                    continue
                cam_role = camera_roles.get(cam_name, "camera")
                content_parts.append(types.Part.from_text(text=f"[Camera: {cam_role}]"))
                content_parts.append(
                    types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg")
                )
            # Wrist camera close-ups for gripper event context
            if fi in plan.wrist_frame_set:
                for wrist_cam in plan.wrist_camera_for_frame.get(fi, []):
                    jpeg_bytes = wrist_camera_frames.get(wrist_cam, {}).get(fi)
                    if jpeg_bytes is None:
                        continue
                    wrist_role = detect_camera_roles([wrist_cam]).get(wrist_cam, "wrist camera")
                    content_parts.append(
                        types.Part.from_text(text=f"[Camera: {wrist_role} \u2014 grasp closeup]")
                    )
                    content_parts.append(
                        types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg")
                    )
        content_parts.append(
            types.Part.from_text(
                text=(
                    "Output a JSON object with an 'annotations' array containing one entry "
                    "per DESCRIBE THIS FRAME image (use the exact frame_index from each label), "
                    "and an 'episode_summary' string."
                )
            )
        )

        is_bimanual = arm_config is not None and arm_config.is_bimanual
        item_properties = {
            "frame_index": {"type": "INTEGER"},
            "description": {"type": "STRING"},
        }
        required_fields = ["frame_index", "description"]
        if is_bimanual:
            item_properties["left_arm_description"] = {"type": "STRING"}
            item_properties["right_arm_description"] = {"type": "STRING"}
            required_fields.extend(["left_arm_description", "right_arm_description"])
        response_schema = {
            "type": "OBJECT",
            "properties": {
                "annotations": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": item_properties,
                        "required": required_fields,
                    },
                },
                "episode_summary": {"type": "STRING"},
            },
            "required": ["annotations", "episode_summary"],
        }
        generate_config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=response_schema,
            temperature=0,
        )
        return content_parts, generate_config, is_bimanual, valid_frame_indices

    def _build_result_from_response(
        self,
        *,
        response: object,
        valid_frame_indices: set[int],
        description_grid_len: int,
        is_bimanual: bool,
        batch_mode: bool,
    ) -> AdapterResult:
        """Parse Gemini response object into normalized AdapterResult."""
        raw_text = self._extract_response_text(response)
        try:
            parsed = json.loads(raw_text)
        except (json.JSONDecodeError, TypeError) as exc:
            logger.error(
                "Gemini: JSON parse failed. Raw response: %s",
                raw_text or "<no text>",
            )
            raise RuntimeError(f"Gemini response JSON parse error: {exc}") from exc

        # Handle object wrapper (new) or flat array (backward compat)
        if isinstance(parsed, dict):
            annotations_data = parsed.get("annotations", [])
            episode_summary = str(parsed.get("episode_summary", "") or "")
        else:
            annotations_data = parsed
            episode_summary = ""

        annotations: list[FrameAnnotation] = []
        for entry in annotations_data:
            fi = int(entry.get("frame_index", 0) or 0)
            if valid_frame_indices and fi not in valid_frame_indices:
                closest = min(valid_frame_indices, key=lambda x: abs(x - fi))
                logger.debug(
                    "Gemini: snapping frame_index %d -> %d (nearest grid)",
                    fi,
                    closest,
                )
                fi = closest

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
                    frame_index=fi,
                    action="",
                    description=entry.get("description", ""),
                    arm_actions=arm_actions,
                    arm_descriptions=arm_descriptions,
                )
            )

        if description_grid_len > 0 and len(annotations) < description_grid_len:
            logger.warning(
                "Gemini: received %d annotations for %d grid frames "
                "(some frames may be indistinguishable)",
                len(annotations),
                description_grid_len,
            )

        usage = getattr(response, "usage_metadata", None)
        input_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
        output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
        cost_usd = compute_cost(
            MODEL_ID,
            input_tokens,
            output_tokens,
            batch_mode=batch_mode,
        )
        return AdapterResult(
            adapter_name="gemini",
            annotations=annotations,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            model_id=MODEL_ID,
            raw_response=annotations_data,
            episode_summary=episode_summary,
        )

    @staticmethod
    def _normalize_batch_state(state: object) -> str:
        if hasattr(state, "value"):
            return str(getattr(state, "value")).upper()
        return str(state or "").upper()

    @staticmethod
    def _extract_response_text(response: object) -> str:
        """Extract JSON text from Gemini response, with candidate fallback."""
        raw_text = (getattr(response, "text", "") or "").strip()
        if raw_text:
            return raw_text

        parts: list[str] = []
        for cand in getattr(response, "candidates", None) or []:
            content = getattr(cand, "content", None)
            for part in getattr(content, "parts", None) or []:
                text = getattr(part, "text", None)
                if text:
                    parts.append(str(text))
        return "\n".join(parts).strip()
