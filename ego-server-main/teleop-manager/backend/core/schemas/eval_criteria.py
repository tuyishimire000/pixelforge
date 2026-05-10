"""Eval criteria schema — task-specific success conditions for model_eval tasks.

Schema version 2 replaces the Likert rubric (version 1) with structured
success conditions: binary (yes/no), categorical (pick from options), and
numeric (value with min/max).  Binary conditions marked ``required_for_success``
form ordered sub-task stages.  Trial result and progress are auto-derived by
the API when metrics contain condition responses.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, field_validator, model_validator


class EvalCondition(BaseModel):
    """A single success condition within an eval criteria definition."""

    id: str
    label: str
    type: Literal["binary", "categorical", "numeric"]
    required_for_success: bool = False
    order: int
    description: str = ""
    # Categorical only
    options: list[str] | None = None
    # Numeric only
    min: float | None = None
    max: float | None = None

    @model_validator(mode="after")
    def validate_type_fields(self) -> "EvalCondition":
        if self.type == "categorical" and not self.options:
            raise ValueError(f"Condition '{self.id}': categorical conditions require 'options'")
        if self.type == "binary" and self.options is not None:
            raise ValueError(f"Condition '{self.id}': binary conditions must not have 'options'")
        if self.type != "categorical" and self.options is not None and self.type != "binary":
            pass  # numeric with options is fine (ignored)
        if self.required_for_success and self.type != "binary":
            raise ValueError(
                f"Condition '{self.id}': only binary conditions can be required_for_success"
            )
        return self


class EvalCriteria(BaseModel):
    """Top-level eval criteria stored in Task.eval_criteria JSONB."""

    schema_version: int = 2
    conditions: list[EvalCondition]
    success_rule: Literal["all_required"] = "all_required"
    trial_timeout_secs: float | None = None
    notes_required: bool = False
    notes_prompt: str = ""

    @field_validator("conditions")
    @classmethod
    def validate_conditions(cls, v: list[EvalCondition]) -> list[EvalCondition]:
        if not v:
            raise ValueError("eval_criteria must have at least one condition")
        ids = [c.id for c in v]
        if len(ids) != len(set(ids)):
            raise ValueError("Condition ids must be unique")
        # Verify required conditions are contiguous from the start of order
        required = sorted([c for c in v if c.required_for_success], key=lambda c: c.order)
        if not required:
            raise ValueError("At least one condition must be required_for_success")
        return v

    @field_validator("schema_version")
    @classmethod
    def validate_version(cls, v: int) -> int:
        if v != 2:
            raise ValueError(f"Expected schema_version 2, got {v}")
        return v


def derive_trial_result(
    eval_criteria: dict,
    condition_responses: dict[str, dict],
) -> tuple[str, float]:
    """Derive trial result and progress from condition responses.

    Args:
        eval_criteria: The task's eval_criteria JSONB (schema_version 2).
        condition_responses: Mapping of condition_id → {"value": ...}.

    Returns:
        Tuple of (result, progress) where result is "success" or "failure"
        and progress is a float 0.0–1.0.
    """
    conditions = eval_criteria.get("conditions", [])
    required = [c for c in conditions if c.get("required_for_success")]
    if not required:
        return ("failure", 0.0)

    stages_total = len(required)
    stages_passed = 0
    for cond in required:
        resp = condition_responses.get(cond["id"], {})
        if resp.get("value") is True:
            stages_passed += 1

    progress = stages_passed / stages_total if stages_total > 0 else 0.0
    result = "success" if stages_passed == stages_total else "failure"
    return (result, progress)
