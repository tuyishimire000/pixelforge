//! Async IPC client that connects to a Dora dataflow via Unix socket.
//!
//! **Wire format:**
//! - Outbound (client -> server): Newline-delimited JSON
//! - Inbound (server -> client): Length-prefixed (4-byte big-endian u32) JSON
//!
//! **Lifecycle:** Runs as a single tokio task that owns the Unix socket connection.
//! All external interaction goes through an `mpsc::Receiver<IpcCommand>`.

use crate::error::IpcError;
use crate::ipc_protocol::{IpcMessage, OutgoingMessage};
use crate::state::{AppState, IpcCommand};

use std::collections::HashMap;
use std::sync::Arc;
use tauri::Emitter;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::UnixStream;
use tokio::sync::{mpsc, oneshot};
use tokio::time::{sleep, Duration};
use tokio_util::sync::CancellationToken;

/// Maximum backoff delay for reconnection attempts.
/// Capped at 10s (not 30s) so the station reconnects promptly when a new dataflow starts.
const MAX_BACKOFF_SECS: u64 = 10;

/// Timeout for waiting for a response to a correlated request.
const RESPONSE_TIMEOUT_SECS: u64 = 5;

/// Maximum allowed IPC frame size (16 MB).
/// Camera frames with 4 cameras × base64 JPEG are typically < 4 MB.
/// 16 MB provides generous headroom while catching corruption early.
const MAX_FRAME_SIZE: usize = 16 * 1024 * 1024;

/// Threshold for logging a warning about large frames (1 MB).
const LARGE_FRAME_WARN_SIZE: usize = 1024 * 1024;

/// Maximum bytes of payload to include in parse error messages.
const MAX_PARSE_ERROR_CONTEXT: usize = 512;

// ---------------------------------------------------------------------------
// Frame reading: length-prefixed (4-byte big-endian u32) JSON
// ---------------------------------------------------------------------------

/// Read exactly `n` bytes from the stream into the buffer.
/// Returns `Err` if the stream closes before `n` bytes are read.
async fn read_exact(stream: &mut UnixStream, buf: &mut [u8]) -> Result<(), IpcError> {
    let mut offset = 0;
    while offset < buf.len() {
        let n = stream
            .read(&mut buf[offset..])
            .await
            .map_err(|e| IpcError::RecvFailed(e.to_string()))?;
        if n == 0 {
            return Err(IpcError::RecvFailed("connection closed".to_string()));
        }
        offset += n;
    }
    Ok(())
}

/// Read one length-prefixed frame from the socket.
/// Format: 4 bytes big-endian u32 length, then `length` bytes of JSON.
async fn read_frame(stream: &mut UnixStream) -> Result<IpcMessage, IpcError> {
    // Read 4-byte length prefix
    let mut len_buf = [0u8; 4];
    read_exact(stream, &mut len_buf).await?;
    let len = u32::from_be_bytes(len_buf) as usize;

    // Reject zero-length frames (likely corruption or protocol error)
    if len == 0 {
        return Err(IpcError::RecvFailed(
            "zero-length frame (possible protocol corruption)".to_string(),
        ));
    }

    // Reject frames exceeding the maximum allowed size
    if len > MAX_FRAME_SIZE {
        return Err(IpcError::RecvFailed(format!(
            "frame too large: {} bytes (max {})",
            len, MAX_FRAME_SIZE
        )));
    }

    // Warn about unusually large frames (may indicate inefficient serialization)
    if len > LARGE_FRAME_WARN_SIZE {
        log::warn!(
            "Large IPC frame: {} bytes ({:.1} MB)",
            len,
            len as f64 / (1024.0 * 1024.0)
        );
    }

    // Read the JSON payload
    let mut payload = vec![0u8; len];
    read_exact(stream, &mut payload).await?;

    // Parse JSON — truncate payload in error message to avoid huge log entries
    serde_json::from_slice::<IpcMessage>(&payload).map_err(|e| {
        let context = String::from_utf8_lossy(&payload[..payload.len().min(MAX_PARSE_ERROR_CONTEXT)]);
        let truncated = if payload.len() > MAX_PARSE_ERROR_CONTEXT {
            format!("{}... ({} bytes total)", context, payload.len())
        } else {
            context.to_string()
        };
        IpcError::ParseError(format!("{}: {}", e, truncated))
    })
}

// ---------------------------------------------------------------------------
// Frame writing: newline-delimited JSON
// ---------------------------------------------------------------------------

