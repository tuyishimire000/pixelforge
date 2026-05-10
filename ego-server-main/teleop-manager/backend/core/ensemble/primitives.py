"""Standard manipulation primitives and deterministic vocabulary builder.

The LLM selects which standard primitives are relevant for a task and pairs
them with task-specific objects.  This module owns the primitive definitions
and the deterministic label/group construction that follows LLM selection.
"""

from __future__ import annotations

import uuid

from core.domains.vocabulary.schema import assign_label_color

# ======================================================================
# Standard primitive pool
# ======================================================================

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

# Derived lookups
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


def build_vocabulary_from_pairings(
    active_primitives: list[dict],
    extra_primitives: list[dict],
) -> tuple[list[dict], list[dict]]:
    """Build deterministic group and label entries from LLM-selected pairings.

    Parameters
    ----------
    active_primitives:
        ``[{"verb": str, "objects": list[str]}, ...]``
        Verbs must be in ``ALL_STANDARD_VERBS``.
    extra_primitives:
        ``[{"verb": str, "objects": list[str], "group": str, "description": str}, ...]``
        Task-specific verbs not in the standard set.

    Returns
    -------
    (group_entries, label_entries) matching the existing vocabulary schema.
    """
    # Collect which groups are used
    used_groups: dict[str, int] = {}  # group_name -> order
    labels: list[dict] = []

    def _ensure_group(group_name: str) -> None:
        if group_name not in used_groups:
            used_groups[group_name] = len(used_groups)

    def _add_label(name: str, group: str | None, description: str | None) -> None:
        labels.append({
            "id": str(uuid.uuid4()),
            "name": name,
            "group": group,
            "description": description,
            "color": assign_label_color(len(labels)),
            "order": len(labels),
        })

    # --- Active (standard) primitives ---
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
                label_name = f"{verb} {obj}"
                _add_label(label_name, group_name, verb_desc)
        else:
            # Bare verb (e.g. "idle", "adjust")
            _add_label(verb, group_name, verb_desc)

    # --- Extra (task-specific) primitives ---
    for prim in extra_primitives:
        verb = prim["verb"]
        objects = prim.get("objects") or []
        group_name = prim.get("group")
        description = prim.get("description")

        # Validate group name against standard groups
        if group_name and group_name not in VALID_GROUP_NAMES:
            group_name = None

        if group_name:
            _ensure_group(group_name)

        if objects:
            for obj in objects:
                label_name = f"{verb} {obj}"
                _add_label(label_name, group_name, description)
        else:
            _add_label(verb, group_name, description)

    # --- Build group entries ---
    group_entries = [
        {
            "id": str(uuid.uuid4()),
            "name": name,
            "order": order,
        }
        for name, order in used_groups.items()
    ]

    return group_entries, labels
