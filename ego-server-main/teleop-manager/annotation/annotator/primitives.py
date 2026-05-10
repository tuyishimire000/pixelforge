"""Standard primitives and deterministic vocabulary construction."""

from __future__ import annotations

import uuid


# Tableau palette shared with the webapp/backend vocabulary tooling.
LABEL_COLOR_PALETTE: list[str] = [
    "#4e79a7",
    "#f28e2b",
    "#e15759",
    "#76b7b2",
    "#59a14f",
    "#edc948",
    "#b07aa1",
    "#ff9da7",
    "#9c755f",
    "#bab0ac",
    "#6b6ecf",
    "#b5cf6b",
    "#d6616b",
    "#ce6dbd",
    "#de9ed6",
    "#7f7f7f",
]


def assign_label_color(label_index: int) -> str:
    return LABEL_COLOR_PALETTE[label_index % len(LABEL_COLOR_PALETTE)]


STANDARD_PRIMITIVES: dict[str, dict] = {
    "Contact": {
        "description": "Establishing or releasing physical contact",
        "verbs": {
            "grasp": "Close gripper to grip an object",
            "release": "Open gripper to release a held object",
            "hold": "Maintain a stable grip without movement",
        },
    },
    "Movement": {
        "description": "Arm transport and positioning",
        "verbs": {
            "approach": "Move toward a target object or location",
            "transport": "Carry a grasped object to a new location",
            "retract": "Pull arm back after completing an action",
            "place": "Set down a held object at a target location",
        },
    },
    "Manipulation": {
        "description": "Fine motor actions that transform object state",
        "verbs": {
            "push": "Apply force to move an object without grasping",
            "pull": "Apply force to draw an object closer",
            "rotate": "Turn or twist an object or wrist",
            "insert": "Fit an object into a slot, hole, or container",
            "pour": "Tilt to transfer contents from a container",
            "align": "Adjust position or orientation for precision",
        },
    },
    "State": {
        "description": "Non-manipulation robot states",
        "verbs": {
            "idle": "Robot is stationary, not performing an action",
            "adjust": "Minor repositioning or corrective movement",
        },
    },
}


ALL_STANDARD_VERBS: set[str] = {
    verb
    for group in STANDARD_PRIMITIVES.values()
    for verb in group["verbs"]
}

VERB_TO_GROUP: dict[str, str] = {
    verb: group_name
    for group_name, group in STANDARD_PRIMITIVES.items()
    for verb in group["verbs"]
}

VALID_GROUP_NAMES: set[str] = set(STANDARD_PRIMITIVES.keys())


def normalize_object_name(name: str) -> str:
    """Replace underscores with spaces in object names.

    VLMs and task context files often use ``snake_case`` for multi-word
    object names (e.g. ``tape_dispenser``).  Labels presented to
    downstream VLMs read better as natural language (``tape dispenser``).
    """
    return name.replace("_", " ")


def build_vocabulary_from_pairings(
    active_primitives: list[dict],
    extra_primitives: list[dict],
) -> tuple[list[dict], list[dict]]:
    """Build group + label entries from LLM-selected primitive pairings."""
    used_groups: dict[str, int] = {}
    labels: list[dict] = []

    def _ensure_group(group_name: str) -> None:
        if group_name not in used_groups:
            used_groups[group_name] = len(used_groups)

    def _add_label(name: str, group: str | None, description: str | None) -> None:
        labels.append(
            {
                "id": str(uuid.uuid4()),
                "name": name,
                "group": group,
                "description": description,
                "color": assign_label_color(len(labels)),
                "order": len(labels),
            }
        )

    for prim in active_primitives:
        verb = prim["verb"]
        objects = prim.get("objects") or []
        group_name = VERB_TO_GROUP.get(verb)
        if group_name:
            _ensure_group(group_name)

        verb_desc = None
        if group_name and group_name in STANDARD_PRIMITIVES:
            verb_desc = STANDARD_PRIMITIVES[group_name]["verbs"].get(verb)

        if objects:
            for obj in objects:
                _add_label(f"{verb} {normalize_object_name(obj)}", group_name, verb_desc)
        else:
            _add_label(verb, group_name, verb_desc)

    for prim in extra_primitives:
        verb = prim["verb"]
        objects = prim.get("objects") or []
        group_name = prim.get("group")
        description = prim.get("description")
        if group_name and group_name not in VALID_GROUP_NAMES:
            group_name = None
        if group_name:
            _ensure_group(group_name)
        if objects:
            for obj in objects:
                _add_label(f"{verb} {normalize_object_name(obj)}", group_name, description)
        else:
            _add_label(verb, group_name, description)

    group_entries = [
        {"id": str(uuid.uuid4()), "name": name, "order": order}
        for name, order in used_groups.items()
    ]
    return group_entries, labels
