"""Smoke test: verify operator modules can be imported."""


def test_can_import_teleop_controller():
    from teleop_controller import ArmState  # noqa: F811

    assert ArmState is not None


def test_can_import_teleop_controller_action_chunk_player():
    from teleop_controller import ActionChunkPlayer  # noqa: F811

    assert ActionChunkPlayer is not None


def test_can_import_robot_interface():
    from robot_interface import GripperType  # noqa: F811

    assert GripperType is not None


def test_can_import_robot_interface_robot_state():
    from robot_interface import RobotState  # noqa: F811

    assert RobotState is not None
