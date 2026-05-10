//! Session orchestration: multi-step start/stop with progress event emission.
//!
//! `start_session()` generates YAML, cleans up stale processes, starts daemon
//! and dataflow, connects the IPC client, and emits progress events at each step.
//! `stop_session()` disconnects IPC, stops dataflow, destroys daemon, and cleans up.

use crate::hardware::role_to_camera_name;
use crate::state::{AppState, IpcCommand};
use serde::Serialize;
use std::sync::Arc;
use tauri::{AppHandle, Emitter};

use super::{process, rpc, yaml_gen, DoraSessionState};

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/// Progress event payload emitted during session start/stop.
#[derive(Debug, Clone, Serialize)]
pub struct SessionProgress {
    /// Step identifier (e.g. "generating_yaml", "starting_daemon").
    pub step: String,
    /// Status: "in_progress", "complete", "failed".
    pub status: String,
    /// Optional descriptive message.
    pub message: Option<String>,
    /// Error message if status is "failed".
    pub error: Option<String>,
}

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const DATAFLOW_NAME: &str = "teleop_session";
const CONTROL_SOCKET_PATH: &str = "/tmp/dora_teleop_control.sock";

// ---------------------------------------------------------------------------
// Session start
// ---------------------------------------------------------------------------

/// Start a Dora session with multi-step progress emission.
///
/// Steps:
/// 1. Generate dataflow YAML from hardware profile
/// 2. Clean up stale processes and start daemon
/// 3. Start the dataflow
/// 4. Connect IPC client to the control socket
/// 5. Emit ready event
///
/// On any step failure, emits that step as failed, transitions session state
/// to Idle, and returns Err.
pub async fn start_session(
    app_handle: &AppHandle,
    app_state: &Arc<AppState>,
) -> Result<(), String> {
    // Stop any running camera previews to release V4L2 devices.
    // Dora camera nodes need exclusive access.
    {
        let had_previews = !app_state.preview_threads.lock().is_empty();
        let state = Arc::clone(app_state);
        let _ = tokio::task::spawn_blocking(move || {
            crate::hardware::preview::stop_all_previews(&state.preview_threads, &state.preview_frames);
        })
        .await;

        // V4L2 TOCTOU: after stopping previews, wait for device handles to
        // fully release before Dora camera nodes try to open them. 2s is needed
        // for RealSense cameras where the kernel must release both V4L2 handles
        // AND the USB device layer before pyrealsense2 can claim the device.
        if had_previews {
            log::info!("Waiting 2s for V4L2 device handles to release");
            tokio::time::sleep(std::time::Duration::from_millis(2000)).await;
        }
    }

    // Get hardware profile and task context
    let profile = app_state.get_hardware_profile();
    let task_context = app_state.task_context.lock().clone();

    // Filter camera assignments to only active roles (excludes stale assignments)
    let mut session_profile = profile.clone();
    session_profile.camera_assignments = profile.active_camera_assignments(&task_context);

    // Resolve directories
    let project_root = derive_project_root();
    let dora_project_dir = project_root.join("backend/products/station/dora");
    let operators_dir = dora_project_dir.join("operators/python");

    // Resolve dora binary
    let dora_bin = process::resolve_dora_binary()?;
    let env = process::build_dora_env(&project_root);

    // Update session state to Starting
    app_state.set_session_state(DoraSessionState::Starting {
        step: "generating_yaml".into(),
    });

    // --- Step 1: Generate YAML ---
    emit_progress(app_handle, "generating_yaml", "in_progress", None, None);

    let use_pyrealsense = task_context.as_ref().map_or(false, |ctx| ctx.use_pyrealsense);
    let yaml_content = match yaml_gen::generate_dataflow_with_options(&session_profile, &operators_dir, &app_state.recording_path, use_pyrealsense) {
        Ok(yaml) => yaml,
        Err(e) => {
            emit_progress(
                app_handle,
                "generating_yaml",
                "failed",
                None,
                Some(&e),
            );
            app_state.set_session_state(DoraSessionState::Idle);
            return Err(format!("YAML generation failed: {e}"));
        }
    };

    // Store generated YAML for "View dataflow" feature
    {
        let mut yaml_guard = app_state.session_yaml.lock();
        *yaml_guard = Some(yaml_content.clone());
    }

    emit_progress(app_handle, "generating_yaml", "complete", None, None);

    // Emit expected camera names so the frontend can detect missing cameras.
    // Camera names are derived from role keys: "cam_left_wrist" -> "left_wrist".
    {
        let expected_cameras: Vec<String> = session_profile
            .camera_assignments
            .keys()
            .map(|role| role_to_camera_name(role).to_string())
            .collect();
        let _ = app_handle.emit(
            "dora:expected_cameras",
            serde_json::json!({ "cameras": expected_cameras }),
        );
    }

    // --- Step 1b: Pre-sync Python venv ---
    // Run `uv sync` once so the .venv is up to date before the dataflow starts.
    // Combined with UV_NO_SYNC=1 in the dora env (set in build_dora_env), this
    // prevents concurrent `uv run` invocations from contending on .venv/.lock
    // which causes camera nodes to hang ("Waiting to acquire exclusive lock").
    {
        let uv_bin = process::resolve_uv_binary()
            .unwrap_or_else(|_| std::path::PathBuf::from("uv"));
        log::info!("Pre-syncing Python venv in {}", dora_project_dir.display());
        let sync_result = tokio::process::Command::new(&uv_bin)
            .arg("sync")
            .current_dir(&dora_project_dir)
            .envs(&env)
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::piped())
            .status()
            .await;
        match sync_result {
            Ok(status) if status.success() => {
                log::info!("uv sync completed successfully");
            }
            Ok(status) => {
                log::warn!("uv sync exited with status {status} — operators may still work");
            }
            Err(e) => {
                log::warn!("uv sync failed to run: {e} — operators may still work");
            }
        }
    }

    // --- Step 2: Start daemon ---
    app_state.set_session_state(DoraSessionState::Starting {
        step: "starting_daemon".into(),
    });
    emit_progress(app_handle, "starting_daemon", "in_progress", None, None);

    // Kill any orphaned processes from previous sessions
    process::kill_orphan_processes().await;

    if let Err(e) = process::start_daemon(&dora_bin, &env).await {
        emit_progress(
            app_handle,
            "starting_daemon",
            "failed",
            None,
            Some(&e),
        );
        app_state.set_session_state(DoraSessionState::Idle);
        return Err(format!("Failed to start daemon: {e}"));
    }

    emit_progress(app_handle, "starting_daemon", "complete", None, None);

    // --- Step 3: Start dataflow ---
    app_state.set_session_state(DoraSessionState::Starting {
        step: "starting_dataflow".into(),
    });
    emit_progress(
        app_handle,
        "starting_dataflow",
        "in_progress",
        None,
        None,
    );

    if let Err(e) =
        rpc::start_dataflow(&yaml_content, DATAFLOW_NAME, &dora_project_dir).await
    {
        emit_progress(
            app_handle,
            "starting_dataflow",
            "failed",
            None,
            Some(&e),
        );
        // Try to destroy coordinator since dataflow failed to start
        rpc::destroy().await.ok();
        app_state.set_session_state(DoraSessionState::Idle);
        return Err(format!("Failed to start dataflow: {e}"));
    }

    emit_progress(app_handle, "starting_dataflow", "complete", None, None);

    // --- Step 3b: Emit hardware initialization info ---
    // The arm and camera nodes are now starting inside the dataflow. Emit
    // informational progress events describing the staggered init plan so
    // the user knows what's happening while we wait for IPC.
    {
        let is_bimanual = session_profile.inferred_robot_type.as_deref() == Some("bimanual");
        let arm_msg = if is_bimanual {
            "Bimanual — left pair first, right pair staggered +1s"
        } else {
            "Leader + follower initializing"
        };
        emit_progress(
            app_handle,
            "initializing_arms",
            "in_progress",
            Some(arm_msg),
            None,
        );

        // Count RealSense cameras to describe stagger
        let rs_count = session_profile
            .camera_assignments
            .keys()
            .filter_map(|role| {
                session_profile
                    .camera_assignments
                    .get(role)
                    .and_then(|dev_id| {
                        session_profile
                            .cameras
                            .iter()
                            .find(|c| &c.device_id == dev_id)
                    })
            })
            .filter(|c| c.vendor_id == "8086")
            .count();
        let total_cams = session_profile.camera_assignments.len();

        let cam_msg = if rs_count > 1 && use_pyrealsense {
            format!("{rs_count} RealSense cameras staggered 2s apart (pyrealsense2)")
        } else if rs_count > 0 && !use_pyrealsense {
            format!("{total_cams} camera(s) initializing (V4L2 mode)")
        } else if rs_count == 1 && use_pyrealsense && total_cams > 1 {
            format!("1 RealSense (pyrealsense2) + {} USB camera(s)", total_cams - 1)
        } else if rs_count == 1 && use_pyrealsense {
            "1 RealSense camera initializing (pyrealsense2)".to_string()
        } else if total_cams > 0 {
            format!("{total_cams} camera(s) initializing")
        } else {
            "No cameras assigned".to_string()
        };
        emit_progress(
            app_handle,
            "initializing_cameras",
            "in_progress",
            Some(&cam_msg),
            None,
        );
    }

    // --- Step 4: Connect IPC client ---
    app_state.set_session_state(DoraSessionState::Starting {
        step: "connecting".into(),
    });
    emit_progress(app_handle, "connecting", "in_progress", None, None);

    {
        // Clone the sender out of the mutex before awaiting to avoid holding
        // a parking_lot::MutexGuard across an await point (not Send).
        let tx_opt = app_state.ipc_tx.lock().clone();
        if let Some(tx) = tx_opt {
            if let Err(e) = tx
                .send(IpcCommand::Connect(CONTROL_SOCKET_PATH.to_string()))
                .await
            {
                emit_progress(
                    app_handle,
                    "connecting",
                    "failed",
                    None,
                    Some(&format!("Failed to send connect command: {e}")),
                );
                // Don't abort session for IPC connect failure -- the dataflow is running
                log::warn!("IPC connect command failed: {e}");
            }
        } else {
            log::warn!("IPC sender not initialized, skipping connect");
        }
    }

    // Poll IPC connection status before transitioning to Running (up to 10s)
    {
        let mut connected = false;
        for _ in 0..100 {
            tokio::time::sleep(std::time::Duration::from_millis(100)).await;
            let status = app_state.status.lock().connection_status.clone();
            if status == "connected" {
                connected = true;
                break;
            }
        }
        if !connected {
            log::warn!("IPC connection not confirmed after 10s — transitioning to Running anyway");
        }
    }

    // Mark hardware init steps complete now that IPC is up
    emit_progress(app_handle, "initializing_arms", "complete", None, None);
    emit_progress(app_handle, "initializing_cameras", "complete", None, None);
    emit_progress(app_handle, "connecting", "complete", None, None);

    // --- Step 5: Ready ---
    let started_at = chrono::Utc::now().to_rfc3339();
    let session_id = uuid::Uuid::new_v4().to_string();
    log::info!("Dora session started with session_id={session_id}");
    app_state.set_session_state(DoraSessionState::Running {
        name: DATAFLOW_NAME.into(),
        started_at,
        session_id,
    });

    // Write PID file for crash recovery
    let pid_file = app_state.app_data_dir.join("dora_session.pid");
    if let Err(e) = std::fs::write(&pid_file, std::process::id().to_string()) {
        log::warn!("Failed to write PID file: {e}");
    }

    emit_progress(app_handle, "ready", "complete", None, None);

    // Also store task context info in the YAML env if task is selected
    if let Some(ref ctx) = task_context {
        log::info!(
            "Session started with task: {} (collection: {})",
            ctx.task_description,
            ctx.collection_id
        );
    }

    Ok(())
}

