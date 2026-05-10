//! Background task that drains the offline API call queue when online.
//!
//! Runs every 30 seconds.  When the station is online (per heartbeat
//! connectivity tracking), reads up to 50 pending API calls from SQLite,
//! pushes them as a batch via `api_client.sync_push()`, and deletes
//! successfully applied calls.

use crate::api_client::SyncOperation;
use crate::api_client::SyncPushRequest;
use crate::offline_queue;
use crate::state::AppState;

use std::collections::HashSet;
use std::sync::Arc;
use std::time::Duration;
use tauri::Emitter;
use tokio_util::sync::CancellationToken;

/// Maximum pending API calls to drain per cycle.
const DRAIN_BATCH_SIZE: u32 = 50;

/// Drain interval in seconds.
const DRAIN_INTERVAL_SECS: u64 = 30;

/// Maximum number of sync attempts before a permanently errored call is dropped.
const MAX_SYNC_ATTEMPTS: i32 = 20;

/// Run the offline sync drain loop.
///
/// Spawned during Tauri setup and cancelled on app shutdown.
pub async fn drain_pending_calls(
    app_handle: tauri::AppHandle,
    state: Arc<AppState>,
    cancel: CancellationToken,
) {
    log::info!(
        "Offline sync drain loop started (interval={}s, batch_size={})",
        DRAIN_INTERVAL_SECS,
        DRAIN_BATCH_SIZE,
    );

    let mut interval = tokio::time::interval(Duration::from_secs(DRAIN_INTERVAL_SECS));
    interval.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);

    loop {
        tokio::select! {
            _ = cancel.cancelled() => {
                log::info!("Offline sync drain loop cancelled, shutting down");
                break;
            }
            _ = interval.tick() => {
                drain_once(&app_handle, &state).await;
            }
        }
    }
}

/// Execute one drain cycle: skip if offline, otherwise push pending calls.
async fn drain_once(app_handle: &tauri::AppHandle, state: &Arc<AppState>) {
    // 1. Check connectivity -- only drain when online
    {
        let conn = state.api_connectivity.lock();
        if !conn.online {
            return;
        }
    }

    // 2. Get pending calls from SQLite
    let db = match state.get_db() {
        Ok(db) => db,
        Err(_) => return,
    };

    let pending = match offline_queue::get_pending_api_calls(&db, DRAIN_BATCH_SIZE).await {
        Ok(calls) => calls,
        Err(e) => {
            log::warn!("Failed to read pending API calls: {e}");
            return;
        }
    };

    if pending.is_empty() {
        return;
    }

    log::info!("Draining {} pending API calls", pending.len());

    // 3. Get API client and station_id
    let api_client = match state.get_api_client() {
        Ok(c) => c,
        Err(_) => return,
    };

    let station_id = {
        let auth = state.auth_state.lock();
        match auth.station_id() {
            Some(id) => id.to_string(),
            None => return,
        }
    };

    // 4. Build SyncPushRequest from pending calls
    let operations: Vec<SyncOperation> = pending
        .iter()
        .map(|call| SyncOperation {
            op: call.op.clone(),
            idempotency_key: call.idempotency_key.clone(),
            payload: call.payload.clone(),
            queued_at: call.queued_at.clone(),
        })
        .collect();

    let req = SyncPushRequest {
        station_id,
        operations,
    };

    // 5. Push to API
    match api_client.sync_push(&req).await {
        Ok(resp) => {
            log::info!(
                "Sync push complete: {} applied, {} skipped, {} errors",
                resp.applied,
                resp.skipped,
                resp.errors.len(),
            );

            // Collect idempotency keys of operations the server rejected
            // so we can keep them for retry instead of silently dropping.
            let errored_keys: HashSet<String> = resp
                .errors
                .iter()
                .filter_map(|e| {
                    e.get("idempotency_key")
                        .and_then(|v| v.as_str())
                        .map(|s| s.to_string())
                })
                .collect();

            for call in &pending {
                if errored_keys.contains(&call.idempotency_key) {
                    // Extract error message from the response
                    let error_msg = resp
                        .errors
                        .iter()
                        .find(|e| {
                            e.get("idempotency_key")
                                .and_then(|v| v.as_str())
                                == Some(&call.idempotency_key)
                        })
                        .and_then(|e| e.get("error").and_then(|v| v.as_str()))
                        .unwrap_or("unknown sync error");

                    if call.attempt_count + 1 >= MAX_SYNC_ATTEMPTS {
                        log::error!(
                            "Sync op permanently failed after {} attempts, dropping: op={} key={} error={}",
                            call.attempt_count + 1,
                            call.op,
                            call.idempotency_key,
                            error_msg,
                        );
                        let _ = offline_queue::delete_api_call(&db, &call.id).await;
                    } else {
                        log::warn!(
                            "Sync op errored, keeping for retry: op={} key={} error={}",
                            call.op,
                            call.idempotency_key,
                            error_msg,
                        );
                        let _ = offline_queue::update_api_call_error(
                            &db,
                            &call.id,
                            error_msg,
                        )
                        .await;
                    }
                } else {
                    // Applied or skipped — safe to delete (idempotency-key
                    // based deduplication means skipped calls were already
                    // applied previously).
                    if let Err(e) = offline_queue::delete_api_call(&db, &call.id).await {
                        log::warn!("Failed to delete synced API call {}: {e}", call.id);
                    }
                }
            }

            // Notify the frontend so it can refresh collections with the
            // now-accurate server counts (episodes have been synced).
            if resp.applied > 0 {
                let _ = app_handle.emit("sync:drained", resp.applied);
            }
        }
        Err(e) => {
            log::warn!("Sync push failed: {e}");
            // Leave calls in queue for next cycle
        }
    }
}
