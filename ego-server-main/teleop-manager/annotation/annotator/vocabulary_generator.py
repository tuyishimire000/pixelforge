"""LLM-powered task vocabulary generation (standalone mirror of webapp flow)."""

from __future__ import annotations

import json
import logging
import os
import textwrap
from dataclasses import dataclass

from openai import AsyncOpenAI, BadRequestError

from annotator.primitives import (
    ALL_STANDARD_VERBS,
    STANDARD_PRIMITIVES,
    VALID_GROUP_NAMES,
    build_vocabulary_from_pairings,
    normalize_object_name,
)

logger = logging.getLogger(__name__)

MODEL_ID = "gpt-5.1"
MANDATORY_GROUP_NAMES = {"Contact", "Movement", "State"}


@dataclass(frozen=True)
class TaskSpec:
    name: str
    description: str = ""
    objects: list[str] | None = None
    expected_action_sequence: list[str] | None = None
    setup_notes: str | None = None


@dataclass(frozen=True)
class VocabularyGenerationConfig:
    max_extra_primitives: int = 3
    max_labels: int = 16


class VocabularyGenerationError(RuntimeError):
    """Raised when vocabulary generation fails or returns malformed output."""


def _extract_openai_error_fields(exc: BadRequestError) -> tuple[str | None, str | None]:
    body = exc.body if isinstance(exc.body, dict) else {}
    if not isinstance(body, dict):
        return None, None
    payload = body.get("error") if isinstance(body.get("error"), dict) else body
    code = payload.get("code") if isinstance(payload, dict) else None
    param = payload.get("param") if isinstance(payload, dict) else None
    return code, param


def _enforce_idle_label(
    all_labels: list[dict],
    selected_labels: list[dict],
    max_labels: int,
) -> list[dict]:
    if not selected_labels:
        return selected_labels

    has_idle = any(
        str(label.get("name") or "").strip().lower() == "idle"
        for label in selected_labels
    )
    if has_idle:
        return selected_labels

    idle_source = next(
        (
            label
            for label in all_labels
            if str(label.get("name") or "").strip().lower() == "idle"
        ),
        None,
    )
    if idle_source is None:
        return selected_labels

    next_idle = dict(idle_source)
    if max_labels > 0 and len(selected_labels) >= max_labels:
        working = [dict(label) for label in selected_labels[:max_labels]]
        working[-1] = next_idle
    else:
        working = [dict(label) for label in selected_labels]
        working.append(next_idle)

    deduped: list[dict] = []
    seen_names: set[str] = set()
    for label in working:
        name_key = str(label.get("name") or "").strip().lower()
        if name_key in seen_names:
            continue
        seen_names.add(name_key)
        next_label = dict(label)
        next_label["order"] = len(deduped)
        deduped.append(next_label)
        if max_labels > 0 and len(deduped) >= max_labels:
            break
    return deduped


def _build_primitives_menu() -> str:
    lines: list[str] = []
    for group_name, group in STANDARD_PRIMITIVES.items():
        lines.append(f"## {group_name} - {group['description']}")
        for verb, desc in group["verbs"].items():
            lines.append(f"  - {verb}: {desc}")
        lines.append("")
    return "\n".join(lines)


def _build_prompt(
    task: TaskSpec,
    config: VocabularyGenerationConfig,
) -> tuple[str, str]:
    objects_str = ", ".join(normalize_object_name(o) for o in (task.objects or [])) if task.objects else "(none specified)"
    sequence_str = (
        ", ".join(task.expected_action_sequence or [])
        if task.expected_action_sequence
        else "(none specified)"
    )

    system_prompt = textwrap.dedent(
        """\
        You are a robot manipulation vocabulary designer. You select standard
        action primitives and pair them with task-specific objects to create
        annotation labels for robot teleoperation episodes.
        Return only JSON matching the requested schema."""
    )

    primitives_menu = _build_primitives_menu()
    user_prompt = textwrap.dedent(
        f"""\
        # Task context
        - Name: {task.name}
        - Description: {task.description or '(none)'}
        - Objects: {objects_str}
        - Expected action sequence: {sequence_str}
        - Setup notes: {task.setup_notes or '(none)'}

        # Standard primitives menu
        {primitives_menu}
        # Instructions

        1. First, identify the KEY ACTIONS that define this task (the actions that
           actually accomplish the goal — e.g. "unwrap", "press", "fold", "wipe").
           If these are not in the standard menu, you MUST add them as extra primitives.
        2. Then select supporting standard primitives (approach, grasp, place, etc.).
           Be economical: pair each verb with only its primary object, not every
           possible object. Prefer one "approach" + one "grasp" over many variants.
        3. Budget: you have {config.max_labels} label slots. Reserve at least half
           for manipulation/task-specific actions. Do not fill the budget with
           approach/grasp/hold variants.
        4. You may suggest up to {config.max_extra_primitives} extra task-specific
           verbs not in the standard set. Use these for the key actions identified
           in step 1.
        5. Keep labels grounded in task context and avoid implausible combinations.
        6. Avoid redundant near-duplicate labels.

        Return your answer as JSON."""
    )
    return system_prompt, user_prompt


