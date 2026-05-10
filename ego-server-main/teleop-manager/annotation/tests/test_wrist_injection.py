"""Tests for wrist camera injection in VLM prompts."""

from __future__ import annotations

import numpy as np

from annotator.frame_sampler import build_description_grid
from annotator.prompt_builder import build_prompt, build_visual_frame_plan
from annotator.schemas import (
    FrameSample,
    PipelineConfig,
    ProprioceptionEvent,
    ProprioceptionResult,
)


# ======================================================================
# FrameSample.arm backward compatibility
# ======================================================================


class TestFrameSampleArm:
    def test_default_arm_is_empty(self):
        fs = FrameSample(frame_index=10, seconds=0.5, trigger="sparse")
        assert fs.arm == ""

    def test_explicit_arm(self):
        fs = FrameSample(frame_index=10, seconds=0.5, trigger="gripper_event", arm="left")
        assert fs.arm == "left"

    def test_arm_does_not_break_existing_usage(self):
        """FrameSample created without arm should behave identically to before."""
        fs = FrameSample(frame_index=42, seconds=1.4, trigger="transition_zone")
        assert fs.frame_index == 42
        assert fs.seconds == 1.4
        assert fs.trigger == "transition_zone"
        assert fs.arm == ""


# ======================================================================
# build_description_grid populating arm field
# ======================================================================


def _make_proprio(
    events: list[ProprioceptionEvent],
    n_frames: int = 300,
    fps: float = 30.0,
) -> ProprioceptionResult:
    return ProprioceptionResult(
        events=events,
        motion_phases=[],
        frame_count=n_frames,
        is_bimanual=False,
        fps=fps,
        changepoints=[],
    )


class TestDescriptionGridArm:
    def test_gripper_events_have_arm(self):
        events = [
            ProprioceptionEvent(
                frame_index=50, seconds=1.67,
                event_type="gripper_close", arm="left",
            ),
            ProprioceptionEvent(
                frame_index=100, seconds=3.33,
                event_type="gripper_open", arm="right",
            ),
        ]
        proprio = _make_proprio(events)
        grid = build_description_grid(proprio)

        arm_by_frame = {fs.frame_index: fs.arm for fs in grid if fs.arm}
        assert arm_by_frame.get(50) == "left"
        assert arm_by_frame.get(100) == "right"

    def test_velocity_events_have_no_arm(self):
        events = [
            ProprioceptionEvent(
                frame_index=80, seconds=2.67,
                event_type="velocity_zero", arm="single",
            ),
        ]
        proprio = _make_proprio(events)
        grid = build_description_grid(proprio)

        for fs in grid:
            if fs.frame_index == 80:
                # velocity events don't populate arm
                assert fs.arm == ""
                break

    def test_non_event_frames_have_empty_arm(self):
        proprio = _make_proprio([])
        grid = build_description_grid(proprio)
        assert all(fs.arm == "" for fs in grid)


# ======================================================================
# build_visual_frame_plan
# ======================================================================


def _make_grid(
    n_frames: int = 10,
    fps: float = 30.0,
    gripper_frames: list[tuple[int, str]] | None = None,
) -> list[FrameSample]:
    """Build a minimal description grid for testing."""
    grid: list[FrameSample] = []
    gripper_set = {f: arm for f, arm in (gripper_frames or [])}
    for i in range(0, n_frames * int(fps), int(fps)):
        if i in gripper_set:
            trigger = "gripper_event"
            arm = gripper_set[i]
        else:
            trigger = "sparse"
            arm = ""
        grid.append(FrameSample(
            frame_index=i,
            seconds=i / fps,
            trigger=trigger,
            arm=arm,
        ))
    return grid


