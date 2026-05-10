# Phase 4: Dora Dataflow Lifecycle - Research

**Researched:** 2026-02-09
**Domain:** Hardware detection, YAML generation, process lifecycle management, Dora CLI orchestration
**Confidence:** HIGH (codebase analysis) / MEDIUM (Dora CLI patterns) / MEDIUM (system-level hardware detection)

## Summary

Phase 4 transforms the Tauri station app from a passive consumer of an externally-started Dora dataflow into the active orchestrator that discovers hardware, generates the correct dataflow YAML, starts/stops the Dora process, and monitors its health. This is a significant architectural evolution.

The codebase already has solid foundations: existing dataflow YAML templates (`teleop_recording.yaml`, `teleop_recording_bimanual.yaml`) define the node graph patterns, the IPC client (`ipc_client.rs`) already handles Unix socket connection with auto-reconnect, and `setup.sh` contains proven shell patterns for CAN detection (`ip -br link show type can`) and camera enumeration (`v4l2-ctl --device=/dev/videoX --info`).

The core challenge is translating bash-based hardware detection and manual `dora up && dora start` invocations into Rust-side Tauri commands with proper privilege escalation (`pkexec` for CAN setup), process lifecycle management (spawn/monitor/kill `dora` processes), and a step-by-step startup UX that reports progress to the frontend.

**Primary recommendation:** Use `tokio::process::Command` directly (not tauri-plugin-shell) to spawn `dora` CLI processes from Rust, detect hardware by reading `/sys/class/net/` and `/dev/video*` + calling `v4l2-ctl`, generate YAML by templating from the existing dataflow patterns, and surface progress through Tauri events (`dora:startup_progress`).

## Standard Stack

### Core (Already in Cargo.toml)
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| tokio | 1 | Async subprocess spawning and monitoring | Already used, `tokio::process::Command` is the standard async subprocess API |
| serde + serde_json | 1 | YAML data structures (serialize to YAML via serde_yaml) | Already used for IPC protocol |
| tauri | 2 | Frontend events, commands, state management | Already used |
| tokio-util | 0.7 | CancellationToken for clean process shutdown | Already used |
| sysinfo | 0.33 | RAM monitoring for recording health | Already used for disk_usage |

### New Dependencies
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| serde_yaml | 0.9 | Serialize Rust structs to Dora YAML dataflow format | YAML generation -- serialize node graph to file |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| serde_yaml | Hand-rolled YAML strings | serde_yaml is type-safe, handles edge cases (escaping, quoting) -- hand-rolled is error-prone |
| tokio::process::Command | tauri-plugin-shell | Shell plugin adds unnecessary JS-side API surface; we only need Rust-side subprocess management. tokio::process is simpler and already available |
| Reading /sys/class/net | netlink crate | Overkill; reading sysfs is simpler and proven in setup.sh. CAN detection is a one-shot operation |

**Installation:**
```bash
cd station/src-tauri && cargo add serde_yaml@0.9
```

## Architecture Patterns

### Recommended Module Structure
```
station/src-tauri/src/
  dora_lifecycle/
    mod.rs            # Re-exports
    hardware.rs       # CAN + camera detection
    yaml_gen.rs       # Dataflow YAML generation
    process.rs        # Dora daemon/dataflow process management
    startup.rs        # Orchestrated multi-step startup sequence
  commands.rs         # New Tauri commands (detect_hardware, start_session, stop_session)
  state.rs            # Extended with DoraProcessState, HardwareConfig
```

### Pattern 1: Hardware Detection as Rust Structs

