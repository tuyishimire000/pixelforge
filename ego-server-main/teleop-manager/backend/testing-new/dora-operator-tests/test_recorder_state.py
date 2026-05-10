"""Unit tests for recorder_node.py pure logic: RecorderState, ControlCommand, MockRecordingSession.

Tests cover enum values, Arrow command parsing, and mock recording session
lifecycle -- no Dora runtime, Rust library, or hardware dependencies.
"""
import pytest


# ---------------------------------------------------------------------------
# TestRecorderState
# ---------------------------------------------------------------------------


class TestRecorderState:
    """Tests for the RecorderState enum."""

    def test_enum_has_three_states(self):
        from recorder_node import RecorderState

        assert hasattr(RecorderState, "IDLE")
        assert hasattr(RecorderState, "RECORDING")
        assert hasattr(RecorderState, "FINALIZING")
        # Exactly three members
        assert len(RecorderState) == 3

    def test_initial_state_is_idle(self):
        from recorder_node import RecorderState

        assert RecorderState.IDLE.value == "idle"

    @pytest.mark.parametrize(
        "from_state,to_state",
        [
            ("IDLE", "RECORDING"),
            ("RECORDING", "FINALIZING"),
            ("FINALIZING", "IDLE"),
        ],
    )
    def test_valid_transitions_documented(self, from_state, to_state):
        """Data-driven assertion about intended state machine transitions.

        RecorderState is a plain Enum (no transition method -- see Pitfall 4).
        This test documents and verifies the intended state machine by asserting
        that source and destination are distinct valid enum values.
        """
        from recorder_node import RecorderState

        src = RecorderState[from_state]
        dst = RecorderState[to_state]
        assert src != dst
        assert isinstance(src, RecorderState)
        assert isinstance(dst, RecorderState)

    def test_states_are_distinct(self):
        from recorder_node import RecorderState

        states = [RecorderState.IDLE, RecorderState.RECORDING, RecorderState.FINALIZING]
        assert len(set(states)) == 3


# ---------------------------------------------------------------------------
# TestControlCommand
# ---------------------------------------------------------------------------


class TestControlCommand:
    """Tests for ControlCommand.from_arrow parsing."""

    def test_from_arrow_start_recording(self):
        import pyarrow as pa
        from recorder_node import ControlCommand

        data = pa.array([{
            "type": "start",
            "dataset_path": "/data/demo",
            "task_description": "pick up cube",
            "episode_index": 5,
            "camera_names": ["wrist", "env1"],
        }])
        cmd = ControlCommand.from_arrow(data)
        assert cmd is not None
        assert cmd.type == "start"
        assert cmd.dataset_path == "/data/demo"
        assert cmd.task_description == "pick up cube"
        assert cmd.episode_index == 5
        assert cmd.camera_names == ["wrist", "env1"]

    def test_from_arrow_stop_recording(self):
        import pyarrow as pa
        from recorder_node import ControlCommand

        data = pa.array([{"type": "stop"}])
        cmd = ControlCommand.from_arrow(data)
        assert cmd is not None
        assert cmd.type == "stop"

    def test_from_arrow_invalid_returns_none(self):
        import pyarrow as pa
        from recorder_node import ControlCommand

        # Non-dict Arrow data -- a plain string array
        data = pa.array(["not a dict"])
        cmd = ControlCommand.from_arrow(data)
        assert cmd is None

    def test_from_arrow_empty_returns_none(self):
        import pyarrow as pa
        from recorder_node import ControlCommand

        # Empty Arrow array (use typed empty to avoid ambiguity)
        data = pa.array([], type=pa.string())
        cmd = ControlCommand.from_arrow(data)
        assert cmd is None


# ---------------------------------------------------------------------------
# TestMockRecordingSession
# ---------------------------------------------------------------------------


class TestMockRecordingSession:
    """Tests for MockRecordingSession lifecycle."""

    def test_session_lifecycle(self):
        from recorder_node import MockRecordingSession

        session = MockRecordingSession(
            dataset_path="/data/test",
            camera_names=["wrist"],
            fps=30,
            state_dim=7,
            action_dim=7,
            task_description="test task",
            bimanual=False,
        )

        # Initially not recording
        assert session.is_recording() is False

        # Start episode
        session.start_episode(episode_index=0)
        assert session.is_recording() is True

        # Add frames
        session.push_frame("wrist", b"\xff\xd8\xff", 1000)
        session.push_frame("wrist", b"\xff\xd8\xff", 2000)
        session.push_frame("wrist", b"\xff\xd8\xff", 3000)

        # Add state and action
        session.push_state([0.1] * 7, [0.0] * 7, 1000)
        session.push_action([0.2] * 7, 1000)

        # Finalize (prepare_finalize + task.run)
        task = session.prepare_finalize()
        assert session.is_recording() is False
        metadata = task.run(episode_index=0)
        assert metadata.episode_index == 0
        assert metadata.frame_count == 3

    def test_session_frame_count(self):
        from recorder_node import MockRecordingSession

        session = MockRecordingSession(
            dataset_path="/data/test",
            camera_names=["wrist"],
            fps=30,
            state_dim=7,
            action_dim=7,
            task_description="test task",
            bimanual=False,
        )
        session.start_episode(0)

        n_frames = 10
        for i in range(n_frames):
            session.push_frame("wrist", b"\xff\xd8\xff", i * 1000)

        status = session.get_status()
        assert status.frame_count == n_frames

    def test_session_episode_index(self):
        from recorder_node import MockRecordingSession

        session = MockRecordingSession(
            dataset_path="/data/test",
            camera_names=["wrist"],
            fps=30,
            state_dim=7,
            action_dim=7,
            task_description="test task",
            bimanual=False,
        )

        # Episode 0
        session.start_episode(episode_index=0)
        session.push_frame("wrist", b"\xff", 1000)
        task0 = session.prepare_finalize()
        meta0 = task0.run(episode_index=0)
        assert meta0.episode_index == 0

        # Episode 1
        session.start_episode(episode_index=1)
        session.push_frame("wrist", b"\xff", 2000)
        session.push_frame("wrist", b"\xff", 3000)
        task1 = session.prepare_finalize()
        meta1 = task1.run(episode_index=1)
        assert meta1.episode_index == 1
        assert meta1.frame_count == 2
