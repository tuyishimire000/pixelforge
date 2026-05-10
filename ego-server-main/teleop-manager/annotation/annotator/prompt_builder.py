"""Unified prompt construction from task context and proprioception.

Produces a single prompt pair (system context, user preamble) shared by
all VLM adapters.  The prompt contains three layers:

1. **System context** -- task description, objects, captioning rules (cacheable)
2. **Episode context** -- proprioception events, motion summary (unique)
3. **Visual input + instructions** -- framing for interleaved images

Camera role detection and selection heuristics are included for
adapters which receive image input.

Per-arm action rule: VLMs provide action-oriented per-frame descriptions
and (for bimanual episodes) per-arm action descriptions. Labels are
assigned later during narration synthesis.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from annotator.schemas import ArmConfig, FrameSample
from annotator.primitives import ALL_STANDARD_VERBS, STANDARD_PRIMITIVES


# ======================================================================
# Action verb list derived from the standard manipulation primitives
# ======================================================================

def _standard_verbs_str() -> str:
    """Return the canonical manipulation verbs as a comma-separated string.

    The ordering follows the group hierarchy in ``STANDARD_PRIMITIVES``
    (Contact → Movement → Manipulation → State) so the prompt reads
    naturally from most common to least common actions.
    """
    ordered: list[str] = []
    for group in STANDARD_PRIMITIVES.values():
        for verb in group["verbs"]:
            if verb not in ordered:
                ordered.append(verb)
    return ", ".join(ordered)


# ======================================================================
# Observation rules — action-oriented (labels assigned during narration)
# ======================================================================


def _build_observation_rule_single(
    vocabulary_labels: list[str] | None = None,
) -> str:
    """Build the single-arm action observation rule.

    When task vocabulary labels are available they are included as
    concrete action examples, giving the VLM a stronger anchor than
    abstract verbs alone.
    """
    verbs = _standard_verbs_str()

    vocab_block = ""
    if vocabulary_labels:
        examples = ", ".join(f'"{v}"' for v in vocabulary_labels[:16])
        vocab_block = (
            f"\nTASK-SPECIFIC ACTIONS (use these when they match what you see): {examples}\n"
        )

    return (
        "ACTION OBSERVATION RULE\n"
        "For each frame, describe the robot's current action in the `description` field.\n"
        f"- Start with an action verb: {verbs}.\n"
        '- Name the object being acted upon and the spatial context (e.g. "grasps the red cup from the table edge").\n'
        '- Use present progressive for ongoing motion ("is reaching toward the cup").\n'
        '- Use simple present for instantaneous state changes ("contacts the lid", "releases the block").\n'
        "- If no motion is visible, describe the static state in terms of the action it relates to "
        '(e.g. "holds the cup steady at the bin edge" not "arm extended with gripper closed"). '
        "Name the object and spatial relationship.\n"
        '- When relevant, note the object\'s state (e.g. "lifts the now-upright cup" not just "lifts the cup").\n'
        "- Ground every claim in visible evidence: arm pose, gripper proximity to objects, visible contact.\n"
        "- Describe the actual motion direction and context — do not default to generic labels.\n"
        '- Do not use hedging language ("appears to", "seems to", "might be").\n'
        "\n"
        "TEMPORAL REASONING\n"
        "- Use surrounding context frames to determine the direction and phase of motion.\n"
        "- When a frame is ambiguous in isolation, infer the action from the visual sequence "
        '(e.g. arm closer to object than in previous frame → "is approaching the cup").\n'
        "- Still ground every claim in visible evidence. Do not narrate outcomes or predict actions "
        "beyond what the visual sequence shows.\n"
        "- Maintain consistent object naming across consecutive frames.\n"
        "- Track action phase progression: if the previous frame shows approach, this frame should show continued approach, contact, or grasp — not skip to release.\n"
        f"{vocab_block}\n"
        "EXAMPLES (for format calibration — do not reference these objects):\n"
        'GOOD: "Grasps the blue cup by the rim, gripper closing around the handle."\n'
        'GOOD: "Is lowering the block toward the target bin while maintaining vertical orientation."\n'
        'GOOD: "Pushes the block along the table surface toward the target zone."\n'
        'GOOD: "Aligns the lid above the container opening with gripper closed."\n'
        'BAD: "The arm appears to be near a cup on the table." (vague, hedging language)\n'
        'BAD: "The robot is performing a pick and place task." (too abstract, no specifics)\n'
        'BAD: "Successfully completed grasping the object." (outcome narration, not frame observation)\n'
        'BAD: "Closes gripper onto the towel sheet." (inferred from sensor data — image shows arm retracting with nothing in gripper)\n'
        'GOOD: "Is retracting from the bin after releasing the block (arm further from bin than in previous frame)."\n'
        'GOOD: "Approaches the cup from the left side, gripper opening in preparation."\n'
        'BAD: "Is near the bin." (no action verb, no temporal reasoning)\n'
    )


def _build_observation_rule_bimanual(
    vocabulary_labels: list[str] | None = None,
) -> str:
    """Build the bimanual action observation rule.

    When task vocabulary labels are available they are included as
    concrete action examples.
    """
    verbs = _standard_verbs_str()

    vocab_block = ""
    if vocabulary_labels:
        examples = ", ".join(f'"{v}"' for v in vocabulary_labels[:16])
        vocab_block = (
            f"\nTASK-SPECIFIC ACTIONS (use these when they match what you see): {examples}\n"
        )

    return (
        "PER-ARM ACTION OBSERVATION RULE\n"
        "This is a bimanual robot with a LEFT arm and a RIGHT arm.\n"
        "For each frame, describe each arm's action independently:\n"
        '- `description`: one sentence summarizing the coordinated action (e.g. "Left arm holds the container while right arm inserts the lid").\n'
        "- `left_arm_description`: what the LEFT arm is doing. Start with an action verb and name the target object.\n"
        "- `right_arm_description`: what the RIGHT arm is doing. Start with an action verb and name the target object.\n"
        "\n"
        f"Action verbs: {verbs}.\n"
        '- Use present progressive for ongoing motion ("is reaching toward"), simple present for state changes ("releases the cup").\n'
        "- When both arms coordinate on one task, describe each arm's role:\n"
        '  Stabilizer: "Holds the bowl steady" | Manipulator: "Stirs the contents" | Symmetric: "Both arms lift the tray from opposite edges."\n'
        "- For a stationary arm, describe the static state in terms of the action it relates to "
        '(e.g. "holds the container steady" not "arm stationary with gripper closed").\n'
        "- Specify gripper state (open/closed) when it changes or is task-relevant.\n"
        '- When relevant, note the object\'s state (e.g. "places the folded towel" not just "places the towel").\n'
        "- If an arm is clearly moving away from the workspace, describe the retraction.\n"
        '- Do not use hedging language ("appears to", "seems to", "might be").\n'
        "\n"
        "TEMPORAL REASONING\n"
        "- Use surrounding context frames to determine the direction and phase of motion for each arm.\n"
        "- When a frame is ambiguous in isolation, infer the action from the visual sequence "
        '(e.g. arm closer to object than in previous frame → "is approaching the cup").\n'
        "- Still ground every claim in visible evidence. Do not narrate outcomes or predict actions "
        "beyond what the visual sequence shows.\n"
        "- Maintain consistent object naming across consecutive frames.\n"
        "- Track action phase progression: if the previous frame shows approach, this frame should show continued approach, contact, or grasp — not skip to release.\n"
        f"{vocab_block}\n"
        "EXAMPLES (for format calibration — do not reference these objects):\n"
        'GOOD description: "Left arm holds the container steady while right arm lowers the lid into place."\n'
        'GOOD left_arm_description: "Holds the container rim with gripper closed, arm stationary."\n'
        'GOOD right_arm_description: "Is lowering the lid onto the container opening, gripper gripping the edge."\n'
        'GOOD right_arm_description: "Pushes the block toward the bin edge with gripper open."\n'
        'BAD: "The left arm is positioned near the object." (no action verb, vague)\n'
        'BAD: "Right arm appears to be doing something with the cup." (hedging, unspecific)\n'
        'BAD: "Right arm grasps the sheet." (inferred from sensor data — image shows arm retracting empty)\n'
        'GOOD description: "Left arm retracts after releasing the bolt while right arm approaches the next bolt."\n'
        'BAD: "Left arm is near the workspace." (no action verb, no temporal reasoning)\n'
    )


# ======================================================================
# Camera role detection and selection
# ======================================================================


def detect_camera_roles(camera_names: list[str]) -> dict[str, str]:
    """Heuristic role detection from camera naming conventions.

    Parameters
    ----------
    camera_names:
        Camera identifiers (e.g. ``"observation.images.env1"``).

    Returns
    -------
    dict[str, str]
        ``{camera_name: role_description}``.
    """
    roles: dict[str, str] = {}
    for name in camera_names:
        lower = name.lower()
        if "left_wrist" in lower or "cam_left_wrist" in lower:
            roles[name] = "left wrist camera"
        elif "right_wrist" in lower or "cam_right_wrist" in lower:
            roles[name] = "right wrist camera"
        elif "wrist" in lower:
            roles[name] = "wrist camera"
        elif "cam_high" in lower or "high" in lower:
            roles[name] = "overhead/environment camera"
        elif "cam_low" in lower or "low" in lower:
            roles[name] = "low angle camera"
        elif "env" in lower:
            roles[name] = "overhead/environment camera"
        else:
            roles[name] = "camera"
    return roles


def _is_third_person(name: str) -> bool:
    """Return True if camera name suggests third-person/overhead view."""
    lower = name.lower()
    return any(
        keyword in lower
        for keyword in ("env", "cam_high", "high", "cam_low", "low", "overhead")
    ) and "wrist" not in lower


def _camera_rank(name: str) -> tuple[int, str]:
    """Rank cameras by desirability for annotation (lower is better)."""
    lower = name.lower()
    if _is_third_person(name):
        return (0, lower)
    if "wrist" not in lower:
        return (1, lower)
    return (2, lower)


def _normalize_names(names: list[str]) -> set[str]:
    return {n.strip().lower() for n in names if n and n.strip()}


def _camera_tokens(name: str) -> set[str]:
    return {
        tok
        for tok in re.split(r"[^a-z0-9]+", str(name or "").lower())
        if tok
    }


def _score_wrist_camera(name: str, side: str) -> int:
    tokens = _camera_tokens(name)
    score = 0
    if side == "left":
        if {"left", "l", "lh"} & tokens:
            score += 3
    elif side == "right":
        if {"right", "r", "rh"} & tokens:
            score += 3

    if {"wrist", "hand", "gripper", "ee", "end", "effector"} & tokens:
        score += 4
    if {"cam", "camera", "observation", "images"} & tokens:
        score += 1
    if {"high", "low", "env", "overhead", "front", "top"} & tokens:
        score -= 2
    return score


def resolve_wrist_cameras(
    camera_names: list[str],
    *,
    left_name: str | None = None,
    right_name: str | None = None,
    auto_detect: bool = True,
) -> dict[str, object]:
    """Resolve left/right wrist cameras from available camera names.

    Returns a dict with resolved names and selection metadata:
    ``{"left": str|None, "right": str|None, "source": str, "available": list[str]}``
    """
    available = [str(c) for c in camera_names if str(c).strip()]
    by_norm = {c.lower(): c for c in available}

    left = None
    right = None
    source_parts: list[str] = []

    if left_name:
        left = by_norm.get(str(left_name).strip().lower())
        if left:
            source_parts.append("left_manual")
    if right_name:
        right = by_norm.get(str(right_name).strip().lower())
        if right:
            source_parts.append("right_manual")

    def pick_best(side: str, used: set[str]) -> str | None:
        best_name = None
        best_score = -999
        for name in available:
            if name in used:
                continue
            score = _score_wrist_camera(name, side)
            if score > best_score:
                best_score = score
                best_name = name
        if best_score < 4:
            return None
        return best_name

    if auto_detect:
        used = {c for c in [left, right] if c}
        if left is None:
            left = pick_best("left", used)
            if left:
                used.add(left)
                source_parts.append("left_auto")
        if right is None:
            right = pick_best("right", used)
            if right:
                used.add(right)
                source_parts.append("right_auto")

    source = "none"
    if source_parts:
        source = "+".join(source_parts)
    return {
        "left": left,
        "right": right,
        "source": source,
        "available": available,
    }


def select_cameras(
    camera_names: list[str],
    *,
    max_cameras: int,
    selection_mode: str = "auto",
    allowlist: list[str] | None = None,
    preferred_order: list[str] | None = None,
    strict: bool = False,
) -> list[str]:
    """Select cameras using configurable policy + heuristic fallback."""
    if not camera_names or max_cameras <= 0:
        return []

    allow_norm = _normalize_names(allowlist or [])
    preferred_norm = [n.strip().lower() for n in (preferred_order or []) if n and n.strip()]
    available_by_norm = {n.lower(): n for n in camera_names}

    candidates = list(camera_names)
    if selection_mode == "allowlist_only":
        candidates = [n for n in candidates if n.lower() in allow_norm]
        if strict and not candidates:
            return []
    if not candidates:
        candidates = list(camera_names)

    selected: list[str] = []
    selected_norm: set[str] = set()

    preferred_candidates = preferred_norm
    if selection_mode == "preferred_first" and not preferred_candidates and allow_norm:
        preferred_candidates = [n for n in camera_names if n.lower() in allow_norm]
        preferred_candidates = [n.strip().lower() for n in preferred_candidates]

    if selection_mode in ("preferred_first", "allowlist_only") and preferred_candidates:
        for norm_name in preferred_candidates:
            original = available_by_norm.get(norm_name)
            if original is None:
                continue
            if original not in candidates:
                continue
            if norm_name in selected_norm:
                continue
            selected.append(original)
            selected_norm.add(norm_name)
            if len(selected) >= max_cameras:
                return selected

        if strict and selection_mode == "preferred_first" and not selected:
            return []

    if selection_mode == "allowlist_only":
        ranked = sorted(
            [n for n in candidates if n.lower() not in selected_norm],
            key=_camera_rank,
        )
        selected.extend(ranked[: max(0, max_cameras - len(selected))])
        return selected[:max_cameras]

    ranked = sorted(
        [n for n in candidates if n.lower() not in selected_norm],
        key=_camera_rank,
    )
    selected.extend(ranked[: max(0, max_cameras - len(selected))])

    if strict and not selected:
        return []
    return selected[:max_cameras]


# Deprecated aliases — use ``select_cameras`` directly in new code.
select_cameras_for_claude = select_cameras
select_cameras_for_gpt = select_cameras


# ======================================================================
# Shared prompt construction helpers
# ======================================================================


def _build_system_context(
    description: str,
    objects_str: str,
    arm_config: ArmConfig | None,
    adapter_intro: str,
    vocabulary_labels: list[str] | None = None,
) -> str:
    """Build the common system-level context block used by all adapters."""
    is_bimanual = arm_config is not None and arm_config.is_bimanual

    observation_block = (
        _build_observation_rule_bimanual(vocabulary_labels)
        if is_bimanual
        else _build_observation_rule_single(vocabulary_labels)
    )

    episode_summary_instruction = (
        "\nEPISODE SUMMARY\n"
        "Provide an 'episode_summary' field (string, outside the per-frame annotations) "
        "with a 1-3 sentence present-tense overview of the episode's task arc.\n"
        "- Describe the goal and the sequence of phases (e.g. approach → grasp → transport → place → retract), "
        "not a frame-by-frame recap.\n"
        "- Name the specific objects involved and their transformations "
        "(e.g. 'picks up the red cup and places it in the bin' not 'manipulates an object').\n"
        "- For bimanual episodes, note each arm's role at key transitions "
        "(e.g. 'left arm stabilizes the container while right arm inserts the lid').\n"
    )

    output_instruction = (
        "OUTPUT FORMAT\n"
        "Required fields per frame: frame_index, description, left_arm_description, right_arm_description.\n"
        "Do not include separate label or action-category fields — action language belongs inside the description fields.\n"
        + episode_summary_instruction
        if is_bimanual
        else
        "OUTPUT FORMAT\n"
        "Required fields per frame: frame_index, description.\n"
        "Do not include separate label or action-category fields — action language belongs inside the description field.\n"
        + episode_summary_instruction
    )

    return (
        f"{adapter_intro}\n"
        "\n"
        f"TASK: {description}\n"
        f"OBJECTS IN SCENE: {objects_str}\n"
        f"{observation_block}"
        f"{output_instruction}"
    )


# ======================================================================
# Inline proprioception event mapping
# ======================================================================


_PROPRIO_EVENT_RE = re.compile(r"^- Frame (\d+) \([^)]+\): (.+)$")


def map_proprio_events_to_frames(
    proprio_events_text: str,
    visual_frame_indices: list[int],
) -> tuple[str, dict[int, list[str]]]:
    """Map proprioception events to their nearest visual frames for inline embedding.

    Parses the formatted proprio events text and assigns each event to the
    closest frame in *visual_frame_indices*.

    Returns
    -------
    tuple[str, dict[int, list[str]]]
        ``(preamble_notes, frame_hints)`` where *preamble_notes* contains any
        non-frame-specific notes (like gripper home state warnings) and
        *frame_hints* maps ``frame_index -> list of inline hint strings``.
    """
    if not proprio_events_text or not visual_frame_indices:
        return "", {}

    sorted_frames = sorted(visual_frame_indices)
    preamble_lines: list[str] = []
    frame_hints: dict[int, list[str]] = {}

    for line in proprio_events_text.splitlines():
        line = line.strip()
        if not line:
            continue

        # Non-frame-specific notes (gripper home state, etc.)
        if line.startswith("NOTE:"):
            preamble_lines.append(line)
            continue

        # Skip headers and footers
        if line in ("PROPRIOCEPTIVE EVENTS:", "(none detected)"):
            continue
        if line.startswith("(showing "):
            continue

        # Parse frame-indexed events
        m = _PROPRIO_EVENT_RE.match(line)
        if m:
            event_frame = int(m.group(1))
            event_desc = m.group(2)

            # Find nearest visual frame
            nearest = min(sorted_frames, key=lambda f: abs(f - event_frame))
            hint = f"[sensor hint - verify against image] {event_desc}"
            frame_hints.setdefault(nearest, []).append(hint)

    preamble = "\n".join(preamble_lines) if preamble_lines else ""
    return preamble, frame_hints


# ======================================================================
# Visual frame plan (shared by all VLM adapters)
# ======================================================================


@dataclass
class VisualFramePlan:
    """Pre-computed frame plan for VLM adapter image construction."""

    sorted_visual_frames: list[int]
    grid_frame_set: set[int]
    wrist_frame_set: set[int]
    wrist_camera_for_frame: dict[int, list[str]]
    inline_hints: dict[int, list[str]]
    proprio_preamble_notes: str
    episode_duration: float


def build_visual_frame_plan(
    *,
    description_grid: list[FrameSample],
    proprio_events_text: str,
    episode_fps: float,
    visual_context_frames: int,
    max_images: int,
    camera_count: int,
    wrist_cameras: dict[str, str | None] | None = None,
    wrist_context_frames: int = 1,
    wrist_enabled: bool = True,
) -> VisualFramePlan:
    """Build the visual frame plan shared by all VLM adapters.

    Consolidates the duplicated visual-frame-selection logic from each
    adapter into a single function.  Returns a plan describing which
    frames to send, which get wrist camera images, and inline proprio
    hints.

    Parameters
    ----------
    description_grid:
        Common description grid from :func:`build_description_grid`.
    proprio_events_text:
        Pre-formatted proprioception event string.
    episode_fps:
        Data-space frames per second.
    visual_context_frames:
        ±frames around events for visual context (primary cameras).
    max_images:
        Total image budget (primary + wrist).
    camera_count:
        Number of primary cameras per frame.
    wrist_cameras:
        ``{"left": cam_name | None, "right": cam_name | None}``.
    wrist_context_frames:
        ±frames around gripper events that receive wrist images.
    wrist_enabled:
        Master toggle for wrist camera injection.
    """
    # ------------------------------------------------------------------
    # 1. Build visual frame set (grid + context around events)
    # ------------------------------------------------------------------
    grid_frame_set = {fs.frame_index for fs in description_grid}
    visual_frame_indices: set[int] = set(grid_frame_set)

    if len(visual_frame_indices) + visual_context_frames * 2 * 10 < max_images:
        for fs in description_grid:
            if fs.trigger in ("gripper_event", "velocity_event"):
                for offset in range(-visual_context_frames, visual_context_frames + 1):
                    fi = fs.frame_index + offset
                    if fi >= 0:
                        visual_frame_indices.add(fi)

    if len(visual_frame_indices) > max_images:
        visual_frame_indices = set(grid_frame_set)
    if len(visual_frame_indices) > max_images:
        sorted_all = sorted(visual_frame_indices)
        step = len(sorted_all) / max_images
        visual_frame_indices = {
            sorted_all[int(i * step)] for i in range(max_images)
        }

    sorted_visual_frames = sorted(visual_frame_indices)

    # ------------------------------------------------------------------
    # 2. Wrist camera frame planning
    # ------------------------------------------------------------------
    wrist_frame_set: set[int] = set()
    wrist_camera_for_frame: dict[int, list[str]] = {}

    resolved_left = (wrist_cameras or {}).get("left")
    resolved_right = (wrist_cameras or {}).get("right")
    has_wrist = wrist_enabled and (resolved_left or resolved_right)

    if has_wrist:
        gripper_event_frames = [
            fs for fs in description_grid if fs.trigger == "gripper_event"
        ]

        if gripper_event_frames:
            # Expand ±wrist_context_frames, intersect with visual set
            frame_to_arm: dict[int, str] = {}
            for fs in gripper_event_frames:
                for offset in range(-wrist_context_frames, wrist_context_frames + 1):
                    fi = fs.frame_index + offset
                    if fi in visual_frame_indices and fi not in frame_to_arm:
                        frame_to_arm[fi] = fs.arm

            # Map each candidate frame to wrist camera names
            for fi in sorted(frame_to_arm.keys()):
                arm = frame_to_arm[fi]
                cameras: list[str] = []
                if arm == "left" and resolved_left:
                    cameras.append(resolved_left)
                elif arm == "right" and resolved_right:
                    cameras.append(resolved_right)
                elif arm == "single":
                    if resolved_left:
                        cameras.append(resolved_left)
                    elif resolved_right:
                        cameras.append(resolved_right)
                else:
                    # No arm info — use all available wrist cameras
                    if resolved_left:
                        cameras.append(resolved_left)
                    if resolved_right:
                        cameras.append(resolved_right)

                if cameras:
                    wrist_camera_for_frame[fi] = cameras
                    wrist_frame_set.add(fi)

            # Budget check
            primary_image_count = len(sorted_visual_frames) * camera_count
            wrist_image_count = sum(
                len(cams) for cams in wrist_camera_for_frame.values()
            )
            if primary_image_count + wrist_image_count > max_images:
                budget = max(0, max_images - primary_image_count)
                if budget == 0:
                    wrist_frame_set = set()
                    wrist_camera_for_frame = {}
                else:
                    event_frame_set = {fs.frame_index for fs in gripper_event_frames}
                    sorted_wrist = sorted(
                        wrist_camera_for_frame.keys(),
                        key=lambda f: min(abs(f - ef) for ef in event_frame_set),
                    )
                    kept: dict[int, list[str]] = {}
                    running = 0
                    for fi in sorted_wrist:
                        cam_count = len(wrist_camera_for_frame[fi])
                        if running + cam_count <= budget:
                            kept[fi] = wrist_camera_for_frame[fi]
                            running += cam_count
                        else:
                            break
                    wrist_camera_for_frame = kept
                    wrist_frame_set = set(kept.keys())

    # ------------------------------------------------------------------
    # 3. Proprio event mapping and episode duration
    # ------------------------------------------------------------------
    proprio_preamble_notes, inline_hints = map_proprio_events_to_frames(
        proprio_events_text, sorted_visual_frames,
    )

    episode_duration = (
        sorted_visual_frames[-1] / episode_fps if sorted_visual_frames else 0.0
    )

    return VisualFramePlan(
        sorted_visual_frames=sorted_visual_frames,
        grid_frame_set=grid_frame_set,
        wrist_frame_set=wrist_frame_set,
        wrist_camera_for_frame=wrist_camera_for_frame,
        inline_hints=inline_hints,
        proprio_preamble_notes=proprio_preamble_notes,
        episode_duration=episode_duration,
    )


# ======================================================================
# Unified prompt builder (shared by all VLM adapters)
# ======================================================================


def build_prompt(
    task_context: dict,
    arm_config: ArmConfig | None = None,
    proprio_preamble_notes: str = "",
    has_wrist_views: bool = False,
) -> tuple[str, str]:
    """Build system prompt and user preamble shared by all VLM adapters.

    Returns ``(system_prompt, user_preamble)`` -- the system-level context
    and the user message text that precedes interleaved images.

    Proprioceptive events are no longer included in the preamble -- they
    are embedded inline next to their corresponding frames by each adapter
    via :func:`map_proprio_events_to_frames`.

    Parameters
    ----------
    task_context:
        ``{"description", "objects", "vocabulary_labels"}``.
    arm_config:
        Optional arm configuration for bimanual episodes.
    proprio_preamble_notes:
        Optional non-frame-specific notes (e.g. gripper home state warnings)
        from :func:`map_proprio_events_to_frames`.
    has_wrist_views:
        When True, append guidance about wrist camera close-ups.

    Returns
    -------
    tuple[str, str]
        ``(system_prompt, user_preamble)``.
    """
    objects_str = ", ".join(task_context.get("objects", []))
    description = task_context.get("description", "")
    vocab_labels = task_context.get("vocabulary_labels") or []

    system_prompt = _build_system_context(
        description=description,
        objects_str=objects_str,
        arm_config=arm_config,
        vocabulary_labels=vocab_labels,
        adapter_intro=(
            "You are a robot action annotator. For each frame from this manipulation episode,\n"
            "describe the action the robot is performing using a specific verb (reach, grasp, lift,\n"
            "lower, place, release, push, rotate, etc.), the object being acted upon, and the\n"
            "spatial relationship (e.g. 'above the bin', 'against the lid'). Be precise about\n"
            "gripper state and contact events."
        ),
    )

    notes_block = ""
    if proprio_preamble_notes:
        notes_block = f"{proprio_preamble_notes}\n\n"

    wrist_block = ""
    if has_wrist_views:
        wrist_block = (
            "\n"
            "Some frames near grasp and release events include a wrist camera view\n"
            "(close-up from the gripper perspective). Use wrist views to verify\n"
            "gripper-object contact, grasp quality, and object state. The wrist\n"
            "camera is labeled [Camera: left wrist camera — grasp closeup] or\n"
            "[Camera: right wrist camera — grasp closeup].\n"
        )

    user_preamble = (
        f"{notes_block}"
        "Below are frames from the episode. Frames marked DESCRIBE THIS FRAME\n"
        "require an action description. Frames marked 'visual context' do NOT\n"
        "need descriptions -- they show what happens before and after each key\n"
        "frame so you can determine the direction and phase of motion.\n"
        "Timestamps are shown as t/T where t is the frame time and T is the\n"
        "total episode duration.\n"
        "\n"
        "Some frames include sensor hints from proprioceptive data (gripper\n"
        "position, joint velocity). These are noisy readings -- always verify\n"
        "against the image. A gripper-close sensor event does NOT mean a grasp\n"
        "occurred unless you can see object contact in the image.\n"
        f"{wrist_block}"
    )

    return system_prompt, user_preamble