**What:** Detect CAN interfaces and cameras, return typed structs to frontend
**When to use:** On app launch and before session start
**Example:**
```rust
// hardware.rs
#[derive(Debug, Clone, Serialize)]
pub struct CanInterface {
    pub name: String,       // "can0", "can1", etc.
    pub state: String,      // "UP", "DOWN", "UNKNOWN"
    pub bitrate: Option<u32>,
}

#[derive(Debug, Clone, Serialize)]
pub struct CameraDevice {
    pub device_path: String,   // "/dev/video0"
    pub card_name: String,     // "USB Camera: P40A"
    pub is_realsense: bool,
    pub capabilities: Vec<String>,  // "Video Capture", etc.
}

#[derive(Debug, Clone, Serialize)]
pub struct HardwareProfile {
    pub can_interfaces: Vec<CanInterface>,
    pub cameras: Vec<CameraDevice>,
    pub arm_count: u32,          // 1 or 2 (derived from CAN count)
    pub is_bimanual: bool,       // arm_count >= 2
    pub realsense_count: u32,
}

/// Detect CAN by listing /sys/class/net/can* directories
pub async fn detect_can_interfaces() -> Vec<CanInterface> {
    let mut interfaces = Vec::new();
    let net_dir = std::path::Path::new("/sys/class/net");
    if let Ok(entries) = std::fs::read_dir(net_dir) {
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().to_string();
            if name.starts_with("can") {
                // Read operstate from /sys/class/net/canX/operstate
                let state_path = net_dir.join(&name).join("operstate");
                let state = std::fs::read_to_string(&state_path)
                    .map(|s| s.trim().to_uppercase())
                    .unwrap_or_else(|_| "UNKNOWN".to_string());
                interfaces.push(CanInterface {
                    name,
                    state,
                    bitrate: None,
                });
            }
        }
    }
    interfaces.sort_by(|a, b| a.name.cmp(&b.name));
    interfaces
}

/// Detect cameras via /dev/video* + v4l2-ctl
pub async fn detect_cameras() -> Vec<CameraDevice> {
    // 1. List /dev/video* files
    // 2. For each, run v4l2-ctl --device=/dev/videoX --info
    // 3. Parse "Card type:" line and "Video Capture" capability
    // 4. Also check for RealSense via rs-enumerate-devices or pyrealsense2
}
```

### Pattern 2: CAN Setup with pkexec Privilege Escalation

**What:** Bring CAN interfaces UP with correct bitrate, using pkexec for privilege escalation
**When to use:** During session startup, before Dora launch
**Example:**
```rust
// hardware.rs
pub async fn setup_can_interface(iface: &str, bitrate: u32) -> Result<(), String> {
    // Step 1: Check if already UP
    let state = get_can_state(iface).await?;
    if state == "UP" {
        return Ok(());
    }

    // Step 2: Use pkexec for privilege escalation
    // pkexec ip link set can0 up type can bitrate 1000000
    let output = tokio::process::Command::new("pkexec")
        .args(["ip", "link", "set", iface, "up", "type", "can", "bitrate", &bitrate.to_string()])
        .output()
        .await
        .map_err(|e| format!("Failed to run pkexec: {e}"))?;

    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        return Err(format!("pkexec failed: {stderr}"));
    }
    Ok(())
}
```

### Pattern 3: YAML Generation from Hardware Profile + Task Spec

**What:** Generate a valid Dora dataflow YAML from detected hardware and task spec
**When to use:** After hardware detection, before Dora launch
**Example:**
```rust
// yaml_gen.rs
use serde::Serialize;

#[derive(Serialize)]
struct DataflowYaml {
    nodes: Vec<NodeConfig>,
}

#[derive(Serialize)]
struct NodeConfig {
    id: String,
    path: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    inputs: Option<std::collections::BTreeMap<String, String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    outputs: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    env: Option<std::collections::BTreeMap<String, String>>,
}

pub fn generate_dataflow(
    hardware: &HardwareProfile,
    cameras: &[CameraMapping],  // Which camera is wrist, env1, env2, etc.
    bimanual: bool,
    dataset_root: &str,
) -> String {
    // Build nodes list based on hardware:
    // 1. Leader/follower arms (1 or 2 pairs based on arm_count)
    // 2. Teleop controller (single-arm or bimanual mode)
    // 3. Camera nodes (one per camera mapping)
    // 4. Control node (always present)
    // 5. Recorder node (always present, cameras list derived from mappings)
    let yaml = DataflowYaml { nodes };
    serde_yaml::to_string(&yaml).unwrap()
}
```

### Pattern 4: Dora Process Lifecycle Management

