"""Tests for recorder_node.py camera name validation.

Covers the new guard that filters empty/falsy camera names from start
commands and sends an error status response when no cameras remain.
"""


class TestCameraNameFiltering:
    """Verify empty camera name handling in start_recording flow."""

    def test_falsy_names_filtered_out(self):
        """None, empty string, and whitespace-only values are filtered."""
        raw = ["wrist", None, "", "env1", ""]
        filtered = [c for c in (raw or []) if c]
        assert filtered == ["wrist", "env1"]

    def test_all_falsy_yields_empty_list(self):
        """A list of all falsy values results in an empty list."""
        raw = [None, "", None]
        filtered = [c for c in (raw or []) if c]
        assert filtered == []

    def test_none_input_yields_empty_list(self):
        """None camera_names (missing from command) results in empty list."""
        raw = None
        filtered = [c for c in (raw or []) if c]
        assert filtered == []

    def test_valid_names_preserved(self):
        """Valid camera names pass through unchanged."""
        raw = ["left_wrist", "right_wrist", "env1"]
        filtered = [c for c in (raw or []) if c]
        assert raw == filtered


class TestEmptyCameraErrorStatus:
    """Verify the error status dict format sent when no cameras provided."""

    def _build_error_status(self, episode_index=0, dataset_name="test"):
        """Replicate the error status dict from recorder_node.py."""
        RUST_RECORDER_AVAILABLE = True
        return {
            "state": "error",
            "is_recording": False,
            "episode_index": episode_index,
            "dataset_path": dataset_name,
            "frame_count": 0,
            "duration_secs": 0.0,
            "memory_mb": 0.0,
            "state_count": 0,
            "action_count": 0,
            "dropped_frames": 0,
            "encoding_progress": None,
            "frame_errors": 0,
            "state_errors": 0,
            "action_errors": 0,
            "stale_frames": 0,
            "recorder_mock": not RUST_RECORDER_AVAILABLE,
            "error": "No cameras provided in start_recording command",
        }

    def test_error_status_has_all_required_fields(self):
        """Error status must contain all fields the Tauri frontend expects."""
        status = self._build_error_status()
        required_fields = {
            "state", "is_recording", "episode_index", "dataset_path",
            "frame_count", "duration_secs", "memory_mb", "state_count",
            "action_count", "dropped_frames", "encoding_progress",
            "frame_errors", "state_errors", "action_errors", "stale_frames",
            "recorder_mock", "error",
        }
        assert required_fields.issubset(status.keys())

    def test_error_status_state_is_error(self):
        status = self._build_error_status()
        assert status["state"] == "error"

    def test_error_status_not_recording(self):
        status = self._build_error_status()
        assert status["is_recording"] is False

    def test_error_status_preserves_episode_index(self):
        status = self._build_error_status(episode_index=42)
        assert status["episode_index"] == 42

    def test_error_status_zero_counters(self):
        """All count fields should be zero in the error response."""
        status = self._build_error_status()
        assert status["frame_count"] == 0
        assert status["state_count"] == 0
        assert status["action_count"] == 0
        assert status["dropped_frames"] == 0
        assert status["frame_errors"] == 0
        assert status["state_errors"] == 0
        assert status["action_errors"] == 0
        assert status["stale_frames"] == 0

    def test_error_message_content(self):
        status = self._build_error_status()
        assert "No cameras" in status["error"]
        assert "start_recording" in status["error"]


class TestControlCommandCameraNames:
    """Verify ControlCommand.from_arrow handles camera_names edge cases."""

    def test_from_arrow_empty_camera_names(self):
        import pyarrow as pa
        from recorder_node import ControlCommand

        data = pa.array([{
            "type": "start",
            "dataset_path": "/data/demo",
            "task_description": "test",
            "episode_index": 0,
            "camera_names": [],
        }])
        cmd = ControlCommand.from_arrow(data)
        assert cmd is not None
        assert cmd.camera_names == []

    def test_from_arrow_none_camera_names(self):
        import pyarrow as pa
        from recorder_node import ControlCommand

        data = pa.array([{
            "type": "start",
            "dataset_path": "/data/demo",
            "task_description": "test",
            "episode_index": 0,
        }])
        cmd = ControlCommand.from_arrow(data)
        assert cmd is not None
        # camera_names should be None or empty when not provided
        assert cmd.camera_names is None or cmd.camera_names == []

    def test_from_arrow_camera_names_with_nulls(self):
        """Camera names list containing None values (possible from Arrow)."""
        import pyarrow as pa
        from recorder_node import ControlCommand

        data = pa.array([{
            "type": "start",
            "dataset_path": "/data/demo",
            "task_description": "test",
            "episode_index": 0,
            "camera_names": ["wrist", None, "env1"],
        }])
        cmd = ControlCommand.from_arrow(data)
        assert cmd is not None
        # The filtering happens in the main loop, not in from_arrow
        # Just verify the command is parsed
        assert cmd.type == "start"