// ---------------------------------------------------------------------------
// Session stop
// ---------------------------------------------------------------------------

/// Stop a running Dora session with progress emission.
///
/// Steps:
/// 1. Transition to Stopping state
/// 2. Disconnect IPC client
/// 3. Graceful dataflow stop (gives arms time to return home)
/// 4. Destroy coordinator via RPC (cleanup daemon)
/// 5. Kill orphans as safety net
/// 6. Clean up session dir and stored YAML
/// 7. Transition to Idle
pub async fn stop_session(
    app_handle: &AppHandle,
    app_state: &Arc<AppState>,
) -> Result<(), String> {
    // Update state to Stopping
    app_state.set_session_state(DoraSessionState::Stopping);
    emit_progress(app_handle, "stopping", "in_progress", None, None);

    // 1. Disconnect IPC client
    {
        let tx_opt = app_state.ipc_tx.lock().clone();
        if let Some(tx) = tx_opt {
            let _ = tx.send(IpcCommand::Disconnect).await;
        }
    }

    // 2. Graceful dataflow stop — gives nodes time to return arms home
    //    grace=10s covers the 8s MAX_RETURN_TIME + margin.
    //    request_timeout=15s > grace so the RPC doesn't time out first.
    emit_progress(
        app_handle,
        "returning_home",
        "in_progress",
        Some("Returning arms to home position"),
        None,
    );
    match rpc::stop_dataflow_by_name(
        DATAFLOW_NAME,
        std::time::Duration::from_secs(10),
        std::time::Duration::from_secs(15),
    )
    .await
    {
        Ok(()) => log::info!("Dataflow stopped gracefully"),
        Err(e) => log::warn!("Graceful dataflow stop failed (will destroy anyway): {e}"),
    }
    emit_progress(app_handle, "returning_home", "complete", None, None);

    // 3. Destroy coordinator (cleanup daemon after dataflow is stopped)
    if let Err(e) = rpc::destroy().await {
        log::warn!("RPC destroy failed (will kill orphans anyway): {e}");
    }

    // 4. Kill orphans as safety net
    process::kill_orphan_processes().await;

    // 4b. Clear lease and camera frame state
    app_state.clear_lease("session_stopped");
    app_state.clear_camera_frames();

    // 4c. Remove PID file
    let pid_file = app_state.app_data_dir.join("dora_session.pid");
    if pid_file.exists() {
        let _ = std::fs::remove_file(&pid_file);
    }

    // 5. Clean up session dir
    let session_dir = app_state.app_data_dir.join("dora_session");
    if session_dir.exists() {
        if let Err(e) = std::fs::remove_dir_all(&session_dir) {
            log::warn!("Failed to clean up session dir: {e}");
        }
    }

    // 6. Clear stored YAML
    {
        let mut yaml_guard = app_state.session_yaml.lock();
        *yaml_guard = None;
    }

    // 7. Transition to Idle
    app_state.set_session_state(DoraSessionState::Idle);

    emit_progress(app_handle, "stopped", "complete", None, None);

    Ok(())
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/// Emit a session progress event.
fn emit_progress(
    app_handle: &AppHandle,
    step: &str,
    status: &str,
    message: Option<&str>,
    error: Option<&str>,
) {
    let progress = SessionProgress {
        step: step.into(),
        status: status.into(),
        message: message.map(|s| s.to_string()),
        error: error.map(|s| s.to_string()),
    };
    let _ = app_handle.emit("dora:session_progress", &progress);
}

/// Derive the project root directory (teleop-manager/).
fn derive_project_root() -> std::path::PathBuf {
    // Explicit override from station-launch wrapper or .env
    if let Ok(root) = std::env::var("TELEOP_ROOT") {
        return std::path::PathBuf::from(root);
    }

    if let Ok(manifest_dir) = std::env::var("CARGO_MANIFEST_DIR") {
        // Dev mode: CARGO_MANIFEST_DIR = frontend/station/src-tauri, root = ../../..
        if let Some(root) = std::path::Path::new(&manifest_dir)
            .parent()
            .and_then(|p| p.parent())
            .and_then(|p| p.parent())
        {
            return root.to_path_buf();
        }
    }

    // Fallback: ~/verlet-server/teleop-manager
    if let Ok(home) = std::env::var("HOME") {
        let default = std::path::PathBuf::from(home).join("verlet-server/teleop-manager");
        if default.exists() {
            return default;
        }
    }

    std::env::current_dir().unwrap_or_else(|_| std::path::PathBuf::from("."))
}
