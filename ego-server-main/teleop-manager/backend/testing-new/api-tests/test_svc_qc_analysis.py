"""Unit tests for api/services/qc_analysis.py.

Tests all 16 testable functions plus QcMetrics dataclass behavior.
Excludes run_qc_analysis (integration-level orchestrator).
Uses synthetic numpy arrays and mocked S3 clients -- zero I/O.
"""
import json
import sys

import numpy as np
import pyarrow as pa
import pytest
from unittest.mock import MagicMock

from core.domains.qc.analysis import (
    QcMetrics,
    compute_hz_and_dropped,
    compute_frozen_frames,
    compute_alignment,
    compute_jerk,
    compute_action_magnitude,
    apply_zscore_flags,
    extract_start_end_state,
    check_parquet_structure,
    check_manifest,
    check_video_frame_alignment,
    _is_position_control,
    _alignment_position_control,
    _alignment_velocity_control,
    _list_to_numpy,
    _short,
    FROZEN_MIN_RUN,
    FROZEN_TRIM_FRAMES,
    ZSCORE_MIN_SAMPLES,
)


# ---------------------------------------------------------------------------
# Helpers -- each call returns a fresh array
# ---------------------------------------------------------------------------

def _make_states(n_frames: int, n_joints: int = 6, pattern: str = "linear") -> np.ndarray:
    """Build a synthetic observation.state array (n_frames x n_joints)."""
    if pattern == "linear":
        return np.linspace(0, 1, n_frames * n_joints, dtype=np.float32).reshape(n_frames, n_joints)
    if pattern == "frozen":
        return np.zeros((n_frames, n_joints), dtype=np.float32)
    if pattern == "random":
        rng = np.random.default_rng(42)
        return rng.standard_normal((n_frames, n_joints)).astype(np.float32)
    raise ValueError(f"Unknown pattern: {pattern}")


def _make_actions(n_frames: int, n_joints: int = 6, pattern: str = "linear") -> np.ndarray:
    """Build a synthetic action array (n_frames x n_joints)."""
    if pattern == "linear":
        return np.linspace(0, 1, n_frames * n_joints, dtype=np.float32).reshape(n_frames, n_joints)
    if pattern == "frozen":
        return np.zeros((n_frames, n_joints), dtype=np.float32)
    if pattern == "random":
        rng = np.random.default_rng(99)
        return rng.standard_normal((n_frames, n_joints)).astype(np.float32)
    raise ValueError(f"Unknown pattern: {pattern}")


# ---------------------------------------------------------------------------
# TestQcMetrics
# ---------------------------------------------------------------------------

class TestQcMetrics:
    """Test QcMetrics dataclass and add_flag/finalize behavior."""

    def test_default_status_is_needs_review(self):
        m = QcMetrics()
        assert m.status == "needs_review"
        assert m.flags == []
        assert m.notes is None

    def test_add_flag_appends(self):
        m = QcMetrics()
        m.add_flag("flag_a")
        m.add_flag("flag_b")
        assert m.flags == ["flag_a", "flag_b"]

    def test_finalize_no_flags_stays_needs_review(self):
        m = QcMetrics()
        m.finalize()
        assert m.status == "needs_review"
        assert m.notes is None

    def test_finalize_with_flags_becomes_flagged(self):
        m = QcMetrics()
        m.add_flag("low fps")
        m.add_flag("frozen")
        m.finalize()
        assert m.status == "flagged"
        assert "low fps" in m.notes
        assert "frozen" in m.notes
        assert "; " in m.notes

    def test_finalize_preserves_existing_notes(self):
        m = QcMetrics()
        m.notes = "alignment_best_lag=2"
        m.add_flag("low fps")
        m.finalize()
        assert "alignment_best_lag=2" in m.notes
        assert "low fps" in m.notes

    def test_finalize_multiple_flags_joined(self):
        m = QcMetrics()
        m.add_flag("a")
        m.add_flag("b")
        m.add_flag("c")
        m.finalize()
        # Flag text should be joined by "; "
        assert m.notes == "a; b; c"


