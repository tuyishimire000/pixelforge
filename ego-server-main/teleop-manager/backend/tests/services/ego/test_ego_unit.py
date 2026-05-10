"""Unit tests for ego domain logic: state machines, QC transitions, bucket routing."""
import pytest

from core.infrastructure.config import settings
from core.infrastructure.r2 import get_ego_r2_bucket_name, get_r2_bucket_alias
from core.domains.ego_episode.lifecycle import validate_ego_episode_transition, validate_ego_qc_transition
from core.rules.state_machines import (
    EGO_EPISODE_TRANSITIONS,
    EGO_QC_TRANSITIONS,
)


# ---------------------------------------------------------------------------
# Episode state machine
# ---------------------------------------------------------------------------


class TestEgoEpisodeTransitions:
    def test_valid_transitions(self):
        valid_cases = [
            ("uploading", "uploaded"),
            ("uploading", "failed"),
            ("uploaded", "processing"),
            ("uploaded", "archived"),
            ("processing", "processed"),
            ("processing", "failed"),
            ("processed", "archived"),
            ("failed", "uploading"),
            ("failed", "processing"),
        ]
        for current, target in valid_cases:
            validate_ego_episode_transition(current, target)  # should not raise

    def test_invalid_transitions(self):
        invalid_cases = [
            ("uploading", "processed"),
            ("uploaded", "failed"),
            ("archived", "uploading"),
            ("processed", "uploaded"),
        ]
        for current, target in invalid_cases:
            with pytest.raises(ValueError):
                validate_ego_episode_transition(current, target)

    def test_unknown_state(self):
        with pytest.raises(ValueError, match="Unknown state"):
            validate_ego_episode_transition("bogus", "uploaded")

    def test_all_states_defined(self):
        expected = {"uploading", "uploaded", "failed", "archived", "processing", "processed"}
        assert set(EGO_EPISODE_TRANSITIONS.keys()) == expected


# ---------------------------------------------------------------------------
# QC state machine
# ---------------------------------------------------------------------------


class TestEgoQcTransitions:
    def test_valid_transitions(self):
        valid_cases = [
            ("pending", "passed"),
            ("pending", "flagged"),
            ("pending", "rejected"),
            ("passed", "rejected"),
            ("flagged", "passed"),
            ("flagged", "rejected"),
        ]
        for current, target in valid_cases:
            validate_ego_qc_transition(current, target)

    def test_invalid_transitions(self):
        invalid_cases = [
            ("rejected", "passed"),
            ("rejected", "flagged"),
            ("passed", "flagged"),
            ("passed", "pending"),
        ]
        for current, target in invalid_cases:
            with pytest.raises(ValueError):
                validate_ego_qc_transition(current, target)

    def test_all_states_defined(self):
        expected = {"pending", "passed", "flagged", "rejected"}
        assert set(EGO_QC_TRANSITIONS.keys()) == expected


class TestEgoBucketRouting:
    def test_local_bucket_name_normalizes_to_cloud_ego_bucket(self):
        original_ego_bucket = settings.r2_ego_bucket_name
        settings.r2_ego_bucket_name = "ego-data-verlet"
        try:
            assert get_ego_r2_bucket_name("teleop-staging") == "ego-data-verlet"
        finally:
            settings.r2_ego_bucket_name = original_ego_bucket

    def test_bucket_alias_prefers_ego_bucket(self):
        original_ego_bucket = settings.r2_ego_bucket_name
        settings.r2_ego_bucket_name = "ego-data-verlet"
        try:
            assert get_r2_bucket_alias("ego/facility-01/demo.egorec", bucket="ego-data-verlet") == "ego"
        finally:
            settings.r2_ego_bucket_name = original_ego_bucket
