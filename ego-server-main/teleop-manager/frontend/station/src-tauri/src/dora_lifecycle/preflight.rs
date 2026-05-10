//! Pre-flight validation checks before starting a Dora session.
//!
//! Validates hardware readiness (CAN interfaces, cameras), task selection,
//! YAML generation, dora binary availability, and system resources (disk, RAM).
//! Returns a list of checks with critical/warning classification and fix hints.

use crate::hardware::HardwareProfile;
use crate::task_context::TaskContext;
use serde::Serialize;
use std::path::Path;

use super::{process, yaml_gen};

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/// Result of a single pre-flight validation check.
#[derive(Debug, Clone, Serialize)]
pub struct PreflightCheck {
    /// Unique identifier for this check (e.g. "can_interfaces", "cameras").
    pub id: String,
    /// Human-readable label (e.g. "CAN Interfaces").
    pub label: String,
    /// Current status of this check.
    pub status: PreflightStatus,
    /// Whether failure of this check should prevent session start.
    pub is_critical: bool,
    /// Human-readable hint for how to fix the issue (if status is Warning/Failed).
    pub fix_hint: Option<String>,
    /// Machine-readable action identifier (e.g. "enable_can:can0", "navigate:hardware_setup").
    pub fix_action: Option<String>,
}

/// Status of a pre-flight check.
#[derive(Debug, Clone, Serialize)]
#[serde(tag = "type", content = "message", rename_all = "snake_case")]
pub enum PreflightStatus {
    /// Check is in progress.
    Checking,
    /// Check passed successfully.
    Passed,
    /// Check passed with a non-blocking warning.
    Warning(String),
    /// Check failed -- blocks session start if is_critical is true.
    Failed(String),
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/// Run all pre-flight checks and return the results.
///
/// Checks are run sequentially and all results are collected (we do not
/// short-circuit on failure so the user sees all issues at once).
///
/// When `session_running` is true, the active CAN probe is skipped because
/// sending raw CAN frames while the teleop controller is commanding motors
/// at 60 Hz causes visible arm jolts.
pub async fn run_preflight_checks(
    profile: &HardwareProfile,
    task_context: &Option<TaskContext>,
    operators_dir: &Path,
    recording_path: &Path,
    session_running: bool,
) -> Vec<PreflightCheck> {
    let mut checks = Vec::new();

    // Critical: CAN interfaces up
    checks.push(check_can_interfaces(profile));

    // Critical: Motors respond on CAN bus (skip active probe during session)
    if session_running {
        // While a session is running the teleop controller owns the CAN bus.
        // Sending probe frames would cause arm jolts, so auto-pass.
        checks.push(PreflightCheck {
            id: "arm_reachability".into(),
            label: "Arm Reachability".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        });
    } else {
        checks.push(check_arm_reachability(profile));
    }

    // Critical: Cameras accessible
    checks.push(check_cameras(profile, task_context));

    // Critical: Task selected
    checks.push(check_task_selected(task_context));

    // Critical: YAML generation (filter profile to task-active assignments,
    // matching what session.rs does before calling generate_dataflow)
    {
        let mut preflight_profile = profile.clone();
        preflight_profile.camera_assignments =
            profile.active_camera_assignments(task_context);
        let use_pyrealsense = task_context.as_ref().map_or(false, |ctx| ctx.use_pyrealsense);
        checks.push(check_yaml_generation(&preflight_profile, operators_dir, recording_path, use_pyrealsense));
    }

    // Critical: Dora binary found
    checks.push(check_dora_binary());

    // Critical: uv binary found (needed to run Python operators)
    checks.push(check_uv_binary());

    // Warning: Disk space
    checks.push(check_disk_space());

    // Warning: RAM usage
    checks.push(check_ram_usage());

    // Warning: Unassigned camera slots
    checks.push(check_unassigned_cameras(profile));

    // Warning: Multiple RealSense cameras on same USB bus
    checks.push(check_usb_bus_sharing(profile, task_context));

    checks
}

// ---------------------------------------------------------------------------
// Individual checks
// ---------------------------------------------------------------------------

/// Check that all CAN interfaces referenced by the hardware profile are up.
fn check_can_interfaces(profile: &HardwareProfile) -> PreflightCheck {
    // Camera-only stations (no CAN) auto-pass
    if profile.can_interfaces.is_empty() {
        return PreflightCheck {
            id: "can_interfaces".into(),
            label: "CAN Interfaces".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        };
    }

    let down_interfaces: Vec<&str> = profile
        .can_interfaces
        .iter()
        .filter(|c| c.state != "up")
        .map(|c| c.name.as_str())
        .collect();

    if down_interfaces.is_empty() {
        PreflightCheck {
            id: "can_interfaces".into(),
            label: "CAN Interfaces".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        }
    } else {
        let names = down_interfaces.join(", ");
        PreflightCheck {
            id: "can_interfaces".into(),
            label: "CAN Interfaces".into(),
            status: PreflightStatus::Failed(format!(
                "Interface(s) not up: {names}"
            )),
            is_critical: true,
            fix_hint: Some(format!("Bring up {names}")),
            fix_action: Some(format!("enable_can:{}", down_interfaces[0])),
        }
    }
}

/// Check that motors actually respond on CAN bus interfaces.
///
/// Goes beyond `check_can_interfaces` (which only verifies the OS-level
/// interface is "up") by probing for real motor responses:
///
/// 1. **Passive check**: reads CAN controller state via `ip`. If BUS-OFF or
///    ERROR-PASSIVE, the arm is unreachable without sending anything.
/// 2. **Active probe**: for ERROR-ACTIVE interfaces, sends a CAN frame and
///    checks whether any device ACKs at the CAN protocol level.
///
/// Probes run in parallel (one thread per interface) to minimize latency.
fn check_arm_reachability(profile: &HardwareProfile) -> PreflightCheck {
    use crate::hardware::can;

    // Auto-pass for camera-only stations
    if profile.can_interfaces.is_empty() {
        return PreflightCheck {
            id: "arm_reachability".into(),
            label: "Arm Reachability".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        };
    }

    // Only probe interfaces that are "up" — down ones are caught by check_can_interfaces
    let up_interfaces: Vec<_> = profile
        .can_interfaces
        .iter()
        .filter(|c| c.state == "up")
        .collect();

    if up_interfaces.is_empty() {
        return PreflightCheck {
            id: "arm_reachability".into(),
            label: "Arm Reachability".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        };
    }

    // Probe all up interfaces in parallel to minimize wall-clock time
    let mut unreachable: Vec<String> = Vec::new();
    let mut probe_errors: Vec<String> = Vec::new();

    std::thread::scope(|s| {
        let handles: Vec<_> = up_interfaces
            .iter()
            .map(|iface| {
                let name = &iface.name;
                s.spawn(move || {
                    // Passive check first (no CAN traffic, no risk of bus-off)
                    if let Some(detail) = can::get_can_bus_detail(name) {
                        match detail.state.as_str() {
                            "BUS-OFF" | "STOPPED" | "ERROR-PASSIVE" => {
                                return (name.clone(), can::CanProbeResult::NoDevice);
                            }
                            _ => {} // ERROR-ACTIVE / ERROR-WARNING → active probe
                        }
                    }

                    // Active probe: send CAN frame, wait for response or error
                    let result = can::probe_can_bus(name, 50);
                    (name.clone(), result)
                })
            })
            .collect();

        for handle in handles {
            if let Ok((name, result)) = handle.join() {
                match result {
                    can::CanProbeResult::MotorDetected => {}
                    can::CanProbeResult::NoDevice => unreachable.push(name),
                    can::CanProbeResult::ProbeError(e) => {
                        probe_errors.push(format!("{name}: {e}"));
                    }
                }
            }
        }
    });

    if !unreachable.is_empty() {
        let names = unreachable.join(", ");
        PreflightCheck {
            id: "arm_reachability".into(),
            label: "Arm Reachability".into(),
            status: PreflightStatus::Failed(format!("No motor response on {names}")),
            is_critical: true,
            fix_hint: Some(
                "Check that arms are powered on and CAN cables are connected".into(),
            ),
            fix_action: None,
        }
    } else if !probe_errors.is_empty() {
        PreflightCheck {
            id: "arm_reachability".into(),
            label: "Arm Reachability".into(),
            status: PreflightStatus::Warning(format!(
                "Could not probe: {}",
                probe_errors.join("; ")
            )),
            is_critical: false,
            fix_hint: None,
            fix_action: None,
        }
    } else {
        PreflightCheck {
            id: "arm_reachability".into(),
            label: "Arm Reachability".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        }
    }
}

/// Check that all assigned cameras have accessible device paths.
fn check_cameras(profile: &HardwareProfile, task_context: &Option<TaskContext>) -> PreflightCheck {
    let required_roles = profile.active_camera_roles(task_context);
    let active_assignments = profile.active_camera_assignments(task_context);

    if required_roles.is_empty() {
        return PreflightCheck {
            id: "cameras".into(),
            label: "Cameras Accessible".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        };
    }

    let missing_roles: Vec<String> = required_roles
        .iter()
        .filter(|role| !active_assignments.contains_key(*role))
        .cloned()
        .collect();

    if !missing_roles.is_empty() {
        return PreflightCheck {
            id: "cameras".into(),
            label: "Cameras Accessible".into(),
            status: PreflightStatus::Failed(format!(
                "Required camera role(s) unassigned: {}",
                missing_roles.join(", ")
            )),
            is_critical: true,
            fix_hint: Some("Assign all required camera roles in hardware setup".into()),
            fix_action: Some("navigate:hardware_setup".into()),
        };
    }

    let mut missing = Vec::new();
    for role in &required_roles {
        let Some(device_id) = active_assignments.get(role) else {
            continue;
        };
        let camera = profile.cameras.iter().find(|c| &c.device_id == device_id);
        match camera {
            Some(cam) => {
                if !Path::new(&cam.device_path).exists() {
                    missing.push(format!("{role} ({device_id})"));
                }
            }
            None => {
                missing.push(format!("{role} ({device_id})"));
            }
        }
    }

    if missing.is_empty() {
        PreflightCheck {
            id: "cameras".into(),
            label: "Cameras Accessible".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        }
    } else {
        PreflightCheck {
            id: "cameras".into(),
            label: "Cameras Accessible".into(),
            status: PreflightStatus::Failed(format!(
                "Camera(s) not accessible: {}",
                missing.join(", ")
            )),
            is_critical: true,
            fix_hint: Some("Reconnect camera or update assignment".into()),
            fix_action: Some("navigate:hardware_setup".into()),
        }
    }
}

/// Check that a task has been selected.
fn check_task_selected(task_context: &Option<TaskContext>) -> PreflightCheck {
    match task_context {
        Some(_) => PreflightCheck {
            id: "task_selected".into(),
            label: "Task Selected".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        },
        None => PreflightCheck {
            id: "task_selected".into(),
            label: "Task Selected".into(),
            status: PreflightStatus::Failed("No task selected".into()),
            is_critical: true,
            fix_hint: Some("Select a task from the task list".into()),
            fix_action: Some("navigate:task_list".into()),
        },
    }
}

/// Check that YAML generation succeeds with the current hardware profile.
fn check_yaml_generation(profile: &HardwareProfile, operators_dir: &Path, recording_path: &Path, use_pyrealsense: bool) -> PreflightCheck {
    match yaml_gen::generate_dataflow_with_options(profile, operators_dir, recording_path, use_pyrealsense) {
        Ok(_) => PreflightCheck {
            id: "yaml_generation".into(),
            label: "Dataflow YAML".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        },
        Err(e) => PreflightCheck {
            id: "yaml_generation".into(),
            label: "Dataflow YAML".into(),
            status: PreflightStatus::Failed(e),
            is_critical: true,
            fix_hint: Some("Review hardware configuration".into()),
            fix_action: Some("navigate:hardware_setup".into()),
        },
    }
}

/// Check that the dora binary is available on the system.
fn check_dora_binary() -> PreflightCheck {
    match process::resolve_dora_binary() {
        Ok(_) => PreflightCheck {
            id: "dora_binary".into(),
            label: "Dora CLI".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        },
        Err(e) => PreflightCheck {
            id: "dora_binary".into(),
            label: "Dora CLI".into(),
            status: PreflightStatus::Failed(e),
            is_critical: true,
            fix_hint: Some("Install Dora CLI: cargo install dora-cli".into()),
            fix_action: None,
        },
    }
}

/// Check that the uv binary is available on the system.
///
/// Required because the dora coordinator uses `uv run` to spawn Python operators
/// with the correct virtual environment.
fn check_uv_binary() -> PreflightCheck {
    match process::resolve_uv_binary() {
        Ok(_) => PreflightCheck {
            id: "uv_binary".into(),
            label: "uv (Python)".into(),
            status: PreflightStatus::Passed,
            is_critical: true,
            fix_hint: None,
            fix_action: None,
        },
        Err(e) => PreflightCheck {
            id: "uv_binary".into(),
            label: "uv (Python)".into(),
            status: PreflightStatus::Failed(e),
            is_critical: true,
            fix_hint: Some(
                "Install uv: curl -LsSf https://astral.sh/uv/install.sh | sh".into(),
            ),
            fix_action: None,
        },
    }
}

/// Check available disk space on the recording path mount.
fn check_disk_space() -> PreflightCheck {
    use sysinfo::Disks;

    let recording_path = std::env::var("RECORDER_DATASET_ROOT")
        .unwrap_or_else(|_| "/".to_string());
    let recording_path = Path::new(&recording_path);

    let disks = Disks::new_with_refreshed_list();

    // Find the disk that contains the recording path (longest mount point match)
    let mut best_match: Option<&sysinfo::Disk> = None;
    let mut best_len = 0;

    for disk in disks.list() {
        let mount = disk.mount_point();
        if recording_path.starts_with(mount) {
            let mount_len = mount.to_string_lossy().len();
            if mount_len > best_len {
                best_match = Some(disk);
                best_len = mount_len;
            }
        }
    }

    match best_match {
        Some(disk) => {
            let free_gb = disk.available_space() as f64 / 1_073_741_824.0;
            if free_gb < 10.0 {
                PreflightCheck {
                    id: "disk_space".into(),
                    label: "Disk Space".into(),
                    status: PreflightStatus::Warning(format!(
                        "Low disk space: {free_gb:.1} GB free"
                    )),
                    is_critical: false,
                    fix_hint: Some("Free up disk space or change recording path".into()),
                    fix_action: None,
                }
            } else {
                PreflightCheck {
                    id: "disk_space".into(),
                    label: "Disk Space".into(),
                    status: PreflightStatus::Passed,
                    is_critical: false,
                    fix_hint: None,
                    fix_action: None,
                }
            }
        }
        None => PreflightCheck {
            id: "disk_space".into(),
            label: "Disk Space".into(),
            status: PreflightStatus::Warning("Could not determine disk space".into()),
            is_critical: false,
            fix_hint: None,
            fix_action: None,
        },
    }
}

/// Check system RAM usage.
fn check_ram_usage() -> PreflightCheck {
    use sysinfo::{MemoryRefreshKind, RefreshKind, System};

    let sys = System::new_with_specifics(
        RefreshKind::nothing().with_memory(MemoryRefreshKind::everything()),
    );

    let total = sys.total_memory();
    let used = sys.used_memory();

    if total == 0 {
        return PreflightCheck {
            id: "ram_usage".into(),
            label: "RAM Usage".into(),
            status: PreflightStatus::Warning("Could not determine RAM usage".into()),
            is_critical: false,
            fix_hint: None,
            fix_action: None,
        };
    }

    let usage_pct = (used as f64 / total as f64) * 100.0;

    if usage_pct > 80.0 {
        PreflightCheck {
            id: "ram_usage".into(),
            label: "RAM Usage".into(),
            status: PreflightStatus::Warning(format!(
                "High RAM usage: {usage_pct:.0}% ({:.1} GB / {:.1} GB)",
                used as f64 / 1_073_741_824.0,
                total as f64 / 1_073_741_824.0,
            )),
            is_critical: false,
            fix_hint: Some("Close unused applications to free memory".into()),
            fix_action: None,
        }
    } else {
        PreflightCheck {
            id: "ram_usage".into(),
            label: "RAM Usage".into(),
            status: PreflightStatus::Passed,
            is_critical: false,
            fix_hint: None,
            fix_action: None,
        }
    }
}

/// Check for displayable cameras detected but not assigned to any role.
///
/// Only considers cameras with displayable formats (MJPEG/YUYV) — phantom
/// V4L2 metadata nodes (depth, IR) are excluded so they don't produce
/// confusing "unassigned" warnings.
fn check_unassigned_cameras(profile: &HardwareProfile) -> PreflightCheck {
    let assigned_ids: std::collections::HashSet<&str> = profile
        .camera_assignments
        .values()
        .map(|id| id.as_str())
        .collect();

    let unassigned: Vec<&str> = profile
        .cameras
        .iter()
        .filter(|c| c.has_displayable_format && !assigned_ids.contains(c.device_id.as_str()))
        .map(|c| c.name.as_str())
        .collect();

    if unassigned.is_empty() {
        PreflightCheck {
            id: "unassigned_cameras".into(),
            label: "Camera Assignments".into(),
            status: PreflightStatus::Passed,
            is_critical: false,
            fix_hint: None,
            fix_action: None,
        }
    } else {
        PreflightCheck {
            id: "unassigned_cameras".into(),
            label: "Camera Assignments".into(),
            status: PreflightStatus::Warning(format!(
                "Detected cameras not in use: {}",
                unassigned.join(", ")
            )),
            is_critical: false,
            fix_hint: Some("These cameras won't be included in recordings".into()),
            fix_action: Some("navigate:hardware_setup".into()),
        }
    }
}

/// Detect when multiple RealSense cameras assigned to active roles share the
/// same USB bus (root controller). Cameras on the same bus contend for ~400 MB/s
/// of USB 3.0 bandwidth, causing dropped frames or failed pipeline starts.
///
/// USB port paths look like "3-1.2:1.0" — the number before the hyphen is the
/// bus ID. Two cameras with the same bus ID share a root controller.
fn check_usb_bus_sharing(
    profile: &HardwareProfile,
    task_context: &Option<TaskContext>,
) -> PreflightCheck {
    let active = profile.active_camera_assignments(task_context);

    // Collect (bus_id, camera_name) for assigned RealSense cameras
    let mut bus_cameras: std::collections::HashMap<&str, Vec<&str>> =
        std::collections::HashMap::new();

    for (_role, device_id) in &active {
        if let Some(cam) = profile.cameras.iter().find(|c| &c.device_id == device_id) {
            if cam.vendor_id != "8086" {
                continue; // Not RealSense
            }
            // Extract bus ID: everything before the first '-' in usb_port_path.
            // Skip cameras with empty port paths (udev didn't provide one).
            if let Some(bus) = cam.usb_port_path.split('-').next().filter(|b| !b.is_empty()) {
                bus_cameras
                    .entry(bus)
                    .or_default()
                    .push(cam.name.as_str());
            }
        }
    }

    let shared: Vec<String> = bus_cameras
        .into_iter()
        .filter(|(_, cams)| cams.len() > 1)
        .map(|(bus, cams)| format!("bus {bus}: {}", cams.join(", ")))
        .collect();

    if shared.is_empty() {
        PreflightCheck {
            id: "usb_bandwidth".into(),
            label: "USB Bandwidth".into(),
            status: PreflightStatus::Passed,
            is_critical: false,
            fix_hint: None,
            fix_action: None,
        }
    } else {
        PreflightCheck {
            id: "usb_bandwidth".into(),
            label: "USB Bandwidth".into(),
            status: PreflightStatus::Warning(format!(
                "RealSense cameras sharing a USB controller: {}",
                shared.join("; ")
            )),
            is_critical: false,
            fix_hint: Some(
                "Move cameras to separate USB controllers to avoid bandwidth contention. \
                 Run 'lsusb -t' to see the controller layout."
                    .into(),
            ),
            fix_action: None,
        }
    }
}
