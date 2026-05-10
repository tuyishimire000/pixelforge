// ---------------------------------------------------------------------------
// Enums (const arrays + type aliases)
// ---------------------------------------------------------------------------

export const ROBOT_TYPES = ["single_arm", "bimanual"] as const;
export type RobotType = (typeof ROBOT_TYPES)[number];

export const ARM_PLATFORMS = [
  "so100",
  "so101",
  "koch_v1_1",
  "moss_v1",
  "yam",
  "yam_pro",
  "piper",
  "arx_x5",
  "unitree_d1t",
  "viperx300s",
  "widowx250s",
  "xarm5",
  "xarm6",
  "xarm7",
  "franka",
  "ur5e",
  "kinova_gen3",
  "kuka_iiwa",
  "custom",
] as const;
export type ArmPlatform = (typeof ARM_PLATFORMS)[number];

export const CAMERA_PRESETS = [
  "aloha_4cam",
  "bimanual_3cam",
  "single_wrist_top",
  "single_top_only",
  "droid_3cam",
  "single_wrist_only",
  "custom",
] as const;
export type CameraPreset = (typeof CAMERA_PRESETS)[number];

export const CAMERA_TYPES = ["generic", "usb", "realsense"] as const;
export type CameraType = (typeof CAMERA_TYPES)[number];

export const TRAINING_TARGETS = [
  "pi0",
  "pi0_fast",
  "act",
  "diffusion_policy",
  "octo",
  "openvla",
  "openvla_oft",
  "xvla",
  "smolvla",
  "tdmpc",
  "general",
] as const;
export type TrainingTarget = (typeof TRAINING_TARGETS)[number];

export const MODEL_TEMPLATES = [
  "aloha_bimanual",
  "bimanual_standard",
  "single_standard",
  "single_minimal",
  "single_droid",
] as const;
export type ModelTemplate = (typeof MODEL_TEMPLATES)[number];

// ---------------------------------------------------------------------------
// Interfaces
// ---------------------------------------------------------------------------

export interface CameraSpec {
  name: string;
  width: number | null;
  height: number | null;
  fps: number | null;
  type: CameraType;
  jpeg_quality: number | null;
  module_slug: string | null;
}

export interface RobotConfig {
  schema_version: 1;
  robot_type: RobotType;
  arm_platform: ArmPlatform | null;
  camera_preset: CameraPreset;
  cameras: CameraSpec[];
  training_target: TrainingTarget | null;
  model_template: ModelTemplate | null;
  arm_dof: number | null;
  custom_arm_name: string | null;
  use_pyrealsense?: boolean;
}

export interface StationCameraInfo {
  name: string;
  device: string | null;
  type: CameraType;
  max_width: number | null;
  max_height: number | null;
  max_fps: number | null;
}

export interface StationHardwareConfig {
  schema_version: 1;
  robot_type: RobotType;
  arm_platform: ArmPlatform;
  arm_dof: number;
  cameras: StationCameraInfo[];
  custom_arm_name: string | null;
}

export interface CompatibilityWarning {
  level: "critical" | "warning" | "info";
  field: string;
  message: string;
}

// ---------------------------------------------------------------------------
// Display Labels
// ---------------------------------------------------------------------------

export const ROBOT_TYPE_LABELS: Record<RobotType, string> = {
  single_arm: "Single Arm",
  bimanual: "Bimanual",
};

export const ARM_PLATFORM_LABELS: Record<ArmPlatform, string> = {
  so100: "SO-100",
  so101: "SO-101",
  koch_v1_1: "Koch v1.1",
  moss_v1: "Moss v1",
  yam: "YAM",
  yam_pro: "YAM Pro",
  piper: "PiPER",
  arx_x5: "ARX-X5",
  unitree_d1t: "Unitree D1-T",
  viperx300s: "ViperX 300 S",
  widowx250s: "WidowX 250 S",
  xarm5: "xArm 5",
  xarm6: "xArm 6",
  xarm7: "xArm 7",
  franka: "Franka Panda",
  ur5e: "UR5e",
  kinova_gen3: "Kinova Gen3",
  kuka_iiwa: "KUKA LBR iiwa",
  custom: "Custom",
};

