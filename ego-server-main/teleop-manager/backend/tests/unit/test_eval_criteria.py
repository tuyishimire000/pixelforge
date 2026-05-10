"""Tests for eval criteria schema validation and trial result derivation."""
import pytest
from core.schemas.eval_criteria import EvalCondition, EvalCriteria, derive_trial_result


class TestEvalCondition:
    def test_binary_condition(self):
        c = EvalCondition(id="grasp", label="Grasp", type="binary", order=1)
        assert c.type == "binary"
        assert c.required_for_success is False

    def test_binary_required(self):
        c = EvalCondition(
            id="grasp", label="Grasp", type="binary",
            required_for_success=True, order=1,
        )
        assert c.required_for_success is True

    def test_categorical_requires_options(self):
        with pytest.raises(ValueError, match="require 'options'"):
            EvalCondition(id="mode", label="Mode", type="categorical", order=1)

    def test_categorical_with_options(self):
        c = EvalCondition(
            id="mode", label="Mode", type="categorical",
            order=1, options=["a", "b"],
        )
        assert c.options == ["a", "b"]

    def test_binary_rejects_options(self):
        with pytest.raises(ValueError, match="must not have 'options'"):
            EvalCondition(
                id="x", label="X", type="binary", order=1, options=["y"],
            )

    def test_numeric_condition(self):
        c = EvalCondition(
            id="attempts", label="Attempts", type="numeric",
            order=1, min=0, max=20,
        )
        assert c.min == 0
        assert c.max == 20

    def test_required_only_binary(self):
        with pytest.raises(ValueError, match="only binary"):
            EvalCondition(
                id="x", label="X", type="numeric",
                required_for_success=True, order=1,
            )


class TestEvalCriteria:
    def _make_criteria(self, **overrides):
        defaults = {
            "conditions": [
                EvalCondition(
                    id="grasp", label="Grasp", type="binary",
                    required_for_success=True, order=1,
                ),
            ],
        }
        defaults.update(overrides)
        return EvalCriteria(**defaults)

    def test_valid_criteria(self):
        ec = self._make_criteria()
        assert ec.schema_version == 2
        assert len(ec.conditions) == 1

    def test_empty_conditions_rejected(self):
        with pytest.raises(ValueError, match="at least one condition"):
            EvalCriteria(conditions=[])

    def test_wrong_schema_version(self):
        with pytest.raises(ValueError, match="Expected schema_version 2"):
            self._make_criteria(schema_version=1)

    def test_duplicate_ids_rejected(self):
        dup = EvalCondition(
            id="grasp", label="Grasp2", type="binary",
            required_for_success=True, order=2,
        )
        with pytest.raises(ValueError, match="unique"):
            EvalCriteria(conditions=[
                EvalCondition(
                    id="grasp", label="Grasp", type="binary",
                    required_for_success=True, order=1,
                ),
                dup,
            ])

    def test_no_required_conditions_rejected(self):
        with pytest.raises(ValueError, match="required_for_success"):
            EvalCriteria(conditions=[
                EvalCondition(id="x", label="X", type="numeric", order=1),
            ])


class TestDeriveTrialResult:
    CRITERIA = {
        "conditions": [
            {"id": "grasp", "required_for_success": True},
            {"id": "lift", "required_for_success": True},
            {"id": "place", "required_for_success": True},
            {"id": "mode", "required_for_success": False},
        ],
    }

    def test_all_pass(self):
        result, progress = derive_trial_result(self.CRITERIA, {
            "grasp": {"value": True},
            "lift": {"value": True},
            "place": {"value": True},
        })
        assert result == "success"
        assert progress == 1.0

    def test_partial_pass(self):
        result, progress = derive_trial_result(self.CRITERIA, {
            "grasp": {"value": True},
            "lift": {"value": True},
            "place": {"value": False},
        })
        assert result == "failure"
        assert abs(progress - 2 / 3) < 0.01

    def test_all_fail(self):
        result, progress = derive_trial_result(self.CRITERIA, {
            "grasp": {"value": False},
            "lift": {"value": False},
            "place": {"value": False},
        })
        assert result == "failure"
        assert progress == 0.0

    def test_missing_responses_counted_as_fail(self):
        result, progress = derive_trial_result(self.CRITERIA, {
            "grasp": {"value": True},
        })
        assert result == "failure"
        assert abs(progress - 1 / 3) < 0.01

    def test_empty_responses(self):
        result, progress = derive_trial_result(self.CRITERIA, {})
        assert result == "failure"
        assert progress == 0.0

    def test_no_required_conditions(self):
        criteria = {"conditions": [{"id": "x", "required_for_success": False}]}
        result, progress = derive_trial_result(criteria, {"x": {"value": True}})
        assert result == "failure"
        assert progress == 0.0

    def test_non_bool_values_not_counted(self):
        """Numeric or string values in 'value' field don't count as True."""
        result, progress = derive_trial_result(self.CRITERIA, {
            "grasp": {"value": 1},
            "lift": {"value": "yes"},
            "place": {"value": True},
        })
        assert result == "failure"
        assert abs(progress - 1 / 3) < 0.01