**What:** Start dora daemon + dataflow as child processes, monitor health, clean shutdown
**When to use:** Session start/stop lifecycle
**Example:**
```rust
// process.rs
use tokio::process::{Child, Command};

pub struct DoraProcess {
    daemon_child: Option<Child>,
    dataflow_name: Option<String>,
    cancel: CancellationToken,
}

impl DoraProcess {
    /// Kill stale dora processes from previous sessions
    pub async fn cleanup_stale() -> Result<(), String> {
        // Run: dora destroy
        let _ = Command::new("dora")
            .arg("destroy")
            .output()
            .await;
        // Also check for orphaned processes
        // pkill -f "dora-daemon" (as fallback)
        Ok(())
    }

    /// Start dora daemon
    pub async fn start_daemon() -> Result<Child, String> {
        let child = Command::new("dora")
            .arg("up")
            .kill_on_drop(true)
            .spawn()
            .map_err(|e| format!("Failed to start dora daemon: {e}"))?;
        // Wait briefly for daemon to be ready
        tokio::time::sleep(Duration::from_secs(2)).await;
        Ok(child)
    }

    /// Start a dataflow from YAML path
    pub async fn start_dataflow(yaml_path: &str, name: &str) -> Result<(), String> {
        let output = Command::new("dora")
            .args(["start", yaml_path, "--name", name, "--detach"])
            .output()
            .await
            .map_err(|e| format!("Failed to start dataflow: {e}"))?;
        if !output.status.success() {
            let stderr = String::from_utf8_lossy(&output.stderr);
            return Err(format!("Dataflow start failed: {stderr}"));
        }
        Ok(())
    }

    /// Stop a running dataflow
    pub async fn stop_dataflow(name: &str) -> Result<(), String> {
        let output = Command::new("dora")
            .args(["stop", "--name", name])
            .output()
            .await
            .map_err(|e| format!("Failed to stop dataflow: {e}"))?;
        // Ignore errors (dataflow may already be stopped)
        Ok(())
    }
}
```

### Pattern 5: Multi-Step Startup Sequence with Progress Events

**What:** Orchestrate CAN setup, camera discovery, Dora launch, and IPC connection with step-by-step progress
**When to use:** When operator clicks "Start Session"
**Example:**
```rust
// startup.rs
#[derive(Clone, Serialize)]
pub struct StartupProgress {
    pub step: String,           // "can_setup", "camera_discovery", "dora_launch", "ipc_connect"
    pub status: String,         // "in_progress", "success", "failed"
    pub message: String,
    pub progress: f32,          // 0.0 - 1.0
}

pub async fn run_startup_sequence(
    app_handle: &tauri::AppHandle,
    hardware: &HardwareProfile,
    yaml_path: &str,
) -> Result<(), String> {
    // Step 1: CAN setup (25%)
    emit_progress(app_handle, "can_setup", "in_progress", "Setting up CAN interfaces...", 0.0);
    for iface in &hardware.can_interfaces {
        setup_can_interface(&iface.name, 1_000_000).await?;
    }
    emit_progress(app_handle, "can_setup", "success", "CAN interfaces ready", 0.25);

    // Step 2: Camera discovery (50%)
    emit_progress(app_handle, "camera_discovery", "in_progress", "Detecting cameras...", 0.25);
    let cameras = detect_cameras().await;
    emit_progress(app_handle, "camera_discovery", "success",
        &format!("{} cameras detected", cameras.len()), 0.50);

    // Step 3: Cleanup stale + launch Dora (75%)
    emit_progress(app_handle, "dora_launch", "in_progress", "Cleaning up stale processes...", 0.50);
    DoraProcess::cleanup_stale().await?;
    emit_progress(app_handle, "dora_launch", "in_progress", "Starting Dora daemon...", 0.55);
    DoraProcess::start_daemon().await?;
    emit_progress(app_handle, "dora_launch", "in_progress", "Starting dataflow...", 0.65);
    DoraProcess::start_dataflow(yaml_path, "teleop").await?;
    emit_progress(app_handle, "dora_launch", "success", "Dora dataflow running", 0.75);

    // Step 4: IPC connection (100%)
    emit_progress(app_handle, "ipc_connect", "in_progress", "Connecting to dataflow...", 0.75);
    // Send Connect command to IPC client (existing logic)
    // Wait for connection status to become "connected" (with timeout)
    emit_progress(app_handle, "ipc_connect", "success", "Connected", 1.0);

    Ok(())
}

fn emit_progress(app_handle: &tauri::AppHandle, step: &str, status: &str, message: &str, progress: f32) {
    let _ = app_handle.emit("dora:startup_progress", StartupProgress {
        step: step.to_string(),
        status: status.to_string(),
        message: message.to_string(),
        progress,
    });
}
```