/// Write an outgoing message as newline-delimited JSON.
async fn write_message(
    stream: &mut UnixStream,
    msg: &OutgoingMessage,
) -> Result<(), IpcError> {
    let bytes = msg
        .to_wire_bytes()
        .map_err(|e| IpcError::SendFailed(e.to_string()))?;
    stream
        .write_all(&bytes)
        .await
        .map_err(|e| IpcError::SendFailed(e.to_string()))?;
    Ok(())
}

// ---------------------------------------------------------------------------
// Pending request correlation
// ---------------------------------------------------------------------------

struct PendingRequests {
    map: HashMap<String, oneshot::Sender<Result<IpcMessage, IpcError>>>,
}

impl PendingRequests {
    fn new() -> Self {
        PendingRequests {
            map: HashMap::new(),
        }
    }

    /// Check if a pending request exists for the given ID.
    fn has(&self, id: &str) -> bool {
        self.map.contains_key(id)
    }

    /// Store a pending request's oneshot sender, keyed by message ID.
    /// If the map exceeds 64 entries, runs cleanup_stale first to evict
    /// dropped receivers (handles burst scenarios between interval ticks).
    fn insert(
        &mut self,
        id: String,
        tx: oneshot::Sender<Result<IpcMessage, IpcError>>,
    ) {
        if self.map.len() > 64 {
            self.cleanup_stale();
        }
        self.map.insert(id, tx);
    }

    /// Resolve a pending request with a response message.
    /// Returns true if a pending request was found and resolved.
    fn resolve(&mut self, id: &str, msg: IpcMessage) -> bool {
        if let Some(tx) = self.map.remove(id) {
            let _ = tx.send(Ok(msg));
            true
        } else {
            false
        }
    }

    /// Fail all pending requests (e.g., on disconnect).
    fn fail_all(&mut self, error_msg: &str) {
        for (_, tx) in self.map.drain() {
            let _ = tx.send(Err(IpcError::RecvFailed(error_msg.to_string())));
        }
    }

    /// Clean up stale pending requests whose oneshot receivers have been dropped.
    /// This prevents memory leaks from requests that timed out on the caller side.
    fn cleanup_stale(&mut self) {
        self.map.retain(|id, tx| {
            if tx.is_closed() {
                log::debug!("Cleaning up stale pending request: {id}");
                false
            } else {
                true
            }
        });
    }
}

// ---------------------------------------------------------------------------
// Message dispatch: handle incoming messages
// ---------------------------------------------------------------------------

fn dispatch_message(
    msg: IpcMessage,
    app_state: &Arc<AppState>,
    app_handle: &tauri::AppHandle,
    pending: &mut PendingRequests,
) {
    // First try correlation: if the message has an ID that matches a pending request
    if let Some(id) = msg.id() {
        let is_response = matches!(
            &msg,
            IpcMessage::AckResponse { .. }
                | IpcMessage::ErrorResponse { .. }
                | IpcMessage::LeaseGrantedResponse { .. }
                | IpcMessage::LeaseDeniedResponse { .. }
        );
        if is_response && pending.has(id) {
            let id_owned = id.to_string();
            // Also dispatch broadcast-like side effects for lease responses
            // before resolving the pending request
            match &msg {
                IpcMessage::LeaseGrantedResponse { lease_id, .. } => {
                    app_state.set_lease_granted(lease_id.clone());
                    let snapshot = app_state.get_status_snapshot();
                    let _ = app_handle.emit("dora:status", &snapshot);
                }
                IpcMessage::LeaseDeniedResponse {
                    current_holder, ..
                } => {
                    app_state.set_lease_denied(current_holder.clone());
                    let snapshot = app_state.get_status_snapshot();
                    let _ = app_handle.emit("dora:status", &snapshot);
                }
                _ => {}
            }
            pending.resolve(&id_owned, msg);
            return;
        }
    }

    // Handle as broadcast / unsolicited message
    match msg {
        IpcMessage::StatusBroadcast {
            recording, teleop, available_cameras, control_mode, model_loaded,
            inference, motor_health, thermal_shutdown, camera_health, ..
        } => {
            let cameras = available_cameras.unwrap_or_default();
            app_state.update_from_status(
                recording, teleop, cameras, control_mode, model_loaded,
                inference, motor_health, thermal_shutdown, camera_health,
            );
            let snapshot = app_state.get_status_snapshot();
            let _ = app_handle.emit("dora:status", &snapshot);
        }

        IpcMessage::ControlModeChangedBroadcast { mode, reason, .. } => {
            app_state.set_control_mode(mode, reason);
            let snapshot = app_state.get_status_snapshot();
            let _ = app_handle.emit("dora:status", &snapshot);
        }

        IpcMessage::CameraFramesBroadcast { frames, .. } => {
            app_state.update_camera_frames(frames);
            // Emit lightweight notification -- NO payload to avoid blocking
            let _ = app_handle.emit("dora:camera_update", ());
        }

        IpcMessage::LeaseGrantedResponse { lease_id, .. } => {
            app_state.set_lease_granted(lease_id);
            let snapshot = app_state.get_status_snapshot();
            let _ = app_handle.emit("dora:status", &snapshot);
        }

        IpcMessage::LeaseDeniedResponse {
            current_holder, ..
        } => {
            app_state.set_lease_denied(current_holder);
            let snapshot = app_state.get_status_snapshot();
            let _ = app_handle.emit("dora:status", &snapshot);
        }

        IpcMessage::LeaseChangedBroadcast {
            lease_id, holder, ..
        } => {
            app_state.update_lease_changed(lease_id, holder);
            let snapshot = app_state.get_status_snapshot();
            let _ = app_handle.emit("dora:status", &snapshot);
        }

        IpcMessage::LeaseReleasedBroadcast { reason, .. } => {
            app_state.clear_lease(&reason);
            let snapshot = app_state.get_status_snapshot();
            let _ = app_handle.emit("dora:status", &snapshot);
        }

        IpcMessage::RobotFrameBroadcast { .. } => {
            // Ignored for now -- Phase 3 will use robot frame data
        }

        // Request types should not arrive from the server, but handle gracefully
        _ => {
            log::warn!("Received unexpected message type from server");
        }
    }
}

