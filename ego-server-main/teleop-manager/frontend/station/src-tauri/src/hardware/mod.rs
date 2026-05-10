//! Hardware discovery and management types.
//!
//! This module provides:
//! - `HardwareProfile`: the top-level hardware state for a station
//! - `CanInterfaceInfo`: CAN bus interface metadata
//! - `CameraInfo`: discovered V4L2 camera metadata with stable IDs
//! - `CameraSettings`: per-camera capture settings

pub mod can;
pub mod camera;
pub mod hotplug;
pub mod preview;
pub mod udev_rules;

use serde::{Deserialize, Serialize};
use std::collections::HashMap;

use crate::task_context::TaskContext;

// ---------------------------------------------------------------------------
// Default camera roles by robot type (mirrors frontend constants)
// ---------------------------------------------------------------------------

const DEFAULT_ROLES_BIMANUAL: &[&str] = &["cam_left_wrist", "cam_right_wrist", "cam_env1"];
const DEFAULT_ROLES_SINGLE_ARM: &[&str] = &["cam_wrist", "cam_env1"];
const FALLBACK_ROLES: &[&str] = &["cam_wrist", "cam_env1"];

// ---------------------------------------------------------------------------
// Hardware profile (top-level)
// ---------------------------------------------------------------------------

/// Complete hardware profile for a station, persisted as JSON and synced to API.
#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct HardwareProfile {
    /// Detected CAN interfaces with state and role inference.
    pub can_interfaces: Vec<CanInterfaceInfo>,

    /// Detected cameras that passed capability check and grab-test.
    pub cameras: Vec<CameraInfo>,

    /// Camera role assignments: role name (e.g. "cam_left_wrist") -> device_id.
    pub camera_assignments: HashMap<String, String>,

    /// Per-camera capture settings: device_id -> settings.
    pub camera_settings: HashMap<String, CameraSettings>,

    /// Inferred robot type from CAN interface count: "single_arm" or "bimanual".
    pub inferred_robot_type: Option<String>,

    /// Arm platform identifier (maps to API ArmPlatform enum: "so100", "custom", etc.).
    /// Defaults to None, treated as "custom" when syncing to API.
    pub arm_platform: Option<String>,

    /// Whether the operator has confirmed the auto-detected arm type.
    pub arm_type_confirmed: bool,

    /// Whether hardware setup is complete (all required roles assigned).
    pub setup_complete: bool,

    /// ISO 8601 timestamp of the last hardware scan.
    pub last_scan: Option<String>,

    /// Gripper type for left arm (e.g. "default", "none", "custom").
    #[serde(default)]
    pub gripper_type_left: Option<String>,

    /// Gripper type for right arm (bimanual only).
    #[serde(default)]
    pub gripper_type_right: Option<String>,

    /// User overrides for CAN interface device roles.
    /// Maps interface name (e.g. "can0") to role ("leader" or "follower").
    /// When set, overrides the auto-detected role from `infer_device_role()`.
    #[serde(default)]
    pub can_role_overrides: HashMap<String, String>,

    /// Persisted arm identifications keyed by USB port path.
    /// Survives reboots even when CAN interface names (can0, can1) shuffle.
    #[serde(default)]
    pub arm_identifications: Vec<ArmIdentification>,
}

// ---------------------------------------------------------------------------
// Arm identification persistence
// ---------------------------------------------------------------------------

/// Persistent arm identification tied to a physical USB port path.
///
/// After interactive arm identification, we save the USB port path of each
/// CAN adapter so that on the next boot — even if `can0` becomes `can2` —
/// we can restore the correct `device_role` and `arm_role`.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ArmIdentification {
    /// Physical USB port path (e.g. "1-3.2"), stable across reboots.
    pub usb_port_path: String,

    /// Device role: "leader" or "follower".
    pub device_role: String,

    /// Arm role: "left", "right", or "single".
    pub arm_role: String,

    /// CAN interface name at the time of identification (informational).
    pub can_interface: String,
}

// ---------------------------------------------------------------------------
// CAN interface info
// ---------------------------------------------------------------------------