### Anti-Patterns to Avoid
- **Embedding dora-rs as a library:** Do NOT try to embed dora-coordinator or dora-daemon as Rust library dependencies. The dora CLI is the stable interface; the internal APIs are not designed for embedding and change frequently.
- **Hardcoding device paths:** Do NOT hardcode `/dev/video0`, `/dev/video2`, etc. Always detect at runtime. USB enumeration order changes on reboot.
- **Blocking the main thread during startup:** Do NOT run CAN setup or process spawning synchronously. Use `tokio::spawn` and report progress via events.
- **Spawning `dora up` without cleanup:** Always run `dora destroy` first to clean up stale processes from crashed sessions.
- **Generating YAML with string concatenation:** Use serde_yaml serialization. String concatenation leads to broken YAML from special characters, incorrect indentation, etc.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| YAML serialization | Manual string formatting | `serde_yaml` crate | Type-safe, handles escaping, validates structure |
| Process health monitoring | Custom PID tracking | `tokio::process::Child::try_wait()` | Handles zombie reaping, exit codes, cross-platform |
| CAN interface detection | Custom /proc parsing | Read `/sys/class/net/canX/operstate` + `ip -br link show type can` | Kernel sysfs is the stable API |
| Camera enumeration | Scan /dev/video* only | `v4l2-ctl --info` subprocess call | Filters non-capture devices (many /dev/video* are metadata-only) |
| RealSense detection | Manual USB enumeration | `rs-enumerate-devices` (if available) or skip | RealSense SDK handles device pairing |
| Privilege escalation | Custom sudo wrapper | `pkexec` | Standard polkit mechanism, shows proper auth dialog |

**Key insight:** Hardware detection in Linux is best done via sysfs (/sys/) for passive queries and CLI tools (`v4l2-ctl`, `ip`) for active queries. Avoid linking against v4l2 or netlink libraries directly -- subprocess calls to standard Linux tools are simpler, more portable, and match the patterns already proven in `dora/setup.sh`.

## Common Pitfalls

### Pitfall 1: /dev/video* Device Number Instability
**What goes wrong:** USB cameras get different /dev/video numbers on each reboot depending on USB enumeration order
**Why it happens:** Linux assigns device numbers sequentially as devices are detected during boot
**How to avoid:** Use udev rules with stable identifiers (serial numbers) to create symlinks like `/dev/camera_wrist`, OR detect cameras by card name / serial at runtime and map them
**Warning signs:** Camera feeds swapping between sessions, "wrong camera" in wrist view

### Pitfall 2: CAN Interface Not Ready After pkexec
**What goes wrong:** `pkexec ip link set canX up` returns success but the interface isn't actually ready for ~100ms
**Why it happens:** Kernel CAN driver initialization is asynchronous
**How to avoid:** After `pkexec` succeeds, poll `/sys/class/net/canX/operstate` until it reads "up" (with 2s timeout)
**Warning signs:** First few CAN frames after startup are lost

### Pitfall 3: Stale Dora Processes from Crashed Sessions
**What goes wrong:** A crash left dora-daemon and operator processes running; new session can't start or gets mixed state
**Why it happens:** Dora daemon runs as a separate process; if the Tauri app crashes, the daemon stays alive
**How to avoid:** Run `dora destroy` on startup before launching new session. Also check for orphaned Python processes matching operator patterns.
**Warning signs:** "Address already in use" errors, Unix socket `/tmp/dora_teleop_control.sock` already exists

### Pitfall 4: `dora start` Blocks When Daemon Isn't Running
**What goes wrong:** Running `dora start dataflow.yaml` without first running `dora up` causes `dora start` to hang or fail silently
**Why it happens:** `dora start` connects to the coordinator (started by `dora up`); if coordinator isn't running, it fails
**How to avoid:** Always run `dora up` first, wait 1-2 seconds, then run `dora start`. Verify with `dora check` that coordinator is alive.
**Warning signs:** Session startup hangs at "Starting dataflow" step

