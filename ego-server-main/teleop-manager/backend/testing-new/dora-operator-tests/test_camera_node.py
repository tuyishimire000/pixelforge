"""Tests for camera_node.py CaptureThread class.

Tests verify CaptureThread lifecycle, frame capture, settings application,
error detection, and thread cleanup using mocked cv2.VideoCapture.

All tests patch camera_node.cv2 at the module level to ensure camera_node
sees the mock regardless of whether real cv2 is installed.
"""
import time

import numpy as np
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_mock_cv2(mock_cap):
    """Create a cv2 mock with all constants camera_node.py uses."""
    mock_cv2 = MagicMock()
    mock_cv2.VideoCapture.return_value = mock_cap
    mock_cv2.CAP_V4L2 = 200
    mock_cv2.CAP_PROP_FOURCC = 6
    mock_cv2.CAP_PROP_FRAME_WIDTH = 3
    mock_cv2.CAP_PROP_FRAME_HEIGHT = 4
    mock_cv2.CAP_PROP_FPS = 5
    mock_cv2.CAP_PROP_BUFFERSIZE = 38
    mock_cv2.VideoWriter_fourcc.return_value = 0x47504A4D  # MJPG
    mock_cv2.IMWRITE_JPEG_QUALITY = 1
    mock_cv2.imencode.return_value = (True, np.zeros(100, dtype=np.uint8))
    return mock_cv2


# ---------------------------------------------------------------------------
# TestCaptureThreadInit
# ---------------------------------------------------------------------------

class TestCaptureThreadInit:
    """Verify CaptureThread initial state before any capture starts."""

    def test_initial_state(self):
        from camera_node import CaptureThread

        ct = CaptureThread()
        assert ct.frame_count == 0
        assert ct.error is None
        frame, ts = ct.get_latest_frame()
        assert frame is None
        assert ts == 0


# ---------------------------------------------------------------------------
# TestCaptureThreadUSB
# ---------------------------------------------------------------------------

class TestCaptureThreadUSB:
    """Tests for CaptureThread USB capture loop with mocked VideoCapture."""

    def test_open_failure_sets_error(self):
        """Mock cap.isOpened() returning False -> error contains 'Failed to open'."""
        from camera_node import CaptureThread

        mock_cap = MagicMock()
        mock_cap.isOpened.return_value = False

        with patch("camera_node.cv2", _make_mock_cv2(mock_cap)):
            ct = CaptureThread()
            ct.start_usb("/dev/video99", 640, 480, 30, "test")
            time.sleep(0.3)

            assert ct.error is not None
            assert "Failed to open" in ct.error
            ct.stop()

    def test_successful_capture_increments_frame_count(self):
        """Mock cap.isOpened()=True, read()=(True, frame) -> frame_count > 0."""
        from camera_node import CaptureThread

        fake_frame = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
        mock_cap = MagicMock()
        mock_cap.isOpened.return_value = True
        mock_cap.read.return_value = (True, fake_frame)
        mock_cap.get.return_value = 640

        with patch("camera_node.cv2", _make_mock_cv2(mock_cap)):
            ct = CaptureThread()
            ct.start_usb("/dev/video0", 640, 480, 30, "test")
            time.sleep(0.5)

            assert ct.frame_count > 0
            assert ct.error is None
            frame, ts = ct.get_latest_frame()
            assert frame is not None
            ct.stop()

    def test_get_latest_frame_returns_frame_and_timestamp(self):
        """After successful capture, frame is numpy array and timestamp > 0."""
        from camera_node import CaptureThread

        fake_frame = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
        mock_cap = MagicMock()
        mock_cap.isOpened.return_value = True
        mock_cap.read.return_value = (True, fake_frame)
        mock_cap.get.return_value = 640

        with patch("camera_node.cv2", _make_mock_cv2(mock_cap)):
            ct = CaptureThread()
            ct.start_usb("/dev/video0", 640, 480, 30, "test")
            time.sleep(0.5)

            frame, ts = ct.get_latest_frame()
            assert isinstance(frame, np.ndarray)
            assert ts > 0
            ct.stop()

    def test_consecutive_failures_trigger_error(self):
        """read() returning (False, None) after warmup triggers consecutive failure error."""
        from camera_node import CaptureThread

        fake_frame = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
        mock_cap = MagicMock()
        mock_cap.isOpened.return_value = True
        # 40 good reads (30 warmup + 10 real), then 100 failures
        # max_consecutive_failures at 30fps = 30*3 = 90
        mock_cap.read.side_effect = (
            [(True, fake_frame)] * 40
            + [(False, None)] * 100
        )
        mock_cap.get.return_value = 640

        with patch("camera_node.cv2", _make_mock_cv2(mock_cap)):
            ct = CaptureThread()
            ct.start_usb("/dev/video0", 640, 480, 30, "test")
            time.sleep(1.5)

            assert ct.error is not None
            assert "consecutive failures" in ct.error
            ct.stop()

    def test_camera_settings_applied(self):
        """After start_usb, cap.set is called with FOURCC, width, height, fps, buffersize."""
        from camera_node import CaptureThread

        fake_frame = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
        mock_cap = MagicMock()
        mock_cap.isOpened.return_value = True
        mock_cap.read.return_value = (True, fake_frame)
        mock_cap.get.return_value = 640

        mock_cv2 = _make_mock_cv2(mock_cap)
        with patch("camera_node.cv2", mock_cv2):
            ct = CaptureThread()
            ct.start_usb("/dev/video0", 640, 480, 30, "test")
            time.sleep(0.3)
            ct.stop()

        # Verify cap.set was called with the expected settings
        set_calls = {call[0][0]: call[0][1] for call in mock_cap.set.call_args_list}

        # CAP_PROP_FOURCC (6) -> MJPG fourcc value
        assert 6 in set_calls  # CAP_PROP_FOURCC
        assert set_calls[6] == 0x47504A4D  # MJPG

        # CAP_PROP_FRAME_WIDTH (3) -> 640
        assert 3 in set_calls  # CAP_PROP_FRAME_WIDTH
        assert set_calls[3] == 640

        # CAP_PROP_FRAME_HEIGHT (4) -> 480
        assert 4 in set_calls  # CAP_PROP_FRAME_HEIGHT
        assert set_calls[4] == 480

        # CAP_PROP_FPS (5) -> 30
        assert 5 in set_calls  # CAP_PROP_FPS
        assert set_calls[5] == 30

        # CAP_PROP_BUFFERSIZE (38) -> 1
        assert 38 in set_calls  # CAP_PROP_BUFFERSIZE
        assert set_calls[38] == 1

    def test_stop_joins_thread(self):
        """After start_usb, calling stop() makes the thread no longer alive."""
        from camera_node import CaptureThread

        fake_frame = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
        mock_cap = MagicMock()
        mock_cap.isOpened.return_value = True
        mock_cap.read.return_value = (True, fake_frame)
        mock_cap.get.return_value = 640

        with patch("camera_node.cv2", _make_mock_cv2(mock_cap)):
            ct = CaptureThread()
            ct.start_usb("/dev/video0", 640, 480, 30, "test")
            time.sleep(0.3)

            assert ct.is_alive is True

            ct.stop()

            assert ct.is_alive is False