async def generate_task_vocabulary(
    task: TaskSpec,
    config: VocabularyGenerationConfig,
) -> tuple[list[dict], list[dict]]:
    """Generate vocabulary groups + labels from task context."""
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise VocabularyGenerationError("OPENAI_API_KEY is not set")

    client = AsyncOpenAI(api_key=api_key)
    system_prompt, user_prompt = _build_prompt(task, config)

    schema_dict = {
        "type": "object",
        "properties": {
            "active_primitives": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "verb": {"type": "string"},
                        "objects": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["verb", "objects"],
                    "additionalProperties": False,
                },
            },
            "extra_primitives": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "verb": {"type": "string"},
                        "objects": {"type": "array", "items": {"type": "string"}},
                        "group": {"type": "string"},
                        "description": {"type": "string"},
                    },
                    "required": ["verb", "objects", "group", "description"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["active_primitives", "extra_primitives"],
        "additionalProperties": False,
    }

    request_payload = {
        "model": MODEL_ID,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "task_vocabulary",
                "strict": True,
                "schema": schema_dict,
            },
        },
        "max_completion_tokens": 1200,
        "temperature": 0.1,
        "top_p": 0.8,
    }

    try:
        response = await client.chat.completions.create(**request_payload)
    except BadRequestError as exc:
        code, param = _extract_openai_error_fields(exc)
        if code != "unsupported_value" or param not in {"temperature", "top_p"}:
            raise
        logger.info(
            "Model %s rejected sampling parameter %s; retrying with defaults",
            MODEL_ID,
            param,
        )
        request_payload.pop("temperature", None)
        request_payload.pop("top_p", None)
        response = await client.chat.completions.create(**request_payload)

    raw_text = response.choices[0].message.content
    try:
        data = json.loads(raw_text or "{}")
    except json.JSONDecodeError as exc:
        raise VocabularyGenerationError(f"Failed to parse LLM output: {exc}") from exc

    active_primitives: list[dict] = []
    rescued_extras: list[dict] = []
    for prim in data.get("active_primitives") or []:
        verb = str(prim.get("verb", "")).strip().lower()
        objects = [normalize_object_name(o.strip()) for o in (prim.get("objects") or []) if o and o.strip()]
        if verb not in ALL_STANDARD_VERBS:
            # LLM put a non-standard verb in active_primitives — rescue it
            # as an extra primitive instead of dropping it.
            logger.info("Rescuing non-standard verb %r from active_primitives to extras", verb)
            rescued_extras.append({
                "verb": verb,
                "objects": objects,
                "group": "Manipulation",
                "description": f"Task-specific action: {verb}",
            })
            continue
        active_primitives.append({"verb": verb, "objects": objects})

    extra_primitives: list[dict] = []
    # Explicit extras from LLM, then rescued non-standard verbs.
    # Rescued verbs don't count against max_extra_primitives since the LLM
    # intended them as standard — dropping them loses task-critical actions.
    explicit_extras = list(data.get("extra_primitives") or [])[: config.max_extra_primitives]
    all_raw_extras = explicit_extras + rescued_extras
    for prim in all_raw_extras:
        verb = str(prim.get("verb", "")).strip().lower()
        if not verb or verb in ALL_STANDARD_VERBS:
            continue
        objects = [normalize_object_name(o.strip()) for o in (prim.get("objects") or []) if o and o.strip()]
        group = str(prim.get("group", "")).strip()
        if group not in VALID_GROUP_NAMES:
            group = None
        description = str(prim.get("description", "")).strip() or None
        extra_primitives.append(
            {
                "verb": verb,
                "objects": objects,
                "group": group,
                "description": description,
            }
        )

    # Backfill mandatory verbs (idle, hold, etc.) as bare labels.
    # These go into a separate list so they appear AFTER LLM-selected +
    # extra primitives, ensuring task-critical labels aren't pushed out
    # by generic filler when the cap is applied.
    active_verbs = {prim["verb"] for prim in active_primitives}
    extra_verbs = {prim["verb"] for prim in extra_primitives}
    mandatory_backfill: list[dict] = []
    for group_name, group in STANDARD_PRIMITIVES.items():
        if group_name not in MANDATORY_GROUP_NAMES:
            continue
        for verb in group["verbs"]:
            if verb not in active_verbs and verb not in extra_verbs:
                mandatory_backfill.append({
                    "verb": verb,
                    "objects": [],
                    "group": group_name,
                    "description": group["verbs"][verb],
                })

    groups, labels = build_vocabulary_from_pairings(
        active_primitives, extra_primitives + mandatory_backfill,
    )
    all_labels = labels
    capped = config.max_labels > 0 and len(labels) > config.max_labels
    if capped:
        labels = labels[: config.max_labels]

    if capped:
        used_group_names = {label.get("group") for label in labels if label.get("group")}
        filtered_groups: list[dict] = []
        for group in groups:
            if group["name"] in used_group_names:
                next_group = dict(group)
                next_group["order"] = len(filtered_groups)
                filtered_groups.append(next_group)
        groups = filtered_groups

    return groups, labels