# ---------------------------------------------------------------------------
# TestComputeHzAndDropped
# ---------------------------------------------------------------------------

class TestComputeHzAndDropped:
    """Test frame rate computation and dropped frame estimation."""

    def test_normal_30fps(self):
        fps, dropped = compute_hz_and_dropped(300, 10.0)
        assert fps == pytest.approx(30.0)
        assert dropped == 0

    def test_zero_duration_returns_none(self):
        assert compute_hz_and_dropped(100, 0.0) == (None, None)

    def test_zero_frames_returns_none(self):
        assert compute_hz_and_dropped(0, 10.0) == (None, None)

    def test_negative_duration_returns_none(self):
        assert compute_hz_and_dropped(100, -1.0) == (None, None)

    def test_with_target_fps_computes_dropped(self):
        fps, dropped = compute_hz_and_dropped(28, 1.0, target_fps=30)
        assert fps == pytest.approx(28.0)
        assert dropped == 2

    def test_without_target_fps_rounds_nominal(self):
        fps, dropped = compute_hz_and_dropped(29, 1.0)
        # nominal = round(29.0) = 29, expected = round(1.0 * 29) = 29, dropped = 0
        assert fps == pytest.approx(29.0)
        assert dropped == 0


# ---------------------------------------------------------------------------
# TestComputeFrozenFrames
# ---------------------------------------------------------------------------

class TestComputeFrozenFrames:
    """Test frozen frame detection with run-length filtering."""

    def test_all_frozen_above_min_run(self):
        n = FROZEN_MIN_RUN + 2 * FROZEN_TRIM_FRAMES + 5
        states = _make_states(n, pattern="frozen")
        actions = _make_actions(n, pattern="frozen")
        count = compute_frozen_frames(states, actions)
        # After trimming, we have n - 2*FROZEN_TRIM_FRAMES frames.
        # Diff reduces by 1, so frozen_mask has n - 2*FROZEN_TRIM_FRAMES - 1 entries.
        # All are frozen, so run_length = n - 2*FROZEN_TRIM_FRAMES - 1 >= FROZEN_MIN_RUN
        assert count >= FROZEN_MIN_RUN

    def test_too_short_returns_zero(self):
        n = FROZEN_MIN_RUN + 2 * FROZEN_TRIM_FRAMES - 1
        states = _make_states(n, pattern="frozen")
        actions = _make_actions(n, pattern="frozen")
        assert compute_frozen_frames(states, actions) == 0

    def test_varying_motion_returns_zero(self):
        n = FROZEN_MIN_RUN + 2 * FROZEN_TRIM_FRAMES + 20
        states = _make_states(n, pattern="linear")
        actions = _make_actions(n, pattern="linear")
        assert compute_frozen_frames(states, actions) == 0

    def test_partial_frozen_run_below_min_not_counted(self):
        # Build array with a frozen run of FROZEN_MIN_RUN - 1 surrounded by motion
        n = FROZEN_MIN_RUN + 2 * FROZEN_TRIM_FRAMES + 30
        states = _make_states(n, pattern="linear")
        actions = _make_actions(n, pattern="linear")
        # Insert a frozen run (FROZEN_MIN_RUN - 1 identical frames) in the trimmed region
        start = FROZEN_TRIM_FRAMES + 5
        end = start + FROZEN_MIN_RUN - 1
        frozen_val = np.full((1, 6), 0.5, dtype=np.float32)
        states[start:end] = frozen_val
        actions[start:end] = frozen_val
        assert compute_frozen_frames(states, actions) == 0

    def test_frozen_at_boundary_min_run(self):
        # Exactly FROZEN_MIN_RUN consecutive frozen frames in trimmed region
        n = FROZEN_MIN_RUN + 2 * FROZEN_TRIM_FRAMES + 30
        states = _make_states(n, pattern="linear")
        actions = _make_actions(n, pattern="linear")
        # Insert exactly FROZEN_MIN_RUN + 1 identical frames (so diff has FROZEN_MIN_RUN frozen entries)
        start = FROZEN_TRIM_FRAMES + 5
        end = start + FROZEN_MIN_RUN + 1
        frozen_val = np.full((1, 6), 0.5, dtype=np.float32)
        states[start:end] = frozen_val
        actions[start:end] = frozen_val
        assert compute_frozen_frames(states, actions) == FROZEN_MIN_RUN


