"""Unit tests for api.services.compatibility — check_compatibility."""

from core.schemas.robot_config import (
    RobotConfig,
    StationHardwareConfig,
    CameraSpec,
    StationCameraInfo,
    RobotType,
    ArmPlatform,
    CameraPreset,
    CameraType,
)
from core.rules.compatibility import check_compatibility


# ---------------------------------------------------------------------------
# Helpers — build config objects with override support
# ---------------------------------------------------------------------------


def _task_config(**overrides) -> RobotConfig:
    defaults = {
        "schema_version": 1,
        "robot_type": RobotType.single_arm,
        "arm_platform": ArmPlatform.so100,
        "camera_preset": CameraPreset.single_top_only,
        "cameras": [CameraSpec(name="top")],
    }
    defaults.update(overrides)
    return RobotConfig(**defaults)


def _station_config(**overrides) -> StationHardwareConfig:
    defaults = {
        "schema_version": 1,
        "robot_type": RobotType.single_arm,
        "arm_platform": ArmPlatform.so100,
        "arm_dof": 6,
        "cameras": [StationCameraInfo(name="top", type=CameraType.generic)],
    }
    defaults.update(overrides)
    return StationHardwareConfig(**defaults)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestCheckCompatibility:
    """Tests for check_compatibility warning generation."""

    def test_matching_configs_no_warnings(self):
        """Identical configs produce an empty warnings list."""
        task = _task_config()
        station = _station_config()
        warnings = check_compatibility(task, station)
        assert warnings == []

    def test_robot_type_mismatch_is_critical(self):
        """robot_type mismatch produces a critical warning."""
        task = _task_config(
            robot_type=RobotType.bimanual,
            camera_preset=CameraPreset.bimanual_3cam,
            cameras=[
                CameraSpec(name="cam_left_wrist"),
                CameraSpec(name="cam_right_wrist"),
                CameraSpec(name="cam_high"),
            ],
        )
        station = _station_config(robot_type=RobotType.single_arm)
        warnings = check_compatibility(task, station)
        rt_warnings = [w for w in warnings if w.field == "robot_type"]
        assert len(rt_warnings) == 1
        assert rt_warnings[0].level == "critical"

    def test_arm_platform_mismatch_is_warning(self):
        """arm_platform mismatch produces a warning-level warning."""
        task = _task_config(arm_platform=ArmPlatform.so100)
        station = _station_config(arm_platform=ArmPlatform.yam)
        warnings = check_compatibility(task, station)
        ap_warnings = [w for w in warnings if w.field == "arm_platform"]
        assert len(ap_warnings) == 1
        assert ap_warnings[0].level == "warning"

    def test_arm_platform_none_skips_check(self):
        """When task arm_platform is None, no arm_platform warning emitted."""
        task = _task_config(arm_platform=None)
        station = _station_config(arm_platform=ArmPlatform.yam)
        warnings = check_compatibility(task, station)
        ap_warnings = [w for w in warnings if w.field == "arm_platform"]
        assert len(ap_warnings) == 0

    def test_dof_mismatch_is_warning(self):
        """arm_dof mismatch produces a warning-level warning."""
        task = _task_config(arm_dof=7)
        station = _station_config(arm_dof=6)
        warnings = check_compatibility(task, station)
        dof_warnings = [w for w in warnings if w.field == "arm_dof"]
        assert len(dof_warnings) == 1
        assert dof_warnings[0].level == "warning"

    def test_dof_none_skips_check(self):
        """When task arm_dof is None, no arm_dof warning emitted."""
        task = _task_config(arm_dof=None)
        station = _station_config(arm_dof=6)
        warnings = check_compatibility(task, station)
        dof_warnings = [w for w in warnings if w.field == "arm_dof"]
        assert len(dof_warnings) == 0

    def test_missing_camera_is_warning(self):
        """Camera required by task but not on station produces a warning."""
        task = _task_config(
            camera_preset=CameraPreset.single_wrist_top,
            cameras=[CameraSpec(name="wrist"), CameraSpec(name="top")],
        )
        station = _station_config(
            cameras=[StationCameraInfo(name="top", type=CameraType.generic)],
        )
        warnings = check_compatibility(task, station)
        cam_warnings = [w for w in warnings if w.field == "cameras" and w.level == "warning"]
        assert len(cam_warnings) == 1
        assert "wrist" in cam_warnings[0].message

    def test_camera_width_exceeds_is_info(self):
        """Camera width exceeding station max produces an info warning."""
        task = _task_config(
            cameras=[CameraSpec(name="top", width=1920)],
        )
        station = _station_config(
            cameras=[StationCameraInfo(name="top", type=CameraType.generic, max_width=1280)],
        )
        warnings = check_compatibility(task, station)
        info_warnings = [w for w in warnings if w.level == "info" and "width" in w.message]
        assert len(info_warnings) == 1

    def test_camera_fps_exceeds_is_info(self):
        """Camera fps exceeding station max produces an info warning."""
        task = _task_config(
            cameras=[CameraSpec(name="top", fps=60)],
        )
        station = _station_config(
            cameras=[StationCameraInfo(name="top", type=CameraType.generic, max_fps=30)],
        )
        warnings = check_compatibility(task, station)
        info_warnings = [w for w in warnings if w.level == "info" and "fps" in w.message]
        assert len(info_warnings) == 1

    def test_camera_within_limits_no_warning(self):
        """Camera specs within station limits produce no info warnings."""
        task = _task_config(
            cameras=[CameraSpec(name="top", width=640, height=480, fps=30)],
        )
        station = _station_config(
            cameras=[
                StationCameraInfo(
                    name="top",
                    type=CameraType.generic,
                    max_width=1920,
                    max_height=1080,
                    max_fps=60,
                ),
            ],
        )
        warnings = check_compatibility(task, station)
        info_warnings = [w for w in warnings if w.level == "info"]
        assert len(info_warnings) == 0
