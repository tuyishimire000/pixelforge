"""Exhaustive parametrized state machine transition tests.

Every (from_state, to_state) pair is tested for all 6 state machines.
Valid transitions succeed; invalid transitions raise ValueError.
"""
import itertools

import pytest

from core.rules.state_machines import (
    ANNOTATION_TRANSITIONS,
    ASSIGNMENT_TRANSITIONS,
    COLLECTION_TRANSITIONS,
    EPISODE_TRANSITIONS,
    QC_TRANSITIONS,
    UPLOAD_TRANSITIONS,
    validate_transition,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _all_pairs(name, transitions):
    """Generate pytest.param for every (src, dst) pair in a transition map."""
    states = list(transitions.keys())
    params = []
    for src, dst in itertools.product(states, states):
        is_valid = dst in transitions[src]
        params.append(pytest.param(src, dst, is_valid, id=f"{name}:{src}->{dst}"))
    return params


# ---------------------------------------------------------------------------
# Collection transitions (6 states = 36 pairs)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("src,dst,is_valid", _all_pairs("collection", COLLECTION_TRANSITIONS))
def test_collection_transition(src, dst, is_valid):
    if is_valid:
        validate_transition(src, dst, COLLECTION_TRANSITIONS)
    else:
        with pytest.raises(ValueError):
            validate_transition(src, dst, COLLECTION_TRANSITIONS)


# ---------------------------------------------------------------------------
# Episode transitions (5 states = 25 pairs)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("src,dst,is_valid", _all_pairs("episode", EPISODE_TRANSITIONS))
def test_episode_transition(src, dst, is_valid):
    if is_valid:
        validate_transition(src, dst, EPISODE_TRANSITIONS)
    else:
        with pytest.raises(ValueError):
            validate_transition(src, dst, EPISODE_TRANSITIONS)


# ---------------------------------------------------------------------------
# Upload transitions (5 states = 25 pairs)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("src,dst,is_valid", _all_pairs("upload", UPLOAD_TRANSITIONS))
def test_upload_transition(src, dst, is_valid):
    if is_valid:
        validate_transition(src, dst, UPLOAD_TRANSITIONS)
    else:
        with pytest.raises(ValueError):
            validate_transition(src, dst, UPLOAD_TRANSITIONS)


# ---------------------------------------------------------------------------
# QC transitions (6 states = 36 pairs)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("src,dst,is_valid", _all_pairs("qc", QC_TRANSITIONS))
def test_qc_transition(src, dst, is_valid):
    if is_valid:
        validate_transition(src, dst, QC_TRANSITIONS)
    else:
        with pytest.raises(ValueError):
            validate_transition(src, dst, QC_TRANSITIONS)


# ---------------------------------------------------------------------------
# Annotation transitions (5 states = 25 pairs)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("src,dst,is_valid", _all_pairs("annotation", ANNOTATION_TRANSITIONS))
def test_annotation_transition(src, dst, is_valid):
    if is_valid:
        validate_transition(src, dst, ANNOTATION_TRANSITIONS)
    else:
        with pytest.raises(ValueError):
            validate_transition(src, dst, ANNOTATION_TRANSITIONS)


# ---------------------------------------------------------------------------
# Assignment transitions (5 states = 25 pairs)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("src,dst,is_valid", _all_pairs("assignment", ASSIGNMENT_TRANSITIONS))
def test_assignment_transition(src, dst, is_valid):
    if is_valid:
        validate_transition(src, dst, ASSIGNMENT_TRANSITIONS)
    else:
        with pytest.raises(ValueError):
            validate_transition(src, dst, ASSIGNMENT_TRANSITIONS)


# ---------------------------------------------------------------------------
# Edge case: unknown source state
# ---------------------------------------------------------------------------


class TestUnknownState:
    def test_unknown_state_raises(self):
        with pytest.raises(ValueError, match="Unknown state"):
            validate_transition("nonexistent", "draft", COLLECTION_TRANSITIONS)
