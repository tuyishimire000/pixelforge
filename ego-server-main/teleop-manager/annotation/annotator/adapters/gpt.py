"""GPT-5-mini adapter with low-detail images.

Sends grid frames as low-detail base64 images (85 tokens each) from
1 third-person camera.  Uses Chat Completions API with strict JSON
schema ``response_format`` for structured output.

Uses GPT-5-mini with strict JSON schema outputs for frame-level annotations.
"""

from __future__ import annotations

import base64
import json
import logging

from openai import AsyncOpenAI

from annotator.adapters.base import VLMAdapter
from annotator.cost import GPT5_MINI_MODEL_ID, compute_cost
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

MODEL_ID = GPT5_MINI_MODEL_ID


class GPTAdapter(VLMAdapter):
    """GPT-5-mini -- low-detail images, 1 third-person camera."""

    @property
    def name(self) -> str:
        return "gpt"

    def __init__(self, api_key: str | None = None) -> None:
        import os
        self.client = AsyncOpenAI(api_key=api_key or os.environ.get("OPENAI_API_KEY"))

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
        # ----------------------------------------------------------
        # 1. Select cameras (prefer third-person, max 2)
        # ----------------------------------------------------------
        camera_names = list(episode_video_paths.keys())
        selected_cameras = select_cameras(
            camera_names,
            max_cameras=max(1, int(config.adapter_camera_count.get("gpt", 1))),
            selection_mode=config.camera_selection_mode,
            allowlist=config.camera_allowlist,
            preferred_order=config.camera_preferred_order,
            strict=config.camera_strict,
        )
        if not selected_cameras:
            raise RuntimeError("GPT-5-mini adapter: no cameras available")

        # Resolve wrist cameras for close-up injection
        wrist_info = resolve_wrist_cameras(
            camera_names,
            left_name=config.wrist_camera_left_name,
            right_name=config.wrist_camera_right_name,
            auto_detect=config.wrist_camera_auto_detect,
        )
        wrist_cameras = {"left": wrist_info["left"], "right": wrist_info["right"]}

        # ----------------------------------------------------------
        # 2. Build visual frame plan (grid + context + wrist)
        # ----------------------------------------------------------
        max_gpt_images = 100
        plan = build_visual_frame_plan(
            description_grid=description_grid,
            proprio_events_text=proprio_events_text,
            episode_fps=episode_fps,
            visual_context_frames=config.claude_visual_context_frames,
            max_images=max_gpt_images,
            camera_count=len(selected_cameras),
            wrist_cameras=wrist_cameras if config.wrist_camera_inject_in_vlm else None,
            wrist_context_frames=config.wrist_camera_vlm_context_frames,
            wrist_enabled=config.wrist_camera_inject_in_vlm and config.wrist_camera_enabled,
        )

        # Extract JPEG frames per camera (no resize -- GPT-5-mini low-detail
        # downsamples to 512x512 internally)
        per_camera_frames: dict[str, dict[int, bytes]] = {}
        for cam_name in selected_cameras:
            video_path = episode_video_paths[cam_name]
            cam_vfps = (video_fps_map or {}).get(cam_name)
            frame_data = self._extract_frames_as_jpeg(
                video_path, plan.sorted_visual_frames, max_size=512,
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
                    video_path, wrist_indices, max_size=512,
                    data_fps=episode_fps if cam_vfps else None,
                    video_fps=cam_vfps,
                )
                wrist_camera_frames[cam_name] = {fi: data for fi, data in frame_data}

        # ----------------------------------------------------------
        # 3. Build content array with low-detail images
        # ----------------------------------------------------------
        system_prompt, user_preamble = build_prompt(
            task_context=task_context,
            arm_config=arm_config,
            proprio_preamble_notes=plan.proprio_preamble_notes,
            has_wrist_views=bool(plan.wrist_frame_set),
        )

        dur_suffix = f"/{plan.episode_duration:.1f}s" if plan.episode_duration > 0 else ""

        content_parts: list[dict] = [
            {"type": "text", "text": user_preamble},
        ]

        for fi in plan.sorted_visual_frames:
            seconds = fi / episode_fps
            if fi in plan.grid_frame_set:
                label = f"[Frame {fi}, {seconds:.1f}s{dur_suffix}] -- DESCRIBE THIS FRAME"
            else:
                label = f"[Frame {fi}, {seconds:.1f}s{dur_suffix} -- visual context]"
            content_parts.append(
                {"type": "text", "text": label}
            )
            if fi in plan.inline_hints:
                for hint in plan.inline_hints[fi]:
                    content_parts.append({"type": "text", "text": f"  {hint}"})

            for cam_name in selected_cameras:
                jpeg_bytes = per_camera_frames.get(cam_name, {}).get(fi)
                if jpeg_bytes is None:
                    continue

                b64 = base64.b64encode(jpeg_bytes).decode()
                content_parts.append(
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{b64}",
                            "detail": "low",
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
                    b64 = base64.b64encode(jpeg_bytes).decode()
                    content_parts.append(
                        {"type": "text", "text": f"[Camera: {wrist_role} \u2014 grasp closeup]"}
                    )
                    content_parts.append(
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{b64}",
                                "detail": "low",
                            },
                        }
                    )

        content_parts.append(
            {
                "type": "text",
                "text": (
                    "Output a JSON object with an 'annotations' array containing one entry "
                    "per DESCRIBE THIS FRAME image (use the exact frame_index from each label), "
                    "and an 'episode_summary' string summarizing the full task arc."
                ),
            }
        )

        # ----------------------------------------------------------
        # 4. Define strict JSON schema for structured output
        # ----------------------------------------------------------
        is_bimanual = arm_config is not None and arm_config.is_bimanual

        item_properties = {
            "frame_index": {"type": "integer"},
            "description": {"type": "string"},
        }
        required_fields = ["frame_index", "description"]

        if is_bimanual:
            item_properties["left_arm_description"] = {"type": "string"}
            item_properties["right_arm_description"] = {"type": "string"}
            required_fields.extend(
                [
                    "left_arm_description",
                    "right_arm_description",
                ]
            )

        schema_dict = {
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
        }

        # ----------------------------------------------------------
        # 5. Call Chat Completions API (NOT Responses API)
        # ----------------------------------------------------------
        response = await self.client.chat.completions.create(
            model=MODEL_ID,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": content_parts},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "episode_annotations",
                    "strict": True,
                    "schema": schema_dict,
                },
            },
            max_completion_tokens=16384,
        )

        # ----------------------------------------------------------
        # 6. Parse response
        # ----------------------------------------------------------
        choice = response.choices[0]
        raw_text = choice.message.content

        if not raw_text:
            finish = choice.finish_reason or "unknown"
            refusal = getattr(choice.message, "refusal", None)
            detail = f"refusal={refusal}" if refusal else f"finish_reason={finish}"
            raise RuntimeError(
                f"GPT-5-mini returned empty content ({detail})"
            )

        try:
            data = json.loads(raw_text)
            raw_annotations = data.get("annotations", [])
            episode_summary = str(data.get("episode_summary", "") or "")
        except json.JSONDecodeError as exc:
            logger.error(
                "GPT-5-mini: JSON parse failed. Raw response: %s", raw_text
            )
            raise RuntimeError(
                f"GPT-5-mini response JSON parse error: {exc}"
            ) from exc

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

        # ----------------------------------------------------------
        # 7. Token counts and cost
        # ----------------------------------------------------------
        input_tokens = response.usage.prompt_tokens
        output_tokens = response.usage.completion_tokens
        cost_usd = compute_cost(MODEL_ID, input_tokens, output_tokens)

        return AdapterResult(
            adapter_name="gpt",
            annotations=annotations,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            model_id=MODEL_ID,
            raw_response=data,
            episode_summary=episode_summary,
        )

    async def regenerate_segment_narration(
        self,
        video_path: str,
        start_frame: int,
        end_frame: int,
        label_text: str,
        fps: float = 30.0,
        num_frames: int = 5,
        *,
        data_fps: float | None = None,
        video_fps: float | None = None,
    ) -> str:
        """Regenerate narration for a single segment using GPT-5-mini.

        Extracts evenly-spaced frames from the segment, sends them with
        minimal context, and returns a concise narration.
        """
        total = end_frame - start_frame + 1
        if total <= num_frames:
            frame_indices = list(range(start_frame, end_frame + 1))
        else:
            step = total / num_frames
            frame_indices = [int(start_frame + i * step) for i in range(num_frames)]

        frame_data = self._extract_frames_as_jpeg(
            video_path, frame_indices, max_size=512,
            data_fps=data_fps, video_fps=video_fps,
        )
        if not frame_data:
            return f"[Could not extract frames for segment {start_frame}-{end_frame}]"

        effective_fps = data_fps if data_fps is not None and data_fps > 0 else fps
        start_sec = start_frame / effective_fps
        end_sec = end_frame / effective_fps

        content_parts: list[dict] = [
            {
                "type": "text",
                "text": (
                    f"This robot manipulation segment spans {start_sec:.1f}s to {end_sec:.1f}s "
                    f"and is labeled '{label_text}'. "
                    f"Write a concise 1-2 sentence narration describing what the robot is doing. "
                    f"Focus on the physical actions, objects being manipulated, and spatial relationships."
                ),
            },
        ]

        for fi, jpeg_bytes in frame_data:
            seconds = fi / effective_fps
            content_parts.append(
                {"type": "text", "text": f"[Frame {fi}, {seconds:.1f}s]"}
            )
            b64 = base64.b64encode(jpeg_bytes).decode()
            content_parts.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/jpeg;base64,{b64}",
                        "detail": "low",
                    },
                }
            )

        response = await self.client.chat.completions.create(
            model=MODEL_ID,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a robotics annotation assistant. "
                        "Generate concise, factual narrations for robot manipulation segments. "
                        "Describe what the robot arm is doing, what objects it interacts with, "
                        "and the outcome of the action."
                    ),
                },
                {"role": "user", "content": content_parts},
            ],
            max_completion_tokens=256,
        )

        return response.choices[0].message.content or ""
