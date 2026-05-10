"""LLM-powered vocabulary generation using standardized action primitives.

The LLM selects which standard manipulation primitives are relevant for a
task, pairs them with task-specific objects, and optionally suggests a few
extra task-specific verbs.  Deterministic label/group construction is
delegated to ``primitives.build_vocabulary_from_pairings``.
"""

from __future__ import annotations

import json
import logging
import os
import textwrap
from dataclasses import dataclass

from openai import AsyncOpenAI, BadRequestError

from core.domains.task.model import Task
from core.ensemble.primitives import (
    ALL_STANDARD_VERBS,
    STANDARD_PRIMITIVES,
    VALID_GROUP_NAMES,
    build_vocabulary_from_pairings,
)

logger = logging.getLogger(__name__)

MODEL_ID = "gpt-5.1"
MANDATORY_GROUP_NAMES = {"Contact", "Movement", "State"}
MANDATORY_VERBS = {
    verb
    for group_name, group in STANDARD_PRIMITIVES.items()
    if group_name in MANDATORY_GROUP_NAMES
    for verb in group["verbs"]
}


@dataclass(frozen=True)
class VocabularyGenerationConfig:
    max_extra_primitives: int = 3
    max_labels: int = 16


class VocabularyGenerationError(RuntimeError):
    """Raised when the LLM response is malformed or unusable."""


def _extract_openai_error_fields(exc: BadRequestError) -> tuple[str | None, str | None]:
    """Return (code, param) from either nested or flat OpenAI error bodies."""
    body = exc.body if isinstance(exc.body, dict) else {}
    if not isinstance(body, dict):
        return None, None
    # Some SDK versions return {"error": {...}} while others return fields flat.
    payload = body.get("error") if isinstance(body.get("error"), dict) else body
    code = payload.get("code") if isinstance(payload, dict) else None
    param = payload.get("param") if isinstance(payload, dict) else None
    return code, param


def _enforce_idle_label(
    all_labels: list[dict],
    selected_labels: list[dict],
    max_labels: int,
) -> list[dict]:
    """Ensure 'idle' is present in the final label set, even after capping."""
    if not selected_labels:
        return selected_labels

    idle_key = "idle"
    has_idle = any(str(label.get("name") or "").strip().lower() == idle_key for label in selected_labels)
    if has_idle:
        return selected_labels

    idle_source = next((label for label in all_labels if str(label.get("name") or "").strip().lower() == idle_key), None)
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
    """Render the standard primitives as a text menu for the LLM prompt."""
    lines: list[str] = []
    for group_name, group in STANDARD_PRIMITIVES.items():
        lines.append(f"## {group_name} — {group['description']}")
        for verb, desc in group["verbs"].items():
            lines.append(f"  - {verb}: {desc}")
        lines.append("")
    return "\n".join(lines)


def _build_prompt(task: Task, config: VocabularyGenerationConfig) -> tuple[str, str]:
    objects_str = ", ".join(task.objects_list) if task.objects_list else "(none specified)"
    sequence_str = ", ".join(task.expected_action_sequence) if task.expected_action_sequence else "(none specified)"

    system_prompt = textwrap.dedent("""\
        You are a robot manipulation vocabulary designer. You select standard
        action primitives and pair them with task-specific objects to create
        annotation labels for robot teleoperation episodes.
        Return only JSON matching the requested schema.""")

    primitives_menu = _build_primitives_menu()

    user_prompt = textwrap.dedent(f"""\
        # Task context
        - Name: {task.name}
        - Description: {task.description or '(none)'}
        - Objects: {objects_str}
        - Expected action sequence: {sequence_str}
        - Setup notes: {task.setup_notes or '(none)'}

        # Standard primitives menu
        {primitives_menu}
        # Instructions

        1. **Select** which standard primitives (verbs) from the menu above are
           relevant for this task.
        2. **Pair** each selected primitive with the task objects it applies to.
           Produce labels like "grasp cup", "transport tray", "place on table".
           You may include short prepositions in the object phrase (e.g., "on table",
           "in bin", "into slot") when it clarifies the target. State primitives
           (idle, adjust) typically have no objects — leave their objects list empty.
           Keep phrasing concise: prefer short, direct object phrases over long
           descriptive wording.
        3. **Optionally suggest** 0-{config.max_extra_primitives} extra task-specific
           verbs NOT in the standard set. For each, specify the verb, objects,
           which standard group it belongs to, and a short description.
        4. Ensure object+verb pairings are grounded in the task context.
           Avoid implausible combinations (e.g., do not suggest "transport table"
           for a paper towel tearing task unless that object/action is explicit).
        5. Avoid redundant vocabulary. Do not include near-duplicate labels,
           synonyms, tense variants, or singular/plural duplicates that express
           the same action. Prefer one canonical, concise label per meaning.
        6. The final vocabulary must contain at most {config.max_labels} total labels.
           Prioritize high-frequency, unambiguous labels over broad coverage.

        Return your answer as JSON.""")

    return system_prompt, user_prompt


