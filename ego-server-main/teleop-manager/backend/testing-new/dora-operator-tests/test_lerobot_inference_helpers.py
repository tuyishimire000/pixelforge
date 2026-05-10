"""Unit tests for lerobot_inference_node.py pure helpers.

Tests cover clamp_actions (safety-critical joint limit enforcement),
parse_camera_mapping (config string parsing), and generate_dummy_chunk
(sinusoidal test action generation) -- no ML frameworks, Dora runtime,
or hardware dependencies.
"""

import numpy as np


# ---------------------------------------------------------------------------
# TestClampActions -- safety-critical
# ---------------------------------------------------------------------------


class TestClampActions:
    """Tests for clamp_actions joint limit enforcement.

    Always unpacks BOTH return values (clamped, max_deg) -- see Pitfall 5.
    """

    def test_clamp_enforces_upper_limit(self):
        from lerobot_inference_node import clamp_actions

        actions = [[1.0, 0.0]]
        limits = {0: (-0.5, 0.5)}
        clamped, max_deg = clamp_actions(actions, limits)
        assert clamped[0][0] == 0.5
        assert max_deg > 0

    def test_clamp_enforces_lower_limit(self):
        from lerobot_inference_node import clamp_actions

        actions = [[-2.0, 0.0]]
        limits = {0: (-0.5, 0.5)}
        clamped, max_deg = clamp_actions(actions, limits)
        assert clamped[0][0] == -0.5
        assert max_deg > 0

    def test_clamp_no_limits_passthrough(self):
        from lerobot_inference_node import clamp_actions

        actions = [[1.0, 2.0, 3.0]]
        clamped, max_deg = clamp_actions(actions, {})
        assert clamped == actions
        assert max_deg == 0.0

    def test_clamp_boundary_values(self):
        from lerobot_inference_node import clamp_actions

        actions = [[0.5, -0.5]]
        limits = {0: (-0.5, 0.5), 1: (-0.5, 0.5)}
        clamped, max_deg = clamp_actions(actions, limits)
        assert clamped[0][0] == 0.5
        assert clamped[0][1] == -0.5
        assert max_deg == 0.0  # No clamping occurred

    def test_clamp_multi_action_chunk(self):
        from lerobot_inference_node import clamp_actions

        actions = [
            [1.0, -1.0],
            [0.3, -0.3],
            [2.0, -2.0],
        ]
        limits = {0: (-0.5, 0.5), 1: (-0.5, 0.5)}
        clamped, max_deg = clamp_actions(actions, limits)

        # First action: both clamped
        assert clamped[0][0] == 0.5
        assert clamped[0][1] == -0.5

        # Second action: within limits
        assert clamped[1][0] == 0.3
        assert clamped[1][1] == -0.3

        # Third action: both clamped
        assert clamped[2][0] == 0.5
        assert clamped[2][1] == -0.5

    def test_max_clamp_degrees_reports_largest(self):
        from lerobot_inference_node import clamp_actions

        # Two actions with different clamping amounts
        actions = [
            [0.6, 0.0],   # 0.1 rad over limit
            [1.5, 0.0],   # 1.0 rad over limit (largest)
        ]
        limits = {0: (-0.5, 0.5)}
        clamped, max_deg = clamp_actions(actions, limits)

        # max_clamp is 1.0 rad (from 1.5 clamped to 0.5), converted to degrees
        expected_deg = float(np.degrees(1.0))
        assert abs(max_deg - expected_deg) < 0.01

    def test_clamp_partial_limits(self):
        from lerobot_inference_node import clamp_actions

        actions = [[10.0, 20.0, 30.0]]
        # Only joint 0 has limits; joints 1 and 2 are unlimited
        limits = {0: (-1.0, 1.0)}
        clamped, max_deg = clamp_actions(actions, limits)

        assert clamped[0][0] == 1.0    # Clamped
        assert clamped[0][1] == 20.0   # Passthrough
        assert clamped[0][2] == 30.0   # Passthrough


# ---------------------------------------------------------------------------
# TestParseCameraMapping
# ---------------------------------------------------------------------------


class TestParseCameraMapping:
    """Tests for parse_camera_mapping config string parsing."""

    def test_single_camera_mapping(self):
        from lerobot_inference_node import parse_camera_mapping

        result = parse_camera_mapping("cam_left_wrist:observation.images.cam_left_wrist")
        assert result == {"cam_left_wrist": "observation.images.cam_left_wrist"}

    def test_multiple_camera_mappings(self):
        from lerobot_inference_node import parse_camera_mapping

        result = parse_camera_mapping(
            "wrist:observation.image,env1:observation.image2"
        )
        assert result == {
            "wrist": "observation.image",
            "env1": "observation.image2",
        }

    def test_empty_string(self):
        from lerobot_inference_node import parse_camera_mapping

        assert parse_camera_mapping("") == {}
        assert parse_camera_mapping("   ") == {}


# ---------------------------------------------------------------------------
# TestGenerateDummyChunk
# ---------------------------------------------------------------------------


class TestGenerateDummyChunk:
    """Tests for generate_dummy_chunk sinusoidal action generation."""

    def test_chunk_size(self):
        from lerobot_inference_node import generate_dummy_chunk

        import time
        chunk = generate_dummy_chunk(
            start_time=time.monotonic() - 1.0,
            num_joints=7,
            chunk_size=10,
        )
        assert len(chunk) == 10

    def test_action_dimensions(self):
        from lerobot_inference_node import generate_dummy_chunk

        import time
        chunk = generate_dummy_chunk(
            start_time=time.monotonic() - 1.0,
            num_joints=7,
            chunk_size=5,
        )
        for action in chunk:
            assert len(action) == 7

    def test_sinusoidal_pattern(self):
        """Actions follow sinusoidal pattern -- values vary between steps."""
        from lerobot_inference_node import generate_dummy_chunk

        import time
        chunk = generate_dummy_chunk(
            start_time=time.monotonic() - 1.0,
            num_joints=7,
            chunk_size=10,
        )
        # At least some actions in the chunk should differ from each other
        # (sinusoidal variation, not constant)
        first_action = chunk[0]
        any_different = False
        for action in chunk[1:]:
            if action != first_action:
                any_different = True
                break
        assert any_different, "All actions in chunk are identical -- expected sinusoidal variation"