# ---------------------------------------------------------------------------
# TestComputeJerk
# ---------------------------------------------------------------------------

class TestComputeJerk:
    """Test jerk computation (3rd derivative of state)."""

    def test_needs_4_frames_minimum(self):
        states = _make_states(3)
        assert compute_jerk(states, 30.0) == (None, None)

    def test_zero_fps_returns_none(self):
        states = _make_states(10)
        assert compute_jerk(states, 0) == (None, None)

    def test_constant_motion_zero_jerk(self):
        # Linearly increasing states: 1st diff = const, 2nd diff = 0, 3rd diff = 0
        n = 100
        states = np.linspace(0, 1, n * 6, dtype=np.float32).reshape(n, 6)
        mean_j, max_j = compute_jerk(states, 30.0)
        assert mean_j == pytest.approx(0.0, abs=1e-2)

    def test_jerky_motion_positive(self):
        # Step discontinuity in the middle
        states = np.zeros((20, 6), dtype=np.float32)
        states[10:] = 1.0  # sudden jump
        mean_j, max_j = compute_jerk(states, 30.0)
        assert mean_j > 0
        assert max_j > 0

    def test_smooth_motion_low_jerk(self):
        # Sinusoidal motion
        t = np.linspace(0, 2 * np.pi, 100)
        states = np.column_stack([np.sin(t + i * 0.5) for i in range(6)]).astype(np.float32)
        mean_j, max_j = compute_jerk(states, 30.0)
        assert mean_j is not None
        assert np.isfinite(mean_j)
        assert mean_j > 0


# ---------------------------------------------------------------------------
# TestComputeActionMagnitude
# ---------------------------------------------------------------------------

class TestComputeActionMagnitude:
    """Test action magnitude and idle frame counting."""

    def test_empty_array_returns_none(self):
        actions = np.empty((0, 6), dtype=np.float32)
        assert compute_action_magnitude(actions) == (None, None, None)

    def test_all_zeros_all_idle(self):
        actions = np.zeros((100, 6), dtype=np.float32)
        mean_n, max_n, idle = compute_action_magnitude(actions)
        assert mean_n == pytest.approx(0.0)
        assert max_n == pytest.approx(0.0)
        assert idle == 100

    def test_large_actions_no_idle(self):
        actions = np.ones((50, 6), dtype=np.float32) * 10
        mean_n, max_n, idle = compute_action_magnitude(actions)
        assert idle == 0
        assert mean_n > 0

    def test_mixed_idle_and_active(self):
        actions = np.zeros((50, 6), dtype=np.float32)
        actions[30:] = 1.0  # last 20 rows active
        mean_n, max_n, idle = compute_action_magnitude(actions)
        assert idle == 30

    def test_single_frame(self):
        actions = np.array([[1.0, 0.0, 0.0, 0.0, 0.0, 0.0]], dtype=np.float32)
        mean_n, max_n, idle = compute_action_magnitude(actions)
        assert mean_n == pytest.approx(1.0)
        assert max_n == pytest.approx(1.0)
        assert idle == 0


# ---------------------------------------------------------------------------
# TestApplyZscoreFlags
# ---------------------------------------------------------------------------