async def generate_task_vocabulary(
    task: Task,
    config: VocabularyGenerationConfig,
) -> tuple[list[dict], list[dict]]:
    """Generate vocabulary via LLM primitive selection + deterministic builder.

    Returns (group_entries, label_entries).
    """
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
                        "objects": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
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
                        "objects": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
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
            "Model %s rejected sampling parameter %s; retrying with default sampling values",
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

    # --- Validate active primitives ---
    active_primitives: list[dict] = []
    for prim in data.get("active_primitives") or []:
        verb = prim.get("verb", "").strip().lower()
        if verb not in ALL_STANDARD_VERBS:
            logger.warning("LLM returned unknown standard verb %r, skipping", verb)
            continue
        objects = [o.strip() for o in (prim.get("objects") or []) if o.strip()]
        active_primitives.append({"verb": verb, "objects": objects})

    # --- Ensure mandatory verbs are present ---
    active_verbs = {prim["verb"] for prim in active_primitives}
    for group_name, group in STANDARD_PRIMITIVES.items():
        if group_name not in MANDATORY_GROUP_NAMES:
            continue
        for verb in group["verbs"]:
            if verb in active_verbs:
                continue
            # Do not auto-attach objects; let the LLM choose appropriate pairings.
            active_primitives.append({"verb": verb, "objects": []})

    # --- Validate extra primitives ---
    extra_primitives: list[dict] = []
    for prim in (data.get("extra_primitives") or [])[:config.max_extra_primitives]:
        verb = prim.get("verb", "").strip().lower()
        if not verb or verb in ALL_STANDARD_VERBS:
            continue  # skip duplicates of standard verbs
        objects = [o.strip() for o in (prim.get("objects") or []) if o.strip()]
        group = prim.get("group", "").strip()
        if group not in VALID_GROUP_NAMES:
            group = None
        description = prim.get("description", "").strip() or None
        extra_primitives.append({
            "verb": verb,
            "objects": objects,
            "group": group,
            "description": description,
        })

    groups, labels = build_vocabulary_from_pairings(active_primitives, extra_primitives)
    all_labels = labels
    capped = config.max_labels > 0 and len(labels) > config.max_labels
    if capped:
        labels = labels[:config.max_labels]
    labels = _enforce_idle_label(all_labels, labels, config.max_labels)
    if config.max_labels > 0 and len(labels) > config.max_labels:
        labels = labels[:config.max_labels]
    if capped:
        # Keep only groups still referenced by the capped label set.
        used_group_names = {label.get("group") for label in labels if label.get("group")}
        filtered_groups: list[dict] = []
        for group in groups:
            if group["name"] in used_group_names:
                next_group = dict(group)
                next_group["order"] = len(filtered_groups)
                filtered_groups.append(next_group)
        groups = filtered_groups

    return groups, labels
