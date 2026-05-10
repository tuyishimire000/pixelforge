"""Extended state machine tests: ego transitions, annotation, assignments, and graph integrity."""
import pytest
from core.rules.state_machines import (
    ANNOTATION_TRANSITIONS,
    ASSIGNMENT_TRANSITIONS,
    COLLECTION_TRANSITIONS,
    EGO_EPISODE_TRANSITIONS,
    EGO_QC_TRANSITIONS,
    EPISODE_TRANSITIONS,
    QC_TRANSITIONS,
    UPLOAD_TRANSITIONS,
    validate_transition,
)


class TestAnnotationTransitions:
    def test_draft_to_submitted(self):
        validate_transition("draft", "submitted", ANNOTATION_TRANSITIONS)

    def test_submitted_to_verified(self):
        validate_transition("submitted", "verified", ANNOTATION_TRANSITIONS)

    def test_submitted_to_rejected(self):
        validate_transition("submitted", "rejected", ANNOTATION_TRANSITIONS)

    def test_rejected_to_draft(self):
        validate_transition("rejected", "draft", ANNOTATION_TRANSITIONS)

    def test_verified_to_exported(self):
        validate_transition("verified", "exported", ANNOTATION_TRANSITIONS)

    def test_exported_is_terminal(self):
        with pytest.raises(ValueError):
            validate_transition("exported", "draft", ANNOTATION_TRANSITIONS)

    def test_draft_to_verified_invalid(self):
        with pytest.raises(ValueError):
            validate_transition("draft", "verified", ANNOTATION_TRANSITIONS)


class TestAssignmentTransitions:
    def test_assigned_to_in_progress(self):
        validate_transition("assigned", "in_progress", ASSIGNMENT_TRANSITIONS)

    def test_in_progress_to_submitted(self):
        validate_transition("in_progress", "submitted", ASSIGNMENT_TRANSITIONS)

    def test_rejected_to_in_progress(self):
        validate_transition("rejected", "in_progress", ASSIGNMENT_TRANSITIONS)

    def test_verified_is_terminal(self):
        with pytest.raises(ValueError):
            validate_transition("verified", "assigned", ASSIGNMENT_TRANSITIONS)


class TestEgoEpisodeTransitions:
    def test_uploading_to_uploaded(self):
        validate_transition("uploading", "uploaded", EGO_EPISODE_TRANSITIONS)

    def test_uploading_to_failed(self):
        validate_transition("uploading", "failed", EGO_EPISODE_TRANSITIONS)

    def test_uploaded_to_processing(self):
        validate_transition("uploaded", "processing", EGO_EPISODE_TRANSITIONS)

    def test_processing_to_processed(self):
        validate_transition("processing", "processed", EGO_EPISODE_TRANSITIONS)

    def test_processed_to_archived(self):
        validate_transition("processed", "archived", EGO_EPISODE_TRANSITIONS)

    def test_archived_is_terminal(self):
        with pytest.raises(ValueError):
            validate_transition("archived", "uploading", EGO_EPISODE_TRANSITIONS)

    def test_failed_can_retry(self):
        validate_transition("failed", "uploading", EGO_EPISODE_TRANSITIONS)
        validate_transition("failed", "processing", EGO_EPISODE_TRANSITIONS)


class TestEgoQcTransitions:
    def test_pending_to_passed(self):
        validate_transition("pending", "passed", EGO_QC_TRANSITIONS)

    def test_pending_to_flagged(self):
        validate_transition("pending", "flagged", EGO_QC_TRANSITIONS)

    def test_pending_to_rejected(self):
        validate_transition("pending", "rejected", EGO_QC_TRANSITIONS)

    def test_flagged_to_passed(self):
        validate_transition("flagged", "passed", EGO_QC_TRANSITIONS)

    def test_rejected_is_terminal(self):
        with pytest.raises(ValueError):
            validate_transition("rejected", "pending", EGO_QC_TRANSITIONS)


class TestValidateTransitionEdgeCases:
    def test_unknown_state(self):
        with pytest.raises(ValueError, match="Unknown state"):
            validate_transition("nonexistent", "completed", EPISODE_TRANSITIONS)

    def test_self_transition_invalid(self):
        """No state machine allows self-transitions."""
        all_machines = [
            COLLECTION_TRANSITIONS, EPISODE_TRANSITIONS, UPLOAD_TRANSITIONS,
            QC_TRANSITIONS, ANNOTATION_TRANSITIONS, ASSIGNMENT_TRANSITIONS,
            EGO_EPISODE_TRANSITIONS, EGO_QC_TRANSITIONS,
        ]
        for machine in all_machines:
            for state, targets in machine.items():
                assert state not in targets, (
                    f"Self-transition found: {state} -> {state}"
                )


class TestGraphIntegrity:
    """Verify all transition graphs are well-formed."""

    @pytest.mark.parametrize("transitions", [
        COLLECTION_TRANSITIONS,
        EPISODE_TRANSITIONS,
        UPLOAD_TRANSITIONS,
        QC_TRANSITIONS,
        ANNOTATION_TRANSITIONS,
        ASSIGNMENT_TRANSITIONS,
        EGO_EPISODE_TRANSITIONS,
        EGO_QC_TRANSITIONS,
    ])
    def test_all_targets_are_known_states(self, transitions):
        """Every target state must also be a key in the transitions dict."""
        known = set(transitions.keys())
        for source, targets in transitions.items():
            for target in targets:
                assert target in known, (
                    f"Target '{target}' from '{source}' is not a known state. "
                    f"Known states: {known}"
                )

    @pytest.mark.parametrize("transitions", [
        COLLECTION_TRANSITIONS,
        EPISODE_TRANSITIONS,
        UPLOAD_TRANSITIONS,
        QC_TRANSITIONS,
        ANNOTATION_TRANSITIONS,
        ASSIGNMENT_TRANSITIONS,
        EGO_EPISODE_TRANSITIONS,
        EGO_QC_TRANSITIONS,
    ])
    def test_has_at_least_one_terminal_state(self, transitions):
        """Every state machine must have at least one terminal state (empty target list)."""
        terminal = [s for s, targets in transitions.items() if not targets]
        assert len(terminal) >= 1, "No terminal states found"