### Pitfall 5: Unix Socket Collision
**What goes wrong:** The control node's Unix socket path (`/tmp/dora_teleop_control.sock`) from a previous session still exists
**Why it happens:** Socket file is not automatically cleaned up if the process is killed
**How to avoid:** The control node already handles this (removes stale socket on bind). But ensure the app doesn't try to connect before the new socket is ready.
**Warning signs:** IPC connection succeeds immediately to the OLD socket from a dead process, then drops

### Pitfall 6: RAM Monitoring False Alarms
**What goes wrong:** System RAM crosses 85% warning threshold due to other processes, not recording
**Why it happens:** RAM monitoring measures system-wide, not process-specific
**How to avoid:** Monitor DORA process group RSS specifically using sysinfo, not just total system memory. Or track the recording-specific memory from the recorder_node status (memory_mb field already exists).
**Warning signs:** Persistent RAM warnings even when not recording

### Pitfall 7: YAML Path Resolution
**What goes wrong:** Generated YAML has relative paths to operator scripts that don't resolve from the YAML file's location
**Why it happens:** Dora resolves `path:` relative to the YAML file's directory, not CWD
**How to avoid:** Generate the YAML file in a known location (e.g., inside the dora/dataflows/ directory or use absolute paths). The existing templates use `../operators/python/` which resolves correctly from `dora/dataflows/`.
**Warning signs:** "No such file or directory" errors from dora for operator scripts

## Code Examples

### CAN Detection via sysfs (proven pattern from setup.sh)
```rust
// Source: dora/setup.sh lines 400-423 (translated to Rust)
use std::path::Path;

pub async fn detect_can_interfaces() -> Vec<CanInterface> {
    let mut interfaces = Vec::new();
    let net_dir = Path::new("/sys/class/net");

    if let Ok(entries) = std::fs::read_dir(net_dir) {
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().to_string();
            if !name.starts_with("can") {
                continue;
            }
            // Check type by reading /sys/class/net/canX/type
            // CAN devices have type 280 (ARPHRD_CAN)
            let type_path = net_dir.join(&name).join("type");
            let is_can = std::fs::read_to_string(&type_path)
                .map(|s| s.trim() == "280")
                .unwrap_or(false);
            if !is_can {
                continue;
            }
            // Read operational state
            let state_path = net_dir.join(&name).join("operstate");
            let state = std::fs::read_to_string(&state_path)
                .map(|s| s.trim().to_uppercase())
                .unwrap_or_else(|_| "UNKNOWN".to_string());

            interfaces.push(CanInterface { name, state, bitrate: None });
        }
    }
    interfaces.sort_by(|a, b| a.name.cmp(&b.name));
    interfaces
}
```

### Camera Detection via v4l2-ctl subprocess
```rust
// Source: dora/setup.sh lines 458-476 (translated to Rust)
use tokio::process::Command;

pub async fn detect_cameras() -> Vec<CameraDevice> {
    let mut cameras = Vec::new();

    // List /dev/video* devices
    let dev_dir = Path::new("/dev");
    if let Ok(entries) = std::fs::read_dir(dev_dir) {
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().to_string();
            if !name.starts_with("video") {
                continue;
            }
            let device_path = format!("/dev/{}", name);

            // Run v4l2-ctl --device=/dev/videoX --info
            let output = Command::new("v4l2-ctl")
                .args(["--device", &device_path, "--info"])
                .output()
                .await;

            if let Ok(output) = output {
                if output.status.success() {
                    let info = String::from_utf8_lossy(&output.stdout);
                    // Check for "Video Capture" capability
                    if !info.contains("Video Capture") {
                        continue;
                    }
                    // Extract card name
                    let card_name = info.lines()
                        .find(|l| l.contains("Card type"))
                        .map(|l| l.split(':').nth(1).unwrap_or("").trim().to_string())
                        .unwrap_or_else(|| "Unknown".to_string());

                    cameras.push(CameraDevice {
                        device_path,
                        card_name,
                        is_realsense: false,  // Detected separately
                        capabilities: vec!["Video Capture".to_string()],
                    });
                }
            }
        }
    }
    cameras.sort_by(|a, b| a.device_path.cmp(&b.device_path));
    cameras
}
```

