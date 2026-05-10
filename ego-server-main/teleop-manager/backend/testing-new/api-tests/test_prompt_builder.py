from core.ensemble.prompt_builder import (
    build_prompt,
    resolve_wrist_cameras,
    select_cameras,
)
from core.ensemble.schemas import ArmConfig


TASK_CONTEXT = {
    "description": "Fold the towel into a rectangle",
    "objects": ["towel", "table"],
}


# ======================================================================
# Single-arm prompt tests
# ======================================================================


def test_prompt_single_arm_has_observation_rule() -> None:
    system_prompt, _ = build_prompt(
        proprio_events_text="PROPRIOCEPTIVE EVENTS: none",
        motion_summary_text="MOTION SUMMARY: none",
        task_context=TASK_CONTEXT,
    )

    assert "ACTION OBSERVATION RULE" in system_prompt
    assert "action verb" in system_prompt.lower()
    assert "TASK: Fold the towel" in system_prompt
    assert "OBJECTS IN SCENE: towel, table" in system_prompt
    # Should NOT have bimanual content
    assert "PER-ARM" not in system_prompt
    assert "left_arm_description" not in system_prompt


def test_prompt_single_arm_has_rich_adapter_intro() -> None:
    """Verify the unified prompt includes the rich verb list and spatial cues."""
    system_prompt, _ = build_prompt(
        proprio_events_text="PROPRIOCEPTIVE EVENTS: none",
        motion_summary_text="MOTION SUMMARY: none",
        task_context=TASK_CONTEXT,
    )

    # Claude's richer adapter_intro includes these verbs
    assert "lower" in system_prompt
    assert "release" in system_prompt
    assert "push" in system_prompt
    assert "rotate" in system_prompt
    assert "spatial relationship" in system_prompt


# ======================================================================
# Bimanual prompt tests
# ======================================================================


BIMANUAL_ARM_CONFIG = ArmConfig(arms=["left", "right"], is_bimanual=True)


def test_prompt_bimanual_has_per_arm_observation_rule() -> None:
    system_prompt, _ = build_prompt(
        proprio_events_text="PROPRIOCEPTIVE EVENTS: none",
        motion_summary_text="MOTION SUMMARY: none",
        task_context=TASK_CONTEXT,
        arm_config=BIMANUAL_ARM_CONFIG,
    )

    assert "PER-ARM ACTION OBSERVATION RULE" in system_prompt
    assert "LEFT arm" in system_prompt
    assert "RIGHT arm" in system_prompt
    assert "left_arm_description" in system_prompt
    assert "right_arm_description" in system_prompt
    assert "Stabilizer" in system_prompt


# ======================================================================
# Vocabulary label integration
# ======================================================================


def test_prompt_includes_task_vocab_when_present() -> None:
    task_with_vocab = {
        "description": "Fold the towel",
        "objects": ["towel"],
        "vocabulary_labels": ["grasp towel", "transport towel", "release towel"],
    }

    system_prompt, _ = build_prompt("", "", task_with_vocab)
    assert "TASK-SPECIFIC ACTIONS" in system_prompt
    assert "grasp towel" in system_prompt


def test_prompt_omits_vocab_block_when_no_labels() -> None:
    system_prompt, _ = build_prompt("", "", TASK_CONTEXT)
    assert "TASK-SPECIFIC ACTIONS" not in system_prompt


# ======================================================================
# Preamble tests
# ======================================================================


def test_prompt_preamble_has_describe_instruction() -> None:
    _, preamble = build_prompt(
        proprio_events_text="PROPRIOCEPTIVE EVENTS: none",
        motion_summary_text="MOTION SUMMARY: none",
        task_context=TASK_CONTEXT,
    )

    assert "DESCRIBE THIS FRAME" in preamble
    assert "proprioceptive" in preamble


def test_prompt_vision_first_hierarchy() -> None:
    """Preamble establishes vision-primary, proprio-secondary hierarchy."""
    system_prompt, preamble = build_prompt(
        proprio_events_text="PROPRIOCEPTIVE EVENTS: none",
        motion_summary_text="MOTION SUMMARY: none",
        task_context=TASK_CONTEXT,
    )

    # Preamble: vision-first rule present, proprio demoted to disambiguation
    assert "VISION-FIRST" in preamble
    assert "what the IMAGE shows" in preamble
    assert "gripper-close event does NOT mean a grasp" in preamble

    # Observation rules: retraction language present
    assert "retraction" in system_prompt or "retracting" in system_prompt
    assert "Retracts" in system_prompt


def test_prompt_preamble_same_regardless_of_duration() -> None:
    """The unified prompt no longer varies by episode duration."""
    _, short_preamble = build_prompt(
        proprio_events_text="PROPRIOCEPTIVE EVENTS: none",
        motion_summary_text="MOTION SUMMARY: none",
        task_context=TASK_CONTEXT,
        episode_duration_secs=45.0,
    )
    _, long_preamble = build_prompt(
        proprio_events_text="PROPRIOCEPTIVE EVENTS: none",
        motion_summary_text="MOTION SUMMARY: none",
        task_context=TASK_CONTEXT,
        episode_duration_secs=180.0,
    )

    assert short_preamble == long_preamble
    # Should NOT have the old step-based preamble
    assert "Step 1" not in short_preamble


# ======================================================================
# Camera selection tests
# ======================================================================


def test_camera_selection_auto_prefers_third_person() -> None:
    cams = ["cam_left_wrist", "cam_high", "cam_right_wrist"]
    selected = select_cameras(cams, max_cameras=1)
    assert selected == ["cam_high"]


def test_camera_selection_preferred_first_honors_order() -> None:
    cams = ["cam_low", "cam_high", "cam_left_wrist"]
    selected = select_cameras(
        cams,
        max_cameras=2,
        selection_mode="preferred_first",
        preferred_order=["cam_low", "cam_high"],
    )
    assert selected == ["cam_low", "cam_high"]


def test_camera_selection_preferred_first_falls_back_beyond_allowlist() -> None:
    cams = ["cam_low", "cam_high", "cam_left_wrist"]
    selected = select_cameras(
        cams,
        max_cameras=2,
        selection_mode="preferred_first",
        allowlist=["cam_low"],
        preferred_order=["cam_low"],
    )
    assert selected == ["cam_low", "cam_high"]


def test_camera_selection_allowlist_only_filters() -> None:
    cams = ["cam_low", "cam_high", "cam_left_wrist"]
    selected = select_cameras(
        cams,
        max_cameras=2,
        selection_mode="allowlist_only",
        allowlist=["cam_left_wrist"],
    )
    assert selected == ["cam_left_wrist"]


def test_resolve_wrist_cameras_auto_detects_left_right() -> None:
    cams = ["cam_high", "cam_left_wrist", "cam_right_wrist"]
    resolved = resolve_wrist_cameras(cams, auto_detect=True)
    assert resolved["left"] == "cam_left_wrist"
    assert resolved["right"] == "cam_right_wrist"


def test_resolve_wrist_cameras_manual_override_requires_match() -> None:
    cams = ["cam_high", "left_hand_cam", "right_hand_cam"]
    resolved = resolve_wrist_cameras(
        cams,
        left_name="left_hand_cam",
        right_name="missing_cam",
        auto_detect=False,
    )
    assert resolved["left"] == "left_hand_cam"
    assert resolved["right"] is None
