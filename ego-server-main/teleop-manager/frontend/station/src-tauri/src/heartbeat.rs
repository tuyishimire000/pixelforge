//! Background heartbeat task reporting station status to the central API.
//!
//! Sends a heartbeat every 5 seconds with station status, recording state,
//! upload queue depth, and app version.  Heartbeats are ephemeral -- they
//! are NOT queued when the station is offline.
//!
//! Connectivity detection:
//! - Success resets the failure counter and marks the station online.
//! - After >= 3 consecutive failures the station is marked offline.
//! - State transitions emit a `connectivity:changed` Tauri event.

use crate::api_client::HeartbeatPayload;
use crate::offline_queue;
use crate::state::AppState;

use std::sync::atomic::Ordering;
use std::sync::Arc;
use std::time::Duration;
use tauri::Emitter;
use tokio_util::sync::CancellationToken;

/// Threshold of consecutive heartbeat failures before going offline.
const OFFLINE_THRESHOLD: u32 = 3;

/// Heartbeat interval in seconds.
const HEARTBEAT_INTERVAL_SECS: u64 = 5;

/// Include hardware/operator snapshot every N heartbeats (N * 5s = 5 min).
const FULL_SNAPSHOT_EVERY: u64 = 60;

/// Run the heartbeat background loop.
///
/// Spawned during Tauri setup and cancelled on app shutdown.
pub async fn heartbeat_loop(
    app_handle: tauri::AppHandle,
    state: Arc<AppState>,
    cancel: CancellationToken,
) {
    log::info!("Heartbeat loop started (interval={}s, offline_threshold={})",
        HEARTBEAT_INTERVAL_SECS, OFFLINE_THRESHOLD);

    let mut interval = tokio::time::interval(Duration::from_secs(HEARTBEAT_INTERVAL_SECS));
    interval.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    let mut tick_count: u64 = 0;

    loop {
        tokio::select! {
            _ = cancel.cancelled() => {
                log::info!("Heartbeat loop cancelled, shutting down");
                break;
            }
            _ = interval.tick() => {
                let full_snapshot = tick_count % FULL_SNAPSHOT_EVERY == 0;
                send_heartbeat(&app_handle, &state, full_snapshot).await;
                tick_count = tick_count.wrapping_add(1);
            }
        }
    }
}

/// Build and send a single heartbeat, updating connectivity state on
/// success or failure.
async fn send_heartbeat(app_handle: &tauri::AppHandle, state: &Arc<AppState>, full_snapshot: bool) {
    // 1. Get API client + station_id from auth state
    let api_client = match state.get_api_client() {
        Ok(c) => c,
        Err(_) => return, // API client not initialized yet -- skip silently
    };

    let station_id = {
        let auth = state.auth_state.lock();
        match auth.station_id() {
            Some(id) => id.to_string(),
            None => return, // Not registered yet
        }
    };

    // 2. Build payload from current state
    let payload = build_payload(state, full_snapshot).await;

    // 3. Send heartbeat
    match api_client.send_heartbeat(&station_id, &payload).await {
        Ok(()) => handle_success(app_handle, state),
        Err(e) => {
            log::debug!("Heartbeat failed: {e}");
            handle_failure(app_handle, state);
        }
    }
}

