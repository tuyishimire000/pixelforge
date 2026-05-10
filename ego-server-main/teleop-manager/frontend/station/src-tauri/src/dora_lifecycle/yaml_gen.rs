//! Dataflow YAML generation from HardwareProfile.
//!
//! Generates a valid Dora dataflow YAML string by mapping the detected hardware
//! profile into node configurations. Supports both single-arm and bimanual setups.
//!
//! The generated YAML supports both single-arm and bimanual setups.
//! Production dataflows are generated at runtime — only `test_full_stack.yaml`
//! is checked in as a smoke test.

use crate::hardware::{role_to_camera_name, CameraSettings, HardwareProfile};
use serde::Serialize;
use std::collections::BTreeMap;
use std::path::Path;

// ---------------------------------------------------------------------------
// Serializable YAML structures
// ---------------------------------------------------------------------------

#[derive(Serialize)]
struct DataflowYaml {
    nodes: Vec<NodeConfig>,
}

#[derive(Serialize)]
struct NodeConfig {
    id: String,
    path: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    inputs: Option<BTreeMap<String, String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    outputs: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    env: Option<BTreeMap<String, String>>,
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/// Generate a valid Dora dataflow YAML from the hardware profile.
///
/// # Arguments
/// - `profile`: The station's hardware profile with CAN interfaces, cameras, and assignments.
/// - `operators_dir`: Absolute path to the Python operators directory (e.g., `{project}/dora/operators/python/`).
///
/// # Returns
/// A YAML string suitable for `dora start <path>`, or an error message.
///
/// All operator paths in the generated YAML are absolute to avoid CWD-dependent
/// resolution failures when dora spawns subprocesses.
pub fn generate_dataflow(
    profile: &HardwareProfile,
    operators_dir: &Path,
    recording_path: &Path,
) -> Result<String, String> {
    generate_dataflow_with_options(profile, operators_dir, recording_path, false)
}

/// Generate the dataflow YAML with explicit pyrealsense2 control.
///
/// When `use_pyrealsense` is false (default), Intel RealSense cameras use the
/// V4L2 code path with MJPG format — same as regular USB cameras. This uses
/// hardware JPEG compression on the camera chip, reducing USB bandwidth by ~10x
/// compared to raw BGR8 via pyrealsense2.
///
/// When `use_pyrealsense` is true, RealSense cameras use the pyrealsense2 SDK
/// with raw BGR8 frames. This is needed for depth stream access but requires
/// significantly more USB bandwidth.
pub fn generate_dataflow_with_options(
    profile: &HardwareProfile,
    operators_dir: &Path,
    recording_path: &Path,
    use_pyrealsense: bool,
) -> Result<String, String> {
    let is_bimanual = profile.inferred_robot_type.as_deref() == Some("bimanual");
    let mut nodes = Vec::new();

    // 1. Arm nodes (leader + follower)
    if is_bimanual {
        build_bimanual_arm_nodes(profile, operators_dir, &mut nodes)?;
    } else {
        build_single_arm_nodes(profile, operators_dir, &mut nodes)?;
    }

    // 2. Teleop controller
    build_teleop_controller(is_bimanual, operators_dir, &mut nodes);

    // 3. Camera nodes (one per assigned role)
    let camera_node_ids = build_camera_nodes(profile, operators_dir, &mut nodes, use_pyrealsense)?;

    // 4. Control node (receives camera frames for GUI preview forwarding)
    build_control_node(&camera_node_ids, operators_dir, &mut nodes);

    // 5. Recorder node
    build_recorder_node(profile, is_bimanual, &camera_node_ids, operators_dir, recording_path, &mut nodes, use_pyrealsense);

    let dataflow = DataflowYaml { nodes };
    serde_yaml_ng::to_string(&dataflow).map_err(|e| format!("YAML serialization failed: {e}"))
}

// ---------------------------------------------------------------------------
// Single-arm arm nodes
// ---------------------------------------------------------------------------

fn build_single_arm_nodes(
    profile: &HardwareProfile,
    operators_dir: &Path,
    nodes: &mut Vec<NodeConfig>,
) -> Result<(), String> {
    // Find leader and follower CAN interfaces
    let leader_can = profile
        .can_interfaces
        .iter()
        .find(|c| c.device_role.as_deref() == Some("leader"))
        .ok_or_else(|| "No CAN interface with device_role='leader' found".to_string())?;

    let follower_can = profile
        .can_interfaces
        .iter()
        .find(|c| c.device_role.as_deref() == Some("follower"))
        .ok_or_else(|| "No CAN interface with device_role='follower' found".to_string())?;

    // Leader node
    let mut leader_env = BTreeMap::new();
    leader_env.insert("LEADER_CAN_CHANNEL".into(), leader_can.name.clone());
    // TODO: Make gripper types configurable when additional arm platforms are supported.
    // Currently hardcoded to ALOHA defaults.
    leader_env.insert("LEADER_GRIPPER_TYPE".into(), "yam_teaching_handle".into());
    leader_env.insert("LEADER_RATE_HZ".into(), "60".into());

    let mut leader_inputs = BTreeMap::new();
    leader_inputs.insert("tick".into(), "dora/timer/millis/16".into());
    leader_inputs.insert("recording_status".into(), "recorder/status".into());

    nodes.push(NodeConfig {
        id: "leader".into(),
        path: operators_dir
            .join("leader_node.py")
            .to_string_lossy()
            .into(),
        inputs: Some(leader_inputs),
        outputs: Some(vec![
            "joint_state".into(),
            "gripper_state".into(),
            "button_state".into(),
            "motor_health".into(),
        ]),
        env: Some(leader_env),
    });

    // Follower node
    let mut follower_env = BTreeMap::new();
    follower_env.insert("FOLLOWER_CAN_CHANNEL".into(), follower_can.name.clone());
    // TODO: Make gripper types configurable when additional arm platforms are supported.
    follower_env.insert("FOLLOWER_GRIPPER_TYPE".into(), "crank_4310".into());
    follower_env.insert("FOLLOWER_RATE_HZ".into(), "60".into());

    let mut follower_inputs = BTreeMap::new();
    follower_inputs.insert("tick".into(), "dora/timer/millis/16".into());
    follower_inputs.insert("command".into(), "teleop_controller/command".into());
    follower_inputs.insert("recording_status".into(), "recorder/status".into());

    nodes.push(NodeConfig {
        id: "follower".into(),
        path: operators_dir
            .join("follower_node.py")
            .to_string_lossy()
            .into(),
        inputs: Some(follower_inputs),
        outputs: Some(vec!["joint_state".into(), "motor_health".into()]),
        env: Some(follower_env),
    });

    Ok(())
}

// ---------------------------------------------------------------------------
// Bimanual arm nodes
// ---------------------------------------------------------------------------

fn build_bimanual_arm_nodes(
    profile: &HardwareProfile,
    operators_dir: &Path,
    nodes: &mut Vec<NodeConfig>,
) -> Result<(), String> {
    // Find CAN interfaces by arm_role + device_role combination
    let find_can = |arm: &str, device: &str| -> Result<String, String> {
        profile
            .can_interfaces
            .iter()
            .find(|c| {
                c.arm_role.as_deref() == Some(arm) && c.device_role.as_deref() == Some(device)
            })
            .map(|c| c.name.clone())
            .ok_or_else(|| {
                format!("No CAN interface with arm_role='{arm}', device_role='{device}' found")
            })
    };

    let leader_left_can = find_can("left", "leader")?;
    let follower_left_can = find_can("left", "follower")?;
    let leader_right_can = find_can("right", "leader")?;
    let follower_right_can = find_can("right", "follower")?;

    // Stagger bimanual arm startup to avoid CAN bus contention.
    // Right-side arms wait 1s so left-side arms complete their CAN handshake
    // (two read_states() calls + 0.5s sleep) before right-side begins.
    let arm_start_delay_right = 1;

    // Helper to build a leader node
    let build_leader = |id: &str, can_channel: &str, start_delay: u32| -> NodeConfig {
        let mut env = BTreeMap::new();
        env.insert("LEADER_CAN_CHANNEL".into(), can_channel.into());
        // TODO: Make gripper types configurable when additional arm platforms are supported.
        env.insert("LEADER_GRIPPER_TYPE".into(), "yam_teaching_handle".into());
        env.insert("LEADER_RATE_HZ".into(), "60".into());
        if start_delay > 0 {
            env.insert("ARM_START_DELAY".into(), format!("{start_delay}"));
        }

        let mut inputs = BTreeMap::new();
        inputs.insert("tick".into(), "dora/timer/millis/16".into());
        inputs.insert("recording_status".into(), "recorder/status".into());

        NodeConfig {
            id: id.into(),
            path: operators_dir
                .join("leader_node.py")
                .to_string_lossy()
                .into(),
            inputs: Some(inputs),
            outputs: Some(vec![
                "joint_state".into(),
                "gripper_state".into(),
                "button_state".into(),
                "motor_health".into(),
            ]),
            env: Some(env),
        }
    };

    // Helper to build a follower node
    let build_follower =
        |id: &str, can_channel: &str, command_source: &str, start_delay: u32| -> NodeConfig {
            let mut env = BTreeMap::new();
            env.insert("FOLLOWER_CAN_CHANNEL".into(), can_channel.into());
            // TODO: Make gripper types configurable when additional arm platforms are supported.
            env.insert("FOLLOWER_GRIPPER_TYPE".into(), "crank_4310".into());
            env.insert("FOLLOWER_RATE_HZ".into(), "60".into());
            if start_delay > 0 {
                env.insert("ARM_START_DELAY".into(), format!("{start_delay}"));
            }

            let mut inputs = BTreeMap::new();
            inputs.insert("tick".into(), "dora/timer/millis/16".into());
            inputs.insert("command".into(), command_source.into());
            inputs.insert("recording_status".into(), "recorder/status".into());

            NodeConfig {
                id: id.into(),
                path: operators_dir
                    .join("follower_node.py")
                    .to_string_lossy()
                    .into(),
                inputs: Some(inputs),
                outputs: Some(vec!["joint_state".into(), "motor_health".into()]),
                env: Some(env),
            }
        };

    // Left arm pair (start immediately)
    nodes.push(build_leader("leader_left", &leader_left_can, 0));
    nodes.push(build_follower(
        "follower_left",
        &follower_left_can,
        "teleop_controller/command_left",
        0,
    ));

    // Right arm pair (staggered to avoid CAN bus contention with left pair)
    nodes.push(build_leader("leader_right", &leader_right_can, arm_start_delay_right));
    nodes.push(build_follower(
        "follower_right",
        &follower_right_can,
        "teleop_controller/command_right",
        arm_start_delay_right,
    ));

    Ok(())
}

// ---------------------------------------------------------------------------
// Teleop controller
// ---------------------------------------------------------------------------

fn build_teleop_controller(
    is_bimanual: bool,
    operators_dir: &Path,
    nodes: &mut Vec<NodeConfig>,
) {
    let mut inputs = BTreeMap::new();
    inputs.insert("tick".into(), "dora/timer/millis/16".into());

    let mut env = BTreeMap::new();
    env.insert("TELEOP_CONTROL_RATE".into(), "60".into());
    env.insert("TELEOP_ARM_JOINTS".into(), "6".into());
    env.insert("TELEOP_ENABLE_ON_START".into(), "true".into());

    let outputs;

    if is_bimanual {
        // Bimanual: inputs from both arm pairs
        inputs.insert("leader_joints_left".into(), "leader_left/joint_state".into());
        inputs.insert(
            "leader_gripper_left".into(),
            "leader_left/gripper_state".into(),
        );
        inputs.insert(
            "leader_buttons_left".into(),
            "leader_left/button_state".into(),
        );
        inputs.insert(
            "follower_joints_left".into(),
            "follower_left/joint_state".into(),
        );
        inputs.insert(
            "leader_joints_right".into(),
            "leader_right/joint_state".into(),
        );
        inputs.insert(
            "leader_gripper_right".into(),
            "leader_right/gripper_state".into(),
        );
        inputs.insert(
            "leader_buttons_right".into(),
            "leader_right/button_state".into(),
        );
        inputs.insert(
            "follower_joints_right".into(),
            "follower_right/joint_state".into(),
        );
        inputs.insert(
            "leader_health_left".into(),
            "leader_left/motor_health".into(),
        );
        inputs.insert(
            "follower_health_left".into(),
            "follower_left/motor_health".into(),
        );
        inputs.insert(
            "leader_health_right".into(),
            "leader_right/motor_health".into(),
        );
        inputs.insert(
            "follower_health_right".into(),
            "follower_right/motor_health".into(),
        );

        env.insert("TELEOP_BIMANUAL".into(), "true".into());

        outputs = vec![
            "command_left".into(),
            "command_right".into(),
            "command_combined".into(),
            "state_combined".into(),
            "status".into(),
        ];
    } else {
        // Single arm: inputs from one leader + one follower
        inputs.insert("leader_joints".into(), "leader/joint_state".into());
        inputs.insert("leader_gripper".into(), "leader/gripper_state".into());
        inputs.insert("leader_buttons".into(), "leader/button_state".into());
        inputs.insert("follower_joints".into(), "follower/joint_state".into());
        inputs.insert("leader_health".into(), "leader/motor_health".into());
        inputs.insert("follower_health".into(), "follower/motor_health".into());

        outputs = vec!["command".into(), "status".into()];
    }

    inputs.insert("teleop_control".into(), "control/teleop_control".into());

    nodes.push(NodeConfig {
        id: "teleop_controller".into(),
        path: operators_dir
            .join("teleop_controller.py")
            .to_string_lossy()
            .into(),
        inputs: Some(inputs),
        outputs: Some(outputs),
        env: Some(env),
    });
}

// ---------------------------------------------------------------------------
// Camera nodes
// ---------------------------------------------------------------------------

/// Build camera nodes from profile assignments. Returns the list of
/// (camera_node_id, role_name) tuples for wiring into the recorder.
fn build_camera_nodes(
    profile: &HardwareProfile,
    operators_dir: &Path,
    nodes: &mut Vec<NodeConfig>,
    use_pyrealsense: bool,
) -> Result<Vec<(String, String)>, String> {
    let mut camera_node_ids = Vec::new();

    // Sort by role name for deterministic output
    let mut assignments: Vec<_> = profile.camera_assignments.iter().collect();
    assignments.sort_by_key(|(role, _)| (*role).clone());

    // Track camera index to stagger startup of ALL cameras (not just
    // RealSense). Concurrent V4L2 opens cause USB bandwidth contention —
    // a 2s gap per camera lets each firmware handshake complete before the
    // next camera starts.
    let mut camera_index: u32 = 0;

    for (role, device_id) in &assignments {
        // Camera name: role without "cam_" prefix
        // e.g., role "cam_left_wrist" -> "left_wrist"
        let camera_name = role_to_camera_name(role);
        // Node ID: "camera_" + camera_name
        // e.g., "cam_left_wrist" -> "camera_left_wrist"
        let node_id = format!("camera_{camera_name}");

        // Resolve device_path from cameras by device_id
        let camera = profile
            .cameras
            .iter()
            .find(|c| &c.device_id == *device_id)
            .ok_or_else(|| {
                format!(
                    "Camera with device_id '{}' not found for role '{}'",
                    device_id, role
                )
            })?;

        // Use pyrealsense2 SDK only when explicitly enabled AND camera is Intel.
        // When off (default), RealSense cameras use V4L2 with MJPG — hardware
        // JPEG compression on the camera chip uses ~10x less USB bandwidth.
        let is_intel = camera.vendor_id == "8086";
        let is_realsense = use_pyrealsense && is_intel;

        // Apply camera_settings if available, otherwise use sensible defaults.
        // For pyrealsense2 mode without explicit settings, cap at 640×480@30fps
        // to avoid saturating USB 3.0 bandwidth (BGR8 at 1080p@30fps = ~177 MB/s).
        // In V4L2 mode, MJPG compression makes higher resolutions feasible.
        let (width, height, fps) = match profile.camera_settings.get(*device_id) {
            Some(settings) => (settings.width, settings.height, settings.fps),
            None if is_realsense => (
                camera.max_width.min(640),
                camera.max_height.min(480),
                camera.max_fps.min(30),
            ),
            None => (camera.max_width, camera.max_height, camera.max_fps),
        };

        let mut env = BTreeMap::new();
        env.insert("CAMERA_NAME".into(), camera_name.into());
        // Re-resolve device path at YAML generation time to handle USB
        // re-enumeration (driver reset, suspend/resume, cable swap) that
        // changes /dev/videoN assignments after the last hardware scan.
        let resolved_path = crate::hardware::camera::resolve_device_path(&camera.device_id)
            .unwrap_or_else(|| camera.device_path.clone());
        env.insert("CAMERA_DEVICE".into(), resolved_path);
        env.insert("CAMERA_DEVICE_ID".into(), camera.device_id.clone());
        env.insert("CAMERA_WIDTH".into(), width.to_string());
        env.insert("CAMERA_HEIGHT".into(), height.to_string());
        env.insert("CAMERA_FPS".into(), fps.to_string());
        env.insert(
            "CAMERA_USE_REALSENSE".into(),
            if is_realsense { "true" } else { "false" }.into(),
        );
        env.insert("CAMERA_JPEG_QUALITY".into(), "85".into());

        // Pass serial number so each RealSense node opens a specific device,
        // preventing EBUSY races when multiple cameras start concurrently.
        // Prefer realsense_serial (from pyrealsense2 SDK) over serial (USB
        // descriptor) — they differ on D435 and other RealSense models.
        if is_realsense {
            if let Some(serial) = camera.realsense_serial.as_ref().or(camera.serial.as_ref()) {
                env.insert("CAMERA_REALSENSE_SERIAL".into(), serial.clone());
            }
        }

        // Stagger startup for ALL cameras (not just RealSense): each
        // successive camera waits an additional 2s before opening its
        // V4L2 device to avoid concurrent USB enumeration that saturates
        // controller bandwidth.
        if camera_index > 0 {
            env.insert(
                "CAMERA_START_DELAY".into(),
                format!("{}", camera_index * 2),
            );
        }
        camera_index += 1;

        let mut inputs = BTreeMap::new();
        inputs.insert("tick".into(), "dora/timer/millis/33".into());
        inputs.insert("recording_status".into(), "recorder/status".into());

        nodes.push(NodeConfig {
            id: node_id.clone(),
            path: operators_dir
                .join("camera_node.py")
                .to_string_lossy()
                .into(),
            inputs: Some(inputs),
            outputs: Some(vec!["frame".into(), "status".into()]),
            env: Some(env),
        });

        camera_node_ids.push((node_id, role.to_string()));
    }

    Ok(camera_node_ids)
}

// ---------------------------------------------------------------------------
// Control node
// ---------------------------------------------------------------------------

fn build_control_node(
    camera_node_ids: &[(String, String)],
    operators_dir: &Path,
    nodes: &mut Vec<NodeConfig>,
) {
    let mut inputs = BTreeMap::new();
    inputs.insert("tick".into(), "dora/timer/millis/100".into());
    inputs.insert("recording_status".into(), "recorder/status".into());
    inputs.insert("teleop_status".into(), "teleop_controller/status".into());

    // Wire camera frame inputs so control_node can forward them to GUI via IPC.
    // Input IDs match the camera node IDs (e.g. "camera_left_wrist"), which the
    // control_node.py handles via `input_id.startswith("camera_")`.
    for (camera_node_id, _role) in camera_node_ids {
        inputs.insert(
            camera_node_id.clone(),
            format!("{camera_node_id}/frame"),
        );
        // Wire camera health status for reconnection state forwarding
        inputs.insert(
            format!("{camera_node_id}_status"),
            format!("{camera_node_id}/status"),
        );
    }

    let mut env = BTreeMap::new();
    env.insert(
        "CONTROL_SOCKET_PATH".into(),
        "/tmp/dora_teleop_control.sock".into(),
    );

    nodes.push(NodeConfig {
        id: "control".into(),
        path: operators_dir
            .join("control_node.py")
            .to_string_lossy()
            .into(),
        inputs: Some(inputs),
        outputs: Some(vec![
            "control".into(),
            "teleop_control".into(),
            "gui_status".into(),
        ]),
        env: Some(env),
    });
}

// ---------------------------------------------------------------------------
// Recorder node
// ---------------------------------------------------------------------------

fn build_recorder_node(
    profile: &HardwareProfile,
    is_bimanual: bool,
    camera_node_ids: &[(String, String)],
    operators_dir: &Path,
    recording_path: &Path,
    nodes: &mut Vec<NodeConfig>,
    use_pyrealsense: bool,
) {
    let mut inputs = BTreeMap::new();
    inputs.insert("control".into(), "control/control".into());

    if is_bimanual {
        // Bimanual: combined state and command from teleop_controller
        inputs.insert(
            "follower_joints".into(),
            "teleop_controller/state_combined".into(),
        );
        inputs.insert(
            "command".into(),
            "teleop_controller/command_combined".into(),
        );
    } else {
        // Single arm: direct from follower and teleop_controller
        inputs.insert("follower_joints".into(), "follower/joint_state".into());
        inputs.insert("command".into(), "teleop_controller/command".into());
    }

    // Wire camera inputs: {camera_node_id}: {camera_node_id}/frame
    for (camera_node_id, _role) in camera_node_ids {
        inputs.insert(
            camera_node_id.clone(),
            format!("{camera_node_id}/frame"),
        );
    }

    let mut env = BTreeMap::new();
    let default_task = if is_bimanual {
        "bimanual teleoperation demonstration"
    } else {
        "teleoperation demonstration"
    };
    env.insert("RECORDER_DEFAULT_TASK".into(), default_task.into());
    env.insert(
        "RECORDER_BIMANUAL".into(),
        if is_bimanual { "true" } else { "false" }.into(),
    );
    env.insert("RECORDER_FPS".into(), "30".into());

    // Always inject the Tauri-resolved recording path so the recorder node
    // uses the same directory regardless of dora's CWD or env state.
    env.insert(
        "RECORDER_DATASET_ROOT".into(),
        recording_path.to_string_lossy().into_owned(),
    );

    // Build camera resolutions JSON: {camera_name: [height, width]}
    // Uses camera_settings when available, falls back to camera max values.
    // Must match the resolution caps applied in build_camera_nodes above.
    let mut resolutions = serde_json::Map::new();
    for (_camera_node_id, role) in camera_node_ids {
        let camera_name = role_to_camera_name(role);

        if let Some(device_id) = profile.camera_assignments.get(role) {
            let is_rs = use_pyrealsense && profile
                .cameras
                .iter()
                .find(|c| &c.device_id == device_id)
                .map(|c| c.vendor_id == "8086")
                .unwrap_or(false);
            let (height, width) = match profile.camera_settings.get(device_id) {
                Some(settings) => (settings.height, settings.width),
                None => {
                    // Fall back to camera's max values, capped for RealSense
                    profile
                        .cameras
                        .iter()
                        .find(|c| &c.device_id == device_id)
                        .map(|c| {
                            if is_rs {
                                (c.max_height.min(480), c.max_width.min(640))
                            } else {
                                (c.max_height, c.max_width)
                            }
                        })
                        .unwrap_or((480, 640))
                }
            };
            resolutions.insert(
                camera_name.to_string(),
                serde_json::json!([height, width]),
            );
        }
    }
    if !resolutions.is_empty() {
        env.insert(
            "RECORDER_CAMERA_RESOLUTIONS".into(),
            serde_json::Value::Object(resolutions).to_string(),
        );
    }

    nodes.push(NodeConfig {
        id: "recorder".into(),
        path: operators_dir
            .join("recorder_node.py")
            .to_string_lossy()
            .into(),
        inputs: Some(inputs),
        outputs: Some(vec!["status".into()]),
        env: Some(env),
    });
}

