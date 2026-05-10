"""Unit tests for robot_interface.py pure logic.

Tests cover: GripperType enum parsing (from_string with all variants),
HealthStatus enum values, ErrorStats dataclass defaults and tracking,
and health degradation/recovery lifecycle via RobotInterface thresholds.

All imports happen inside test functions so conftest.py sys.modules mocks
are in place before any operator code is loaded.
"""

from unittest.mock import MagicMock


# ---------------------------------------------------------------------------
# GripperType tests (DOPU-02)
# ---------------------------------------------------------------------------


class TestGripperType:
    """GripperType.from_string parses gripper type strings with fallback."""

    def test_from_string_crank_4310(self):
        """Parses 'crank_4310' to CRANK_4310."""
        from robot_interface import GripperType

        assert GripperType.from_string("crank_4310") == GripperType.CRANK_4310

    def test_from_string_case_insensitive(self):
        """Parses uppercase 'CRANK_4310' to CRANK_4310 (case insensitive)."""
        from robot_interface import GripperType

        assert GripperType.from_string("CRANK_4310") == GripperType.CRANK_4310

    def test_from_string_no_gripper(self):
        """Parses 'no_gripper' to NO_GRIPPER."""
        from robot_interface import GripperType

        assert GripperType.from_string("no_gripper") == GripperType.NO_GRIPPER

    def test_from_string_none_string(self):
        """Parses 'none' to NO_GRIPPER."""
        from robot_interface import GripperType

        assert GripperType.from_string("none") == GripperType.NO_GRIPPER

    def test_from_string_unknown_falls_back(self):
        """Unknown string falls back to NO_GRIPPER."""
        from robot_interface import GripperType

        assert GripperType.from_string("unknown_xyz") == GripperType.NO_GRIPPER

    def test_from_string_yam_teaching_handle(self):
        """Parses 'yam_teaching_handle' to YAM_TEACHING_HANDLE."""
        from robot_interface import GripperType

        assert GripperType.from_string("yam_teaching_handle") == GripperType.YAM_TEACHING_HANDLE

    def test_from_string_linear_4310(self):
        """Parses 'linear_4310' to LINEAR_4310."""
        from robot_interface import GripperType

        assert GripperType.from_string("linear_4310") == GripperType.LINEAR_4310

    def test_from_string_linear_3507(self):
        """Parses 'linear_3507' to LINEAR_3507."""
        from robot_interface import GripperType

        assert GripperType.from_string("linear_3507") == GripperType.LINEAR_3507

    def test_from_string_mixed_case_variants(self):
        """Case insensitivity works for all gripper types."""
        from robot_interface import GripperType

        assert GripperType.from_string("LINEAR_4310") == GripperType.LINEAR_4310
        assert GripperType.from_string("No_Gripper") == GripperType.NO_GRIPPER
        assert GripperType.from_string("YAM_TEACHING_HANDLE") == GripperType.YAM_TEACHING_HANDLE


# ---------------------------------------------------------------------------
# HealthStatus tests (DOPU-02)
# ---------------------------------------------------------------------------


class TestHealthStatus:
    """HealthStatus enum has expected values."""

    def test_enum_values_exist(self):
        """HealthStatus has OK, DEGRADED, ERROR, DISCONNECTED values."""
        from robot_interface import HealthStatus

        assert HealthStatus.OK.value == "ok"
        assert HealthStatus.DEGRADED.value == "degraded"
        assert HealthStatus.ERROR.value == "error"
        assert HealthStatus.DISCONNECTED.value == "disconnected"


# ---------------------------------------------------------------------------
# ErrorStats tests (DOPU-02)
# ---------------------------------------------------------------------------


class TestErrorStats:
    """ErrorStats dataclass tracks motor and encoder errors."""

    def test_default_counts_zero(self):
        """Fresh ErrorStats has all counts at 0."""
        from robot_interface import ErrorStats

        stats = ErrorStats()
        assert stats.motor_errors == 0
        assert stats.encoder_errors == 0
        assert stats.total_motor_errors == 0
        assert stats.total_encoder_errors == 0
        assert stats.last_motor_error is None
        assert stats.last_encoder_error is None
        assert stats.last_error_time is None

    def test_motor_error_increments(self):
        """Direct mutation of motor_errors field works."""
        from robot_interface import ErrorStats

        stats = ErrorStats()
        stats.motor_errors += 1
        assert stats.motor_errors == 1
        stats.total_motor_errors += 1
        assert stats.total_motor_errors == 1

    def test_encoder_error_increments(self):
        """Direct mutation of encoder_errors field works."""
        from robot_interface import ErrorStats

        stats = ErrorStats()
        stats.encoder_errors += 1
        assert stats.encoder_errors == 1
        stats.total_encoder_errors += 1
        assert stats.total_encoder_errors == 1


# ---------------------------------------------------------------------------
# Health tracking tests (DOPU-02 -- most important)
# ---------------------------------------------------------------------------


def _make_robot_interface():
    """Create a RobotInterface without calling __init__ (avoids hardware)."""
    from robot_interface import RobotInterface, ErrorStats

    robot = RobotInterface.__new__(RobotInterface)
    robot._connected = True
    robot._robot = MagicMock()
    robot._error_stats = ErrorStats()
    robot._on_error = None
    return robot


