"""Pure unit tests for state machine transition rules."""
import pytest

from core.rules.state_machines import (
    COLLECTION_TRANSITIONS,
    EPISODE_TRANSITIONS,
    QC_TRANSITIONS,
    UPLOAD_TRANSITIONS,
    validate_transition,
)


class TestCollectionTransitions:
    def test_draft_to_assigned(self):
        validate_transition("draft", "assigned", COLLECTION_TRANSITIONS)

    def test_draft_to_cancelled(self):
        validate_transition("draft", "cancelled", COLLECTION_TRANSITIONS)

    def test_draft_to_completed_invalid(self):
        with pytest.raises(ValueError):
            validate_transition("draft", "completed", COLLECTION_TRANSITIONS)

    def test_draft_to_in_progress_invalid(self):
        with pytest.raises(ValueError):
            validate_transition("draft", "in_progress", COLLECTION_TRANSITIONS)

    def test_assigned_to_in_progress(self):
        validate_transition("assigned", "in_progress", COLLECTION_TRANSITIONS)

    def test_in_progress_to_paused(self):
        validate_transition("in_progress", "paused", COLLECTION_TRANSITIONS)

    def test_in_progress_to_completed(self):
        validate_transition("in_progress", "completed", COLLECTION_TRANSITIONS)

    def test_paused_to_in_progress(self):
        validate_transition("paused", "in_progress", COLLECTION_TRANSITIONS)

    def test_completed_is_terminal(self):
        with pytest.raises(ValueError):
            validate_transition("completed", "draft", COLLECTION_TRANSITIONS)

    def test_cancelled_is_terminal(self):
        with pytest.raises(ValueError):
            validate_transition("cancelled", "draft", COLLECTION_TRANSITIONS)


class TestEpisodeTransitions:
    def test_recording_to_finalizing(self):
        validate_transition("recording", "finalizing", EPISODE_TRANSITIONS)

    def test_recording_to_discarded(self):
        validate_transition("recording", "discarded", EPISODE_TRANSITIONS)

    def test_recording_to_completed_invalid(self):
        with pytest.raises(ValueError):
            validate_transition("recording", "completed", EPISODE_TRANSITIONS)

    def test_finalizing_to_completed(self):
        validate_transition("finalizing", "completed", EPISODE_TRANSITIONS)

    def test_completed_to_flagged(self):
        validate_transition("completed", "flagged", EPISODE_TRANSITIONS)

    def test_flagged_to_completed(self):
        validate_transition("flagged", "completed", EPISODE_TRANSITIONS)

    def test_flagged_to_discarded(self):
        validate_transition("flagged", "discarded", EPISODE_TRANSITIONS)

    def test_discarded_is_terminal(self):
        with pytest.raises(ValueError):
            validate_transition("discarded", "recording", EPISODE_TRANSITIONS)


class TestUploadTransitions:
    def test_pending_to_uploading(self):
        validate_transition("pending", "uploading", UPLOAD_TRANSITIONS)

    def test_pending_to_failed(self):
        validate_transition("pending", "failed", UPLOAD_TRANSITIONS)

    def test_uploading_to_completed(self):
        validate_transition("uploading", "completed", UPLOAD_TRANSITIONS)

    def test_completed_to_verified(self):
        validate_transition("completed", "verified", UPLOAD_TRANSITIONS)

    def test_failed_to_pending_retry(self):
        validate_transition("failed", "pending", UPLOAD_TRANSITIONS)

    def test_verified_is_terminal(self):
        with pytest.raises(ValueError):
            validate_transition("verified", "pending", UPLOAD_TRANSITIONS)


class TestQcTransitions:
    def test_pending_to_needs_review(self):
        validate_transition("pending", "needs_review", QC_TRANSITIONS)

    def test_pending_to_flagged(self):
        validate_transition("pending", "flagged", QC_TRANSITIONS)

    def test_needs_review_to_approved(self):
        validate_transition("needs_review", "approved", QC_TRANSITIONS)

    def test_flagged_to_approved(self):
        validate_transition("flagged", "approved", QC_TRANSITIONS)

    def test_flagged_to_rejected(self):
        validate_transition("flagged", "rejected", QC_TRANSITIONS)

    def test_approved_is_terminal(self):
        with pytest.raises(ValueError):
            validate_transition("approved", "pending", QC_TRANSITIONS)

    def test_rejected_is_terminal(self):
        with pytest.raises(ValueError):
            validate_transition("rejected", "pending", QC_TRANSITIONS)


class TestUnknownState:
    def test_unknown_state_raises(self):
        with pytest.raises(ValueError, match="Unknown state"):
            validate_transition("nonexistent", "draft", COLLECTION_TRANSITIONS)
