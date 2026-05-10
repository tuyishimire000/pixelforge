"""Fixtures for Dora operator unit tests.

These tests run WITHOUT a live Dora dataflow. They test extracted
pure functions, classes, and state machines from operator modules.
No dora.Node() is instantiated. No hardware is required.

IMPORTANT: The sys.modules mocks at the top of this file allow
importing operator modules that have 'from dora import Node' at
the top level. Without these mocks, test collection would fail
with ImportError.
"""
import os
import sys
from unittest.mock import MagicMock

import numpy as np
import pytest

# ---------------------------------------------------------------------------
# Add the dora operators directory to sys.path so bare imports work.
# The operators moved from backend/dora/operators/python/ to
# backend/products/station/dora/operators/python/ during modular refactoring.
# ---------------------------------------------------------------------------
_OPERATORS_DIR = os.path.join(
    os.path.dirname(__file__), "..", "..", "products", "station", "dora", "operators", "python"
)
if _OPERATORS_DIR not in sys.path:
    sys.path.insert(0, os.path.abspath(_OPERATORS_DIR))

# ---------------------------------------------------------------------------
# Module-level mocks: allow importing operators without their runtime deps.
# Must be BEFORE any operator imports (including in test files).
# ---------------------------------------------------------------------------

_mock_dora = MagicMock()
_mock_dora.Node = MagicMock
_mock_dora.DoraStatus = MagicMock()
_mock_dora.DoraStatus.CONTINUE = 0
_mock_dora.DoraStatus.STOP = 1
sys.modules.setdefault("dora", _mock_dora)

# teleop_recorder is a Rust FFI extension (used by recorder_node.py)
sys.modules.setdefault("teleop_recorder", MagicMock())

# cv2 may not be available on macOS test environments
# Only mock if not already importable
try:
    import cv2  # noqa: F401
except ImportError:
    _mock_cv2 = MagicMock()
    _mock_cv2.VideoCapture = MagicMock
    _mock_cv2.CAP_PROP_FRAME_WIDTH = 3
    _mock_cv2.CAP_PROP_FRAME_HEIGHT = 4
    _mock_cv2.CAP_PROP_FPS = 5
    _mock_cv2.IMWRITE_JPEG_QUALITY = 1
    _mock_cv2.COLOR_BGR2RGB = 4
    sys.modules.setdefault("cv2", _mock_cv2)

# pyrealsense2 is not available on macOS
sys.modules.setdefault("pyrealsense2", MagicMock())

# i2rt SDK for robot communication (not available in test env)
sys.modules.setdefault("i2rt", MagicMock())
sys.modules.setdefault("i2rt.motor_drivers", MagicMock())
sys.modules.setdefault("i2rt.motor_drivers.dm_driver", MagicMock())
sys.modules.setdefault("i2rt.robots", MagicMock())
sys.modules.setdefault("i2rt.robots.motor_chain_robot", MagicMock())
sys.modules.setdefault("i2rt.robots.utils", MagicMock())


# ---------------------------------------------------------------------------
# Sample data fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_joint_positions():
    """Standard 7-DOF joint positions (6 arm + 1 gripper)."""
    return np.array([0.0, -0.5, 0.5, 0.0, 0.5, 0.0, 0.5], dtype=np.float64)


@pytest.fixture
def sample_leader_state():
    """Leader arm state dict as would arrive via Arrow deserialization."""
    return {
        "timestamp_ns": 1_000_000_000,
        "position": [0.1, -0.3, 0.4, 0.0, 0.5, 0.1, 0.6],
        "velocity": [0.0] * 7,
        "effort": [0.0] * 7,
    }


@pytest.fixture
def sample_follower_state():
    """Follower arm state dict as would arrive via Arrow deserialization."""
    return {
        "timestamp_ns": 1_000_000_000,
        "position": [0.0, -0.5, 0.5, 0.0, 0.5, 0.0, 0.5],
        "velocity": [0.0] * 7,
        "effort": [0.0] * 7,
    }


@pytest.fixture
def sample_action_chunk():
    """5Hz action chunk (2 steps of 7-DOF positions)."""
    return [
        [0.1, -0.3, 0.4, 0.0, 0.5, 0.1, 0.6],
        [0.2, -0.4, 0.5, 0.1, 0.6, 0.2, 0.7],
    ]