### YAML Generation Using serde_yaml
```rust
// Source: Derived from existing dora/dataflows/teleop_recording.yaml structure
use serde::Serialize;
use std::collections::BTreeMap;

#[derive(Serialize)]
struct DataflowYaml {
    nodes: Vec<NodeDef>,
}

#[derive(Serialize)]
struct NodeDef {
    id: String,
    path: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    inputs: Option<BTreeMap<String, String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    outputs: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    env: Option<BTreeMap<String, String>>,
}

pub fn generate_single_arm_dataflow(
    can_leader: &str,
    can_follower: &str,
    cameras: &[(String, String, bool)],  // (name, device, is_realsense)
    operators_path: &str,                 // "../operators/python"
) -> String {
    let mut nodes = Vec::new();

    // Leader node
    nodes.push(NodeDef {
        id: "leader".into(),
        path: format!("{}/leader_node.py", operators_path),
        inputs: Some(btree!("tick" => "dora/timer/millis/16")),
        outputs: Some(vec!["joint_state".into(), "gripper_state".into(), "button_state".into()]),
        env: Some(btree!(
            "LEADER_CAN_CHANNEL" => can_leader,
            "LEADER_GRIPPER_TYPE" => "yam_teaching_handle",
            "LEADER_RATE_HZ" => "60"
        )),
    });

    // Follower node
    nodes.push(NodeDef {
        id: "follower".into(),
        path: format!("{}/follower_node.py", operators_path),
        inputs: Some(btree!(
            "tick" => "dora/timer/millis/16",
            "command" => "teleop_controller/command"
        )),
        outputs: Some(vec!["joint_state".into()]),
        env: Some(btree!(
            "FOLLOWER_CAN_CHANNEL" => can_follower,
            "FOLLOWER_GRIPPER_TYPE" => "crank_4310",
            "FOLLOWER_RATE_HZ" => "60"
        )),
    });

    // ... (teleop_controller, camera nodes, control node, recorder node)

    let df = DataflowYaml { nodes };
    serde_yaml::to_string(&df).unwrap()
}
```