// ---------------------------------------------------------------------------
// Emit connection status change to frontend
// ---------------------------------------------------------------------------

fn emit_connection_status(
    app_state: &Arc<AppState>,
    app_handle: &tauri::AppHandle,
    status: &str,
) {
    // Clear stale camera frames on disconnect so a new session with
    // different cameras doesn't briefly show the previous session's frames.
    if status == "disconnected" {
        app_state.clear_camera_frames();
    }
    app_state.set_connection_status(status);
    let snapshot = app_state.get_status_snapshot();
    let _ = app_handle.emit("dora:status", &snapshot);
}

// ---------------------------------------------------------------------------
// Connected read/write loop
// ---------------------------------------------------------------------------

async fn connected_loop(
    stream: &mut UnixStream,
    app_state: &Arc<AppState>,
    app_handle: &tauri::AppHandle,
    cmd_rx: &mut mpsc::Receiver<IpcCommand>,
    cancel: &CancellationToken,
) -> Result<(), IpcError> {
    let mut pending = PendingRequests::new();
    let mut cleanup_interval = tokio::time::interval(Duration::from_secs(10));
    cleanup_interval.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);

    loop {
        tokio::select! {
            // Read next length-prefixed frame from socket
            frame_result = read_frame(stream) => {
                let msg = frame_result?;
                dispatch_message(msg, app_state, app_handle, &mut pending);
            }

            // Receive next command from Tauri commands
            cmd = cmd_rx.recv() => {
                match cmd {
                    Some(IpcCommand::Send(msg, response_tx)) => {
                        let msg_id = msg.id().to_string();

                        // Write message to socket
                        if let Err(e) = write_message(stream, &msg).await {
                            let err_msg = e.to_string();
                            let _ = response_tx.send(Err(IpcError::SendFailed(err_msg.clone())));
                            // Write failure means connection is broken
                            pending.fail_all("connection lost");
                            return Err(IpcError::SendFailed(err_msg));
                        }

                        // Store pending request for correlation
                        // Spawn a timeout task
                        let timeout_tx = {
                            let (timeout_check_tx, timeout_check_rx) = oneshot::channel::<()>();
                            pending.insert(msg_id.clone(), response_tx);

                            // We cannot easily cancel the timeout if the response arrives,
                            // but the oneshot will simply be dropped if already resolved.
                            let cancel_clone = cancel.clone();
                            let _msg_id_clone = msg_id.clone();
                            tokio::spawn(async move {
                                tokio::select! {
                                    _ = sleep(Duration::from_secs(RESPONSE_TIMEOUT_SECS)) => {
                                        // Timeout expired -- the pending map entry
                                        // will be cleaned up on next iteration or disconnect
                                    }
                                    _ = cancel_clone.cancelled() => {}
                                    _ = timeout_check_rx => {
                                        // Response arrived before timeout
                                    }
                                }
                            });
                            timeout_check_tx
                        };

                        // We drop timeout_tx immediately -- if response arrives first,
                        // the timeout task's timeout_check_rx will get a RecvError and stop.
                        // If timeout fires first, the pending entry is already resolved by then.
                        drop(timeout_tx);
                    }
                    Some(IpcCommand::Connect(_)) => {
                        // Already connected -- ignore duplicate connect
                        log::warn!("Received Connect command while already connected");
                    }
                    Some(IpcCommand::Disconnect) => {
                        log::info!("Disconnect requested, closing connection");
                        pending.fail_all("disconnected by user");
                        return Ok(());
                    }
                    None => {
                        // Channel closed -- app is shutting down
                        log::info!("Command channel closed, shutting down IPC client");
                        pending.fail_all("shutdown");
                        return Ok(());
                    }
                }
            }

            // Periodic cleanup of stale pending requests
            _ = cleanup_interval.tick() => {
                pending.cleanup_stale();
            }

            // Clean shutdown
            _ = cancel.cancelled() => {
                log::info!("IPC client cancelled, shutting down");
                pending.fail_all("shutdown");
                return Ok(());
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Auto-reconnect with exponential backoff
// ---------------------------------------------------------------------------

async fn reconnect_loop(
    mut socket_path: String,
    app_state: &Arc<AppState>,
    app_handle: &tauri::AppHandle,
    cmd_rx: &mut mpsc::Receiver<IpcCommand>,
    cancel: &CancellationToken,
) {
    let mut backoff_secs: u64 = 1;

    loop {
        emit_connection_status(app_state, app_handle, "reconnecting");
        let attempt = app_state
            .status
            .lock()
            .reconnect_attempt
            + 1;
        app_state.set_reconnect_attempt(attempt);
        log::info!(
            "Reconnecting to {} (attempt {}, backoff {}s)",
            socket_path,
            attempt,
            backoff_secs
        );

        // Wait for backoff period (or cancellation / user command)
        tokio::select! {
            _ = sleep(Duration::from_secs(backoff_secs)) => {}
            _ = cancel.cancelled() => {
                log::info!("Reconnect cancelled during backoff");
                return;
            }
            cmd = cmd_rx.recv() => {
                match cmd {
                    Some(IpcCommand::Disconnect) => {
                        log::info!("Disconnect requested during reconnect backoff");
                        emit_connection_status(app_state, app_handle, "disconnected");
                        app_state.set_reconnect_attempt(0);
                        return;
                    }
                    Some(IpcCommand::Connect(new_path)) => {
                        log::info!("Connect requested during backoff, retrying immediately with path: {}", new_path);
                        socket_path = new_path;
                        backoff_secs = 0;
                        continue;
                    }
                    Some(IpcCommand::Send(_, tx)) => {
                        // Reject the send but do NOT restart the backoff timer —
                        // let the select! sleep branch complete naturally.
                        let _ = tx.send(Err(IpcError::NotConnected));
                        // Fall through to attempt connection immediately
                        // (the backoff was already partially waited)
                    }
                    None => {
                        log::info!("Command channel closed during reconnect backoff");
                        return;
                    }
                }
            }
        }

        // Attempt connection
        match UnixStream::connect(&socket_path).await {
            Ok(mut stream) => {
                log::info!("Reconnected to {}", socket_path);
                emit_connection_status(app_state, app_handle, "connected");
                app_state.set_reconnect_attempt(0);

                // Re-acquire lease after reconnect
                let lease_msg = OutgoingMessage::acquire_lease(Some("station".to_string()));
                if let Err(e) = write_message(&mut stream, &lease_msg).await {
                    log::error!("Failed to send lease request after reconnect: {}", e);
                    // Fall through to retry
                } else {
                    // Enter connected loop
                    match connected_loop(&mut stream, app_state, app_handle, cmd_rx, cancel).await {
                        Ok(()) => {
                            // connected_loop returned Ok = Disconnect command or channel closed.
                            // Emit disconnected and return — the outer run_ipc_client
                            // loop will wait for a new Connect command.
                            log::info!("Clean disconnect during reconnect session, exiting reconnect loop");
                            emit_connection_status(app_state, app_handle, "disconnected");
                            app_state.set_reconnect_attempt(0);
                            return;
                        }
                        Err(e) => {
                            log::warn!("Connection lost after reconnect: {}", e);
                            // Fall through to retry
                        }
                    }
                }

                // Reset backoff on successful connection (even if it later fails)
                backoff_secs = 1;
            }
            Err(e) => {
                log::debug!("Reconnect attempt {} failed: {}", attempt, e);
                // Exponential backoff (min 1s to prevent spin loops, cap at 10s for responsiveness)
                backoff_secs = (backoff_secs * 2).max(1).min(MAX_BACKOFF_SECS);
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Main IPC client entry point
// ---------------------------------------------------------------------------

/// Run the IPC client task. This function runs indefinitely until cancelled.
///
/// The client waits for a `Connect(socket_path)` command, then connects
/// to the Unix socket, enters the read/write loop, and auto-reconnects
/// on failure with exponential backoff.
pub async fn run_ipc_client(
    app_handle: tauri::AppHandle,
    app_state: Arc<AppState>,
    mut cmd_rx: mpsc::Receiver<IpcCommand>,
    cancel: CancellationToken,
) {
    log::info!("IPC client task started, waiting for Connect command");

    loop {
        // Wait for a Connect command (or shutdown)
        let socket_path = tokio::select! {
            cmd = cmd_rx.recv() => {
                match cmd {
                    Some(IpcCommand::Connect(path)) => {
                        log::info!("Received Connect command for path: {}", path);
                        path
                    }
                    Some(IpcCommand::Send(_, tx)) => {
                        let _ = tx.send(Err(IpcError::NotConnected));
                        continue;
                    }
                    Some(IpcCommand::Disconnect) => {
                        log::debug!("Received Disconnect while already idle — ignoring");
                        continue;
                    }
                    None => {
                        log::info!("Command channel closed, IPC client shutting down");
                        return;
                    }
                }
            }
            _ = cancel.cancelled() => {
                log::info!("IPC client cancelled before connection");
                return;
            }
        };

        log::info!("Connecting to Dora dataflow at {}", socket_path);
        emit_connection_status(&app_state, &app_handle, "connecting");

        // Attempt initial connection
        match UnixStream::connect(&socket_path).await {
            Ok(mut stream) => {
                log::info!("Connected to {}", socket_path);
                emit_connection_status(&app_state, &app_handle, "connected");

                // Send initial lease request
                let lease_msg = OutgoingMessage::acquire_lease(Some("station".to_string()));
                if let Err(e) = write_message(&mut stream, &lease_msg).await {
                    log::error!("Failed to send initial lease request: {} — entering reconnect loop", e);
                    // Don't just go to idle — the session might still be starting
                    // and the socket not fully ready. Use reconnect_loop to retry.
                    reconnect_loop(
                        socket_path.clone(),
                        &app_state,
                        &app_handle,
                        &mut cmd_rx,
                        &cancel,
                    )
                    .await;
                    log::info!("Reconnect loop exited after lease failure — returning to idle");
                    continue;
                }

                // Enter connected loop
                match connected_loop(
                    &mut stream,
                    &app_state,
                    &app_handle,
                    &mut cmd_rx,
                    &cancel,
                )
                .await
                {
                    Ok(()) => {
                        // Clean disconnect (user requested or channel closed)
                        log::info!("Clean disconnect — returning to idle, waiting for Connect command");
                        emit_connection_status(&app_state, &app_handle, "disconnected");
                        // Go back to waiting for Connect command
                        continue;
                    }
                    Err(e) => {
                        log::warn!("Connection lost: {} — entering reconnect loop", e);
                        // Enter reconnect loop
                        reconnect_loop(
                            socket_path.clone(),
                            &app_state,
                            &app_handle,
                            &mut cmd_rx,
                            &cancel,
                        )
                        .await;
                        // reconnect_loop exited (Disconnect received or shutdown)
                        // — fall through to top of loop to wait for new Connect
                        log::info!("Reconnect loop exited — returning to idle, waiting for Connect command");
                    }
                }
            }
            Err(e) => {
                log::warn!("Initial connection failed: {} — entering reconnect loop", e);
                // Enter reconnect loop
                reconnect_loop(
                    socket_path,
                    &app_state,
                    &app_handle,
                    &mut cmd_rx,
                    &cancel,
                )
                .await;
                log::info!("Reconnect loop exited — returning to idle, waiting for Connect command");
            }
        }
    }
}