class TestApplyZscoreFlags:
    """Test z-score outlier flagging for jerk and action magnitude."""

    def test_flags_outlier_jerk(self):
        m = QcMetrics(mean_jerk=10.0)
        stats = {"mean_jerk": (2.0, 1.0, 10)}
        apply_zscore_flags(m, stats)
        assert len(m.flags) == 1
        assert "jerk" in m.flags[0].lower()

    def test_no_flag_within_threshold(self):
        m = QcMetrics(mean_jerk=2.5)
        stats = {"mean_jerk": (2.0, 1.0, 10)}
        apply_zscore_flags(m, stats)
        assert len(m.flags) == 0

    def test_skips_when_count_below_minimum(self):
        m = QcMetrics(mean_jerk=100.0)
        stats = {"mean_jerk": (2.0, 1.0, ZSCORE_MIN_SAMPLES - 1)}
        apply_zscore_flags(m, stats)
        assert len(m.flags) == 0

    def test_skips_when_std_near_zero(self):
        m = QcMetrics(mean_jerk=100.0)
        stats = {"mean_jerk": (2.0, 1e-12, 10)}
        apply_zscore_flags(m, stats)
        assert len(m.flags) == 0

    def test_flags_both_jerk_and_action(self):
        m = QcMetrics(mean_jerk=10.0, mean_action_norm=10.0)
        stats = {
            "mean_jerk": (2.0, 1.0, 10),
            "mean_action_norm": (2.0, 1.0, 10),
        }
        apply_zscore_flags(m, stats)
        assert len(m.flags) == 2


# ---------------------------------------------------------------------------
# TestComputeAlignment
# ---------------------------------------------------------------------------

class TestComputeAlignment:
    """Test action-state alignment (best of position + velocity control modes)."""

    def test_perfectly_correlated_position_control(self):
        # Position-control alignment: cmd_delta = action - state correlates with
        # actual_delta = state[lag:] - state[:-lag].
        # Build states that respond to the commanded target with lag 1.
        rng = np.random.default_rng(10)
        n = 200
        targets = np.cumsum(rng.standard_normal((n, 6)) * 0.1, axis=0).astype(np.float32)
        states = np.zeros_like(targets)
        states[0] = targets[0]
        for t in range(1, n):
            # Robot moves toward target with gain 0.8
            states[t] = states[t - 1] + 0.8 * (targets[t - 1] - states[t - 1])
        actions = targets.copy()  # actions are position targets
        score, lag = compute_alignment(states, actions)
        assert score is not None
        assert score > 0.5

    def test_uncorrelated_returns_low_score(self):
        rng1 = np.random.default_rng(1)
        rng2 = np.random.default_rng(2)
        states = rng1.standard_normal((100, 6)).astype(np.float32)
        actions = rng2.standard_normal((100, 6)).astype(np.float32)
        score, lag = compute_alignment(states, actions)
        # Score could be None or low; accept slightly above 0.5 due to random correlation
        if score is not None:
            assert score < 0.6

    def test_too_few_frames_returns_none(self):
        states = _make_states(2)
        actions = _make_actions(2)
        score, lag = compute_alignment(states, actions)
        assert score is None
        assert lag == 1

    def test_returns_best_of_position_and_velocity(self):
        # Build data and verify compute_alignment returns the max of the two modes
        rng = np.random.default_rng(55)
        n = 200
        actions = rng.standard_normal((n, 6)).astype(np.float32) * 0.1
        states = np.cumsum(actions, axis=0).astype(np.float32)
        score, lag = compute_alignment(states, actions)
        pos_score, _ = _alignment_position_control(states, actions)
        vel_score, _ = _alignment_velocity_control(states, actions)
        candidates = [s for s in (pos_score, vel_score) if s is not None]
        if candidates:
            best = max(candidates)
            assert score == pytest.approx(best, abs=1e-4)
        else:
            assert score is None


# ---------------------------------------------------------------------------
# TestIsPositionControl
# ---------------------------------------------------------------------------

