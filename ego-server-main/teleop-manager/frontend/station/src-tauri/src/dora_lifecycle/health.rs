//! Periodic health monitoring of running Dora dataflows.
//!
//! Polls the coordinator via direct TCP RPC every 1 second to track dataflow
//! status. Detects crashes (unexpected "Failed" or "Finished" status) and emits
//! events to the frontend.
//!
//! Also tracks per-arm connection health from IPC StatusBroadcast messages and
//! periodically polls CAN bus state.

use crate::hardware::can;
use crate::ipc_protocol::ArmInfo;
use crate::state::AppState;
use serde::Serialize;
use std::sync::Arc;
use tauri::{AppHandle, Emitter};
use tokio_util::sync::CancellationToken;

use super::{rpc, DoraSessionState};

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/// Health information for a running dataflow, emitted to the frontend.
#[derive(Debug, Clone, Serialize)]
pub struct DataflowHealth {
    /// Dataflow UUID from dora.
    pub uuid: String,
    /// Dataflow name (matches the --name argument).
    pub name: String,
    /// Current status string (e.g. "Running", "Failed", "Finished").
    pub status: String,
    /// Number of nodes in the dataflow (from session YAML).
    pub node_count: Option<usize>,
    /// Node IDs extracted from the session YAML.
    pub nodes: Vec<String>,
}

/// Event payload for session crash detection.
#[derive(Debug, Clone, Serialize)]
struct CrashEvent {
    error: String,
    had_active_recording: bool,
}

/// Per-arm health event payload emitted to the frontend.
#[derive(Debug, Clone, Serialize)]
pub struct ArmHealthEvent {
    /// Per-arm connection info (name, leader_connected, follower_connected).
    pub arms: Vec<ArmInfo>,
    /// Overall: all arms have both leader and follower connected.
    pub all_connected: bool,
}

/// CAN bus health event payload emitted to the frontend.
#[derive(Debug, Clone, Serialize)]
pub struct CanHealthEvent {
    pub interfaces: Vec<CanInterfaceHealth>,
}

