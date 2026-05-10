"""Compatibility checks between task robot_config and station hardware_config."""

from core.schemas.robot_config import (
    CompatibilityWarning,
    RobotConfig,
    StationHardwareConfig,
)


def check_compatibility(
    task_config: RobotConfig,
    station_config: StationHardwareConfig,
) -> list[CompatibilityWarning]:
    """Compare task requirements against station capabilities. Returns warnings."""
    warnings: list[CompatibilityWarning] = []

    # Robot type mismatch (critical)
    if task_config.robot_type != station_config.robot_type:
        warnings.append(CompatibilityWarning(
            level="critical",
            field="robot_type",
            message=f"Task requires {task_config.robot_type.value} but station is {station_config.robot_type.value}",
        ))

    # Arm platform mismatch (warning -- only when both specified)
    if (
        task_config.arm_platform is not None
        and task_config.arm_platform != station_config.arm_platform
    ):
        warnings.append(CompatibilityWarning(
            level="warning",
            field="arm_platform",
            message=f"Task expects {task_config.arm_platform.value} but station has {station_config.arm_platform.value}",
        ))

    # DOF mismatch (warning -- only when both specified)
    if (
        task_config.arm_dof is not None
        and task_config.arm_dof != station_config.arm_dof
    ):
        warnings.append(CompatibilityWarning(
            level="warning",
            field="arm_dof",
            message=f"Task expects {task_config.arm_dof} DOF but station has {station_config.arm_dof} DOF",
        ))

    # Missing cameras (warning)
    station_cam_names = {c.name for c in station_config.cameras}
    for cam in task_config.cameras:
        if cam.name not in station_cam_names:
            warnings.append(CompatibilityWarning(
                level="warning",
                field="cameras",
                message=f"Task requires camera '{cam.name}' not found on station",
            ))

    # Camera resolution/fps exceeds station max (info -- only when both specified)
    station_cam_map = {c.name: c for c in station_config.cameras}
    for cam in task_config.cameras:
        sc = station_cam_map.get(cam.name)
        if sc is None:
            continue
        if sc.max_width is not None and cam.width is not None and cam.width > sc.max_width:
            warnings.append(CompatibilityWarning(
                level="info",
                field="cameras",
                message=f"Camera '{cam.name}' width {cam.width} exceeds station max {sc.max_width}",
            ))
        if sc.max_height is not None and cam.height is not None and cam.height > sc.max_height:
            warnings.append(CompatibilityWarning(
                level="info",
                field="cameras",
                message=f"Camera '{cam.name}' height {cam.height} exceeds station max {sc.max_height}",
            ))
        if sc.max_fps is not None and cam.fps is not None and cam.fps > sc.max_fps:
            warnings.append(CompatibilityWarning(
                level="info",
                field="cameras",
                message=f"Camera '{cam.name}' fps {cam.fps} exceeds station max {sc.max_fps}",
            ))

    return warnings