class TestHealthTracking:
    """Health status transitions based on error thresholds."""

    def test_initial_health_is_ok(self):
        """Fresh instance with no errors has HealthStatus.OK."""
        from robot_interface import HealthStatus

        robot = _make_robot_interface()
        assert robot.health_status == HealthStatus.OK

    def test_motor_errors_degrade_to_error(self):
        """After 3 consecutive motor errors, health_status is ERROR."""
        from robot_interface import HealthStatus, RobotInterface

        robot = _make_robot_interface()
        # MOTOR_ERROR_THRESHOLD = 3
        for _ in range(RobotInterface.MOTOR_ERROR_THRESHOLD):
            robot._record_motor_error(Exception("CAN timeout"))
        assert robot.health_status == HealthStatus.ERROR

    def test_motor_errors_below_threshold_stays_ok(self):
        """Fewer than 3 consecutive motor errors keeps health OK."""
        from robot_interface import HealthStatus, RobotInterface

        robot = _make_robot_interface()
        for _ in range(RobotInterface.MOTOR_ERROR_THRESHOLD - 1):
            robot._record_motor_error(Exception("CAN timeout"))
        assert robot.health_status == HealthStatus.OK

    def test_motor_success_resets_consecutive(self):
        """After recording a motor success, consecutive error count resets."""
        from robot_interface import HealthStatus, RobotInterface

        robot = _make_robot_interface()
        # Accumulate errors just below threshold
        for _ in range(RobotInterface.MOTOR_ERROR_THRESHOLD - 1):
            robot._record_motor_error(Exception("CAN timeout"))
        # Success resets
        robot._record_motor_success()
        assert robot._error_stats.motor_errors == 0
        assert robot.health_status == HealthStatus.OK

    def test_encoder_errors_degrade_to_degraded(self):
        """After 10 consecutive encoder errors, health_status is DEGRADED."""
        from robot_interface import HealthStatus, RobotInterface

        robot = _make_robot_interface()
        # ENCODER_ERROR_THRESHOLD = 10
        for _ in range(RobotInterface.ENCODER_ERROR_THRESHOLD):
            robot._record_encoder_error(Exception("Teaching handle timeout"))
        assert robot.health_status == HealthStatus.DEGRADED

    def test_encoder_success_resets_consecutive(self):
        """After recording an encoder success, consecutive error count resets."""
        from robot_interface import HealthStatus, RobotInterface

        robot = _make_robot_interface()
        for _ in range(RobotInterface.ENCODER_ERROR_THRESHOLD - 1):
            robot._record_encoder_error(Exception("Teaching handle timeout"))
        robot._record_encoder_success()
        assert robot._error_stats.encoder_errors == 0
        assert robot.health_status == HealthStatus.OK

    def test_motor_error_takes_priority_over_encoder(self):
        """Motor ERROR status takes priority over encoder DEGRADED."""
        from robot_interface import HealthStatus, RobotInterface

        robot = _make_robot_interface()
        # Both thresholds exceeded
        for _ in range(RobotInterface.ENCODER_ERROR_THRESHOLD):
            robot._record_encoder_error(Exception("Teaching handle timeout"))
        for _ in range(RobotInterface.MOTOR_ERROR_THRESHOLD):
            robot._record_motor_error(Exception("CAN timeout"))
        # Motor error check comes first in health_status property
        assert robot.health_status == HealthStatus.ERROR

    def test_reset_error_stats_clears_all(self):
        """reset_error_stats() returns health to OK."""
        from robot_interface import HealthStatus, RobotInterface

        robot = _make_robot_interface()
        for _ in range(RobotInterface.MOTOR_ERROR_THRESHOLD):
            robot._record_motor_error(Exception("CAN timeout"))
        assert robot.health_status == HealthStatus.ERROR

        robot.reset_error_stats()
        assert robot.health_status == HealthStatus.OK
        assert robot._error_stats.motor_errors == 0
        assert robot._error_stats.encoder_errors == 0

    def test_disconnected_overrides_all(self):
        """When not connected, health_status is DISCONNECTED regardless of errors."""
        from robot_interface import HealthStatus

        robot = _make_robot_interface()
        robot._connected = False
        assert robot.health_status == HealthStatus.DISCONNECTED

    def test_total_errors_persist_after_success(self):
        """Total error counts persist even after consecutive count resets."""

        robot = _make_robot_interface()
        robot._record_motor_error(Exception("err1"))
        robot._record_motor_error(Exception("err2"))
        robot._record_motor_success()
        # Consecutive resets but total persists
        assert robot._error_stats.motor_errors == 0
        assert robot._error_stats.total_motor_errors == 2

    def test_error_callback_fires_at_threshold(self):
        """on_error callback fires when motor errors reach threshold."""
        from robot_interface import RobotInterface

        robot = _make_robot_interface()
        callback_calls = []
        robot._on_error = lambda comp, msg, exc: callback_calls.append((comp, msg))

        for _ in range(RobotInterface.MOTOR_ERROR_THRESHOLD):
            robot._record_motor_error(Exception("CAN timeout"))

        assert len(callback_calls) == 1
        assert callback_calls[0][0] == "motor"