/// Metadata for a single SocketCAN interface.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CanInterfaceInfo {
    /// Interface name (e.g. "can0", "can1").
    pub name: String,

    /// Operational state: "up", "down", or "unknown".
    pub state: String,

    /// Current bitrate in bits/second if the interface is up.
    pub bitrate: Option<u32>,

    /// Inferred arm role: "left", "right", or "single".
    pub arm_role: Option<String>,

    /// Inferred device role: "leader" or "follower".
    pub device_role: Option<String>,

    /// USB port path extracted from sysfs (e.g. "1-3.2"), stable across reboots.
    /// Used to persist arm identifications even when CAN interface names change.
    #[serde(default)]
    pub usb_port_path: Option<String>,

    /// Motor-level diagnostics from the last `diagnose_can_bus()` probe.
    #[serde(default)]
    pub diagnostics: Option<CanDiagnostics>,
}

// ---------------------------------------------------------------------------
// Motor probe diagnostics
// ---------------------------------------------------------------------------

/// Result of probing a single motor on the CAN bus.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MotorProbeResult {
    /// Motor CAN ID (1-6 for arm joints, 7 for gripper).
    pub motor_id: u8,
    /// Whether the motor responded to the enable/disable probe.
    pub responded: bool,
    /// Motor type inferred from ID: "DM4340" (1-3) or "DM4310" (4-6/7).
    pub motor_type: String,
}

/// Full diagnostic report for a CAN interface.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CanDiagnostics {
    /// Interface name (e.g. "can0").
    pub interface: String,
    /// Per-motor probe results for motors 1-6.
    pub motors: Vec<MotorProbeResult>,
    /// Whether the gripper motor (ID 0x07) responded.
    pub has_gripper_motor: bool,
    /// Whether the encoder (CAN ID 0x50E) responded.
    pub has_encoder: bool,
    /// Encoder firmware version string parsed from response, if available.
    pub encoder_firmware: Option<String>,
    /// Role inferred from probe results: "leader" or "follower".
    pub inferred_role: Option<String>,
    /// CAN controller state: "ERROR-ACTIVE", "ERROR-PASSIVE", "BUS-OFF", "STOPPED".
    pub bus_state: String,
    /// TX error counter from the CAN controller.
    pub tx_errors: u32,
    /// RX error counter from the CAN controller.
    pub rx_errors: u32,
    /// Human-readable diagnostic hints for the operator.
    pub diagnostic_hints: Vec<String>,
}

// ---------------------------------------------------------------------------
// Camera info
// ---------------------------------------------------------------------------

/// Metadata for a discovered V4L2 camera that passed the grab-test.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CameraInfo {
    /// Device path (e.g. "/dev/video0").
    pub device_path: String,

    /// Stable device ID: "serial:{serial}" or "port:{usb_port_path}".
    pub device_id: String,

    /// V4L2 card name from capabilities query.
    pub name: String,

    /// USB serial number from udev attributes (if available).
    pub serial: Option<String>,

    /// USB port path extracted from udev devpath (e.g. "1-3.2:1.0").
    pub usb_port_path: String,

    /// USB vendor ID (e.g. "046d").
    pub vendor_id: String,

    /// USB product ID (e.g. "0825").
    pub product_id: String,

    /// Human-readable camera model derived from vendor_id + product_id.
    /// Falls back to the V4L2 card name when the product is not in the lookup table.
    #[serde(default)]
    pub model: Option<String>,

    /// Maximum supported capture width in pixels.
    pub max_width: u32,

    /// Maximum supported capture height in pixels.
    pub max_height: u32,

    /// Maximum supported capture frame rate.
    pub max_fps: u32,

    /// Whether the device passed the grab-test (always true for discovered cameras).
    pub grab_test_passed: bool,

    /// Whether the device supports a displayable pixel format (MJPEG or YUYV).
    /// Phantom metadata nodes (Z16, GREY, Y8I) are not displayable.
    /// Used by preflight to avoid warning about non-displayable unassigned devices.
    #[serde(default = "default_true")]
    pub has_displayable_format: bool,

    /// RealSense SDK serial number (differs from USB descriptor serial).
    /// Only populated for Intel RealSense cameras (vendor_id "8086").
    /// The USB `serial` field comes from udev and does NOT match the serial
    /// that pyrealsense2 uses to identify devices.
    #[serde(default)]
    pub realsense_serial: Option<String>,
}

fn default_true() -> bool {
    true
}