export const CAMERA_PRESET_LABELS: Record<CameraPreset, string> = {
  aloha_4cam: "ALOHA 4-cam (high + low + wrists)",
  bimanual_3cam: "Bimanual 3-cam (high + wrists)",
  single_wrist_top: "Wrist + Top",
  single_top_only: "Top Only",
  droid_3cam: "DROID 3-cam",
  single_wrist_only: "Wrist Only",
  custom: "Custom",
};

export const TRAINING_TARGET_LABELS: Record<TrainingTarget, string> = {
  pi0: "Pi0",
  pi0_fast: "Pi0-FAST",
  act: "ACT",
  diffusion_policy: "Diffusion Policy",
  octo: "Octo",
  openvla: "OpenVLA",
  openvla_oft: "OpenVLA-OFT",
  xvla: "xVLA",
  smolvla: "SmolVLA",
  tdmpc: "TD-MPC",
  general: "General",
};

// ---------------------------------------------------------------------------
// Arm Platform Info
// ---------------------------------------------------------------------------

type PriceTier = "hobby" | "research" | "industrial";

export interface ArmPlatformInfo {
  label: string;
  dof: number | null;
  manufacturer: string;
  price_tier: PriceTier | null;
}

export const ARM_PLATFORM_INFO: Record<ArmPlatform, ArmPlatformInfo> = {
  so100: { label: "SO-100", dof: 6, manufacturer: "The Robot Studio", price_tier: "hobby" },
  so101: { label: "SO-101", dof: 6, manufacturer: "The Robot Studio", price_tier: "hobby" },
  koch_v1_1: { label: "Koch v1.1", dof: 6, manufacturer: "Community / Jess Moss", price_tier: "hobby" },
  moss_v1: { label: "Moss v1", dof: 6, manufacturer: "Community / Jess Moss", price_tier: "hobby" },
  yam: { label: "YAM", dof: 6, manufacturer: "I2RT Robotics", price_tier: "research" },
  yam_pro: { label: "YAM Pro", dof: 6, manufacturer: "I2RT Robotics", price_tier: "research" },
  piper: { label: "PiPER", dof: 6, manufacturer: "AgileX Robotics", price_tier: "research" },
  arx_x5: { label: "ARX-X5", dof: 6, manufacturer: "ARX Robotics", price_tier: "research" },
  unitree_d1t: { label: "Unitree D1-T", dof: 6, manufacturer: "Unitree Robotics", price_tier: "research" },
  viperx300s: { label: "ViperX 300 S", dof: 6, manufacturer: "Trossen Robotics", price_tier: "research" },
  widowx250s: { label: "WidowX 250 S", dof: 6, manufacturer: "Trossen Robotics", price_tier: "research" },
  xarm5: { label: "xArm 5", dof: 5, manufacturer: "UFACTORY", price_tier: "research" },
  xarm6: { label: "xArm 6", dof: 6, manufacturer: "UFACTORY", price_tier: "research" },
  xarm7: { label: "xArm 7", dof: 7, manufacturer: "UFACTORY", price_tier: "research" },
  franka: { label: "Franka Panda", dof: 7, manufacturer: "Franka Emika", price_tier: "industrial" },
  ur5e: { label: "UR5e", dof: 6, manufacturer: "Universal Robots", price_tier: "industrial" },
  kinova_gen3: { label: "Kinova Gen3", dof: 7, manufacturer: "Kinova Robotics", price_tier: "industrial" },
  kuka_iiwa: { label: "KUKA LBR iiwa", dof: 7, manufacturer: "KUKA", price_tier: "industrial" },
  custom: { label: "Custom", dof: null, manufacturer: "Custom", price_tier: null },
};

// ---------------------------------------------------------------------------
// Camera Preset Specs
// ---------------------------------------------------------------------------