### Dora Process Health Monitoring
```rust
// Source: tokio::process::Child API + existing CancellationToken pattern from ipc_client.rs
pub async fn monitor_dora_health(
    app_handle: tauri::AppHandle,
    app_state: Arc<AppState>,
    cancel: CancellationToken,
) {
    let mut interval = tokio::time::interval(Duration::from_secs(5));

    loop {
        tokio::select! {
            _ = interval.tick() => {
                // Check if dora daemon is still running
                let check_output = Command::new("dora")
                    .arg("list")
                    .output()
                    .await;

                match check_output {
                    Ok(output) if output.status.success() => {
                        // Dora is running, parse output for dataflow status
                        let stdout = String::from_utf8_lossy(&output.stdout);
                        let running = stdout.lines().any(|l| l.contains("teleop"));
                        if !running {
                            // Dataflow crashed but daemon still up
                            app_state.set_dora_health("dataflow_crashed");
                            let _ = app_handle.emit("dora:health", "dataflow_crashed");
                        }
                    }
                    _ => {
                        // Dora daemon is down
                        app_state.set_dora_health("daemon_down");
                        let _ = app_handle.emit("dora:health", "daemon_down");
                    }
                }
            }
            _ = cancel.cancelled() => break,
        }
    }
}
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Manual `dora up && dora start` in terminal | App-managed startup sequence | Phase 4 | Operator never touches terminal |
| Hardcoded dataflow YAML | Generated from hardware detection | Phase 4 | Supports variable hardware configs |
| External CAN setup (setup.sh) | In-app CAN setup with pkexec | Phase 4 | Single-click session start |
| Assume Dora is already running | App owns Dora lifecycle | Phase 4 | No orphaned processes |

**Deprecated/outdated:**
- Pre-existing `dora/dataflows/generated/teleop_recording_generated.yaml` is deprecated. The Tauri station will generate its own YAML fresh each time.
- The pattern of requiring operators to run terminal commands before using the app is eliminated.

## Mapping: Success Criteria to Architecture

| Success Criterion | Implementation Approach |
|---|---|
| SC1: CAN + camera detection, CAN up via pkexec | `hardware.rs` - detect_can_interfaces(), detect_cameras(), setup_can_interface(). ARM count derived from CAN count (2 CAN = single-arm, 4 CAN = bimanual). Camera roles assigned by user in UI. |
| SC2: Valid Dora YAML from hardware + task spec | `yaml_gen.rs` - Template-based generation matching existing teleop_recording.yaml / bimanual.yaml patterns. Task spec determines bimanual flag and camera requirements. |
| SC3: Start/stop Dora from app, step-by-step progress | `startup.rs` + `process.rs` - run_startup_sequence() emits progress events. Frontend renders step-by-step progress UI. |
| SC4: Health monitoring + stale cleanup | `process.rs` - cleanup_stale() runs on launch. monitor_dora_health() polls `dora list` periodically. Frontend shows health status. |
| SC5: Recording metadata (episode stats, RAM, no-drop, SaveResult) | Partially exists in recorder_node.py (memory_mb, frame_count, duration_secs). Needs: episode stats (min/max/mean/std per dimension) via Rust recorder, RAM threshold warning at 85%, and SaveResult confirmation with frame count/duration returned from finalize(). |

## CAN-to-Arm Mapping Convention

From the existing dataflow YAMLs, the established convention is:

**Single-arm:**
- CAN0 = Follower arm
- CAN1 = Leader arm

**Bimanual:**
- CAN0 = Follower Left
- CAN1 = Leader Left
- CAN2 = Follower Right
- CAN3 = Leader Right

**Detection logic:**
- 2 CAN interfaces (can0, can1) -> single-arm
- 4 CAN interfaces (can0-can3) -> bimanual
- Other counts -> error or user confirmation needed

**Confidence:** HIGH (verified from teleop_recording.yaml line 29-30, teleop_recording_bimanual.yaml lines 6-10)

## Dora CLI Sequence for Session Lifecycle

```
Startup:
  1. dora destroy          # Clean up stale processes (always safe, no-op if nothing running)
  2. sleep 1               # Wait for cleanup
  3. dora up               # Start coordinator + daemon
  4. sleep 1-2             # Wait for daemon readiness
  5. dora start <yaml>     # Start the dataflow (--name teleop --detach)
  6. dora check            # Verify coordinator and daemon are healthy (optional)
  7. [IPC connect]         # Connect to /tmp/dora_teleop_control.sock

Shutdown:
  1. [IPC disconnect]      # Disconnect from socket
  2. dora stop --name teleop  # Stop the dataflow (--grace-duration 5)
  3. dora destroy          # Tear down daemon + coordinator

Health check (periodic):
  1. dora list             # Check if dataflow "teleop" is still running