class TestIsPositionControl:
    """Test position vs velocity control mode detection."""

    def test_position_control_high_correlation(self):
        states = np.linspace(0, 1, 100 * 6, dtype=np.float32).reshape(100, 6)
        actions = states + 0.001
        assert _is_position_control(states, actions) is True

    def test_velocity_control_low_correlation(self):
        rng = np.random.default_rng(42)
        actions = rng.standard_normal((100, 6)).astype(np.float32) * 0.01
        states = np.cumsum(actions, axis=0).astype(np.float32)
        assert _is_position_control(states, actions) is False

    def test_constant_columns_skipped(self):
        # Some joints have std=0 -- should not crash
        states = np.ones((50, 6), dtype=np.float32)
        actions = np.ones((50, 6), dtype=np.float32) * 2
        # All columns constant -> skipped -> returns False (no valid corrs)
        result = _is_position_control(states, actions)
        assert result is False


# ---------------------------------------------------------------------------
# TestAlignmentPositionControl
# ---------------------------------------------------------------------------

class TestAlignmentPositionControl:
    """Test position-control alignment mode directly."""

    def test_too_few_frames(self):
        states = _make_states(2)
        actions = _make_actions(2)
        score, lag = _alignment_position_control(states, actions)
        assert score is None
        assert lag == 1

    def test_good_tracking(self):
        # cmd_delta = actions - states varies and correlates with actual_delta
        rng = np.random.default_rng(11)
        n = 200
        targets = np.cumsum(rng.standard_normal((n, 6)) * 0.1, axis=0).astype(np.float32)
        states = np.zeros_like(targets)
        states[0] = targets[0]
        for t in range(1, n):
            states[t] = states[t - 1] + 0.8 * (targets[t - 1] - states[t - 1])
        actions = targets.copy()
        score, lag = _alignment_position_control(states, actions)
        assert score is not None
        assert score > 0.5


# ---------------------------------------------------------------------------
# TestAlignmentVelocityControl
# ---------------------------------------------------------------------------

class TestAlignmentVelocityControl:
    """Test velocity-control alignment mode directly."""

    def test_zero_joints(self):
        states = np.empty((10, 0), dtype=np.float32)
        actions = np.empty((10, 0), dtype=np.float32)
        score, lag = _alignment_velocity_control(states, actions)
        assert score is None
        assert lag == 1

    def test_velocity_aligned(self):
        # Velocity control: action[t] ≈ delta_state[t+lag].
        # Build states where state[t+1] - state[t] = action[t] (lag=1).
        rng = np.random.default_rng(7)
        n = 300
        actions = rng.standard_normal((n, 6)).astype(np.float32) * 0.1
        # states[t+1] = states[t] + actions[t] → delta_state[t+1] = actions[t]
        states = np.zeros((n + 1, 6), dtype=np.float32)
        for t in range(n):
            states[t + 1] = states[t] + actions[t]
        # Trim to match action length (use states[0:n+1] so delta has n entries)
        states = states[:n + 1]
        actions = actions[:n]
        score, lag = _alignment_velocity_control(states, actions)
        assert score is not None
        assert score > 0.5


# ---------------------------------------------------------------------------
# TestExtractStartEndState
# ---------------------------------------------------------------------------

class TestExtractStartEndState:
    """Test first/last frame extraction."""

    def test_basic_extraction(self):
        states = np.arange(30, dtype=np.float32).reshape(5, 6)
        start, end = extract_start_end_state(states)
        assert start == states[0].tolist()
        assert end == states[-1].tolist()

    def test_single_frame(self):
        states = np.array([[1.0, 2.0, 3.0, 4.0, 5.0, 6.0]], dtype=np.float32)
        start, end = extract_start_end_state(states)
        assert start == end


# ---------------------------------------------------------------------------
# TestCheckParquetStructure
# ---------------------------------------------------------------------------