const cam = (
  name: string,
  type: CameraType = "generic",
): CameraSpec => ({ name, width: null, height: null, fps: null, type, jpeg_quality: null, module_slug: null });

export const CAMERA_PRESET_SPECS: Record<Exclude<CameraPreset, "custom">, CameraSpec[]> = {
  aloha_4cam: [
    cam("cam_left_wrist"),
    cam("cam_right_wrist"),
    cam("cam_high"),
    cam("cam_low"),
  ],
  bimanual_3cam: [
    cam("cam_left_wrist"),
    cam("cam_right_wrist"),
    cam("cam_high"),
  ],
  single_wrist_top: [
    cam("wrist"),
    cam("top"),
  ],
  single_top_only: [
    cam("top"),
  ],
  droid_3cam: [
    cam("wrist"),
    cam("env_left"),
    cam("env_right"),
  ],
  single_wrist_only: [
    cam("wrist"),
  ],
};

// ---------------------------------------------------------------------------
// Model Template Definitions
// ---------------------------------------------------------------------------

export interface ModelTemplateDef {
  robot_type: RobotType;
  camera_preset: Exclude<CameraPreset, "custom">;
  description: string;
}

export const MODEL_TEMPLATE_DEFS: Record<ModelTemplate, ModelTemplateDef> = {
  aloha_bimanual: {
    robot_type: "bimanual",
    camera_preset: "aloha_4cam",
    description: "ALOHA-style bimanual, 4 cameras (high + low + wrists)",
  },
  bimanual_standard: {
    robot_type: "bimanual",
    camera_preset: "bimanual_3cam",
    description: "Standard bimanual, 3 cameras (high + wrists)",
  },
  single_standard: {
    robot_type: "single_arm",
    camera_preset: "single_wrist_top",
    description: "Standard single arm, wrist + top cameras",
  },
  single_minimal: {
    robot_type: "single_arm",
    camera_preset: "single_top_only",
    description: "Minimal single arm, top camera only",
  },
  single_droid: {
    robot_type: "single_arm",
    camera_preset: "droid_3cam",
    description: "DROID-style single arm, 3 cameras",
  },
};

// ---------------------------------------------------------------------------
// Model Template Info (UI labels + short descriptions)
// ---------------------------------------------------------------------------

export interface ModelTemplateInfo {
  label: string;
  description: string;
}

export const MODEL_TEMPLATE_INFO: Record<ModelTemplate, ModelTemplateInfo> = {
  aloha_bimanual: { label: "ALOHA Bimanual", description: "4 cameras (high + low + wrists)" },
  bimanual_standard: { label: "Standard Bimanual", description: "3 cameras (high + wrists)" },
  single_standard: { label: "Standard Single Arm", description: "Wrist + top cameras" },
  single_minimal: { label: "Minimal Single Arm", description: "Top camera only" },
  single_droid: { label: "DROID Single Arm", description: "3 cameras (wrist + env)" },
};

// ---------------------------------------------------------------------------
// Helper Functions
// ---------------------------------------------------------------------------

export function expandTemplate(template: ModelTemplate): RobotConfig {
  const def = MODEL_TEMPLATE_DEFS[template];
  const cameras = CAMERA_PRESET_SPECS[def.camera_preset] ?? [];
  return {
    schema_version: 1,
    robot_type: def.robot_type,
    arm_platform: null,
    camera_preset: def.camera_preset,
    cameras: cameras.map((c) => ({ ...c })),
    training_target: null,
    model_template: template,
    arm_dof: null,
    custom_arm_name: null,
  };
}

export function isStructuredRobotConfig(
  config: Record<string, unknown> | null,
): config is Record<string, unknown> & RobotConfig {
  return config !== null && config.schema_version === 1 && typeof config.robot_type === "string";
}

export function getDofForPlatform(platform: ArmPlatform): number | null {
  return ARM_PLATFORM_INFO[platform]?.dof ?? null;
}