/// Resolve a human-readable camera model from USB vendor + product IDs.
pub fn resolve_camera_model(vendor_id: &str, product_id: &str) -> Option<String> {
    match (vendor_id, product_id) {
        // Intel RealSense
        ("8086", "0b07") => Some("RealSense D435".into()),
        ("8086", "0b5c") => Some("RealSense D405".into()),
        ("8086", "0b3a") => Some("RealSense D435i".into()),
        ("8086", "0b64") => Some("RealSense D456".into()),
        ("8086", "0b4d") => Some("RealSense D455".into()),
        ("8086", "0b01") => Some("RealSense D415".into()),
        ("8086", "0b3d") => Some("RealSense D430".into()),
        // Logitech
        ("046d", "0825") => Some("Logitech C270".into()),
        ("046d", "082d") => Some("Logitech C920".into()),
        ("046d", "085c") => Some("Logitech C922".into()),
        ("046d", "0893") => Some("Logitech C920e".into()),
        _ => None,
    }
}

// ---------------------------------------------------------------------------
// Camera settings
// ---------------------------------------------------------------------------

/// Per-camera capture settings configured by the operator.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CameraSettings {
    /// Capture width in pixels.
    pub width: u32,

    /// Capture height in pixels.
    pub height: u32,

    /// Capture frame rate.
    pub fps: u32,

    /// V4L2 CID exposure value (manual mode).
    pub exposure: Option<i32>,

    /// V4L2 CID white balance temperature value (manual mode).
    pub white_balance: Option<i32>,

    /// Whether auto-exposure is enabled.
    pub auto_exposure: bool,

    /// Whether auto white balance is enabled.
    pub auto_white_balance: bool,
}

// ---------------------------------------------------------------------------
// Setup wizard result types
// ---------------------------------------------------------------------------

/// Result of the one-button setup wizard.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SetupWizardResult {
    /// Updated hardware profile after scan + diagnose + role assignment.
    pub profile: HardwareProfile,
    /// Whether the operator needs to squeeze a trigger (bimanual with 2+ leaders).
    pub needs_trigger: bool,
    /// Leader CAN interface names (for trigger squeeze step).
    pub leader_interfaces: Vec<String>,
    /// Whether the operator needs to squeeze a gripper (bimanual with 2+ followers).
    pub needs_gripper: bool,
    /// Follower CAN interface names (for gripper squeeze step).
    pub follower_interfaces: Vec<String>,
    /// Suggested camera role assignments based on camera count and robot type.
    pub suggested_camera_roles: Vec<SuggestedCameraRole>,
    /// Per-interface CAN diagnostics collected during the wizard.
    pub diagnostics: Vec<(String, CanDiagnostics)>,
}

/// A suggested camera role assignment from the setup wizard.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SuggestedCameraRole {
    /// Camera role identifier (e.g. "cam_left_wrist", "cam_high").
    pub role: String,
    /// Device ID to assign, if auto-matched (None = user must assign).
    pub device_id: Option<String>,
    /// Human-readable display name for the role.
    pub display_name: String,
}

// ---------------------------------------------------------------------------
// Camera role display names
// ---------------------------------------------------------------------------

/// Convert a camera role name to the recorder/YAML camera name by stripping
/// the `cam_` prefix.
///
/// e.g. `"cam_left_wrist"` → `"left_wrist"`, `"wrist"` → `"wrist"`.
pub fn role_to_camera_name(role: &str) -> &str {
    role.strip_prefix("cam_").unwrap_or(role)
}

/// Human-readable display names for camera role identifiers.
pub fn camera_role_display_name(role: &str) -> &str {
    match role {
        "cam_left_wrist" => "Left Wrist Camera",
        "cam_right_wrist" => "Right Wrist Camera",
        "cam_wrist" => "Wrist Camera",
        "cam_high" => "High Camera",
        "cam_low" => "Low Camera",
        "cam_env1" => "Environment Camera",
        "cam_top" => "Top Camera",
        "cam_front" => "Front Camera",
        _ => role,
    }
}