def _make_pa_table(
    state_data: list[list[float]] | None = None,
    action_data: list[list[float]] | None = None,
    extra_columns: dict | None = None,
    include_state: bool = True,
    include_action: bool = True,
) -> pa.Table:
    """Build a pyarrow table mimicking the parquet format."""
    columns = {}
    list_type = pa.list_(pa.float32())
    if include_state:
        data = state_data or [[1.0, 2.0], [3.0, 4.0]]
        columns["observation.state"] = pa.array(data, type=list_type)
    if include_action:
        data = action_data or [[0.1, 0.2], [0.3, 0.4]]
        columns["action"] = pa.array(data, type=list_type)
    if extra_columns:
        for k, v in extra_columns.items():
            columns[k] = v
    return pa.table(columns)


class TestCheckParquetStructure:
    """Test parquet column and NaN validation."""

    def test_valid_table_passes(self):
        table = _make_pa_table()
        ok, msg = check_parquet_structure(table)
        assert ok is True
        assert msg == ""

    def test_missing_required_column(self):
        table = _make_pa_table(include_action=False)
        ok, msg = check_parquet_structure(table)
        assert ok is False
        assert "missing columns" in msg.lower()

    def test_nan_in_state_fails(self):
        table = _make_pa_table(state_data=[[1.0, float("nan")], [3.0, 4.0]])
        ok, msg = check_parquet_structure(table)
        assert ok is False
        assert "nan" in msg.lower()

    def test_extra_columns_ok(self):
        table = _make_pa_table(
            extra_columns={"frame_index": pa.array([0, 1], type=pa.int64())}
        )
        ok, msg = check_parquet_structure(table)
        assert ok is True
        assert msg == ""


# ---------------------------------------------------------------------------
# TestListToNumpy
# ---------------------------------------------------------------------------

class TestListToNumpy:
    """Test pyarrow list<float> column -> numpy conversion."""

    def test_valid_list_column(self):
        col = pa.array([[1.0, 2.0], [3.0, 4.0]], type=pa.list_(pa.float32()))
        result = _list_to_numpy(col)
        assert result is not None
        assert result.shape == (2, 2)
        assert result.dtype == np.float32

    def test_none_first_row_returns_none(self):
        col = pa.array([None, [1.0, 2.0]], type=pa.list_(pa.float32()))
        result = _list_to_numpy(col)
        assert result is None

    def test_empty_column_returns_none(self):
        col = pa.array([], type=pa.list_(pa.float32()))
        result = _list_to_numpy(col)
        assert result is None


# ---------------------------------------------------------------------------
# TestShort
# ---------------------------------------------------------------------------

class TestShort:
    """Test _short exception message sanitizer."""

    def test_returns_string(self):
        result = _short(ValueError("test error"))
        assert isinstance(result, str)
        assert len(result) > 0

    def test_truncates_long_message(self):
        long_msg = "x" * 500
        result = _short(ValueError(long_msg), max_len=50)
        assert len(result) <= 50


# ---------------------------------------------------------------------------
# TestCheckManifest
# ---------------------------------------------------------------------------

class TestCheckManifest:
    """Test S3 manifest verification with mocked S3 client."""

    @staticmethod
    def _make_s3_client(
        manifest_body: dict | None = None,
        raise_no_such_key: bool = False,
        head_content_length: int = 1024,
    ) -> MagicMock:
        """Build a MagicMock S3 client for check_manifest tests."""
        s3 = MagicMock()
        # Set up exceptions attribute
        s3.exceptions.NoSuchKey = type("NoSuchKey", (Exception,), {})

        if raise_no_such_key:
            s3.get_object.side_effect = s3.exceptions.NoSuchKey("not found")
        elif manifest_body is not None:
            body_bytes = json.dumps(manifest_body).encode()
            body_mock = MagicMock()
            body_mock.read.return_value = body_bytes
            s3.get_object.return_value = {"Body": body_mock}

        s3.head_object.return_value = {"ContentLength": head_content_length}
        return s3

    def test_valid_manifest_returns_true(self):
        manifest = {
            "files": [
                {"relative_path": "data/ep.parquet", "size": 1024},
            ]
        }
        s3 = self._make_s3_client(manifest_body=manifest, head_content_length=1024)
        assert check_manifest(s3, "bucket", "prefix", 0) is True

    def test_missing_manifest_returns_false(self):
        s3 = self._make_s3_client(raise_no_such_key=True)
        assert check_manifest(s3, "bucket", "prefix", 0) is False

    def test_empty_files_list_returns_false(self):
        manifest = {"files": []}
        s3 = self._make_s3_client(manifest_body=manifest)
        assert check_manifest(s3, "bucket", "prefix", 0) is False

    def test_size_mismatch_returns_false(self):
        manifest = {
            "files": [
                {"relative_path": "data/ep.parquet", "size": 1024},
            ]
        }
        s3 = self._make_s3_client(manifest_body=manifest, head_content_length=512)
        assert check_manifest(s3, "bucket", "prefix", 0) is False