class TestBuildVisualFramePlan:
    def test_no_wrist_cameras_returns_empty_wrist_set(self):
        grid = _make_grid(gripper_frames=[(30, "single")])
        plan = build_visual_frame_plan(
            description_grid=grid,
            proprio_events_text="",
            episode_fps=30.0,
            visual_context_frames=2,
            max_images=100,
            camera_count=1,
            wrist_cameras=None,
        )
        assert plan.wrist_frame_set == set()
        assert plan.wrist_camera_for_frame == {}

    def test_wrist_disabled_returns_empty(self):
        grid = _make_grid(gripper_frames=[(30, "single")])
        plan = build_visual_frame_plan(
            description_grid=grid,
            proprio_events_text="",
            episode_fps=30.0,
            visual_context_frames=2,
            max_images=100,
            camera_count=1,
            wrist_cameras={"left": "cam_left_wrist", "right": None},
            wrist_enabled=False,
        )
        assert plan.wrist_frame_set == set()

    def test_wrist_frames_near_gripper_events(self):
        grid = _make_grid(gripper_frames=[(30, "single")])
        plan = build_visual_frame_plan(
            description_grid=grid,
            proprio_events_text="",
            episode_fps=30.0,
            visual_context_frames=2,
            max_images=100,
            camera_count=1,
            wrist_cameras={"left": "cam_left_wrist", "right": None},
            wrist_context_frames=1,
        )
        # Frame 30 is a gripper event; ±1 context. Only frame 30 itself
        # is in the visual set (grid frames), so wrist should include it.
        assert 30 in plan.wrist_frame_set
        # Camera should be the left wrist (single arm uses whatever's available)
        assert "cam_left_wrist" in plan.wrist_camera_for_frame.get(30, [])

    def test_bimanual_arm_mapping(self):
        grid = [
            FrameSample(frame_index=10, seconds=0.33, trigger="sparse"),
            FrameSample(frame_index=30, seconds=1.0, trigger="gripper_event", arm="left"),
            FrameSample(frame_index=60, seconds=2.0, trigger="gripper_event", arm="right"),
            FrameSample(frame_index=90, seconds=3.0, trigger="sparse"),
        ]
        plan = build_visual_frame_plan(
            description_grid=grid,
            proprio_events_text="",
            episode_fps=30.0,
            visual_context_frames=2,
            max_images=100,
            camera_count=1,
            wrist_cameras={"left": "cam_left_wrist", "right": "cam_right_wrist"},
            wrist_context_frames=0,  # only the exact event frame
        )
        assert plan.wrist_camera_for_frame.get(30) == ["cam_left_wrist"]
        assert plan.wrist_camera_for_frame.get(60) == ["cam_right_wrist"]

    def test_budget_trimming(self):
        """When budget is tight, wrist frames should be trimmed first."""
        # Create a grid that fills nearly all the budget
        grid = [
            FrameSample(frame_index=i, seconds=i / 30.0, trigger="sparse")
            for i in range(98)
        ]
        # Add 2 gripper events
        grid.append(FrameSample(frame_index=98, seconds=98 / 30.0, trigger="gripper_event", arm="left"))
        grid.append(FrameSample(frame_index=99, seconds=99 / 30.0, trigger="gripper_event", arm="right"))

        plan = build_visual_frame_plan(
            description_grid=grid,
            proprio_events_text="",
            episode_fps=30.0,
            visual_context_frames=0,  # no context to keep frame count = grid size
            max_images=100,
            camera_count=1,
            wrist_cameras={"left": "cam_left_wrist", "right": "cam_right_wrist"},
            wrist_context_frames=0,
        )
        # 100 primary frames + 2 wrist = 102 > 100, so wrist should be trimmed
        primary_count = len(plan.sorted_visual_frames)
        wrist_count = sum(len(c) for c in plan.wrist_camera_for_frame.values())
        assert primary_count + wrist_count <= 100

    def test_no_gripper_events_no_wrist(self):
        """When there are no gripper events, no wrist frames should be added."""
        grid = _make_grid()  # no gripper events
        plan = build_visual_frame_plan(
            description_grid=grid,
            proprio_events_text="",
            episode_fps=30.0,
            visual_context_frames=2,
            max_images=100,
            camera_count=1,
            wrist_cameras={"left": "cam_left_wrist", "right": None},
        )
        assert plan.wrist_frame_set == set()

    def test_wrist_only_on_visual_frames(self):
        """Wrist frames must be a subset of sorted_visual_frames."""
        grid = _make_grid(gripper_frames=[(30, "single")])
        plan = build_visual_frame_plan(
            description_grid=grid,
            proprio_events_text="",
            episode_fps=30.0,
            visual_context_frames=2,
            max_images=100,
            camera_count=1,
            wrist_cameras={"left": "cam_left_wrist", "right": None},
            wrist_context_frames=5,  # wide context
        )
        visual_set = set(plan.sorted_visual_frames)
        assert plan.wrist_frame_set.issubset(visual_set)


# ======================================================================
# build_prompt wrist guidance
# ======================================================================


class TestBuildPromptWristGuidance:
    def test_no_wrist_views_no_guidance(self):
        _, preamble = build_prompt({"description": "test", "objects": []})
        assert "wrist camera" not in preamble

    def test_wrist_views_adds_guidance(self):
        _, preamble = build_prompt(
            {"description": "test", "objects": []},
            has_wrist_views=True,
        )
        assert "wrist camera" in preamble
        assert "grasp closeup" in preamble


# ======================================================================
# PipelineConfig new fields
# ======================================================================


class TestWristVLMConfig:
    def test_defaults(self):
        cfg = PipelineConfig()
        assert cfg.wrist_camera_inject_in_vlm is True
        assert cfg.wrist_camera_vlm_context_frames == 1

    def test_override(self):
        cfg = PipelineConfig(
            wrist_camera_inject_in_vlm=False,
            wrist_camera_vlm_context_frames=3,
        )
        assert cfg.wrist_camera_inject_in_vlm is False
        assert cfg.wrist_camera_vlm_context_frames == 3
