"""Ego episode state machine transitions."""

from core.rules.state_machines import validate_transition, EGO_EPISODE_TRANSITIONS, EGO_QC_TRANSITIONS


def validate_ego_episode_transition(current: str, target: str) -> None:
    """Validate an ego episode status transition."""
    validate_transition(current, target, EGO_EPISODE_TRANSITIONS)


def validate_ego_qc_transition(current: str, target: str) -> None:
    """Validate an ego episode QC status transition."""
    validate_transition(current, target, EGO_QC_TRANSITIONS)