/// Build the heartbeat payload from current app state.
///
/// When `full_snapshot` is true, includes connected hardware and operator
/// info. This is done on the first heartbeat and then every 5 minutes
/// to avoid unnecessary overhead on every 5-second tick.
async fn build_payload(state: &Arc<AppState>, full_snapshot: bool) -> HeartbeatPayload {
    // Snapshot recording and teleop state
    let (recording_state, is_recording) = {
        let status = state.status.lock();
        let rec = serde_json::json!({
            "state": status.recording.state,
            "is_recording": status.recording.is_recording,
            "episode_index": status.recording.episode_index,
            "frame_count": status.recording.frame_count,
            "duration_secs": status.recording.duration_secs,
        });
        let active = status.recording.is_recording;
        (rec, active)
    };

    // Upload queue depth (best-effort)
    let queue_depth = match state.get_db() {
        Ok(db) => offline_queue::get_upload_queue_depth(&db)
            .await
            .unwrap_or(0),
        Err(_) => 0,
    };

    let upload_queue = serde_json::json!({
        "pending_count": queue_depth,
    });

    let station_status = if is_recording { "recording" } else { "active" };

    // GPU: include static info on first heartbeat, live stats every heartbeat
    let gpu_status = {
        let gpu_static = state.gpu_info.lock().clone();
        if gpu_static.available {
            let mut payload = serde_json::Map::new();

            // Send static info on first heartbeat (or after connectivity restore)
            if !state.gpu_static_sent.load(Ordering::Relaxed) {
                payload.insert(
                    "static".to_string(),
                    serde_json::to_value(&gpu_static).unwrap_or_default(),
                );
                state.gpu_static_sent.store(true, Ordering::Relaxed);
            }

            // Always include live stats
            if let Some(live) = crate::gpu_detect::get_live_stats() {
                payload.insert(
                    "live".to_string(),
                    serde_json::to_value(&live).unwrap_or_default(),
                );
            }

            Some(serde_json::Value::Object(payload))
        } else {
            None
        }
    };

    // Task context, app version, dora session: only on full snapshot ticks
    let (current_task_context, app_version, dora_session) = if full_snapshot {
        let task_ctx = {
            let ctx = state.task_context.lock();
            ctx.as_ref().map(|tc| {
                serde_json::json!({
                    "task_id": tc.task_id,
                    "collection_id": tc.collection_id,
                    "dataset_name": tc.dataset_name,
                    "task_description": tc.task_description,
                    "task_type": tc.task_type,
                    "target_episodes": tc.target_episodes,
                    "completed_episodes": tc.completed_episodes,
                })
            })
        };

        let version = option_env!("CARGO_PKG_VERSION").map(|v| v.to_string());

        let session = {
            let sess = state.dora_session.lock();
            Some(serde_json::to_value(&*sess).unwrap_or_default())
        };

        (task_ctx, version, session)
    } else {
        (None, None, None)
    };

    // Connected hardware + operator: only on full snapshot ticks (first + every 5 min)
    let (connected_hardware, operator) = if full_snapshot {
        let hw_snapshot = {
            let hw = state.get_hardware_profile();
            let can_interfaces: Vec<serde_json::Value> = hw.can_interfaces.iter().map(|iface| {
                serde_json::json!({
                    "name": iface.name,
                    "state": iface.state,
                    "device_role": iface.device_role,
                    "arm_role": iface.arm_role,
                })
            }).collect();

            let cameras: Vec<serde_json::Value> = hw.cameras.iter().map(|cam| {
                let assigned_role = hw.camera_assignments.iter()
                    .find(|(_, dev_id)| *dev_id == &cam.device_id)
                    .map(|(role, _)| role.clone());
                serde_json::json!({
                    "name": cam.name,
                    "device_id": cam.device_id,
                    "assigned_role": assigned_role,
                })
            }).collect();

            serde_json::json!({
                "can_interfaces": can_interfaces,
                "cameras": cameras,
            })
        };

        let op_snapshot = {
            let auth = state.auth_state.lock();
            match &*auth {
                crate::auth::state::StationAuthState::OperatorLoggedIn {
                    operator_id,
                    operator_name,
                    operator_email,
                    ..
                } => Some(serde_json::json!({
                    "id": operator_id,
                    "name": operator_name,
                    "email": operator_email,
                })),
                _ => None,
            }
        };

        (Some(hw_snapshot), op_snapshot)
    } else {
        (None, None)
    };

    HeartbeatPayload {
        status: station_status.to_string(),
        teleop_status: None,
        recording_status: Some(recording_state),
        disk_usage: None,
        upload_queue: Some(upload_queue),
        gpu_status,
        connected_hardware,
        operator,
        current_task_context,
        app_version,
        dora_session,
    }
}

/// Handle a successful heartbeat: reset failures, mark online, emit event
/// if transitioning from offline.
fn handle_success(app_handle: &tauri::AppHandle, state: &Arc<AppState>) {
    let mut conn = state.api_connectivity.lock();
    let was_offline = !conn.online;

    conn.consecutive_failures = 0;
    conn.online = true;
    conn.last_success_at = Some(chrono::Utc::now().to_rfc3339());

    let snapshot = conn.clone();
    drop(conn);

    if was_offline {
        // Re-send GPU static info on next heartbeat after reconnect
        state.gpu_static_sent.store(false, Ordering::Relaxed);
        log::info!("API connectivity restored");
        let _ = app_handle.emit("connectivity:changed", &snapshot);
    }
}

/// Handle a failed heartbeat: increment failures, mark offline after
/// threshold, emit event if transitioning.
fn handle_failure(app_handle: &tauri::AppHandle, state: &Arc<AppState>) {
    let mut conn = state.api_connectivity.lock();
    conn.consecutive_failures += 1;

    let was_online = conn.online;
    if conn.consecutive_failures >= OFFLINE_THRESHOLD {
        conn.online = false;
    }

    let snapshot = conn.clone();
    drop(conn);

    if was_online && !snapshot.online {
        log::warn!(
            "API connectivity lost after {} consecutive failures",
            snapshot.consecutive_failures,
        );
        let _ = app_handle.emit("connectivity:changed", &snapshot);
    }
}
