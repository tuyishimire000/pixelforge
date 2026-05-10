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

from core.ensemble.schemas import ArmConfig
from core.ensemble.primitives import STANDARD_PRIMITIVES


# ======================================================================
# Action verb list derived from the standard manipulation primitives
# ======================================================================

def _standard_verbs_str() -> str:
    """Return the canonical manipulation verbs as a comma-separated string.

    The ordering follows the group hierarchy in ``STANDARD_PRIMITIVES``
    (Contact -> Movement -> Manipulation -> State) so the prompt reads
    naturally from most common to least common actions.
    """
    ordered: list[str] = []
    for group in STANDARD_PRIMITIVES.values():
        for verb in group["verbs"]:
            if verb not in ordered:
                ordered.append(verb)
    return ", ".join(ordered)


# ======================================================================
# Observation rules -- action-oriented (labels assigned during narration)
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
        '- If no motion is visible, state the hold or idle posture and gripper state explicitly (e.g. "holds the cup steady with gripper closed").\n'
        "- Ground every claim in visible evidence: arm pose, gripper proximity to objects, visible contact.\n"
        "- If the arm is moving away from the workspace or returning to a rest pose, describe the retraction — do not invent a new manipulation action.\n"
        '- Do not use hedging language ("appears to", "seems to", "might be").\n'
        "- Describe only what THIS frame shows. Do not predict future actions or narrate task outcomes.\n"
        f"{vocab_block}\n"
        "EXAMPLES (for format calibration — do not reference these objects):\n"
        'GOOD: "Grasps the blue cup by the rim, gripper closing around the handle."\n'
        'GOOD: "Is lowering the block toward the target bin while maintaining vertical orientation."\n'
        'GOOD: "Holds the container steady with gripper fully closed, arm stationary above the workspace."\n'
        'GOOD: "Retracts with gripper closed toward the home position, no object in gripper."\n'
        'BAD: "The arm appears to be near a cup on the table." (vague, hedging language)\n'
        'BAD: "The robot is performing a pick and place task." (too abstract, no specifics)\n'
        'BAD: "Successfully completed grasping the object." (outcome narration, not frame observation)\n'
        'BAD: "Closes gripper onto the towel sheet." (inferred from sensor data — image shows arm retracting with nothing in gripper)\n'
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
        '- For a stationary arm, describe its role explicitly: "holds the roll steady" or "idles with gripper open above the workspace".\n'
        "- Specify gripper state (open/closed) when it changes or is task-relevant.\n"
        "- If an arm is moving away from the workspace or returning to a rest pose, describe the retraction — do not invent a new manipulation action.\n"
        '- Do not use hedging language ("appears to", "seems to", "might be").\n'
        "- Describe only the visible action in THIS frame. Do not predict future actions.\n"
        f"{vocab_block}\n"
        "EXAMPLES (for format calibration — do not reference these objects):\n"
        'GOOD description: "Left arm holds the container steady while right arm lowers the lid into place."\n'
        'GOOD left_arm_description: "Holds the container rim with gripper closed, arm stationary."\n'
        'GOOD right_arm_description: "Is lowering the lid onto the container opening, gripper gripping the edge."\n'
        'GOOD right_arm_description: "Retracts toward rest position with gripper closed, no object held."\n'
        'BAD: "The left arm is positioned near the object." (no action verb, vague)\n'
        'BAD: "Right arm appears to be doing something with the cup." (hedging, unspecific)\n'
        'BAD: "Right arm grasps the sheet." (inferred from sensor data — image shows arm retracting empty)\n'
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


# Deprecated aliases -- use ``select_cameras`` directly in new code.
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

    output_instruction = (
        "OUTPUT FORMAT\n"
        "Required fields per frame: frame_index, description, left_arm_description, right_arm_description.\n"
        "Do not include separate label or action-category fields — action language belongs inside the description fields.\n"
        if is_bimanual
        else
        "OUTPUT FORMAT\n"
        "Required fields per frame: frame_index, description.\n"
        "Do not include separate label or action-category fields — action language belongs inside the description field.\n"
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
# Unified prompt builder (shared by all VLM adapters)
# ======================================================================


def build_prompt(
    proprio_events_text: str,
    motion_summary_text: str,
    task_context: dict,
    episode_duration_secs: float = 0.0,
    arm_config: ArmConfig | None = None,
) -> tuple[str, str]:
    """Build system prompt and user preamble shared by all VLM adapters.

    Returns ``(system_prompt, user_preamble)`` -- the system-level context
    and the user message text that precedes interleaved images.

    Parameters
    ----------
    proprio_events_text:
        Pre-formatted ``PROPRIOCEPTIVE EVENTS:`` block.
    motion_summary_text:
        Pre-formatted ``MOTION SUMMARY:`` block (currently unused).
    task_context:
        ``{"description", "objects", "vocabulary_labels"}``.
    episode_duration_secs:
        Total episode duration in seconds (reserved for future use).
    arm_config:
        Optional arm configuration for bimanual episodes.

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

    user_preamble = (
        f"{proprio_events_text}\n"
        "\n"
        "---\n"
        "\n"
        "Below are frames from the episode. Frames marked DESCRIBE THIS FRAME\n"
        "require an action description. Use surrounding context frames to determine\n"
        "the direction of motion.\n"
        "\n"
        "VISION-FIRST RULE: Always describe what the IMAGE shows. The proprioceptive\n"
        "events above are noisy sensor readings — use them only to disambiguate when\n"
        "the image is unclear. Never infer an action from a proprioceptive event alone.\n"
        "A gripper-close event does NOT mean a grasp occurred — check the image for\n"
        "actual object contact. If the arm is visibly retracting or idle, say so,\n"
        "regardless of what the proprioceptive events suggest.\n"
    )

    return system_prompt, user_preamble