/// Suggest camera roles based on camera count and robot type.
///
/// | Cameras | Robot Type | Suggested Roles |
/// |---------|-----------|-----------------|
/// | 1       | any       | cam_env1 |
/// | 2       | single    | cam_wrist, cam_env1 |
/// | 2       | bimanual  | cam_left_wrist, cam_right_wrist |
/// | 3       | single    | cam_wrist, cam_env1, cam_top |
/// | 3       | bimanual  | cam_left_wrist, cam_right_wrist, cam_env1 |
/// | 4       | bimanual  | cam_left_wrist, cam_right_wrist, cam_env1, cam_top |
/// | 5+      | bimanual  | cam_left_wrist, cam_right_wrist, cam_env1, cam_top, cam_front |
pub fn suggest_camera_roles(
    camera_count: usize,
    robot_type: Option<&str>,
    cameras: &[CameraInfo],
) -> Vec<SuggestedCameraRole> {
    let is_bimanual = robot_type == Some("bimanual");

    let role_names: Vec<&str> = match (camera_count, is_bimanual) {
        (0, _) => vec![],
        (1, _) => vec!["cam_env1"],
        (2, false) => vec!["cam_wrist", "cam_env1"],
        (2, true) => vec!["cam_left_wrist", "cam_right_wrist"],
        (3, false) => vec!["cam_wrist", "cam_env1", "cam_top"],
        (3, true) => vec!["cam_left_wrist", "cam_right_wrist", "cam_env1"],
        (4, false) => vec!["cam_wrist", "cam_env1", "cam_top", "cam_front"],
        (4, true) => vec!["cam_left_wrist", "cam_right_wrist", "cam_env1", "cam_top"],
        (_, false) => vec!["cam_wrist", "cam_env1", "cam_top", "cam_front"],
        (_, true) => vec!["cam_left_wrist", "cam_right_wrist", "cam_env1", "cam_top", "cam_front"],
    };

    role_names
        .into_iter()
        .enumerate()
        .map(|(i, role)| {
            let device_id = cameras.get(i).map(|c| c.device_id.clone());
            SuggestedCameraRole {
                role: role.to_string(),
                device_id,
                display_name: camera_role_display_name(role).to_string(),
            }
        })
        .collect()
}

// ---------------------------------------------------------------------------
// HardwareProfile persistence
// ---------------------------------------------------------------------------

impl HardwareProfile {
    /// Load a persisted hardware profile from `{app_data_dir}/hardware/config.json`.
    ///
    /// Returns `Ok(None)` if the file does not exist. Returns an error on
    /// parse failure so the caller can decide whether to fall back to default.
    pub fn load(app_data_dir: &std::path::Path) -> Result<Option<Self>, String> {
        let path = app_data_dir.join("hardware").join("config.json");
        if !path.exists() {
            return Ok(None);
        }
        let contents = std::fs::read_to_string(&path)
            .map_err(|e| format!("Failed to read hardware config: {e}"))?;
        let profile: Self = serde_json::from_str(&contents)
            .map_err(|e| format!("Failed to parse hardware config: {e}"))?;
        Ok(Some(profile))
    }

    /// Save the hardware profile to `{app_data_dir}/hardware/config.json`.
    ///
    /// Uses atomic write (write to temp file, then rename) to avoid
    /// corruption on crash.
    pub fn save(&self, app_data_dir: &std::path::Path) -> Result<(), String> {
        let dir = app_data_dir.join("hardware");
        std::fs::create_dir_all(&dir)
            .map_err(|e| format!("Failed to create hardware config dir: {e}"))?;

        let path = dir.join("config.json");
        let tmp_path = dir.join("config.json.tmp");

        let json = serde_json::to_string_pretty(self)
            .map_err(|e| format!("Failed to serialize hardware config: {e}"))?;

        std::fs::write(&tmp_path, &json)
            .map_err(|e| format!("Failed to write temp hardware config: {e}"))?;

        std::fs::rename(&tmp_path, &path)
            .map_err(|e| format!("Failed to rename hardware config: {e}"))?;

        Ok(())
    }