/// Per-CAN-interface health info.
#[derive(Debug, Clone, Serialize)]
pub struct CanInterfaceHealth {
    pub name: String,
    pub state: String,
    pub tx_errors: u32,
    pub rx_errors: u32,
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/// Background health monitor loop.
///
/// Polls dataflow health every 1 second while a session is running.
/// Detects crashes (unexpected "Failed" or "Finished" status) and emits
/// events to the frontend. After 3 consecutive health check failures,
/// transitions the session to Crashed state.
pub async fn health_monitor_loop(
    app_handle: AppHandle,
    app_state: Arc<AppState>,
    cancel: CancellationToken,
) {
    let mut consecutive_misses: u32 = 0;
    let mut can_poll_counter: u32 = 0;
    let mut prev_arm_connected: Option<bool> = None;

    loop {
        tokio::select! {
            _ = cancel.cancelled() => {
                log::debug!("Health monitor cancelled");
                return;
            }
            _ = tokio::time::sleep(std::time::Duration::from_secs(1)) => {}
        }

        // Only check health when session is Running
        let expected_name = {
            let session = app_state.dora_session.lock().clone();
            match session {
                DoraSessionState::Running { ref name, .. } => name.clone(),
                _ => {
                    // Not running -- reset miss counter and skip
                    consecutive_misses = 0;
                    continue;
                }
            }
        };

        match rpc::list_dataflows().await {
            Ok(entries) => {
                // Find our dataflow by name
                if let Some(entry) = entries
                    .iter()
                    .find(|e| e.id.name.as_deref() == Some(&expected_name))
                {
                    match entry.status {
                        rpc::DataflowStatus::Failed | rpc::DataflowStatus::Finished => {
                            let had_active_recording = {
                                let status = app_state.status.lock();
                                status.recording.state == "recording"
                            };

                            // Auto-save: partial recordings are already crash-safe
                            // (fMP4 encoding), emit event so frontend can finalize
                            if had_active_recording {
                                log::warn!("Crash detected with active recording — partial episode preserved (fMP4 crash-safe)");
                                let _ = app_handle.emit("dora:recording_auto_saved", &serde_json::json!({
                                    "reason": "session_crashed"
                                }));
                            }

                            let status_str = format!("{:?}", entry.status);
                            let error = format!(
                                "Dataflow '{}' entered unexpected state: {}",
                                expected_name, status_str
                            );

                            app_state.set_session_state(DoraSessionState::Crashed {
                                error: error.clone(),
                                had_active_recording,
                            });

                            let _ = app_handle.emit(
                                "dora:session_crashed",
                                &CrashEvent {
                                    error: error.clone(),
                                    had_active_recording,
                                },
                            );

                            log::error!(
                                "Dataflow '{}' crashed with status: {}",
                                expected_name,
                                status_str
                            );
                            return;
                        }
                        rpc::DataflowStatus::Running => {
                            consecutive_misses = 0;

                            // Emit health update with node info from session YAML
                            let (node_count, nodes) = {
                                let yaml_guard = app_state.session_yaml.lock();
                                if let Some(ref yaml) = *yaml_guard {
                                    let ids = extract_node_ids(yaml);
                                    (Some(ids.len()), ids)
                                } else {
                                    (None, vec![])
                                }
                            };
                            let health = DataflowHealth {
                                uuid: entry.id.uuid.to_string(),
                                name: expected_name.clone(),
                                status: "Running".to_string(),
                                node_count,
                                nodes,
                            };
                            let _ = app_handle.emit("dora:health_update", &health);

                            // --- Per-arm health from latest StatusBroadcast ---
                            let (arms, teleop_leader, teleop_follower) = {
                                let status = app_state.status.lock();
                                (
                                    status.teleop.arms.clone(),
                                    status.teleop.leader_connected,
                                    status.teleop.follower_connected,
                                )
                            };
                            let all_connected = if arms.is_empty() {
                                teleop_leader && teleop_follower
                            } else {
                                arms.iter().all(|a| a.leader_connected && a.follower_connected)
                            };

                            // Only emit arm health when connection state changes
                            if prev_arm_connected != Some(all_connected) {
                                prev_arm_connected = Some(all_connected);
                                let arm_event = ArmHealthEvent {
                                    arms: arms.clone(),
                                    all_connected,
                                };
                                let _ = app_handle.emit("dora:arm_health", &arm_event);
                                if !all_connected {
                                    log::warn!("Arm connection lost: {:?}", arms);

                                    // Auto-stop recording on arm disconnect
                                    let is_recording = {
                                        let status = app_state.status.lock();
                                        status.recording.state == "recording"
                                    };
                                    if is_recording {
                                        log::warn!("Arm disconnected during recording — sending auto-stop");
                                        let tx_opt = app_state.ipc_tx.lock().clone();
                                        if let Some(tx) = tx_opt {
                                            let msg = crate::ipc_protocol::OutgoingMessage::stop_recording();
                                            let (resp_tx, _resp_rx) = tokio::sync::oneshot::channel();
                                            let _ = tx.send(crate::state::IpcCommand::Send(msg, resp_tx)).await;
                                        }
                                        let _ = app_handle.emit("dora:recording_auto_stopped", &serde_json::json!({
                                            "reason": "arm_disconnected"
                                        }));
                                    }
                                }
                            }

                            // --- CAN bus health (every 5 ticks = ~5s) ---
                            can_poll_counter = can_poll_counter.wrapping_add(1);
                            if can_poll_counter % 5 == 0 {
                                let profile = app_state.get_hardware_profile();
                                let can_health: Vec<CanInterfaceHealth> = profile
                                    .can_interfaces
                                    .iter()
                                    .filter_map(|iface| {
                                        can::get_can_bus_detail(&iface.name).map(|detail| {
                                            CanInterfaceHealth {
                                                name: iface.name.clone(),
                                                state: detail.state,
                                                tx_errors: detail.tx_errors,
                                                rx_errors: detail.rx_errors,
                                            }
                                        })
                                    })
                                    .collect();
                                if !can_health.is_empty() {
                                    let _ = app_handle.emit(
                                        "dora:can_health",
                                        &CanHealthEvent { interfaces: can_health },
                                    );
                                }
                            }
                        }
                    }
                } else {
                    // Dataflow not in list — treat as miss
                    consecutive_misses = consecutive_misses.saturating_add(1);
                    log::warn!(
                        "Dataflow '{}' not found in coordinator list ({consecutive_misses}/3)",
                        expected_name
                    );
                }
            }
            Err(e) => {
                consecutive_misses = consecutive_misses.saturating_add(1);
                log::warn!(
                    "Health check failed ({consecutive_misses}/3): {e}"
                );
            }
        }

        if consecutive_misses >= 3 {
            let had_active_recording = {
                let status = app_state.status.lock();
                status.recording.state == "recording"
            };

            if had_active_recording {
                log::warn!("Consecutive health misses with active recording — partial episode preserved (fMP4 crash-safe)");
                let _ = app_handle.emit("dora:recording_auto_saved", &serde_json::json!({
                    "reason": "session_lost"
                }));
            }

            let error = format!(
                "Lost contact with dataflow '{}' after 3 consecutive health check failures",
                expected_name
            );

            app_state.set_session_state(DoraSessionState::Crashed {
                error: error.clone(),
                had_active_recording,
            });

            let _ = app_handle.emit(
                "dora:session_crashed",
                &CrashEvent {
                    error,
                    had_active_recording,
                },
            );

            log::error!(
                "Dataflow '{}' presumed crashed after 3 consecutive health check failures",
                expected_name
            );
            return;
        }
    }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/// Extract node IDs from a Dora dataflow YAML string.
fn extract_node_ids(yaml: &str) -> Vec<String> {
    #[derive(serde::Deserialize)]
    struct DataflowYaml {
        nodes: Vec<NodeEntry>,
    }
    #[derive(serde::Deserialize)]
    struct NodeEntry {
        id: String,
    }

    serde_yaml_ng::from_str::<DataflowYaml>(yaml)
        .map(|df| df.nodes.into_iter().map(|n| n.id).collect())
        .unwrap_or_default()
}