```

**Confidence:** MEDIUM (Verified CLI commands from official docs; the `--name` and `--detach` flags need runtime verification as they were documented but not tested)

## Recording Metadata Enhancements (SC5)

The existing `recorder_node.py` already reports:
- `frame_count`, `duration_secs`, `memory_mb`, `state_count`, `action_count`, `encoding_progress`
- These flow through control_node.py -> IPC -> Tauri -> frontend

What's NEW for SC5:
1. **Episode stats (min/max/mean/std per dimension):** The Rust `teleop_recorder` library likely computes these during finalization. Need to verify and surface via the EpisodeMetadata return from `session.finalize()`.
2. **RAM monitoring at 85% threshold:** Use sysinfo crate (already a dependency) to check system RAM, OR use the `memory_mb` field from recorder status and compare against a threshold.
3. **No-drop video guarantee:** The Rust recorder already uses a separate encoding thread. Need to verify frame drop detection and add a warning when frames are missed.
4. **SaveResult confirmation:** The `session.finalize()` already returns `EpisodeMetadata` with `frame_count` and `duration_secs`. Need to propagate this back through IPC to the frontend as a confirmation.

**Confidence:** MEDIUM (Rust recorder internals not fully inspected; episode stats capability needs verification)

## Open Questions

1. **`dora start --detach` flag:**
   - What we know: The `--detach` flag is documented in the CLI reference
   - What's unclear: Whether `dora start` blocks until all nodes are initialized, or returns immediately. The `--attach` option suggests `--detach` is the default or an explicit opt-out.
   - Recommendation: Test `dora start` behavior at runtime; may need to poll `dora list` for dataflow readiness

2. **Camera role assignment UI:**
   - What we know: Cameras are detected by device path + card name
   - What's unclear: How to present camera assignment (wrist vs env) to the operator -- automatic (by card name pattern) or manual (UI picker)?
   - Recommendation: Auto-assign by convention (RealSense = wrist, USB = env), with manual override available

3. **Dora daemon location on PATH:**
   - What we know: `dora` CLI is installed to `~/.cargo/bin/` per setup.sh
   - What's unclear: Whether the Tauri app's process inherits the PATH modification, especially when launched from a desktop shortcut
   - Recommendation: Use absolute path to dora binary (detect via `which dora` at app startup, or fallback to `~/.cargo/bin/dora`)

4. **Episode stats from Rust recorder:**
   - What we know: `session.finalize()` returns `EpisodeMetadata` with `frame_count`, `duration_secs`, `task`, `timestamp`
   - What's unclear: Whether it also returns per-dimension statistics (min/max/mean/std)
   - Recommendation: Inspect Rust recorder source. If not available, compute from the saved parquet file post-finalization.

5. **Generated YAML location:**
   - What we know: Existing generated YAML lives at `dora/dataflows/generated/`
   - What's unclear: Best location for app-generated YAML (user's app data dir vs project dir?)
   - Recommendation: Write to Tauri's app data dir (e.g., `~/.local/share/com.teleop.station/dataflows/session.yaml`). This avoids writing to the git-tracked project directory.

## Sources

### Primary (HIGH confidence)
- Codebase analysis: `dora/dataflows/teleop_recording.yaml`, `teleop_recording_bimanual.yaml` (node graph structure)
- Codebase analysis: `station/src-tauri/src/ipc_client.rs`, `state.rs`, `lib.rs` (existing architecture)
- Codebase analysis: `dora/setup.sh` (CAN detection + camera detection patterns)
- Codebase analysis: `dora/operators/python/recorder_node.py` (recording lifecycle)
- Codebase analysis: `dora/operators/python/camera_node.py` (camera configuration)
- Codebase analysis: `dora/schemas/types.py` (Arrow schemas, data dimensions)

### Secondary (MEDIUM confidence)
- [dora-rs CLI documentation](https://dora-rs.ai/docs/api/cli/) - CLI commands and options
- [dora-rs Dataflow Configuration](https://dora-rs.ai/docs/api/dataflow-config/) - YAML schema
- [tokio::process::Command docs](https://docs.rs/tokio/latest/tokio/process/struct.Command.html) - Subprocess API
- [Tauri v2 Shell Plugin](https://v2.tauri.app/plugin/shell/) - Alternative to tokio::process (not recommended)
- [Linux SocketCAN Kernel docs](https://www.kernel.org/doc/html/latest/networking/can.html) - CAN sysfs interface
- [serde_yaml crate](https://crates.io/crates/serde_yaml) - YAML serialization

### Tertiary (LOW confidence)
- dora-rs `--name` and `--detach` flags for `dora start` (documented but not runtime-tested)
- Rust teleop_recorder episode stats capability (not inspected in this research)

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH - All libraries verified via existing Cargo.toml + crates.io
- Architecture: HIGH - Patterns derived directly from existing codebase (YAML templates, IPC client, setup.sh)
- Hardware detection: HIGH - Patterns proven in setup.sh, translated to Rust equivalents
- Dora CLI lifecycle: MEDIUM - CLI docs verified but runtime behavior of `--name`/`--detach` not tested
- Recording metadata: MEDIUM - Existing recorder_node.py analyzed but Rust recorder internals not fully inspected
- Pitfalls: HIGH - Derived from real-world Linux hardware issues + existing codebase patterns

**Research date:** 2026-02-09
**Valid until:** 2026-03-09 (stable domain -- CAN/V4L2/Dora CLI rarely change)