# ---------------------------------------------------------------------------
# TestCheckVideoFrameAlignment
# ---------------------------------------------------------------------------

class TestCheckVideoFrameAlignment:
    """Test video-parquet frame alignment with mocked S3 and av."""

    @staticmethod
    def _make_s3_with_video(
        video_key: str = "prefix/videos/chunk-000/observation.images.cam0_episode_000000.mp4",
        has_contents: bool = True,
    ) -> MagicMock:
        """Build a mocked S3 client for video alignment tests."""
        s3 = MagicMock()
        if has_contents:
            s3.list_objects_v2.return_value = {
                "Contents": [{"Key": video_key}]
            }
            body_mock = MagicMock()
            body_mock.read.return_value = b"fake-video-bytes"
            s3.get_object.return_value = {"Body": body_mock}
        else:
            s3.list_objects_v2.return_value = {"Contents": []}
        return s3

    def test_aligned_frames_returns_true(self, monkeypatch):
        s3 = self._make_s3_with_video()
        # Mock av.open to return a container with 100 video frames
        mock_stream = MagicMock()
        mock_stream.frames = 100
        mock_container = MagicMock()
        mock_container.streams.video = [mock_stream]

        mock_av = MagicMock()
        mock_av.open.return_value = mock_container
        monkeypatch.setitem(sys.modules, "av", mock_av)

        aligned, vid_frames = check_video_frame_alignment(
            s3, "bucket", "prefix", 0, 100
        )
        assert aligned is True
        assert vid_frames == 100

    def test_misaligned_frames_returns_false(self, monkeypatch):
        s3 = self._make_s3_with_video()
        mock_stream = MagicMock()
        mock_stream.frames = 50
        mock_container = MagicMock()
        mock_container.streams.video = [mock_stream]

        mock_av = MagicMock()
        mock_av.open.return_value = mock_container
        monkeypatch.setitem(sys.modules, "av", mock_av)

        aligned, vid_frames = check_video_frame_alignment(
            s3, "bucket", "prefix", 0, 100
        )
        assert aligned is False
        assert vid_frames == 50

    def test_no_pyav_returns_true_none(self, monkeypatch):
        s3 = self._make_s3_with_video()
        # Remove av from sys.modules so the import fails
        monkeypatch.delitem(sys.modules, "av", raising=False)

        original_import = __builtins__.__import__ if hasattr(__builtins__, "__import__") else __import__

        def _mock_import(name, *args, **kwargs):
            if name == "av":
                raise ImportError("No module named 'av'")
            return original_import(name, *args, **kwargs)

        monkeypatch.setattr("builtins.__import__", _mock_import)

        aligned, vid_frames = check_video_frame_alignment(
            s3, "bucket", "prefix", 0, 100
        )
        assert aligned is True
        assert vid_frames is None

    def test_no_videos_returns_none(self):
        s3 = self._make_s3_with_video(has_contents=False)
        # Even with av available, no videos -> (None, None)
        aligned, vid_frames = check_video_frame_alignment(
            s3, "bucket", "prefix", 0, 100
        )
        assert aligned is None
        assert vid_frames is None