    /// Convert to the API `StationHardwareConfig` JSON format.
    ///
    /// The API schema requires: `schema_version: 1`, `robot_type`, `arm_platform`,
    /// `arm_dof: 7`, and a `cameras` array with role, device, type, resolution, fps.
    pub fn to_api_config(&self) -> serde_json::Value {
        let robot_type = self
            .inferred_robot_type
            .as_deref()
            .unwrap_or("single_arm");

        let arm_platform = self.arm_platform.as_deref().unwrap_or("custom");

        let cameras: Vec<serde_json::Value> = self
            .active_camera_assignments(&None)
            .iter()
            .map(|(role, device_id)| {
                // Find the camera info for resolution/fps
                let cam = self.cameras.iter().find(|c| c.device_id == *device_id);
                // Check for custom settings
                let settings = self.camera_settings.get(device_id);

                let (max_width, max_height, max_fps) = match (cam, settings) {
                    (_, Some(s)) => (s.width, s.height, s.fps),
                    (Some(c), None) => (c.max_width, c.max_height, c.max_fps),
                    (None, None) => (640, 480, 30),
                };

                let device_path = cam
                    .map(|c| c.device_path.as_str())
                    .unwrap_or("unknown");

                serde_json::json!({
                    "name": role,
                    "device": device_path,
                    "type": "usb",
                    "max_width": max_width,
                    "max_height": max_height,
                    "max_fps": max_fps,
                })
            })
            .collect();

        serde_json::json!({
            "schema_version": 1,
            "robot_type": robot_type,
            "arm_platform": arm_platform,
            "arm_dof": 7,
            "cameras": cameras,
        })
    }

    /// Return the active camera roles for the current context.
    ///
    /// Priority: task-specified cameras > robot-type defaults > fallback.
    pub fn active_camera_roles(&self, task_context: &Option<TaskContext>) -> Vec<String> {
        // 1. Task cameras take priority
        if let Some(ctx) = task_context {
            if !ctx.cameras.is_empty() {
                return ctx.cameras.clone();
            }
        }

        // 2. Robot-type defaults
        let defaults = match self.inferred_robot_type.as_deref() {
            Some("bimanual") => DEFAULT_ROLES_BIMANUAL,
            Some("single_arm") => DEFAULT_ROLES_SINGLE_ARM,
            _ => FALLBACK_ROLES,
        };

        defaults.iter().map(|s| (*s).to_string()).collect()
    }

    /// Rebuild `arm_identifications` from current `can_interfaces` state.
    ///
    /// Any interface with `device_role` + `arm_role` + `usb_port_path` gets
    /// persisted. Call this after updating roles on `can_interfaces` so that
    /// identifications survive CAN name shuffles across reboots.
    pub fn rebuild_arm_identifications(&mut self) {
        self.arm_identifications = self
            .can_interfaces
            .iter()
            .filter_map(|iface| {
                match (
                    &iface.device_role,
                    &iface.arm_role,
                    &iface.usb_port_path,
                ) {
                    (Some(device_role), Some(arm_role), Some(usb_port)) => {
                        Some(ArmIdentification {
                            usb_port_path: usb_port.clone(),
                            device_role: device_role.clone(),
                            arm_role: arm_role.clone(),
                            can_interface: iface.name.clone(),
                        })
                    }
                    _ => None,
                }
            })
            .collect();
    }

    /// Clean up stale state when `inferred_robot_type` changes.
    ///
    /// Call this after updating `inferred_robot_type`. It clears
    /// bimanual-only fields and resets setup flags when active roles
    /// are no longer fully assigned. Camera assignments are kept as a
    /// persistent pool — each task sees only its relevant subset via
    /// `active_camera_assignments()`.
    pub fn on_robot_type_changed(&mut self, old_type: &Option<String>) {
        if self.inferred_robot_type == *old_type {
            return;
        }

        // a) Clear gripper_type_right when leaving bimanual
        if old_type.as_deref() == Some("bimanual")
            && self.inferred_robot_type.as_deref() != Some("bimanual")
        {
            self.gripper_type_right = None;
        }

        // b) Reset setup flags if active roles are no longer fully assigned
        let active_roles = self.active_camera_roles(&None);
        let all_assigned = active_roles
            .iter()
            .all(|r| self.camera_assignments.contains_key(r));
        if !all_assigned {
            self.setup_complete = false;
            self.arm_type_confirmed = false;
            self.arm_identifications.clear();
        }
    }

    /// Return `camera_assignments` filtered to only active roles.
    ///
    /// Stale assignments for inactive roles are excluded so downstream
    /// consumers (YAML generation, preflight, UI counts) only see cameras
    /// that are actually needed.
    pub fn active_camera_assignments(
        &self,
        task_context: &Option<TaskContext>,
    ) -> HashMap<String, String> {
        let active = self.active_camera_roles(task_context);
        self.camera_assignments
            .iter()
            .filter(|(role, _)| active.contains(role))
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect()
    }
}
