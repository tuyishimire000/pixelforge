"""Robot configuration schemas, enums, and preset definitions."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, model_validator


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class RobotType(str, Enum):
    single_arm = "single_arm"
    bimanual = "bimanual"


class ArmPlatform(str, Enum):
    # Hobby
    so100 = "so100"
    so101 = "so101"
    koch_v1_1 = "koch_v1_1"
    moss_v1 = "moss_v1"
    # Research entry
    yam = "yam"
    yam_pro = "yam_pro"
    piper = "piper"
    arx_x5 = "arx_x5"
    unitree_d1t = "unitree_d1t"
    # Research mid
    viperx300s = "viperx300s"
    widowx250s = "widowx250s"
    xarm5 = "xarm5"
    xarm6 = "xarm6"
    xarm7 = "xarm7"
    # Industrial
    franka = "franka"
    ur5e = "ur5e"
    kinova_gen3 = "kinova_gen3"
    kuka_iiwa = "kuka_iiwa"
    # Custom
    custom = "custom"


class CameraPreset(str, Enum):
    aloha_4cam = "aloha_4cam"
    bimanual_3cam = "bimanual_3cam"
    single_wrist_top = "single_wrist_top"
    single_top_only = "single_top_only"
    droid_3cam = "droid_3cam"
    single_wrist_only = "single_wrist_only"
    custom = "custom"


class CameraType(str, Enum):
    generic = "generic"
    usb = "usb"
    realsense = "realsense"


class TrainingTarget(str, Enum):
    pi0 = "pi0"
    pi0_fast = "pi0_fast"
    act = "act"
    diffusion_policy = "diffusion_policy"
    octo = "octo"
    openvla = "openvla"
    openvla_oft = "openvla_oft"
    xvla = "xvla"
    smolvla = "smolvla"
    tdmpc = "tdmpc"
    general = "general"


class ModelTemplate(str, Enum):
    aloha_bimanual = "aloha_bimanual"
    bimanual_standard = "bimanual_standard"
    single_standard = "single_standard"
    single_minimal = "single_minimal"
    single_droid = "single_droid"


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class CameraSpec(BaseModel):
    name: str
    width: int | None = None
    height: int | None = None
    fps: int | None = None
    type: CameraType = CameraType.generic
    jpeg_quality: int | None = None
    module_slug: str | None = None


class RobotConfig(BaseModel):
    schema_version: Literal[1]
    robot_type: RobotType
    arm_platform: ArmPlatform | None = None
    camera_preset: CameraPreset
    cameras: list[CameraSpec]
    training_target: TrainingTarget | None = None
    model_template: ModelTemplate | None = None
    arm_dof: int | None = None
    custom_arm_name: str | None = None
    use_pyrealsense: bool = False


    # ---- Logical consistency checks ----

    _BIMANUAL_PRESETS = {"aloha_4cam", "bimanual_3cam"}
    _SINGLE_ARM_PRESETS = {"single_wrist_top", "single_top_only", "droid_3cam", "single_wrist_only"}

    @model_validator(mode="after")
    def check_logical_consistency(self) -> "RobotConfig":
        errors: list[str] = []

        if self.camera_preset != CameraPreset.custom:
            preset_val = self.camera_preset.value

            # Robot type vs preset
            if self.robot_type == RobotType.single_arm and preset_val in self._BIMANUAL_PRESETS:
                errors.append(f"Camera preset '{preset_val}' is for bimanual setups but robot_type is single_arm")
            elif self.robot_type == RobotType.bimanual and preset_val in self._SINGLE_ARM_PRESETS:
                errors.append(f"Camera preset '{preset_val}' is for single arm setups but robot_type is bimanual")

            # Camera count vs preset
            expected = CAMERA_PRESET_SPECS.get(preset_val, [])
            if len(self.cameras) != len(expected):
                errors.append(
                    f"Camera preset '{preset_val}' expects {len(expected)} cameras but got {len(self.cameras)}"
                )

        if errors:
            raise ValueError("; ".join(errors))

        return self


class StationCameraInfo(BaseModel):
    name: str
    device: str | None = None
    type: CameraType
    max_width: int | None = None
    max_height: int | None = None
    max_fps: int | None = None


class StationHardwareConfig(BaseModel):
    schema_version: Literal[1]
    robot_type: RobotType
    arm_platform: ArmPlatform
    arm_dof: int = 7
    cameras: list[StationCameraInfo]
    custom_arm_name: str | None = None


class CompatibilityWarning(BaseModel):
    level: Literal["critical", "warning", "info"]
    field: str
    message: str


# ---------------------------------------------------------------------------
# Constants: arm platform info
# ---------------------------------------------------------------------------

ARM_PLATFORM_INFO: dict[str, dict] = {
    "so100": {
        "label": "SO-100",
        "dof": 6,
        "gripper_type": "Parallel jaw (3D printed)",
        "manufacturer": "The Robot Studio",
        "price_tier": "hobby",
    },
    "so101": {
        "label": "SO-101",
        "dof": 6,
        "gripper_type": "Parallel jaw (3D printed)",
        "manufacturer": "The Robot Studio",
        "price_tier": "hobby",
    },
    "koch_v1_1": {
        "label": "Koch v1.1",
        "dof": 6,
        "gripper_type": "Parallel jaw (3D printed)",
        "manufacturer": "Community / Jess Moss",
        "price_tier": "hobby",
    },
    "moss_v1": {
        "label": "Moss v1",
        "dof": 6,
        "gripper_type": "Parallel jaw (3D printed)",
        "manufacturer": "Community / Jess Moss",
        "price_tier": "hobby",
    },
    "yam": {
        "label": "YAM",
        "dof": 6,
        "gripper_type": "Parallel jaw (95mm)",
        "manufacturer": "I2RT Robotics",
        "price_tier": "research",
    },
    "yam_pro": {
        "label": "YAM Pro",
        "dof": 6,
        "gripper_type": "Parallel jaw (95mm)",
        "manufacturer": "I2RT Robotics",
        "price_tier": "research",
    },
    "piper": {
        "label": "PiPER",
        "dof": 6,
        "gripper_type": "Parallel jaw (40N)",
        "manufacturer": "AgileX Robotics",
        "price_tier": "research",
    },
    "arx_x5": {
        "label": "ARX-X5",
        "dof": 6,
        "gripper_type": "Parallel jaw",
        "manufacturer": "ARX Robotics",
        "price_tier": "research",
    },
    "unitree_d1t": {
        "label": "Unitree D1-T",
        "dof": 6,
        "gripper_type": "Parallel jaw",
        "manufacturer": "Unitree Robotics",
        "price_tier": "research",
    },
    "viperx300s": {
        "label": "ViperX 300 S",
        "dof": 6,
        "gripper_type": "Parallel jaw (swappable)",
        "manufacturer": "Trossen Robotics",
        "price_tier": "research",
    },
    "widowx250s": {
        "label": "WidowX 250 S",
        "dof": 6,
        "gripper_type": "Parallel jaw",
        "manufacturer": "Trossen Robotics",
        "price_tier": "research",
    },
    "xarm5": {
        "label": "xArm 5",
        "dof": 5,
        "gripper_type": "Parallel jaw / vacuum",
        "manufacturer": "UFACTORY",
        "price_tier": "research",
    },
    "xarm6": {
        "label": "xArm 6",
        "dof": 6,
        "gripper_type": "Parallel jaw / vacuum",
        "manufacturer": "UFACTORY",
        "price_tier": "research",
    },
    "xarm7": {
        "label": "xArm 7",
        "dof": 7,
        "gripper_type": "Parallel jaw / vacuum",
        "manufacturer": "UFACTORY",
        "price_tier": "research",
    },
    "franka": {
        "label": "Franka Panda",
        "dof": 7,
        "gripper_type": "Franka Hand (70N)",
        "manufacturer": "Franka Emika",
        "price_tier": "industrial",
    },
    "ur5e": {
        "label": "UR5e",
        "dof": 6,
        "gripper_type": "Robotiq 2F-85 (typical)",
        "manufacturer": "Universal Robots",
        "price_tier": "industrial",
    },
    "kinova_gen3": {
        "label": "Kinova Gen3",
        "dof": 7,
        "gripper_type": "Robotiq 2F-85",
        "manufacturer": "Kinova Robotics",
        "price_tier": "industrial",
    },
    "kuka_iiwa": {
        "label": "KUKA LBR iiwa",
        "dof": 7,
        "gripper_type": "Third-party",
        "manufacturer": "KUKA",
        "price_tier": "industrial",
    },
    "custom": {
        "label": "Custom",
        "dof": None,
        "gripper_type": None,
        "manufacturer": None,
        "price_tier": None,
    },
}


# ---------------------------------------------------------------------------
# Constants: camera preset specs
# ---------------------------------------------------------------------------

CAMERA_PRESET_SPECS: dict[str, list[dict]] = {
    "aloha_4cam": [
        {"name": "cam_left_wrist", "type": "generic"},
        {"name": "cam_right_wrist", "type": "generic"},
        {"name": "cam_high", "type": "generic"},
        {"name": "cam_low", "type": "generic"},
    ],
    "bimanual_3cam": [
        {"name": "cam_left_wrist", "type": "generic"},
        {"name": "cam_right_wrist", "type": "generic"},
        {"name": "cam_high", "type": "generic"},
    ],
    "single_wrist_top": [
        {"name": "wrist", "type": "generic"},
        {"name": "top", "type": "generic"},
    ],
    "single_top_only": [
        {"name": "top", "type": "generic"},
    ],
    "droid_3cam": [
        {"name": "wrist", "type": "generic"},
        {"name": "env_left", "type": "generic"},
        {"name": "env_right", "type": "generic"},
    ],
    "single_wrist_only": [
        {"name": "wrist", "type": "generic"},
    ],
}


# ---------------------------------------------------------------------------
# Constants: model template definitions
# ---------------------------------------------------------------------------

MODEL_TEMPLATE_DEFS: dict[str, dict] = {
    "aloha_bimanual": {
        "robot_type": "bimanual",
        "camera_preset": "aloha_4cam",
        "description": "ALOHA-style bimanual, 4 cameras (high + low + wrists)",
    },
    "bimanual_standard": {
        "robot_type": "bimanual",
        "camera_preset": "bimanual_3cam",
        "description": "Standard bimanual, 3 cameras (high + wrists)",
    },
    "single_standard": {
        "robot_type": "single_arm",
        "camera_preset": "single_wrist_top",
        "description": "Standard single arm, wrist + top cameras",
    },
    "single_minimal": {
        "robot_type": "single_arm",
        "camera_preset": "single_top_only",
        "description": "Minimal single arm, top camera only",
    },
    "single_droid": {
        "robot_type": "single_arm",
        "camera_preset": "droid_3cam",
        "description": "DROID-style single arm, 3 cameras",
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def expand_template(template: ModelTemplate) -> RobotConfig:
    """Expand a model template into a full RobotConfig.

    Looks up the template definition, populates cameras from the
    corresponding camera preset, and returns a complete config.
    The arm_platform and training_target are left as None.
    """
    defn = MODEL_TEMPLATE_DEFS[template.value]
    preset_key = defn["camera_preset"]
    cameras = [
        CameraSpec(
            name=cam["name"],
            type=CameraType(cam["type"]),
        )
        for cam in CAMERA_PRESET_SPECS[preset_key]
    ]
    return RobotConfig(
        schema_version=1,
        robot_type=RobotType(defn["robot_type"]),
        arm_platform=None,
        camera_preset=CameraPreset(preset_key),
        cameras=cameras,
        training_target=None,
        model_template=template,
    )
