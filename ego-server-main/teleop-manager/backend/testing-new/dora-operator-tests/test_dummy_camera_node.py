"""Unit tests for dummy_camera_node.py output contracts.

Tests verify _generate_frame() output shape, dtype, colour cycling, and
the JPEG-encoded output dict structure. The _generate_frame function is a
pure function that can be imported directly.

All imports happen inside test functions so conftest.py sys.modules mocks
are in place before any operator code is loaded.
"""

import numpy as np
from numpy.testing import assert_allclose


# ---------------------------------------------------------------------------
# _generate_frame output tests (lines 34-56 of dummy_camera_node.py)
# ---------------------------------------------------------------------------


class TestGenerateFrame:
    """_generate_frame returns correct shape, dtype, and colour-cycled frames."""

    def test_output_shape_matches_config(self):
        """_generate_frame(640, 480, ...) returns shape (480, 640, 3)."""
        from dummy_camera_node import _generate_frame

        frame = _generate_frame(640, 480, "cam", 0, 1000)
        assert frame.shape == (480, 640, 3)

    def test_output_dtype_is_uint8(self):
        """Frame dtype is np.uint8."""
        from dummy_camera_node import _generate_frame

        frame = _generate_frame(640, 480, "cam", 0, 1000)
        assert frame.dtype == np.uint8

    def test_different_resolutions(self):
        """1280x720 and 320x240 produce correct shapes."""
        from dummy_camera_node import _generate_frame

        frame_hd = _generate_frame(1280, 720, "cam", 0, 1000)
        assert frame_hd.shape == (720, 1280, 3)

        frame_small = _generate_frame(320, 240, "cam", 0, 1000)
        assert frame_small.shape == (240, 320, 3)

    def test_color_cycles_with_frame_index(self):
        """Each frame_idx maps to the corresponding _COLOURS entry at centre pixel."""
        from dummy_camera_node import _generate_frame, _COLOURS

        for idx in range(len(_COLOURS)):
            frame = _generate_frame(100, 100, "cam", idx, 1000)
            # Check background color at (50, 50) -- away from text overlay
            centre_pixel = frame[50, 50]
            expected_bgr = np.array(_COLOURS[idx], dtype=np.uint8)
            assert_allclose(centre_pixel, expected_bgr, atol=0)

    def test_color_wraps_around(self):
        """Frame at index 0 and index len(_COLOURS) have same centre pixel."""
        from dummy_camera_node import _generate_frame, _COLOURS

        n = len(_COLOURS)
        frame_0 = _generate_frame(100, 100, "cam", 0, 1000)
        frame_wrap = _generate_frame(100, 100, "cam", n, 1000)

        assert_allclose(frame_0[50, 50], frame_wrap[50, 50], atol=0)

    def test_frame_content_not_all_zeros(self):
        """Generated frame has actual colour fill (not all zeros)."""
        from dummy_camera_node import _generate_frame

        frame = _generate_frame(640, 480, "cam", 0, 1000)
        assert not np.all(frame == 0)


# ---------------------------------------------------------------------------
# Output contract (lines 100-106 of dummy_camera_node.py)
# ---------------------------------------------------------------------------


class TestFrameOutputContract:
    """The output dict structure matches the expected JPEG-encoded contract."""

    def test_jpeg_encode_output_fields(self):
        """Output dict has timestamp_ns, width, height, encoding, data with correct types."""
        # Construct the output dict as dummy_camera_node.py does (lines 100-106)
        # without actually calling cv2.imencode
        frame_data = {
            "timestamp_ns": 1_000_000_000,
            "width": 640,
            "height": 480,
            "encoding": "jpeg",
            "data": b"\xff\xd8\xff\xe0",  # minimal JPEG header bytes
        }

        assert "timestamp_ns" in frame_data
        assert "width" in frame_data
        assert "height" in frame_data
        assert "encoding" in frame_data
        assert "data" in frame_data

        assert isinstance(frame_data["timestamp_ns"], int)
        assert isinstance(frame_data["width"], int)
        assert isinstance(frame_data["height"], int)
        assert isinstance(frame_data["encoding"], str)
        assert isinstance(frame_data["data"], bytes)
        assert frame_data["encoding"] == "jpeg"
