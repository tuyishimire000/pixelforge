//! Tauri command handlers for connection, lease, teleop, recording, and auth management.
//!
//! Commands send messages to the IPC client task via mpsc channel.
//! They do NOT block waiting for responses -- the response comes
//! asynchronously via the "dora:status" event system.
//!
//! Auth commands (initialize_auth, generate_identity, operator_login, etc.)
//! coordinate identity, API client, and session modules to drive the setup
//! wizard, login flow, and auth-gated features.

use crate::api_client::{
    ApiClient, CollectionResponse, EpisodeCreate, EpisodeUpdate, QcTaskSummary, RegisterRequest,
    TaskResponse, TrialCreate, TrialResponse, TrialUpdate, UploadCreate,
};
use crate::auth::state::AuthStateSnapshot;
use crate::auth::{
    login_operator, logout_operator, try_restore_session, CachedOperator, OperatorSession,
    SessionFile, SessionStore, StationAuthState,
};
use crate::dora_lifecycle::{self, DataflowHealth, DoraSessionState, PreflightCheck};
use crate::error::CommandError;
use crate::gpu_detect::{GpuLiveStats, GpuStaticInfo};
use crate::hardware::{self, role_to_camera_name, CameraSettings, HardwareProfile};
use crate::identity::{
    compute_hardware_fingerprint, load_signing_key, store_signing_key, IdentityConfig,
    StationKeypair,
};
use crate::ipc_protocol::{CameraFrameItem, OutgoingMessage};
use crate::offline_queue::{self, UploadQueueItem};
use crate::s3_pusher::S3Config;
use crate::state::{ApiConnectivity, AppState, EpisodeRecord, IpcCommand, StatusSnapshot};
use crate::task_context::TaskContext;
use crate::trash;

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use tauri::{AppHandle, Emitter, State};
use tokio::sync::oneshot;
use tokio_util::sync::CancellationToken;

// ---------------------------------------------------------------------------
// Helper: get the IPC sender or return an error
// ---------------------------------------------------------------------------

fn get_ipc_tx(
    app_state: &Arc<AppState>,
) -> Result<tokio::sync::mpsc::Sender<IpcCommand>, CommandError> {
    let tx = app_state.ipc_tx.lock().clone();
    tx.ok_or_else(|| CommandError {
        code: "NOT_INITIALIZED".to_string(),
        message: "IPC client not initialized".to_string(),
    })
}

// ---------------------------------------------------------------------------
// Auth commands
// ---------------------------------------------------------------------------

/// Hydrate auth state from persisted config + session on app startup.
///
/// Checks if identity config exists, loads keypair, creates API client,
/// checks approval status, and optionally restores operator session.
#[tauri::command]
pub async fn initialize_auth(
    app_state: State<'_, Arc<AppState>>,
) -> Result<AuthStateSnapshot, CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();

    // 0. Migrate legacy session.json to per-operator format if needed
    if let Err(e) = SessionStore::migrate_from_legacy(&app_data_dir) {
        log::warn!("Legacy session migration failed (non-fatal): {e}");
    }

    // 1. Check if identity config exists
    let config = IdentityConfig::load(&app_data_dir).map_err(|e| CommandError {
        code: "CONFIG_ERROR".to_string(),
        message: format!("Failed to load identity config: {e}"),
    })?;

    let config = match config {
        Some(c) => c,
        None => {
            // No config = first launch, stay Unregistered
            app_state.set_auth_state(StationAuthState::Unregistered);
            return Ok(app_state.get_auth_snapshot());
        }
    };

    // 2. Load keypair from storage
    let key_bytes = match load_signing_key(&app_data_dir) {
        Ok(bytes) => bytes,
        Err(e) => {
            // Keypair corrupted or missing -- treat as unregistered
            log::warn!("Station identity corrupted: {e}. A new identity will be generated.");
            app_state.set_auth_state(StationAuthState::Unregistered);
            return Ok(app_state.get_auth_snapshot());
        }
    };

    let keypair = StationKeypair::from_bytes(&key_bytes).map_err(|e| CommandError {
        code: "KEYPAIR_ERROR".to_string(),
        message: format!("Failed to reconstruct keypair: {e}"),
    })?;

    // 3. Create ApiClient with loaded keypair
    let api_client = ApiClient::new(
        config.api_url.clone(),
        config.station_id.clone(),
        keypair.signing_key(),
    );
    let api_client = Arc::new(api_client);

    // Store API client in app state
    {
        let mut guard = app_state.api_client.lock();
        *guard = Some(api_client.clone());
    }

    // 4. Check approval status via API
    let session_store = SessionStore::new(app_data_dir.clone());
    let approval_status = match api_client.get_approval_status(&config.station_id).await {
        Ok(status) => status,
        Err(e) => {
            // API unreachable -- use last-known values from config
            log::warn!("API unreachable during auth init: {e}. Using cached config.");
            // If we have an active operator session, assume approved (session implies prior approval)
            if session_store.get_active_operator().ok().flatten().is_some() {
                "approved".to_string()
            } else {
                "pending".to_string()
            }
        }
    };

    // 5. Set auth state based on approval status
    match approval_status.as_str() {
        "approved" => {
            // Try to restore active operator's session via SessionStore
            let active_session = session_store
                .get_active_operator()
                .ok()
                .flatten()
                .and_then(|op_id| session_store.load_session(&op_id).ok().flatten());

            if let Some(op_session) = active_session {
                // Convert OperatorSession to SessionFile for try_restore_session
                let session_for_restore = SessionFile {
                    refresh_token: op_session.refresh_token.clone(),
                    operator_id: op_session.operator_id.clone(),
                    operator_name: op_session.operator_name.clone(),
                    operator_email: op_session.operator_email.clone(),
                };
                match try_restore_session(&api_client, &session_for_restore).await {
                    Ok(operator) => {
                        app_state.set_auth_state(StationAuthState::OperatorLoggedIn {
                            station_id: config.station_id.clone(),
                            station_name: config.station_name.clone(),
                            fingerprint: config.fingerprint.clone(),
                            operator_id: operator.id.clone(),
                            operator_name: operator.name.clone(),
                            operator_email: operator.email.clone(),
                        });

                        // Update the session's last_used_at and refresh token (may have rotated)
                        if let Some(new_refresh) = api_client.get_refresh_token().await {
                            let updated = OperatorSession {
                                refresh_token: new_refresh,
                                operator_id: operator.id,
                                operator_name: operator.name,
                                operator_email: operator.email,
                                last_used_at: chrono::Utc::now().to_rfc3339(),
                            };
                            session_store.save_session(&updated).ok();
                        }
                    }
                    Err(e) => {
                        // Session invalid/expired -- remove and fall back to Registered
                        log::warn!("Session restore failed: {e}. Clearing stale session.");
                        session_store.remove_session(&op_session.operator_id).ok();
                        session_store.clear_active_operator().ok();
                        app_state.set_auth_state(StationAuthState::Registered {
                            station_id: config.station_id.clone(),
                            station_name: config.station_name.clone(),
                            fingerprint: config.fingerprint.clone(),
                        });
                    }
                }
            } else {
                // No active session -- show login screen
                app_state.set_auth_state(StationAuthState::Registered {
                    station_id: config.station_id.clone(),
                    station_name: config.station_name.clone(),
                    fingerprint: config.fingerprint.clone(),
                });
            }
        }
        "rejected" => {
            // Rejected -- force re-registration
            log::warn!("Station was rejected. Clearing identity for re-registration.");
            app_state.set_auth_state(StationAuthState::Unregistered);
        }
        _ => {
            // "pending" or unknown
            app_state.set_auth_state(StationAuthState::PendingApproval {
                station_id: config.station_id.clone(),
                station_name: config.station_name.clone(),
                fingerprint: config.fingerprint.clone(),
            });
        }
    }

    Ok(app_state.get_auth_snapshot())
}

/// Generate a new station identity and register with the API.
///
/// Called from the setup wizard. Creates a keypair, computes a hardware
/// fingerprint, registers with the API, and saves the identity config.
#[tauri::command]
pub async fn generate_identity(
    app_state: State<'_, Arc<AppState>>,
    api_url: String,
    station_name: String,
) -> Result<AuthStateSnapshot, CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();

    // 1. Generate keypair
    let keypair = StationKeypair::generate();

    // 2. Compute hardware fingerprint
    let fingerprint = compute_hardware_fingerprint().map_err(|e| CommandError {
        code: "FINGERPRINT_ERROR".to_string(),
        message: format!("Failed to compute hardware fingerprint: {e}"),
    })?;

    // 3. Store private key securely
    store_signing_key(&keypair.private_key_bytes(), &app_data_dir).map_err(|e| CommandError {
        code: "KEY_STORAGE_ERROR".to_string(),
        message: format!("Failed to store signing key: {e}"),
    })?;

    // 4. Create API client with new keypair (use placeholder station_id until registration)
    let public_key_b64 = keypair.public_key_base64();
    let temp_client = ApiClient::new(
        api_url.clone(),
        "pending-registration".to_string(),
        keypair.signing_key(),
    );

    // 5. Register with API (include MINIO_ENDPOINT for auto facility assignment)
    let minio_endpoint = std::env::var("MINIO_ENDPOINT").ok();
    let register_req = RegisterRequest {
        name: station_name.clone(),
        public_key_ed25519: public_key_b64.clone(),
        hardware_fingerprint: fingerprint.clone(),
        station_type: "teleop".to_string(),
        minio_endpoint,
    };

    let station_resp = temp_client.register(register_req).await.map_err(|e| CommandError {
        code: "REGISTRATION_FAILED".to_string(),
        message: format!("API registration failed: {e}"),
    })?;

    // 6. Save identity config
    let identity_config = IdentityConfig {
        api_url: api_url.clone(),
        station_id: station_resp.id.clone(),
        station_name: station_name.clone(),
        fingerprint: fingerprint.clone(),
        public_key_base64: public_key_b64,
    };

    identity_config.save(&app_data_dir).map_err(|e| CommandError {
        code: "CONFIG_SAVE_ERROR".to_string(),
        message: format!("Failed to save identity config: {e}"),
    })?;

    // 7. Create proper API client with real station_id
    let api_client = ApiClient::new(
        api_url,
        station_resp.id.clone(),
        keypair.signing_key(),
    );
    let api_client = Arc::new(api_client);

    // Store API client in app state
    {
        let mut guard = app_state.api_client.lock();
        *guard = Some(api_client);
    }

    // 8. Set auth state based on approval_status from response
    match station_resp.approval_status.as_str() {
        "approved" => {
            app_state.set_auth_state(StationAuthState::Registered {
                station_id: station_resp.id.clone(),
                station_name: station_name.clone(),
                fingerprint: fingerprint.clone(),
            });
        }
        _ => {
            app_state.set_auth_state(StationAuthState::PendingApproval {
                station_id: station_resp.id.clone(),
                station_name: station_name.clone(),
                fingerprint: fingerprint.clone(),
            });
        }
    }

    Ok(app_state.get_auth_snapshot())
}

/// Check the current approval status by querying the API.
///
/// Called from the pending-approval screen to poll for admin approval.
#[tauri::command]
pub async fn check_approval_status(
    app_state: State<'_, Arc<AppState>>,
) -> Result<AuthStateSnapshot, CommandError> {
    let api_client = app_state.get_api_client()?;

    // Get station_id from current auth state
    let station_id = {
        let guard = app_state.auth_state.lock();
        guard.station_id().map(|s| s.to_string())
    };

    let station_id = station_id.ok_or_else(|| CommandError {
        code: "NOT_REGISTERED".to_string(),
        message: "Station not registered -- cannot check approval".to_string(),
    })?;

    let approval_status = api_client
        .get_approval_status(&station_id)
        .await
        .map_err(|e| CommandError {
            code: "API_ERROR".to_string(),
            message: format!("Failed to check approval status: {e}"),
        })?;

    if approval_status == "approved" {
        // Transition from PendingApproval to Registered
        let guard = app_state.auth_state.lock();
        if let StationAuthState::PendingApproval {
            station_id,
            station_name,
            fingerprint,
        } = &*guard
        {
            let new_state = StationAuthState::Registered {
                station_id: station_id.clone(),
                station_name: station_name.clone(),
                fingerprint: fingerprint.clone(),
            };
            drop(guard);
            app_state.set_auth_state(new_state);
        }
    }

    Ok(app_state.get_auth_snapshot())
}

/// Authenticate an operator with email and password.
///
/// On success, saves the session file and transitions to OperatorLoggedIn.
#[tauri::command]
pub async fn operator_login(
    app_state: State<'_, Arc<AppState>>,
    email: String,
    password: String,
) -> Result<AuthStateSnapshot, CommandError> {
    let api_client = app_state.get_api_client()?;
    let app_data_dir = app_state.app_data_dir.clone();

    // Login via API
    let operator = login_operator(&api_client, &email, &password)
        .await
        .map_err(|e| CommandError {
            code: "LOGIN_FAILED".to_string(),
            message: format!("Login failed: {e}"),
        })?;

    // Get refresh token from API client to persist
    let refresh_token = api_client
        .get_refresh_token()
        .await
        .unwrap_or_default();

    // Save session to per-operator SessionStore (replaces old SessionFile::save)
    let session_store = SessionStore::new(app_data_dir.clone());
    let op_session = OperatorSession {
        refresh_token,
        operator_id: operator.id.clone(),
        operator_name: operator.name.clone(),
        operator_email: operator.email.clone(),
        last_used_at: chrono::Utc::now().to_rfc3339(),
    };
    session_store.save_session(&op_session).map_err(|e| CommandError {
        code: "SESSION_SAVE_ERROR".to_string(),
        message: format!("Failed to save session: {e}"),
    })?;
    session_store.set_active_operator(&operator.id).map_err(|e| CommandError {
        code: "SESSION_SAVE_ERROR".to_string(),
        message: format!("Failed to set active operator: {e}"),
    })?;

    // Extract station info from current auth state for the transition.
    // Only allow login from Registered or OperatorLoggedIn (re-login).
    // PendingApproval must NOT be allowed -- station needs admin approval first.
    let (station_id, station_name, fingerprint) = {
        let guard = app_state.auth_state.lock();
        match &*guard {
            StationAuthState::Registered {
                station_id,
                station_name,
                fingerprint,
            }
            | StationAuthState::OperatorLoggedIn {
                station_id,
                station_name,
                fingerprint,
                ..
            } => (
                station_id.clone(),
                station_name.clone(),
                fingerprint.clone(),
            ),
            StationAuthState::PendingApproval { .. } => {
                return Err(CommandError {
                    code: "STATION_NOT_APPROVED".to_string(),
                    message: "Station is pending admin approval -- login is not allowed yet".to_string(),
                });
            }
            StationAuthState::Unregistered => {
                return Err(CommandError {
                    code: "NOT_REGISTERED".to_string(),
                    message: "Station not registered -- cannot log in".to_string(),
                });
            }
        }
    };

    // Transition to OperatorLoggedIn
    app_state.set_auth_state(StationAuthState::OperatorLoggedIn {
        station_id,
        station_name,
        fingerprint,
        operator_id: operator.id,
        operator_name: operator.name,
        operator_email: operator.email,
    });

    Ok(app_state.get_auth_snapshot())
}

/// Log out the current operator.
///
/// Stops Dora session if running, clears task context, saves rotated
/// refresh token, clears API tokens, and reverts to Registered state
/// (station keeps its identity).
#[tauri::command]
pub async fn operator_logout(
    app_handle: AppHandle,
    app_state: State<'_, Arc<AppState>>,
) -> Result<AuthStateSnapshot, CommandError> {
    // Stop Dora session if running
    {
        let session_state = app_state.get_session_state();
        if !matches!(session_state, dora_lifecycle::DoraSessionState::Idle) {
            {
                let guard = app_state.health_cancel.lock();
                if let Some(ref token) = *guard {
                    token.cancel();
                }
            }
            {
                let guard = app_state.log_cancel.lock();
                if let Some(ref token) = *guard {
                    token.cancel();
                }
            }
            if let Err(e) = dora_lifecycle::session::stop_session(&app_handle, &app_state).await {
                log::warn!("Failed to stop Dora session during logout: {e}");
            }
        }
    }

    // Clear task context
    {
        let mut guard = app_state.task_context.lock();
        *guard = None;
    }

    let api_client = app_state.get_api_client()?;
    let app_data_dir = app_state.app_data_dir.clone();

    // Save current refresh token before clearing (it may have rotated)
    if let Some(refresh_token) = api_client.get_refresh_token().await {
        let auth = app_state.auth_state.lock();
        if let StationAuthState::OperatorLoggedIn {
            operator_id,
            operator_name,
            operator_email,
            ..
        } = &*auth
        {
            let session_store = SessionStore::new(app_data_dir.clone());
            let updated_session = OperatorSession {
                refresh_token,
                operator_id: operator_id.clone(),
                operator_name: operator_name.clone(),
                operator_email: operator_email.clone(),
                last_used_at: chrono::Utc::now().to_rfc3339(),
            };
            session_store.save_session(&updated_session).ok();
        }
    }

    // Clear tokens from API client
    logout_operator(&api_client).await;

    // Clear active operator pointer (but preserve cached session for fast re-login)
    let session_store = SessionStore::new(app_data_dir.clone());
    session_store.clear_active_operator().map_err(|e| CommandError {
        code: "SESSION_DELETE_ERROR".to_string(),
        message: format!("Failed to clear active operator: {e}"),
    })?;

    // Extract station info for state transition
    let (station_id, station_name, fingerprint) = {
        let guard = app_state.auth_state.lock();
        match &*guard {
            StationAuthState::OperatorLoggedIn {
                station_id,
                station_name,
                fingerprint,
                ..
            }
            | StationAuthState::Registered {
                station_id,
                station_name,
                fingerprint,
            }
            | StationAuthState::PendingApproval {
                station_id,
                station_name,
                fingerprint,
            } => (
                station_id.clone(),
                station_name.clone(),
                fingerprint.clone(),
            ),
            StationAuthState::Unregistered => {
                return Err(CommandError {
                    code: "NOT_REGISTERED".to_string(),
                    message: "Station not registered".to_string(),
                });
            }
        }
    };

    // Revert to Registered (NOT Unregistered -- station keeps identity)
    app_state.set_auth_state(StationAuthState::Registered {
        station_id,
        station_name,
        fingerprint,
    });

    Ok(app_state.get_auth_snapshot())
}

/// Get the current auth state snapshot (non-blocking).
#[tauri::command]
pub fn get_auth_state(app_state: State<'_, Arc<AppState>>) -> AuthStateSnapshot {
    app_state.get_auth_snapshot()
}

/// List cached operators for the operator picker UI.
///
/// Returns up to 10 operators sorted by most recently used first.
/// No refresh tokens are exposed -- only display info.
#[tauri::command]
pub fn get_cached_operators(
    app_state: State<'_, Arc<AppState>>,
) -> Result<Vec<CachedOperator>, CommandError> {
    let session_store = SessionStore::new(app_state.app_data_dir.clone());
    session_store.list_cached_operators().map_err(|e| CommandError {
        code: "SESSION_STORE_ERROR".to_string(),
        message: format!("Failed to list cached operators: {e}"),
    })
}

/// Remove a cached operator's session.
///
/// Deletes the operator's session file. If the removed operator is the
/// currently active one, also clears auth state to Registered and clears
/// API client tokens.
#[tauri::command]
pub async fn remove_cached_operator(
    app_state: State<'_, Arc<AppState>>,
    operator_id: String,
) -> Result<(), CommandError> {
    let session_store = SessionStore::new(app_state.app_data_dir.clone());

    // Check if the removed operator is the currently active one
    let is_active = {
        let guard = app_state.auth_state.lock();
        match &*guard {
            StationAuthState::OperatorLoggedIn {
                operator_id: active_id,
                ..
            } => active_id == &operator_id,
            _ => false,
        }
    };

    session_store.remove_session(&operator_id).map_err(|e| CommandError {
        code: "SESSION_STORE_ERROR".to_string(),
        message: format!("Failed to remove cached operator: {e}"),
    })?;

    // If the removed operator was active, clear auth state and API tokens
    if is_active {
        if let Ok(api_client) = app_state.get_api_client() {
            api_client.logout().await;
        }

        let (station_id, station_name, fingerprint) = {
            let guard = app_state.auth_state.lock();
            match &*guard {
                StationAuthState::OperatorLoggedIn {
                    station_id,
                    station_name,
                    fingerprint,
                    ..
                }
                | StationAuthState::Registered {
                    station_id,
                    station_name,
                    fingerprint,
                }
                | StationAuthState::PendingApproval {
                    station_id,
                    station_name,
                    fingerprint,
                } => (
                    station_id.clone(),
                    station_name.clone(),
                    fingerprint.clone(),
                ),
                StationAuthState::Unregistered => {
                    return Ok(());
                }
            }
        };

        app_state.set_auth_state(StationAuthState::Registered {
            station_id,
            station_name,
            fingerprint,
        });
    }

    Ok(())
}

/// Switch the active operator to a cached operator.
///
/// Handles the full transition atomically:
/// 1. Block if recording is in progress
/// 2. Stop Dora session if running (health monitor, log streams, dataflow)
/// 3. Clear task context
/// 4. Save current operator's rotated refresh token
/// 5. Load + validate target operator's session
/// 6. On success: transition auth state
/// 7. On failure: remove stale session, restore previous operator's tokens
#[tauri::command]
pub async fn switch_operator(
    app_handle: AppHandle,
    app_state: State<'_, Arc<AppState>>,
    operator_id: String,
) -> Result<AuthStateSnapshot, CommandError> {
    // 1. Recording guard: block if recording is active
    {
        let status = app_state.status.lock();
        if status.recording.is_recording {
            return Err(CommandError {
                code: "RECORDING_IN_PROGRESS".to_string(),
                message: "Stop or discard the current recording before switching operators"
                    .to_string(),
            });
        }
    }

    // 2. Stop Dora session if running (cancel health + logs, stop dataflow)
    {
        let session_state = app_state.get_session_state();
        if !matches!(session_state, dora_lifecycle::DoraSessionState::Idle) {
            // Cancel health monitor
            {
                let guard = app_state.health_cancel.lock();
                if let Some(ref token) = *guard {
                    token.cancel();
                }
            }
            // Cancel log streams
            {
                let guard = app_state.log_cancel.lock();
                if let Some(ref token) = *guard {
                    token.cancel();
                }
            }
            if let Err(e) = dora_lifecycle::session::stop_session(&app_handle, &app_state).await {
                log::warn!("Failed to stop Dora session during operator switch: {e}");
                // Non-fatal: continue with the switch
            }
        }
    }

    // 3. Clear task context
    {
        let mut guard = app_state.task_context.lock();
        *guard = None;
    }

    let api_client = app_state.get_api_client()?;
    let session_store = SessionStore::new(app_state.app_data_dir.clone());

    // 4. Save current operator's tokens (refresh may have rotated since login)
    let saved_refresh = api_client.get_refresh_token().await;
    if let Some(ref current_refresh) = saved_refresh {
        let auth = app_state.auth_state.lock();
        if let StationAuthState::OperatorLoggedIn {
            operator_id: current_id,
            operator_name,
            operator_email,
            ..
        } = &*auth
        {
            let current_session = OperatorSession {
                refresh_token: current_refresh.clone(),
                operator_id: current_id.clone(),
                operator_name: operator_name.clone(),
                operator_email: operator_email.clone(),
                last_used_at: chrono::Utc::now().to_rfc3339(),
            };
            session_store.save_session(&current_session).ok();
        }
    }

    // 5. Load target operator's session
    let target_session = session_store
        .load_session(&operator_id)
        .map_err(|e| CommandError {
            code: "SESSION_LOAD_ERROR".to_string(),
            message: format!("Failed to load session for operator: {e}"),
        })?
        .ok_or_else(|| CommandError {
            code: "SESSION_NOT_FOUND".to_string(),
            message: "No cached session found for this operator".to_string(),
        })?;

    // 6. Token swap: set target's refresh token and attempt refresh
    api_client
        .set_tokens(String::new(), target_session.refresh_token.clone())
        .await;

    match api_client.refresh_token().await {
        Ok(()) => {
            // 7a. SUCCESS: Update auth state to target operator
            let (station_id, station_name, fingerprint) = {
                let guard = app_state.auth_state.lock();
                match &*guard {
                    StationAuthState::OperatorLoggedIn {
                        station_id,
                        station_name,
                        fingerprint,
                        ..
                    }
                    | StationAuthState::Registered {
                        station_id,
                        station_name,
                        fingerprint,
                    }
                    | StationAuthState::PendingApproval {
                        station_id,
                        station_name,
                        fingerprint,
                    } => (
                        station_id.clone(),
                        station_name.clone(),
                        fingerprint.clone(),
                    ),
                    StationAuthState::Unregistered => {
                        return Err(CommandError {
                            code: "NOT_REGISTERED".to_string(),
                            message: "Station not registered".to_string(),
                        });
                    }
                }
            };

            app_state.set_auth_state(StationAuthState::OperatorLoggedIn {
                station_id,
                station_name,
                fingerprint,
                operator_id: target_session.operator_id.clone(),
                operator_name: target_session.operator_name.clone(),
                operator_email: target_session.operator_email.clone(),
            });

            // Update session store: set active + update last_used_at + save rotated refresh token
            session_store.set_active_operator(&target_session.operator_id).ok();
            if let Some(new_refresh) = api_client.get_refresh_token().await {
                let updated = OperatorSession {
                    refresh_token: new_refresh,
                    operator_id: target_session.operator_id,
                    operator_name: target_session.operator_name,
                    operator_email: target_session.operator_email,
                    last_used_at: chrono::Utc::now().to_rfc3339(),
                };
                session_store.save_session(&updated).ok();
            }

            Ok(app_state.get_auth_snapshot())
        }
        Err(_) => {
            // 7b. FAILURE: Remove stale session, restore previous operator's tokens
            log::warn!(
                "Token refresh failed for operator {}. Removing stale session.",
                target_session.operator_name
            );
            session_store.remove_session(&operator_id).ok();

            // Restore previous operator's tokens if we had them
            if let Some(prev_refresh) = saved_refresh {
                api_client.set_tokens(String::new(), prev_refresh).await;
                // Attempt to re-validate the previous operator's token
                let _ = api_client.refresh_token().await;
            } else {
                api_client.logout().await;
            }

            Err(CommandError {
                code: "SESSION_EXPIRED".to_string(),
                message: format!(
                    "Session expired for {}. Please sign in with password.",
                    target_session.operator_name
                ),
            })
        }
    }
}

// ---------------------------------------------------------------------------
// Server configuration commands
// ---------------------------------------------------------------------------

/// Return the API URL from the `TELEOP_API_URL` environment variable, if set.
///
/// Called by the setup wizard on mount to pre-populate the server URL field,
/// so operators don't have to type it after running `setup-station.sh`.
#[tauri::command]
pub fn get_env_api_url() -> Option<String> {
    IdentityConfig::api_url_from_env()
}

/// Return the API URL currently persisted in the identity config.
///
/// Falls back to the `TELEOP_API_URL` env var if no identity exists yet
/// (pre-registration). Used by ServerTab and ChangeServerDialog to show
/// the actual configured URL rather than the env var (which may differ
/// after the user changed it via update_api_url).
#[tauri::command]
pub fn get_configured_api_url(
    app_state: State<'_, Arc<AppState>>,
) -> Option<String> {
    let app_data_dir = app_state.app_data_dir.clone();
    match IdentityConfig::load(&app_data_dir) {
        Ok(Some(config)) => Some(config.api_url),
        _ => IdentityConfig::api_url_from_env(),
    }
}

/// Update the API URL in the persisted identity config.
///
/// Used when an operator needs to point the station at a different server
/// (e.g. the facility server IP changed). Requires the station to be
/// registered (identity config must already exist).
///
/// After updating, the app should be restarted so the API client
/// reconnects to the new URL.
#[tauri::command]
pub async fn update_api_url(
    app_state: State<'_, Arc<AppState>>,
    new_url: String,
) -> Result<(), CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();

    let mut config = IdentityConfig::load(&app_data_dir)
        .map_err(|e| CommandError {
            code: "CONFIG_ERROR".to_string(),
            message: format!("Failed to load identity config: {e}"),
        })?
        .ok_or_else(|| CommandError {
            code: "NOT_REGISTERED".to_string(),
            message: "Station not registered — cannot update API URL".to_string(),
        })?;

    config.api_url = new_url.clone();
    config.save(&app_data_dir).map_err(|e| CommandError {
        code: "CONFIG_ERROR".to_string(),
        message: format!("Failed to save identity config: {e}"),
    })?;

    log::info!("API URL updated to {new_url} — restart app to reconnect");
    Ok(())
}

// ---------------------------------------------------------------------------
// Storage config commands
// ---------------------------------------------------------------------------

/// Return the current storage (S3/MinIO) configuration.
///
/// Returns the active config with the source ("persisted" if loaded from
/// storage/config.json, "env" if from environment variables). The secret key
/// is masked for display safety.
#[tauri::command]
pub fn get_storage_config(
    app_state: State<'_, Arc<AppState>>,
) -> Result<serde_json::Value, CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();

    // Check for persisted config first, then fall back to env
    let (endpoint, access_key, secret_key, bucket, region, api_url, source) =
        match crate::storage_config::StorageConfig::load(&app_data_dir) {
            Ok(Some(sc)) if sc.is_complete() => {
                let api_url = sc.api_url.clone();
                (sc.endpoint, sc.access_key, sc.secret_key, sc.bucket, sc.region, api_url, "persisted")
            }
            _ => {
                let s3 = S3Config::from_env();
                (s3.endpoint, s3.access_key, s3.secret_key, s3.bucket, s3.region, None, "env")
            }
        };

    // For api_url: use persisted value, fall back to TELEOP_API_URL env var
    let api_url = api_url.or_else(|| std::env::var("TELEOP_API_URL").ok());

    let masked = if secret_key.len() > 4 {
        format!("{}****", &secret_key[..4])
    } else {
        "****".to_string()
    };

    Ok(serde_json::json!({
        "endpoint": endpoint,
        "access_key": access_key,
        "secret_key_masked": masked,
        "bucket": bucket,
        "region": region,
        "api_url": api_url,
        "source": source,
    }))
}

/// Persist new storage credentials to `storage/config.json` and update
/// in-process environment variables so the upload loop picks them up
/// immediately (no restart required).
#[tauri::command]
pub async fn update_storage_config(
    app_state: State<'_, Arc<AppState>>,
    endpoint: String,
    access_key: String,
    secret_key: String,
    bucket: String,
    region: String,
    api_url: Option<String>,
) -> Result<(), CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();

    let sc = crate::storage_config::StorageConfig {
        endpoint: endpoint.clone(),
        access_key: access_key.clone(),
        secret_key: secret_key.clone(),
        bucket: bucket.clone(),
        region: region.clone(),
        api_url: api_url.clone(),
        auto_cleanup: true,
        cleanup_threshold_pct: 85,
        cleanup_target_pct: 70,
        min_retention_hours: 24,
    };

    if !sc.is_complete() {
        return Err(CommandError {
            code: "VALIDATION_ERROR".to_string(),
            message: "All storage fields are required".to_string(),
        });
    }

    sc.save(&app_data_dir)?;

    // NOTE: We intentionally do NOT call std::env::set_var() here.
    // set_var is unsound in multithreaded programs (background upload/heartbeat
    // loops may be reading env vars concurrently). The upload loop already
    // re-reads S3Config::load() each iteration, which picks up the persisted
    // storage/config.json written by sc.save() above.

    log::info!("Storage config updated: endpoint={endpoint}, bucket={bucket}");
    Ok(())
}

/// Provision R2 storage credentials from the central API.
///
/// Fetches org-wide R2 credentials via the station's Ed25519 auth,
/// saves them as the active StorageConfig, and tests connectivity.
/// Delegates to [`s3_pusher::auto_provision_storage`] so the same
/// provisioning logic is shared with the upload loop's auto-provision.
#[tauri::command]
pub async fn provision_storage(
    app_state: State<'_, Arc<AppState>>,
) -> Result<serde_json::Value, CommandError> {
    let api_client = app_state.get_api_client()?;

    let station_id = {
        let auth = app_state.auth_state.lock();
        auth.station_id().map(|s| s.to_string())
    };
    let station_id = station_id.ok_or_else(|| CommandError {
        code: "NOT_REGISTERED".to_string(),
        message: "Station ID not available".to_string(),
    })?;

    let config = crate::s3_pusher::auto_provision_storage(&api_client, &station_id, &app_state.app_data_dir)
        .await
        .map_err(|e| CommandError {
            code: "API_ERROR".to_string(),
            message: e,
        })?;

    Ok(serde_json::json!({
        "endpoint": config.endpoint,
        "bucket": config.bucket,
        "region": config.region,
    }))
}

/// Test S3 storage connectivity by running a `head_bucket` call against the
/// provided credentials. Returns a JSON object with `success` and `message`.
///
/// Uses the same S3 client builder as the upload loop (`create_s3_client_pub`)
/// to avoid configuration drift. The only difference is the error is returned
/// immediately instead of retried.
#[tauri::command]
pub async fn test_storage_connection(
    endpoint: String,
    access_key: String,
    secret_key: String,
    bucket: String,
    region: String,
) -> Result<serde_json::Value, CommandError> {
    use aws_sdk_s3::error::DisplayErrorContext;

    // Ensure the endpoint has a scheme — without it the AWS SDK tries HTTPS
    // and the hyper connector fails with an opaque "dispatch failure".
    let endpoint = if !endpoint.starts_with("http://") && !endpoint.starts_with("https://") {
        format!("http://{endpoint}")
    } else {
        endpoint
    };

    // Reuse the same client builder as the upload loop to avoid config drift.
    let config = S3Config {
        endpoint: endpoint.clone(),
        access_key,
        secret_key,
        bucket: bucket.clone(),
        region,
    };
    let client = crate::s3_pusher::create_s3_client_pub(&config);

    match client.head_bucket().bucket(&bucket).send().await {
        Ok(_) => Ok(serde_json::json!({
            "success": true,
            "message": format!("Connected to bucket '{bucket}' at {endpoint}"),
        })),
        Err(e) => {
            // DisplayErrorContext unwraps the full error chain — e.to_string()
            // on a DispatchFailure only shows "dispatch failure" with no cause.
            let full_err = format!("{}", DisplayErrorContext(&e));
            log::warn!("Storage connection test failed: {full_err}");

            let message = if full_err.contains("connection refused") {
                format!(
                    "Connection refused at {endpoint} — MinIO or the proxy (nginx) is not running"
                )
            } else if full_err.contains("dispatch failure") || full_err.contains("connector error") {
                format!(
                    "Cannot reach {endpoint} — verify the IP/port is correct and \
                     the facility server is reachable from this station. Detail: {full_err}"
                )
            } else if full_err.contains("timeout") || full_err.contains("timed out") {
                format!("Connection timed out reaching {endpoint} — check firewall and network")
            } else if full_err.contains("403")
                || full_err.contains("AccessDenied")
                || full_err.contains("Access Denied")
                || full_err.contains("InvalidAccessKeyId")
                || full_err.contains("SignatureDoesNotMatch")
            {
                "Access denied — check your access key and secret key".to_string()
            } else if full_err.contains("404") || full_err.contains("NoSuchBucket") || full_err.contains("NotFound") {
                format!("Bucket '{bucket}' does not exist on {endpoint}")
            } else {
                format!("Connection failed: {full_err}")
            };
            Ok(serde_json::json!({
                "success": false,
                "message": message,
            }))
        }
    }
}

/// Test storage using the persisted config (no need to pass credentials).
///
/// Reads `storage/config.json` and runs `head_bucket` against the saved
/// endpoint + credentials. Used by the pending approval screen to verify
/// that facility enrollment configured storage correctly.
#[tauri::command]
pub async fn test_persisted_storage(
    app_state: State<'_, Arc<AppState>>,
) -> Result<serde_json::Value, CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();
    let config = crate::storage_config::StorageConfig::load(&app_data_dir)?;

    let config = config.ok_or_else(|| CommandError {
        code: "NOT_CONFIGURED".to_string(),
        message: "No storage configuration found. Enroll with a facility first.".to_string(),
    })?;

    if !config.is_complete() {
        return Err(CommandError {
            code: "INCOMPLETE_CONFIG".to_string(),
            message: "Storage configuration is incomplete.".to_string(),
        });
    }

    // Delegate to the existing test logic
    test_storage_connection(
        config.endpoint,
        config.access_key,
        config.secret_key,
        config.bucket,
        config.region,
    )
    .await
}

// ---------------------------------------------------------------------------
// Facility discovery commands
// ---------------------------------------------------------------------------

/// Discover facility servers on the LAN via mDNS.
///
/// Returns a list of discovered facilities (may be empty if none found
/// within the 3-second timeout). The station can then fetch facility info
/// and enroll with a selected facility.
#[tauri::command]
pub async fn discover_facility() -> Result<Vec<crate::facility_discovery::DiscoveredFacility>, CommandError> {
    crate::facility_discovery::discover_facilities().await
}

/// Fetch info from a facility API at the given URL.
///
/// Used after mDNS discovery or manual URL entry to confirm the facility
/// is valid before enrollment.
#[tauri::command]
pub async fn get_facility_info(
    api_url: String,
) -> Result<crate::facility_discovery::FacilityInfo, CommandError> {
    crate::facility_discovery::fetch_facility_info(&api_url).await
}

/// Enroll this station with a facility to obtain per-station MinIO credentials.
///
/// Requires an enrollment token from the facility admin. On success, persists
/// the StorageConfig and FacilityConfig so the station can immediately start
/// uploading without manual credential entry.
#[tauri::command]
pub async fn enroll_station(
    app_state: State<'_, Arc<AppState>>,
    api_url: String,
    enrollment_token: String,
    station_name: String,
    station_type: String,
) -> Result<crate::facility_discovery::EnrollmentResult, CommandError> {
    use crate::facility_discovery;
    use crate::identity::{compute_hardware_fingerprint, load_signing_key, StationKeypair};

    let app_data_dir = app_state.app_data_dir.clone();

    // Load existing keypair (station must be registered first via generate_identity)
    let key_bytes = load_signing_key(&app_data_dir).map_err(|e| CommandError {
        code: "IDENTITY_ERROR".to_string(),
        message: format!(
            "Station identity not found — complete the Server setup first. Error: {e}"
        ),
    })?;
    let keypair = StationKeypair::from_bytes(&key_bytes).map_err(|e| CommandError {
        code: "IDENTITY_ERROR".to_string(),
        message: format!("Invalid keypair: {e}"),
    })?;

    let public_key_b64 = keypair.public_key_base64();
    let fingerprint = compute_hardware_fingerprint().map_err(|e| CommandError {
        code: "IDENTITY_ERROR".to_string(),
        message: format!("Failed to compute hardware fingerprint: {e}"),
    })?;

    // Enroll with facility
    let result = facility_discovery::enroll_with_facility(
        &api_url,
        &enrollment_token,
        &station_name,
        &public_key_b64,
        &fingerprint,
        &station_type,
    )
    .await?;

    // Save FacilityConfig FIRST — if this fails, we haven't committed any state
    let fc = facility_discovery::FacilityConfig {
        api_url: api_url.clone(),
        facility_id: result.facility_id.clone(),
        facility_name: result.facility_name.clone(),
        station_id: result.station_id.clone(),
        credential_expires_at: result.credential_expires_at.clone(),
    };
    fc.save(&app_data_dir)?;

    // Auto-save StorageConfig — no manual paste needed!
    let sc = crate::storage_config::StorageConfig {
        endpoint: result.minio_endpoint.clone(),
        access_key: result.access_key.clone(),
        secret_key: result.secret_key.clone(),
        bucket: result.bucket.clone(),
        region: result.region.clone(),
        api_url: None,
        auto_cleanup: true,
        cleanup_threshold_pct: 85,
        cleanup_target_pct: 70,
        min_retention_hours: 24,
    };
    sc.save(&app_data_dir)?;

    // No env::set_var — the upload loop re-reads persisted StorageConfig
    // on each tick. set_var is also unsound in multi-threaded Rust.

    log::info!(
        "Enrolled with facility '{}' — station_id={}, access_key={}",
        result.facility_name,
        result.station_id,
        &result.access_key[..result.access_key.len().min(8)],
    );

    Ok(result)
}

/// Refresh MinIO credentials from the facility.
///
/// Called when credentials are approaching expiry. Signs the request with
/// the station's Ed25519 key for authentication.
#[tauri::command]
pub async fn refresh_credentials(
    app_state: State<'_, Arc<AppState>>,
) -> Result<crate::facility_discovery::CredentialRefreshResult, CommandError> {
    use crate::facility_discovery;
    use crate::identity::{load_signing_key, StationKeypair};

    let app_data_dir = app_state.app_data_dir.clone();

    // Load facility config
    let fc = facility_discovery::FacilityConfig::load(&app_data_dir)?
        .ok_or_else(|| CommandError {
            code: "NOT_ENROLLED".to_string(),
            message: "Station is not enrolled with any facility".to_string(),
        })?;

    // Load signing key
    let key_bytes = load_signing_key(&app_data_dir).map_err(|e| CommandError {
        code: "IDENTITY_ERROR".to_string(),
        message: format!("Failed to load signing key: {e}"),
    })?;
    let keypair = StationKeypair::from_bytes(&key_bytes).map_err(|e| CommandError {
        code: "IDENTITY_ERROR".to_string(),
        message: format!("Invalid keypair: {e}"),
    })?;

    let result = facility_discovery::refresh_facility_credentials(
        &fc.api_url,
        &fc.station_id,
        &keypair.signing_key(),
    )
    .await?;

    // Update StorageConfig with new credentials
    match crate::storage_config::StorageConfig::load(&app_data_dir) {
        Ok(Some(mut sc)) => {
            sc.access_key = result.access_key.clone();
            sc.secret_key = result.secret_key.clone();
            sc.save(&app_data_dir)?;
        }
        Ok(None) => {
            // StorageConfig was deleted or never created — this shouldn't happen
            // after enrollment, but recover by logging an error. The upload loop
            // won't work without a StorageConfig file.
            log::error!(
                "StorageConfig missing during credential refresh — \
                 new credentials cannot be persisted. Re-enroll with the facility."
            );
            return Err(CommandError {
                code: "STORAGE_CONFIG_MISSING".to_string(),
                message: "Storage config is missing. Re-enroll with the facility to restore it.".to_string(),
            });
        }
        Err(e) => {
            log::error!("Failed to load StorageConfig during refresh: {e}");
            return Err(CommandError {
                code: "STORAGE_CONFIG_ERROR".to_string(),
                message: format!("Failed to load storage config: {e}"),
            });
        }
    }

    // Update FacilityConfig with new expiry date
    let mut updated_fc = fc;
    updated_fc.credential_expires_at = result.credential_expires_at.clone();
    updated_fc.save(&app_data_dir)?;

    // No env::set_var — the upload loop re-reads persisted StorageConfig.

    log::info!(
        "Credentials refreshed — new access_key={}, expires={}",
        result.access_key, result.credential_expires_at,
    );

    Ok(result)
}

/// Get the current facility enrollment status.
#[tauri::command]
pub fn get_facility_status(
    app_state: State<'_, Arc<AppState>>,
) -> Result<serde_json::Value, CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();

    match crate::facility_discovery::FacilityConfig::load(&app_data_dir)? {
        Some(fc) => Ok(serde_json::json!({
            "enrolled": true,
            "facility_id": fc.facility_id,
            "facility_name": fc.facility_name,
            "station_id": fc.station_id,
            "api_url": fc.api_url,
            "credential_expires_at": fc.credential_expires_at,
        })),
        None => Ok(serde_json::json!({
            "enrolled": false,
        })),
    }
}

/// Clear the facility enrollment config and associated storage config.
///
/// Removes `facility/config.json` and `storage/config.json` so the station
/// can re-enroll with a different facility or switch to manual credentials.
#[tauri::command]
pub fn clear_facility_config(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();

    let facility_path = app_data_dir.join("facility").join("config.json");
    if facility_path.exists() {
        std::fs::remove_file(&facility_path).map_err(|e| CommandError {
            code: "IO_ERROR".to_string(),
            message: format!("Failed to remove facility config: {e}"),
        })?;
    }

    let storage_path = app_data_dir.join("storage").join("config.json");
    if storage_path.exists() {
        std::fs::remove_file(&storage_path).map_err(|e| CommandError {
            code: "IO_ERROR".to_string(),
            message: format!("Failed to remove storage config: {e}"),
        })?;
    }

    log::info!("Facility and storage config cleared");
    Ok(())
}

// ---------------------------------------------------------------------------
// Connection commands
// ---------------------------------------------------------------------------

/// Connect to the Dora dataflow at the given Unix socket path.
/// If `socket_path` is empty, defaults to `/tmp/dora_teleop_control.sock`.
#[tauri::command]
pub async fn connect_dora(
    app_state: State<'_, Arc<AppState>>,
    socket_path: String,
) -> Result<(), CommandError> {
    let path = if socket_path.is_empty() {
        "/tmp/dora_teleop_control.sock".to_string()
    } else {
        socket_path
    };
    let tx = get_ipc_tx(&app_state)?;
    tx.send(IpcCommand::Connect(path))
        .await
        .map_err(|e| CommandError {
            code: "SEND_FAILED".to_string(),
            message: format!("Failed to send connect command: {}", e),
        })?;
    Ok(())
}

/// Disconnect from the Dora dataflow.
#[tauri::command]
pub async fn disconnect_dora(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let tx = get_ipc_tx(&app_state)?;
    tx.send(IpcCommand::Disconnect)
        .await
        .map_err(|e| CommandError {
            code: "SEND_FAILED".to_string(),
            message: format!("Failed to send disconnect command: {}", e),
        })?;
    Ok(())
}

// ---------------------------------------------------------------------------
// Status commands
// ---------------------------------------------------------------------------

/// Get the current Dora status snapshot (non-blocking, microsecond lock).
#[tauri::command]
pub fn get_dora_status(app_state: State<'_, Arc<AppState>>) -> StatusSnapshot {
    app_state.get_status_snapshot()
}

// ---------------------------------------------------------------------------
// Lease commands
// ---------------------------------------------------------------------------

/// Acquire the control lease. Does NOT wait for the response -- lease
/// grant/deny arrives asynchronously via the "dora:status" event.
#[tauri::command]
pub async fn acquire_lease(
    app_state: State<'_, Arc<AppState>>,
    client_name: Option<String>,
) -> Result<(), CommandError> {
    let tx = get_ipc_tx(&app_state)?;
    let msg = OutgoingMessage::acquire_lease(client_name);
    let (_resp_tx, _resp_rx) = oneshot::channel();
    tx.send(IpcCommand::Send(msg, _resp_tx))
        .await
        .map_err(|e| CommandError {
            code: "SEND_FAILED".to_string(),
            message: format!("Failed to send acquire_lease command: {}", e),
        })?;
    // Do NOT await _resp_rx -- lease result comes via event
    Ok(())
}

/// Release the control lease. Does NOT wait for the response -- lease
/// release confirmation arrives asynchronously via the "dora:status" event.
#[tauri::command]
pub async fn release_lease(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let tx = get_ipc_tx(&app_state)?;
    let msg = OutgoingMessage::release_lease();
    let (_resp_tx, _resp_rx) = oneshot::channel();
    tx.send(IpcCommand::Send(msg, _resp_tx))
        .await
        .map_err(|e| CommandError {
            code: "SEND_FAILED".to_string(),
            message: format!("Failed to send release_lease command: {}", e),
        })?;
    // Do NOT await _resp_rx -- release confirmation comes via event
    Ok(())
}

// ---------------------------------------------------------------------------
// Teleop commands
// ---------------------------------------------------------------------------

/// Enable teleoperation. Fire-and-forget -- result comes via status broadcast.
#[tauri::command]
pub async fn enable_teleop(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let tx = get_ipc_tx(&app_state)?;
    let msg = OutgoingMessage::enable_teleop(true);
    let (_resp_tx, _resp_rx) = oneshot::channel();
    tx.send(IpcCommand::Send(msg, _resp_tx))
        .await
        .map_err(|e| CommandError {
            code: "SEND_FAILED".to_string(),
            message: format!("Failed to send enable_teleop command: {}", e),
        })?;
    Ok(())
}

/// Disable teleoperation. Fire-and-forget -- result comes via status broadcast.
#[tauri::command]
pub async fn disable_teleop(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let tx = get_ipc_tx(&app_state)?;
    let msg = OutgoingMessage::enable_teleop(false);
    let (_resp_tx, _resp_rx) = oneshot::channel();
    tx.send(IpcCommand::Send(msg, _resp_tx))
        .await
        .map_err(|e| CommandError {
            code: "SEND_FAILED".to_string(),
            message: format!("Failed to send disable_teleop command: {}", e),
        })?;
    Ok(())
}

/// Set the control mode (teleop or policy). Sends `set_control_mode` via IPC
/// and waits for an acknowledgement (with timeout handled by ipc_client).
#[tauri::command]
pub async fn set_control_mode(
    app_state: State<'_, Arc<AppState>>,
    mode: String,
) -> Result<(), CommandError> {
    let tx = get_ipc_tx(&app_state)?;
    let msg = OutgoingMessage::set_control_mode(mode);
    let (response_tx, response_rx) = oneshot::channel();
    tx.send(IpcCommand::Send(msg, response_tx))
        .await
        .map_err(|_| CommandError {
            code: "SEND_FAILED".to_string(),
            message: "Failed to send set_control_mode to IPC client".to_string(),
        })?;
    // Wait for ack (with timeout handled by ipc_client)
    match response_rx.await {
        Ok(Ok(_)) => Ok(()),
        Ok(Err(e)) => Err(CommandError {
            code: "IPC_ERROR".to_string(),
            message: e.to_string(),
        }),
        Err(_) => Err(CommandError {
            code: "TIMEOUT".to_string(),
            message: "Timed out waiting for set_control_mode response".to_string(),
        }),
    }
}

/// Load a VLA model on the inference node. Sends `load_model` via IPC.
#[tauri::command]
pub async fn load_model(
    app_state: State<'_, Arc<AppState>>,
    policy_path: String,
    device: Option<String>,
    task_instruction: Option<String>,
) -> Result<(), CommandError> {
    let tx = get_ipc_tx(&app_state)?;
    let msg = OutgoingMessage::load_model(
        policy_path,
        device.unwrap_or_default(),
        task_instruction.unwrap_or_default(),
    );
    let (response_tx, response_rx) = oneshot::channel();
    tx.send(IpcCommand::Send(msg, response_tx))
        .await
        .map_err(|_| CommandError {
            code: "SEND_FAILED".to_string(),
            message: "Failed to send load_model to IPC client".to_string(),
        })?;
    match response_rx.await {
        Ok(Ok(_)) => Ok(()),
        Ok(Err(e)) => Err(CommandError {
            code: "IPC_ERROR".to_string(),
            message: e.to_string(),
        }),
        Err(_) => Err(CommandError {
            code: "TIMEOUT".to_string(),
            message: "Timed out waiting for load_model response".to_string(),
        }),
    }
}

/// Unload the current VLA model. Sends `unload_model` via IPC.
#[tauri::command]
pub async fn unload_model(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let tx = get_ipc_tx(&app_state)?;
    let msg = OutgoingMessage::unload_model();
    let (response_tx, response_rx) = oneshot::channel();
    tx.send(IpcCommand::Send(msg, response_tx))
        .await
        .map_err(|_| CommandError {
            code: "SEND_FAILED".to_string(),
            message: "Failed to send unload_model to IPC client".to_string(),
        })?;
    match response_rx.await {
        Ok(Ok(_)) => Ok(()),
        Ok(Err(e)) => Err(CommandError {
            code: "IPC_ERROR".to_string(),
            message: e.to_string(),
        }),
        Err(_) => Err(CommandError {
            code: "TIMEOUT".to_string(),
            message: "Timed out waiting for unload_model response".to_string(),
        }),
    }
}

/// Emergency stop. NEVER fails from the Tauri side.
///
/// If IPC channel is closed or send fails, logs the error but returns Ok(())
/// to ensure the frontend never sees an error from e-stop invocation.
/// Also disables teleop in local state immediately.
#[tauri::command]
pub async fn emergency_stop(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    // Immediately update local state -- teleop off
    {
        let mut status = app_state.status.lock();
        status.teleop.enabled = false;
    }

    // Attempt to send the emergency stop over IPC
    let tx_result = app_state.ipc_tx.lock().clone();
    if let Some(tx) = tx_result {
        let msg = OutgoingMessage::emergency_stop();
        let (_resp_tx, _resp_rx) = oneshot::channel();
        if let Err(e) = tx.send(IpcCommand::Send(msg, _resp_tx)).await {
            eprintln!("[ESTOP] IPC send failed (channel closed?): {}", e);
        }
    } else {
        eprintln!("[ESTOP] IPC not initialized -- local state updated only");
    }

    // NEVER return an error
    Ok(())
}

// ---------------------------------------------------------------------------
// Camera commands
// ---------------------------------------------------------------------------

/// Get the latest camera frames from the shared buffer (non-blocking, microsecond lock).
///
/// Uses parking_lot::RwLock read lock so multiple invoke() calls can read
/// concurrently without blocking writers for more than microseconds.
#[tauri::command]
pub fn get_camera_frames(app_state: State<'_, Arc<AppState>>) -> Vec<CameraFrameItem> {
    let frames = app_state.camera_frames.read();
    frames.values().cloned().collect()
}

/// Get the latest preview frames from the hardware setup preview cache.
///
/// Same pattern as get_camera_frames but reads from the preview_frames RwLock
/// populated by preview threads (not the Dora recording path).
#[tauri::command]
pub fn get_preview_frames(app_state: State<'_, Arc<AppState>>) -> Vec<CameraFrameItem> {
    let frames = app_state.preview_frames.read();
    frames.values().cloned().collect()
}

// ---------------------------------------------------------------------------
// Recording commands
// ---------------------------------------------------------------------------

/// Start recording an episode. Requires an active connection, lease, and
/// operator login (auth gate).
///
/// Constructs a StartRecording outgoing message and sends via IPC channel.
/// Pre-checks auth state, connection, and lease status before sending.
#[tauri::command]
pub async fn start_recording(
    app_state: State<'_, Arc<AppState>>,
    dataset_path: String,
    task: String,
    cameras: Vec<String>,
    episode_index: Option<u32>,
) -> Result<(), CommandError> {
    // Auth gate: only OperatorLoggedIn can record
    {
        let auth = app_state.auth_state.lock();
        if !auth.can_record() {
            return Err(CommandError {
                code: "AUTH_NOT_READY".to_string(),
                message: "Must be logged in as operator to record".to_string(),
            });
        }
    }

    // Pre-check: must be connected and hold lease
    {
        let status = app_state.status.lock();
        if status.connection_status != "connected" {
            return Err(CommandError {
                code: "NOT_CONNECTED".to_string(),
                message: "Must be connected to start recording".to_string(),
            });
        }
        if !status.lease.held {
            return Err(CommandError {
                code: "LEASE_NOT_HELD".to_string(),
                message: "Must hold lease to start recording".to_string(),
            });
        }
    }

    // Resolve recorder camera names from active hardware assignments so recording
    // always matches the generated YAML wiring, even if GUI status cameras are stale.
    let resolved_cameras = {
        let profile = app_state.get_hardware_profile();
        let task_context = app_state.task_context.lock().clone();
        let required_roles = profile.active_camera_roles(&task_context);
        let active_assignments = profile.active_camera_assignments(&task_context);
        let task_has_explicit_camera_roles = task_context
            .as_ref()
            .map(|ctx| !ctx.cameras.is_empty())
            .unwrap_or(false);

        if task_has_explicit_camera_roles {
            let missing_roles: Vec<String> = required_roles
                .iter()
                .filter(|role| !active_assignments.contains_key(*role))
                .cloned()
                .collect();
            if !missing_roles.is_empty() {
                return Err(CommandError {
                    code: "MISSING_CAMERA_ASSIGNMENTS".to_string(),
                    message: format!(
                        "Missing required camera role assignment(s): {}",
                        missing_roles.join(", ")
                    ),
                });
            }
        }

        if active_assignments.is_empty() {
            // Fallback to the caller-provided list when no assignments are available.
            cameras
        } else {
            let mut roles: Vec<String> = active_assignments.keys().cloned().collect();
            roles.sort();
            roles
                .into_iter()
                .map(|role| role_to_camera_name(&role).to_string())
                .filter(|name| !name.is_empty())
                .collect()
        }
    };

    if resolved_cameras.is_empty() {
        return Err(CommandError {
            code: "NO_CAMERAS".to_string(),
            message: "No active camera assignments found for recording".to_string(),
        });
    }

    let tx = get_ipc_tx(&app_state)?;
    let ep_idx = episode_index.unwrap_or(0);
    let msg = OutgoingMessage::start_recording(dataset_path, task, resolved_cameras, ep_idx);
    let (_resp_tx, _resp_rx) = oneshot::channel();
    tx.send(IpcCommand::Send(msg, _resp_tx))
        .await
        .map_err(|e| CommandError {
            code: "SEND_FAILED".to_string(),
            message: format!("Failed to send start_recording command: {}", e),
        })?;
    Ok(())
}

/// Stop the current recording. Sends StopRecording via IPC channel.
#[tauri::command]
pub async fn stop_recording(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let tx = get_ipc_tx(&app_state)?;
    let msg = OutgoingMessage::stop_recording();
    let (_resp_tx, _resp_rx) = oneshot::channel();
    tx.send(IpcCommand::Send(msg, _resp_tx))
        .await
        .map_err(|e| CommandError {
            code: "SEND_FAILED".to_string(),
            message: format!("Failed to send stop_recording command: {}", e),
        })?;
    Ok(())
}

/// Discard the current recording. Sends DiscardRecording via IPC channel.
#[tauri::command]
pub async fn discard_recording(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let tx = get_ipc_tx(&app_state)?;
    let msg = OutgoingMessage::discard_recording();
    let (_resp_tx, _resp_rx) = oneshot::channel();
    tx.send(IpcCommand::Send(msg, _resp_tx))
        .await
        .map_err(|e| CommandError {
            code: "SEND_FAILED".to_string(),
            message: format!("Failed to send discard_recording command: {}", e),
        })?;
    Ok(())
}

// ---------------------------------------------------------------------------
// Disk usage commands
// ---------------------------------------------------------------------------

/// Disk usage status for the volume containing the recording path.
#[derive(serde::Serialize)]
pub struct DiskStatus {
    pub total_bytes: u64,
    pub available_bytes: u64,
    pub used_percent: f64,
    pub warning: bool,  // >= 90%
    pub critical: bool, // >= 95%
}

// ---------------------------------------------------------------------------
// Operator schedule commands
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Task queue commands
// ---------------------------------------------------------------------------

/// Response wrapper for fetch_collections indicating whether data is from cache.
#[derive(Debug, Clone, serde::Serialize)]
pub struct FetchCollectionsResponse {
    pub data: Vec<CollectionResponse>,
    pub from_cache: bool,
}

/// Fetch collections assigned to the current operator.
///
/// On API success, caches the result to SQLite for offline use.
/// On network error, returns cached data if available.
#[tauri::command]
pub async fn fetch_collections(
    app_state: State<'_, Arc<AppState>>,
) -> Result<FetchCollectionsResponse, CommandError> {
    // Try the live API first
    let api_result = match app_state.get_api_client() {
        Ok(api_client) => Some(api_client.get_my_collections().await),
        Err(_) => None,
    };

    match api_result {
        Some(Ok(collections)) => {
            // Cache for offline use
            if let Ok(db) = app_state.get_db() {
                if let Ok(json) = serde_json::to_string(&collections) {
                    let _ = offline_queue::cache_collections(&db, &json).await;
                }
            }
            Ok(FetchCollectionsResponse { data: collections, from_cache: false })
        }
        Some(Err(e)) => {
            // API call failed — try cache
            if let Some(cached) = try_cached_collections(&app_state).await {
                return Ok(cached);
            }
            Err(CommandError {
                code: "API_ERROR".to_string(),
                message: format!("Failed to fetch collections: {e}"),
            })
        }
        None => {
            // No API client (not logged in yet) — try cache
            if let Some(cached) = try_cached_collections(&app_state).await {
                return Ok(cached);
            }
            Err(CommandError {
                code: "NOT_INITIALIZED".to_string(),
                message: "API client not available".to_string(),
            })
        }
    }
}

/// Attempt to load collections from the SQLite cache.
async fn try_cached_collections(
    app_state: &AppState,
) -> Option<FetchCollectionsResponse> {
    let db = app_state.get_db().ok()?;
    let json = offline_queue::get_cached_collections(&db).await.ok()??;
    let cached = serde_json::from_str::<Vec<CollectionResponse>>(&json).ok()?;
    log::info!("API unavailable, returning {} cached collections", cached.len());
    Some(FetchCollectionsResponse { data: cached, from_cache: true })
}

/// Fetch QC task summaries from the central API.
#[tauri::command]
pub async fn get_qc_task_summary(
    app_state: State<'_, Arc<AppState>>,
) -> Result<Vec<QcTaskSummary>, CommandError> {
    let api_client = app_state.get_api_client()?;
    api_client
        .get_qc_task_summary()
        .await
        .map_err(|e| CommandError {
            code: "API_ERROR".to_string(),
            message: format!("Failed to fetch QC summary: {e}"),
        })
}

/// Mark a collection as complete.
#[tauri::command]
pub async fn complete_collection(
    app_state: State<'_, Arc<AppState>>,
    collection_id: String,
) -> Result<serde_json::Value, CommandError> {
    let api_client = app_state.get_api_client()?;
    api_client
        .complete_collection(&collection_id)
        .await
        .map_err(|e| CommandError {
            code: "API_ERROR".to_string(),
            message: format!("Failed to complete collection: {e}"),
        })
}

/// Resume a paused or completed collection.
#[tauri::command]
pub async fn resume_collection(
    app_state: State<'_, Arc<AppState>>,
    collection_id: String,
) -> Result<serde_json::Value, CommandError> {
    let api_client = app_state.get_api_client()?;
    api_client
        .resume_collection(&collection_id)
        .await
        .map_err(|e| CommandError {
            code: "API_ERROR".to_string(),
            message: format!("Failed to resume collection: {e}"),
        })
}

/// Fetch task details by task ID.
///
/// Calls `api_client.get_task(task_id)` (Bearer-authed GET).
#[tauri::command]
pub async fn get_task_details(
    app_state: State<'_, Arc<AppState>>,
    task_id: String,
) -> Result<TaskResponse, CommandError> {
    let api_client = app_state.get_api_client()?;
    api_client
        .get_task(&task_id)
        .await
        .map_err(|e| CommandError {
            code: "API_ERROR".to_string(),
            message: format!("Failed to fetch task details: {e}"),
        })
}

/// Select a task for recording.
///
/// Stores TaskContext in AppState immediately (no Dora connection required).
/// If Dora is connected, also forwards the context via IPC.
#[tauri::command]
pub async fn select_task(
    app_state: State<'_, Arc<AppState>>,
    collection_id: String,
    task_id: String,
    dataset_name: String,
    task_description: String,
    target_episodes: u32,
    cameras: Vec<String>,
    setup_notes: Option<String>,
    objects_list: Option<Vec<String>>,
    expected_action_sequence: Option<Vec<String>>,
    task_type: Option<String>,
    model_id: Option<String>,
    eval_criteria: Option<serde_json::Value>,
    target_trials: Option<u32>,
    completed_trials: Option<u32>,
    use_pyrealsense: Option<bool>,
) -> Result<(), CommandError> {
    // Store TaskContext in AppState (no Dora connection required)
    let ctx = TaskContext {
        collection_id,
        task_id: task_id.clone(),
        dataset_name: dataset_name.clone(),
        task_description: task_description.clone(),
        target_episodes,
        completed_episodes: 0,
        cameras: cameras.clone(),
        setup_notes,
        objects_list,
        expected_action_sequence,
        task_type: task_type.unwrap_or_else(|| "data_collection".to_string()),
        model_id,
        eval_criteria,
        target_trials,
        completed_trials,
        use_pyrealsense: use_pyrealsense.unwrap_or(false),
    };
    {
        let mut guard = app_state.task_context.lock();
        *guard = Some(ctx);
    }

    // Forward to Dora via IPC if connected (best-effort — not required for pre-session selection)
    if let Ok(tx) = get_ipc_tx(&app_state) {
        let connected = {
            let status = app_state.status.lock();
            status.connection_status == "connected"
        };
        if connected {
            let msg = OutgoingMessage::set_task_context(
                task_id,
                dataset_name,
                task_description,
                target_episodes,
                cameras,
            );
            let (_resp_tx, _resp_rx) = oneshot::channel();
            let _ = tx.send(IpcCommand::Send(msg, _resp_tx)).await;
        }
    }

    Ok(())
}

/// Clear the current task context.
///
/// Called when the operator deselects or finishes a task.
#[tauri::command]
pub fn clear_task_context(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let mut guard = app_state.task_context.lock();
    *guard = None;
    Ok(())
}

/// Get the current task context (non-blocking).
#[tauri::command]
pub fn get_task_context(
    app_state: State<'_, Arc<AppState>>,
) -> Option<TaskContext> {
    let guard = app_state.task_context.lock();
    guard.clone()
}

/// Toggle the pyrealsense SDK flag on the active task context.
///
/// Called from the session-launch camera assignment UI so operators can
/// override the manager-set default before YAML generation.
#[tauri::command]
pub fn set_use_pyrealsense(
    app_state: State<'_, Arc<AppState>>,
    enabled: bool,
) -> Result<(), CommandError> {
    let mut guard = app_state.task_context.lock();
    if let Some(ctx) = guard.as_mut() {
        ctx.use_pyrealsense = enabled;
        Ok(())
    } else {
        Err(CommandError {
            code: "NO_TASK_CONTEXT".to_string(),
            message: "No task selected".to_string(),
        })
    }
}

// ---------------------------------------------------------------------------
// Disk usage commands
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Upload queue commands
// ---------------------------------------------------------------------------

/// Get all items in the upload queue (all statuses, for the UI).
#[tauri::command]
pub async fn get_upload_queue(
    app_state: State<'_, Arc<AppState>>,
) -> Result<Vec<UploadQueueItem>, CommandError> {
    let db = app_state.get_db()?;
    offline_queue::get_all_uploads(&db)
        .await
        .map_err(|e| CommandError {
            code: "DB_ERROR".to_string(),
            message: format!("Failed to read upload queue: {e}"),
        })
}

/// Get the number of pending/in-progress uploads.
#[tauri::command]
pub async fn get_upload_queue_depth(
    app_state: State<'_, Arc<AppState>>,
) -> Result<u32, CommandError> {
    let db = app_state.get_db()?;
    offline_queue::get_upload_queue_depth(&db)
        .await
        .map_err(|e| CommandError {
            code: "DB_ERROR".to_string(),
            message: format!("Failed to read upload queue depth: {e}"),
        })
}

/// Enqueue a new episode upload.
///
/// Called after episode finalization to queue the episode for S3 upload.
/// `dataset_root` is the absolute local path to the dataset directory.
/// `dataset_path` is the logical dataset name used as S3 prefix.
#[tauri::command]
pub async fn queue_episode_upload(
    app_state: State<'_, Arc<AppState>>,
    episode_id: String,
    collection_id: String,
    dataset_root: String,
    dataset_path: String,
    episode_index: u32,
    s3_bucket: String,
) -> Result<(), CommandError> {
    let db = app_state.get_db()?;
    // Namespace under collections/{id} to avoid key collisions in shared R2 bucket
    let s3_prefix = format!("collections/{}/{}", collection_id, dataset_path);
    let item = UploadQueueItem {
        id: uuid::Uuid::new_v4().to_string(),
        episode_id,
        collection_id,
        dataset_root,
        episode_index,
        s3_bucket,
        s3_prefix,
        status: "pending".to_string(),
        total_bytes: 0,
        transferred_bytes: 0,
        manifest: None,
        upload_id: None,
        attempt_count: 0,
        created_at: chrono::Utc::now().to_rfc3339(),
        last_attempt_at: None,
        error_message: None,
    };
    offline_queue::enqueue_upload(&db, &item)
        .await
        .map_err(|e| CommandError {
            code: "DB_ERROR".to_string(),
            message: format!("Failed to enqueue upload: {e}"),
        })
}

/// Cancel a pending or retrying upload by deleting it from the queue.
///
/// Only works for uploads with status "pending" or "retrying". Uploads
/// that are already "in_progress" cannot be cancelled (the S3 multipart
/// upload must complete or the lifecycle rule will clean it up).
#[tauri::command]
pub async fn cancel_upload(
    app_state: State<'_, Arc<AppState>>,
    upload_id: String,
) -> Result<(), CommandError> {
    let db = app_state.get_db()?;
    // Fetch the upload to check its status
    let queue = offline_queue::get_all_uploads(&db)
        .await
        .map_err(|e| CommandError {
            code: "DB_ERROR".to_string(),
            message: format!("Failed to read upload queue: {e}"),
        })?;
    let item = queue
        .iter()
        .find(|i| i.id == upload_id)
        .ok_or_else(|| CommandError {
            code: "NOT_FOUND".to_string(),
            message: format!("Upload {upload_id} not found"),
        })?;
    // Only allow cancellation of non-active uploads
    if item.status != "pending" && item.status != "failed" {
        return Err(CommandError {
            code: "INVALID_STATE".to_string(),
            message: format!(
                "Cannot cancel upload with status '{}'. Only 'pending' or 'failed' uploads can be cancelled.",
                item.status
            ),
        });
    }
    offline_queue::delete_upload(&db, &upload_id)
        .await
        .map_err(|e| CommandError {
            code: "DB_ERROR".to_string(),
            message: format!("Failed to delete upload: {e}"),
        })
}

/// Upload dataset metadata files to S3.
///
/// Uploads `meta/info.json`, `meta/episodes.jsonl`, `meta/tasks.jsonl`, and
/// `meta/episodes_stats.jsonl` directly (not queued, since they're small).
/// Called when a collection is completed or manually by the operator.
#[tauri::command]
pub async fn upload_dataset_meta(
    app_state: State<'_, Arc<AppState>>,
    dataset_path: String,
) -> Result<(), CommandError> {
    use aws_sdk_s3::primitives::ByteStream;

    // Resolve dataset root
    let recording_root = app_state.recording_path.to_string_lossy().to_string();
    let resolved_dataset = if std::path::Path::new(&dataset_path).is_absolute() {
        dataset_path.clone()
    } else {
        format!("{}/{}", recording_root, dataset_path)
    };

    let s3_config = S3Config::load(Some(&app_state.app_data_dir));
    let client = crate::s3_pusher::create_s3_client_pub(&s3_config);

    let meta_files = ["info.json", "episodes.jsonl", "tasks.jsonl", "episodes_stats.jsonl"];
    let mut uploaded = 0u32;

    for filename in &meta_files {
        let local_path = format!("{}/meta/{}", resolved_dataset, filename);
        let local = std::path::Path::new(&local_path);
        if !local.exists() {
            log::debug!("Meta file not found, skipping: {local_path}");
            continue;
        }

        let data = tokio::fs::read(local).await.map_err(|e| CommandError {
            code: "IO_ERROR".to_string(),
            message: format!("Failed to read {filename}: {e}"),
        })?;

        let s3_key = format!("{}/meta/{}", dataset_path, filename);
        let body = ByteStream::from(data);

        client
            .put_object()
            .bucket(&s3_config.bucket)
            .key(&s3_key)
            .body(body)
            .content_type("application/json")
            .send()
            .await
            .map_err(|e| CommandError {
                code: "S3_ERROR".to_string(),
                message: format!("Failed to upload {filename}: {e}"),
            })?;

        uploaded += 1;
        log::info!("Uploaded meta file: {s3_key}");
    }

    log::info!("Dataset meta upload complete: {uploaded} files for {dataset_path}");
    Ok(())
}

/// Retry all failed uploads by resetting them to pending.
///
/// First syncs the API state (failed → pending) for each upload that has an
/// API upload ID, then resets the local SQLite queue. This prevents a state
/// machine conflict where the S3 pusher tries to transition an API upload
/// from "failed" directly to "uploading" or "completed" (which is disallowed).
///
/// Returns the number of uploads reset for retry.
#[tauri::command]
pub async fn retry_failed_uploads(
    app_state: State<'_, Arc<AppState>>,
) -> Result<u32, CommandError> {
    let db = app_state.get_db()?;

    // 1. Get API upload IDs for failed items before resetting SQLite
    let api_ids = offline_queue::get_failed_upload_api_ids(&db)
        .await
        .map_err(|e| CommandError {
            code: "DB_ERROR".to_string(),
            message: format!("Failed to read failed upload IDs: {e}"),
        })?;

    // 2. Retry each upload in the API (failed → pending)
    if !api_ids.is_empty() {
        if let Ok(api_client) = app_state.get_api_client() {
            for api_id in &api_ids {
                if let Err(e) = api_client.retry_upload(api_id).await {
                    log::warn!("Failed to retry API upload {api_id}: {e}");
                }
            }
        }
    }

    // 3. Reset local SQLite queue
    offline_queue::retry_all_failed_uploads(&db)
        .await
        .map_err(|e| CommandError {
            code: "DB_ERROR".to_string(),
            message: format!("Failed to retry failed uploads: {e}"),
        })
}

/// Get the count of pending API calls (offline sync queue).
///
/// Used for the "N pending syncs" badge in the UI.
#[tauri::command]
pub async fn get_pending_sync_count(
    app_state: State<'_, Arc<AppState>>,
) -> Result<u32, CommandError> {
    let db = app_state.get_db()?;
    offline_queue::get_pending_api_call_count(&db)
        .await
        .map_err(|e| CommandError {
            code: "DB_ERROR".to_string(),
            message: format!("Failed to read pending sync count: {e}"),
        })
}

// ---------------------------------------------------------------------------
// Episode lifecycle commands
// ---------------------------------------------------------------------------

/// Finalize an episode: push metadata to API (or queue offline), and enqueue
/// the directory for S3 upload.
///
/// Called from the frontend after the operator accepts a recorded episode.
/// Returns an `EpisodeRecord` for the episode history UI.
#[tauri::command]
pub async fn finalize_episode(
    app_state: State<'_, Arc<AppState>>,
    episode_index: u32,
    collection_id: String,
    dataset_path: String,
    duration_secs: f64,
    frame_count: u32,
) -> Result<EpisodeRecord, CommandError> {
    // 1. Get station_id and operator_id from auth state
    let (station_id, operator_id) = {
        let auth = app_state.auth_state.lock();
        match &*auth {
            StationAuthState::OperatorLoggedIn {
                station_id,
                operator_id,
                ..
            } => (station_id.clone(), Some(operator_id.clone())),
            _ => {
                let sid = auth.station_id().map(|s| s.to_string()).unwrap_or_default();
                (sid, None)
            }
        }
    };

    // 2. Generate a stable episode ID upfront so the same UUID is used whether
    //    the API call succeeds immediately or is replayed later via offline sync.
    //    This prevents ID mismatches between local SQLite records and the API.
    let episode_id = uuid::Uuid::new_v4().to_string();

    // 2a. Read session_id from current Dora session state (if running).
    let current_session_id = match app_state.get_session_state() {
        DoraSessionState::Running { session_id, .. } => Some(session_id),
        _ => None,
    };

    // 2b. Snapshot camera hardware config for this episode.
    //     Only includes cameras with assigned roles (i.e. the ones actually recording).
    let camera_config = {
        let hw = app_state.get_hardware_profile();
        let cameras: Vec<serde_json::Value> = hw.camera_assignments.iter().filter_map(|(role, dev_id)| {
            let cam = hw.cameras.iter().find(|c| &c.device_id == dev_id)?;
            let settings = hw.camera_settings.get(dev_id);
            Some(serde_json::json!({
                "role": role,
                "device_id": cam.device_id,
                "serial": cam.serial,
                "name": cam.name,
                "model": cam.model,
                "vendor_id": cam.vendor_id,
                "product_id": cam.product_id,
                "type": if cam.vendor_id == "8086" { "realsense" } else { "usb" },
                "width": settings.map(|s| s.width),
                "height": settings.map(|s| s.height),
                "fps": settings.map(|s| s.fps),
                "max_width": cam.max_width,
                "max_height": cam.max_height,
                "max_fps": cam.max_fps,
                "exposure": settings.and_then(|s| s.exposure),
                "white_balance": settings.and_then(|s| s.white_balance),
                "auto_exposure": settings.map(|s| s.auto_exposure),
                "auto_white_balance": settings.map(|s| s.auto_white_balance),
                "realsense_serial": cam.realsense_serial,
                "intrinsics": null,
            }))
        }).collect();
        if cameras.is_empty() { None } else { Some(serde_json::Value::Array(cameras)) }
    };

    // 3. Build EpisodeCreate payload (includes our pre-generated ID)
    //    frame_count and duration_secs are included atomically to avoid
    //    the race condition where a separate update call could fail silently.
    let episode_create = EpisodeCreate {
        id: Some(episode_id.clone()),
        collection_id: collection_id.clone(),
        station_id: Some(station_id),
        operator_id,
        episode_index: episode_index as i64,
        status: "completed".to_string(),
        frame_count: frame_count as i64,
        duration_secs,
        task_description: None,
        dataset_path: Some(dataset_path.clone()),
        session_id: current_session_id.clone(),
        camera_config,
    };

    // 4. Try to push to API; if it fails, queue offline.
    //    In both paths the same episode_id is used.
    let api_episode_id = match app_state.get_api_client() {
        Ok(api_client) => match api_client.create_episode(&episode_create).await {
            Ok(resp) => {
                log::info!("Episode created via API: {}", resp.id);
                Some(resp.id)
            }
            Err(e) => {
                log::warn!("API create_episode failed, queuing offline: {e}");
                // Queue offline — payload includes our pre-generated ID so the
                // sync/push handler will create the episode with the same UUID.
                if let Ok(db) = app_state.get_db() {
                    let idempotency_key = format!("{}:{}", collection_id, episode_index);
                    let payload = serde_json::to_value(&episode_create).unwrap_or_default();
                    let _ = offline_queue::enqueue_api_call(
                        &db,
                        "create_episode",
                        &idempotency_key,
                        &payload,
                    )
                    .await;
                }
                None
            }
        },
        Err(_) => {
            log::warn!("API client not initialized, queuing episode offline");
            if let Ok(db) = app_state.get_db() {
                let idempotency_key = format!("{}:{}", collection_id, episode_index);
                let payload = serde_json::to_value(&episode_create).unwrap_or_default();
                let _ = offline_queue::enqueue_api_call(
                    &db,
                    "create_episode",
                    &idempotency_key,
                    &payload,
                )
                .await;
            }
            None
        }
    };

    // Use the API-returned ID if available (should match our pre-generated one),
    // otherwise fall back to our pre-generated ID (offline case).
    let episode_id = api_episode_id.clone().unwrap_or(episode_id);

    // 4a. Resolve dataset path and S3 config (needed for both upload registration and queue)
    let recording_root = app_state.recording_path.to_string_lossy().to_string();
    let resolved_dataset = if std::path::Path::new(&dataset_path).is_absolute() {
        dataset_path.clone()
    } else {
        format!("{}/{}", recording_root, dataset_path)
    };
    // 4a-qc. Compute edge QC stats from the local parquet file.
    // This writes meta/qc_stats.json so the normal upload includes it,
    // allowing the backend to skip its expensive S3-based recomputation.
    // Runs on a blocking thread to avoid holding the async runtime.
    {
        let qc_dataset = resolved_dataset.clone();
        let qc_frame_count = frame_count as u64;
        let qc_duration = duration_secs;
        let qc_episode_index = episode_index;
        let _ = tokio::task::spawn_blocking(move || {
            let dataset_path = std::path::Path::new(&qc_dataset);
            let qc_stats_dir = dataset_path.join("meta").join("qc_stats");
            std::fs::create_dir_all(&qc_stats_dir).ok();

            // Use 30.0 fps as default target (standard recording rate).
            // video_frame_count is not available from recorder metadata at
            // this point, so pass None (backend will check if needed).
            match crate::qc_analysis::compute_qc_stats(
                dataset_path,
                qc_frame_count,
                qc_duration,
                30.0,
                None,
                qc_episode_index,
            ) {
                Ok(stats) => {
                    // Write per-episode QC file so each episode has its own
                    // stats (the old shared meta/qc_stats.json was overwritten
                    // by whichever episode ran last).
                    let qc_path = qc_stats_dir.join(format!("episode_{:06}.json", qc_episode_index));
                    match serde_json::to_string_pretty(&stats) {
                        Ok(json) => {
                            if let Err(e) = std::fs::write(&qc_path, &json) {
                                log::warn!("Failed to write qc_stats.json: {e}");
                            } else {
                                log::info!(
                                    "Edge QC stats computed: status={}, flags={}",
                                    stats.status,
                                    stats.flags.len()
                                );
                            }
                        }
                        Err(e) => log::warn!("Failed to serialize qc_stats: {e}"),
                    }
                }
                Err(e) => {
                    log::warn!("Edge QC analysis failed (will fall back to server-side): {e}");
                }
            }
        })
        .await
        .ok();
    }

    let s3_config = S3Config::load(Some(&app_state.app_data_dir));

    // 4b. Register upload in PostgreSQL (best-effort)
    // This makes the upload visible in the manager dashboard's Uploads page.
    // Always attempt registration — if the episode was created offline, use
    // the pre-generated episode_id and queue the upload for offline sync so
    // it gets created once the episode record is synced.
    let mut api_upload_id: Option<String> = None;
    {
        let (station_id_for_upload, _) = {
            let auth = app_state.auth_state.lock();
            match &*auth {
                StationAuthState::OperatorLoggedIn { station_id, .. } => {
                    (Some(station_id.clone()), ())
                }
                _ => (auth.station_id().map(|s| s.to_string()), ()),
            }
        };
        // Namespace uploads under collections/{id} to avoid key collisions
        // across stations sharing the same R2 bucket.
        let s3_prefix = format!("collections/{}/{}", collection_id, dataset_path);
        let upload_create = UploadCreate {
            episode_id: episode_id.clone(),
            station_id: station_id_for_upload,
            local_directory: Some(resolved_dataset.clone()),
            s3_bucket: Some(s3_config.bucket.clone()),
            s3_prefix: Some(s3_prefix.clone()),
            total_bytes: None, // computed later by the upload loop
            manifest: None,
            idempotency_key: Some(format!("upload:{}:{}", collection_id, episode_index)),
            cloud_sync_status: Some("direct".to_string()),
        };

        // Try direct API call if episode was created successfully and client is available
        let mut registered = false;
        if api_episode_id.is_some() {
            if let Ok(api_client) = app_state.get_api_client() {
                match api_client.create_upload(&upload_create).await {
                    Ok(resp) => {
                        log::info!("Upload registered in API: {}", resp.id);
                        api_upload_id = Some(resp.id);
                        registered = true;
                    }
                    Err(e) => {
                        log::warn!("Failed to register upload in API (will retry via sync): {e}");
                    }
                }
            }
        }

        // If direct registration failed (API down, episode offline, no client),
        // queue for offline sync so it's created when connectivity resumes.
        if !registered {
            if let Ok(db) = app_state.get_db() {
                let payload = serde_json::to_value(&upload_create).unwrap_or_default();
                let idem_key = format!("upload:{}:{}", collection_id, episode_index);
                let _ = offline_queue::enqueue_api_call(
                    &db, "create_upload", &idem_key, &payload,
                )
                .await;
                log::info!("Upload queued for offline sync: {idem_key}");
            }
        }
    }

    // 5. Queue upload to local SQLite for S3 background push
    //
    // Uses the centrally-resolved recording_path from AppState (set at startup
    // from RECORDER_DATASET_ROOT env var or default app data dir).
    // s3_prefix namespaced under collections/{id} to avoid key collisions in R2.
    let s3_prefix = format!("collections/{}/{}", collection_id, dataset_path);

    if let Ok(db) = app_state.get_db() {
        let upload_item = UploadQueueItem {
            id: uuid::Uuid::new_v4().to_string(),
            episode_id: episode_id.clone(),
            collection_id: collection_id.clone(),
            dataset_root: resolved_dataset.clone(),
            episode_index,
            s3_bucket: s3_config.bucket,
            s3_prefix,
            status: "pending".to_string(),
            total_bytes: 0, // Will be computed by the upload loop via manifest
            transferred_bytes: 0,
            manifest: None,
            upload_id: api_upload_id.clone(), // API upload record ID for dashboard status updates
            attempt_count: 0,
            created_at: chrono::Utc::now().to_rfc3339(),
            last_attempt_at: None,
            error_message: None,
        };
        if let Err(e) = offline_queue::enqueue_upload(&db, &upload_item).await {
            log::warn!("Failed to enqueue upload: {e}");
        }
    }

    // 6. Build EpisodeRecord and store in memory
    let this_station_id = {
        let auth = app_state.auth_state.lock();
        auth.station_id().map(|s| s.to_string())
    };
    let record = EpisodeRecord {
        id: episode_id,
        collection_id,
        episode_index,
        dataset_path,
        duration_secs,
        frame_count,
        status: "completed".to_string(),
        upload_status: "pending".to_string(),
        created_at: chrono::Utc::now().to_rfc3339(),
        station_id: this_station_id,
        session_id: current_session_id,
    };

    // Primary: persist to SQLite (idempotent -- duplicate finalize calls are safely ignored)
    // Secondary: update in-memory cache only when a new record was actually inserted,
    // preventing duplicate entries on re-finalize calls.
    if let Ok(db) = app_state.get_db() {
        match offline_queue::insert_episode_idempotent(&db, &record).await {
            Ok(true) => {
                log::info!("Episode persisted to SQLite");
                // New record — add to in-memory cache
                let mut episodes = app_state.episodes.lock();
                episodes.push(record.clone());
                if episodes.len() > crate::state::MAX_INMEMORY_EPISODES {
                    let excess = episodes.len() - crate::state::MAX_INMEMORY_EPISODES;
                    episodes.drain(..excess);
                }
            }
            Ok(false) => {
                log::info!("Episode {} already existed in SQLite (dedup), skipping in-memory push", record.id);
            }
            Err(e) => {
                log::error!("Failed to insert episode into SQLite: {e}");
                // Still push to in-memory as fallback (with dedup guard)
                let mut episodes = app_state.episodes.lock();
                if !episodes.iter().any(|ep| {
                    ep.collection_id == record.collection_id && ep.episode_index == record.episode_index
                }) {
                    episodes.push(record.clone());
                    if episodes.len() > crate::state::MAX_INMEMORY_EPISODES {
                        let excess = episodes.len() - crate::state::MAX_INMEMORY_EPISODES;
                        episodes.drain(..excess);
                    }
                }
            }
        }
    } else {
        // No DB available — push to in-memory with dedup guard
        let mut episodes = app_state.episodes.lock();
        if !episodes.iter().any(|ep| {
            ep.collection_id == record.collection_id && ep.episode_index == record.episode_index
        }) {
            episodes.push(record.clone());
            if episodes.len() > crate::state::MAX_INMEMORY_EPISODES {
                let excess = episodes.len() - crate::state::MAX_INMEMORY_EPISODES;
                episodes.drain(..excess);
            }
        }
    }

    Ok(record)
}

/// Delete a finalized episode: cancel pending upload, move local files to
/// per-dataset trash with manifest, update dataset metadata, and mark as
/// discarded in the API.
///
/// Files are moved to `{dataset}/.trash/{stem}_{timestamp}/` preserving the
/// original directory structure. A `trash_manifest.json` is written for
/// future restoration.
///
/// Rejects deletion if the episode is currently being uploaded.
#[tauri::command]
pub async fn delete_episode(
    app_state: State<'_, Arc<AppState>>,
    episode_id: String,
) -> Result<(), CommandError> {
    // 1. Block if upload in_progress
    if let Ok(db) = app_state.get_db() {
        let uploads = offline_queue::get_all_uploads(&db)
            .await
            .unwrap_or_default();
        let active_upload = uploads
            .iter()
            .find(|u| u.episode_id == episode_id && u.status == "in_progress");
        if active_upload.is_some() {
            return Err(CommandError {
                code: "UPLOAD_IN_PROGRESS".to_string(),
                message: "Cannot delete episode while upload is in progress".to_string(),
            });
        }

        // 2. Cancel pending/failed uploads for this episode
        for upload in uploads
            .iter()
            .filter(|u| u.episode_id == episode_id && (u.status == "pending" || u.status == "failed"))
        {
            let _ = offline_queue::delete_upload(&db, &upload.id).await;
        }

        // 2b. Queue S3 deletion for already-uploaded episodes
        if let Some(completed_upload) = uploads
            .iter()
            .find(|u| u.episode_id == episode_id && u.status == "completed")
        {
            let deletion_item = offline_queue::DeletionQueueItem {
                id: uuid::Uuid::new_v4().to_string(),
                s3_bucket: completed_upload.s3_bucket.clone(),
                s3_prefix: completed_upload.s3_prefix.clone(),
                episode_index: completed_upload.episode_index,
                status: "pending".to_string(),
                attempt_count: 0,
                created_at: chrono::Utc::now().to_rfc3339(),
                last_attempt_at: None,
                error_message: None,
            };
            if let Err(e) = offline_queue::enqueue_deletion(&db, &deletion_item).await {
                log::warn!("Failed to queue S3 deletion for episode {}: {e}", episode_id);
            } else {
                log::info!("Queued S3 deletion for episode {} (prefix={})", episode_id, completed_upload.s3_prefix);
            }
        }
    }

    // 3. Look up the full EpisodeRecord (need collection_id, duration, frame_count, etc.)
    let episode_record: EpisodeRecord = {
        let from_memory = {
            let episodes = app_state.episodes.lock();
            episodes.iter().find(|e| e.id == episode_id).cloned()
        };
        match from_memory {
            Some(rec) => rec,
            None => {
                // Fallback: query SQLite
                if let Ok(db) = app_state.get_db() {
                    let all = offline_queue::get_episodes(&db, None).await.unwrap_or_default();
                    all.into_iter()
                        .find(|e| e.id == episode_id)
                        .ok_or_else(|| CommandError {
                            code: "NOT_FOUND".to_string(),
                            message: format!("Episode {episode_id} not found in local records"),
                        })?
                } else {
                    return Err(CommandError {
                        code: "NOT_FOUND".to_string(),
                        message: format!("Episode {episode_id} not found (no DB available)"),
                    });
                }
            }
        }
    };

    let dataset_path = &episode_record.dataset_path;
    let episode_index = episode_record.episode_index;

    // Resolve the dataset directory path
    let dataset_root = app_state.recording_path.to_string_lossy().to_string();
    let resolved_dataset = if std::path::Path::new(dataset_path).is_absolute() {
        dataset_path.clone()
    } else {
        format!("{}/{}", dataset_root, dataset_path)
    };

    // 4. Find and move episode files to per-dataset trash
    let episode_stem = format!("episode_{:06}", episode_index);
    let resolved_clone = resolved_dataset.clone();
    let stem_clone = episode_stem.clone();
    let episode_files: Vec<std::path::PathBuf> =
        tokio::task::spawn_blocking(move || {
            let mut files = Vec::new();
            for entry in walkdir::WalkDir::new(&resolved_clone)
                .into_iter()
                .filter_map(|e| e.ok())
            {
                if entry.file_type().is_file() {
                    if let Some(name) = entry.file_name().to_str() {
                        if let Some(base) = name.rsplit_once('.').map(|(b, _)| b) {
                            if base == stem_clone {
                                files.push(entry.into_path());
                            }
                        }
                    }
                }
            }
            files
        })
        .await
        .unwrap_or_default();

    let timestamp = chrono::Utc::now();
    let timestamp_str = timestamp.format("%Y%m%d_%H%M%S").to_string();
    // Per-dataset trash: {dataset}/.trash/{stem}_{timestamp}/
    let trash_episode_dir = format!(
        "{}/.trash/{}_{}",
        resolved_dataset, episode_stem, timestamp_str
    );

    let mut trashed_files: Vec<trash::TrashedFile> = Vec::new();

    if !episode_files.is_empty() {
        tokio::fs::create_dir_all(&trash_episode_dir)
            .await
            .map_err(|e| CommandError {
                code: "IO_ERROR".to_string(),
                message: format!("Failed to create trash directory: {e}"),
            })?;

        for file_path in &episode_files {
            let relative = file_path
                .strip_prefix(&resolved_dataset)
                .unwrap_or(file_path);
            let relative_str = relative.to_string_lossy().to_string();

            // Preserve original directory structure inside trash
            let dest = std::path::PathBuf::from(&trash_episode_dir).join(relative);
            if let Some(parent) = dest.parent() {
                tokio::fs::create_dir_all(parent).await.ok();
            }
            if let Err(e) = tokio::fs::rename(file_path, &dest).await {
                let file_name = file_path
                    .file_name()
                    .unwrap_or_default()
                    .to_string_lossy();
                log::warn!("Failed to move {} to trash: {e}", file_name);
            } else {
                trashed_files.push(trash::TrashedFile {
                    original_relative_path: relative_str,
                });
            }
        }
        log::info!(
            "Moved {} episode files to trash: {trash_episode_dir}",
            trashed_files.len()
        );
    }

    // 5. Write trash_manifest.json
    let manifest = trash::TrashManifest {
        episode_id: episode_record.id.clone(),
        collection_id: episode_record.collection_id.clone(),
        episode_index,
        dataset_path: episode_record.dataset_path.clone(),
        duration_secs: episode_record.duration_secs,
        frame_count: episode_record.frame_count,
        created_at: episode_record.created_at.clone(),
        trashed_at: timestamp.to_rfc3339(),
        files: trashed_files,
    };
    if !trash_episode_dir.is_empty() {
        tokio::fs::create_dir_all(&trash_episode_dir).await.ok();
        if let Err(e) = trash::write_trash_manifest(&trash_episode_dir, &manifest).await {
            log::warn!("Failed to write trash manifest: {e}");
        }
    }

    // 6. Update meta/episodes.jsonl (remove deleted episode line)
    // 7. Update meta/info.json (recompute totals)
    if let Err(e) = trash::update_dataset_metadata_after_deletion(
        &resolved_dataset,
        episode_index,
    )
    .await
    {
        log::warn!("Failed to update dataset metadata: {e}");
        // Non-fatal: metadata will be stale but dataset still usable
    }

    // 8. PATCH API: status → "discarded" — retry via offline queue on failure
    let discard_success = if let Ok(api_client) = app_state.get_api_client() {
        api_client
            .update_episode(
                &episode_id,
                &EpisodeUpdate {
                    status: Some("discarded".to_string()),
                    frame_count: None,
                    duration_secs: None,
                    parquet_path: None,
                    video_paths: None,
                    quality_score: None,
                    review_notes: None,
                },
            )
            .await
            .is_ok()
    } else {
        false
    };

    if !discard_success {
        log::warn!("API discard failed for episode {episode_id}, queuing for retry");
        if let Ok(db) = app_state.get_db() {
            let idempotency_key = format!(
                "discard:{}:{}",
                episode_record.collection_id, episode_index
            );
            let payload = serde_json::json!({
                "episode_id": episode_id,
                "collection_id": episode_record.collection_id,
                "status": "discarded"
            });
            let _ = offline_queue::enqueue_api_call(
                &db,
                "update_episode",
                &idempotency_key,
                &payload,
            )
            .await;
        }
    }

    // 9. Delete from SQLite + in-memory
    if let Ok(db) = app_state.get_db() {
        if let Err(e) = offline_queue::delete_episode_record(&db, &episode_id).await {
            log::warn!("Failed to delete episode from SQLite: {e}");
        }
    }
    {
        let mut episodes = app_state.episodes.lock();
        episodes.retain(|e| e.id != episode_id);
    }

    Ok(())
}

/// Restore a previously trashed episode (scaffold — not yet implemented).
///
/// Will read `trash_manifest.json`, move files back to their original
/// locations, re-insert the SQLite record, and PATCH the API.
#[tauri::command]
pub async fn restore_episode(
    _app_state: State<'_, Arc<AppState>>,
    _trash_path: String,
) -> Result<EpisodeRecord, CommandError> {
    Err(CommandError {
        code: "NOT_IMPLEMENTED".to_string(),
        message: "Episode restore is not yet implemented".to_string(),
    })
}

/// List episodes tracked locally, reading from SQLite as primary source.
///
/// Optionally filter by collection_id. Returns all episodes if no filter
/// is provided. Falls back to in-memory cache if SQLite read fails.
#[tauri::command]
pub async fn list_local_episodes(
    app_state: State<'_, Arc<AppState>>,
    collection_id: Option<String>,
) -> Result<Vec<EpisodeRecord>, CommandError> {
    // Primary: read from SQLite
    if let Ok(db) = app_state.get_db() {
        match offline_queue::get_episodes(&db, collection_id.as_deref()).await {
            Ok(episodes) => return Ok(episodes),
            Err(e) => log::warn!("SQLite episode read failed, using in-memory: {e}"),
        }
    }
    // Fallback: in-memory
    let episodes = app_state.episodes.lock();
    Ok(match collection_id {
        Some(cid) => episodes.iter().filter(|e| e.collection_id == cid).cloned().collect(),
        None => episodes.clone(),
    })
}

/// Return the effective episode count for a collection: server count + unsynced
/// local episodes still in the offline queue − pending discards.
///
/// This prevents the UI from regressing (e.g. "5/10" → "0/10") when the server
/// hasn't received offline episodes yet, and also accounts for episodes deleted
/// locally but not yet confirmed by the server.
#[tauri::command]
pub async fn get_effective_episode_count(
    app_state: State<'_, Arc<AppState>>,
    collection_id: String,
    server_count: i64,
) -> Result<i64, CommandError> {
    let db = app_state.get_db()?;
    let pending_creates = offline_queue::count_pending_episode_creates(&db, &collection_id)
        .await
        .unwrap_or(0) as i64;
    let pending_discards = offline_queue::count_pending_episode_discards(&db, &collection_id)
        .await
        .unwrap_or(0) as i64;
    Ok((server_count + pending_creates - pending_discards).max(0))
}

/// Return a merged view of server + local episodes.
///
/// When `collection_id` is provided, scopes to that collection.
/// When `None`, returns all episodes across all collections.
///
/// Fetches episodes from the API (all stations) and merges with local SQLite
/// records. Local entries take precedence (they have upload_status, dataset_path).
/// Episodes pending local discard are excluded from API results to prevent
/// deleted episodes from reappearing as "remote."
/// Falls back to local-only when the API call fails (offline).
#[tauri::command]
pub async fn list_collection_episodes(
    app_state: State<'_, Arc<AppState>>,
    collection_id: Option<String>,
) -> Result<Vec<EpisodeRecord>, CommandError> {
    // 1. Get local episodes from SQLite
    let db = app_state.get_db().ok();
    let local_episodes = if let Some(ref db) = db {
        offline_queue::get_episodes(db, collection_id.as_deref())
            .await
            .unwrap_or_default()
    } else {
        let episodes = app_state.episodes.lock();
        match &collection_id {
            Some(cid) => episodes.iter().filter(|e| e.collection_id == *cid).cloned().collect(),
            None => episodes.clone(),
        }
    };

    // Get episode IDs pending discard (deleted locally, not yet confirmed by server).
    // These should be excluded from API results to prevent "ghost" episodes.
    let pending_discard_ids: std::collections::HashSet<String> = if let Some(ref db) = db {
        offline_queue::get_pending_discard_episode_ids(db)
            .await
            .unwrap_or_default()
            .into_iter()
            .collect()
    } else {
        std::collections::HashSet::new()
    };

    // Build lookup by episode id
    let mut merged: std::collections::HashMap<String, EpisodeRecord> = std::collections::HashMap::new();
    for ep in &local_episodes {
        merged.insert(ep.id.clone(), ep.clone());
    }

    // 2. Try to fetch server episodes (all stations)
    if let Ok(api_client) = app_state.get_api_client() {
        match api_client.list_episodes(collection_id.as_deref()).await {
            Ok(server_episodes) => {
                for sep in server_episodes {
                    // Skip episodes that were deleted locally but not yet confirmed
                    if pending_discard_ids.contains(&sep.id) {
                        continue;
                    }
                    if !merged.contains_key(&sep.id) {
                        // Server-only episode (from another station)
                        merged.insert(sep.id.clone(), EpisodeRecord {
                            id: sep.id,
                            collection_id: sep.collection_id,
                            episode_index: sep.episode_index as u32,
                            dataset_path: sep.dataset_path.unwrap_or_default(),
                            duration_secs: sep.duration_secs,
                            frame_count: sep.frame_count as u32,
                            status: sep.status,
                            upload_status: "unknown".to_string(),
                            created_at: String::new(),
                            station_id: sep.station_id,
                            session_id: sep.session_id,
                        });
                    }
                }
            }
            Err(e) => {
                log::debug!("list_collection_episodes: API fetch failed (offline?): {e}");
                // Fall back to local-only — that's fine
            }
        }
    }

    // 3. Collect and sort by episode_index
    let mut result: Vec<EpisodeRecord> = merged.into_values().collect();
    result.sort_by_key(|e| e.episode_index);
    Ok(result)
}

// ---------------------------------------------------------------------------
// Trial commands
// ---------------------------------------------------------------------------

/// Create a new trial record via the API.
///
/// Called when an eval recording starts. The trial is created with
/// `episode_id=None`; the episode is linked later via `update_trial`.
#[tauri::command]
pub async fn create_trial(
    app_state: State<'_, Arc<AppState>>,
    collection_id: String,
    model_id: String,
    trial_index: i32,
) -> Result<TrialResponse, CommandError> {
    let api_client = app_state.get_api_client()?;

    // Get station_id from auth state
    let station_id = {
        let auth = app_state.auth_state.lock();
        match &*auth {
            StationAuthState::OperatorLoggedIn { station_id, .. } => Some(station_id.clone()),
            StationAuthState::Registered { station_id, .. } => Some(station_id.clone()),
            _ => auth.station_id().map(|s| s.to_string()),
        }
    };

    let trial_create = TrialCreate {
        collection_id,
        model_id,
        trial_index,
        station_id,
    };

    api_client
        .create_trial(&trial_create)
        .await
        .map_err(|e| CommandError {
            code: "API_ERROR".to_string(),
            message: format!("Failed to create trial: {e}"),
        })
}

/// Update a trial record via the API.
///
/// Called after recording finalization to link the episode, record duration,
/// metrics, intervention events, and result.
#[tauri::command]
pub async fn update_trial(
    app_state: State<'_, Arc<AppState>>,
    trial_id: String,
    result: Option<String>,
    duration_secs: Option<f64>,
    metrics: Option<serde_json::Value>,
    progress: Option<f64>,
    intervention_count: Option<i32>,
    intervention_events: Option<serde_json::Value>,
    notes: Option<String>,
    episode_id: Option<String>,
) -> Result<TrialResponse, CommandError> {
    let api_client = app_state.get_api_client()?;

    let trial_update = TrialUpdate {
        result,
        duration_secs,
        metrics,
        progress,
        intervention_count,
        intervention_events,
        notes,
        episode_id,
    };

    api_client
        .update_trial(&trial_id, &trial_update)
        .await
        .map_err(|e| CommandError {
            code: "API_ERROR".to_string(),
            message: format!("Failed to update trial: {e}"),
        })
}

// ---------------------------------------------------------------------------
// Connectivity commands
// ---------------------------------------------------------------------------

/// Get the current API connectivity state (non-blocking).
///
/// Returns whether the station is online/offline, the consecutive failure
/// count, and the last successful heartbeat timestamp.
#[tauri::command]
pub fn get_connectivity(app_state: State<'_, Arc<AppState>>) -> ApiConnectivity {
    let conn = app_state.api_connectivity.lock();
    conn.clone()
}

// ---------------------------------------------------------------------------
// GPU commands
// ---------------------------------------------------------------------------

/// Get the static GPU info detected at startup (non-blocking).
///
/// Returns `GpuStaticInfo` with `available = false` on systems without
/// an NVIDIA GPU. Used by the station info panel to display GPU name,
/// VRAM, CUDA version, etc.
#[tauri::command]
pub async fn get_gpu_info(
    app_state: State<'_, Arc<AppState>>,
) -> Result<GpuStaticInfo, CommandError> {
    let info = app_state.gpu_info.lock().clone();
    Ok(info)
}

/// Get real-time GPU stats (VRAM usage, utilization, temperature).
///
/// Returns `None` when no GPU is available. Queries NVML on each call
/// so the data is always fresh (suitable for 2-second polling from the
/// station info panel).
#[tauri::command]
pub async fn get_gpu_live_stats(
    app_state: State<'_, Arc<AppState>>,
) -> Result<Option<GpuLiveStats>, CommandError> {
    let info = app_state.gpu_info.lock();
    if !info.available {
        return Ok(None);
    }
    drop(info);
    Ok(crate::gpu_detect::get_live_stats())
}

// ---------------------------------------------------------------------------
// Model cache commands
// ---------------------------------------------------------------------------

/// Download a model checkpoint to local cache.
///
/// Emits "model:download-progress" Tauri events during download.
/// Returns the local cache path on success.
///
/// Errors:
/// - `DOWNLOAD_IN_PROGRESS`: Another download is already active
/// - `DOWNLOAD_FAILED`: Download failed (S3 error, HF CLI error, integrity check, etc.)
#[tauri::command]
pub async fn download_model(
    app_handle: tauri::AppHandle,
    app_state: State<'_, Arc<AppState>>,
    model: crate::api_client::ModelResponse,
) -> Result<String, CommandError> {
    // Check if already cached
    if crate::model_cache::is_model_cached(&app_state.app_data_dir, &model.id) {
        return Ok(crate::model_cache::model_cache_path(&app_state.app_data_dir, &model.id)
            .to_string_lossy()
            .to_string());
    }

    // Check if another download is already active
    {
        let active = app_state.active_download.lock();
        if active.is_some() {
            return Err(CommandError {
                code: "DOWNLOAD_IN_PROGRESS".to_string(),
                message: "Another model download is already in progress".to_string(),
            });
        }
    }

    // Create cancellation token
    let cancel = tokio_util::sync::CancellationToken::new();
    {
        let mut active = app_state.active_download.lock();
        *active = Some(cancel.clone());
    }

    // Run download (cleanup token on completion)
    let result = crate::model_cache::download_model_checkpoint(
        &app_handle,
        &app_state.app_data_dir,
        &model,
        cancel,
    )
    .await;

    // Clear active download
    {
        let mut active = app_state.active_download.lock();
        *active = None;
    }

    match result {
        Ok(path) => Ok(path.to_string_lossy().to_string()),
        Err(e) => Err(CommandError {
            code: "DOWNLOAD_FAILED".to_string(),
            message: e.to_string(),
        }),
    }
}

/// Cancel an active model download.
///
/// Triggers cancellation of the in-progress download. The download task
/// will clean up partial files and emit a "cancelled" status event.
#[tauri::command]
pub async fn cancel_model_download(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let active = app_state.active_download.lock();
    if let Some(cancel) = active.as_ref() {
        cancel.cancel();
        Ok(())
    } else {
        Err(CommandError {
            code: "NO_DOWNLOAD".to_string(),
            message: "No active download to cancel".to_string(),
        })
    }
}

/// Check if a specific model is cached locally.
#[tauri::command]
pub fn is_model_cached(
    app_state: State<'_, Arc<AppState>>,
    model_id: String,
) -> bool {
    crate::model_cache::is_model_cached(&app_state.app_data_dir, &model_id)
}

/// Get cache status: list of cached models and total size.
#[tauri::command]
pub fn get_model_cache_status(
    app_state: State<'_, Arc<AppState>>,
) -> crate::model_cache::CacheStatus {
    crate::model_cache::get_cache_status(&app_state.app_data_dir)
}

/// Remove a specific model from cache.
#[tauri::command]
pub fn clear_model_cache(
    app_state: State<'_, Arc<AppState>>,
    model_id: String,
) -> Result<(), CommandError> {
    crate::model_cache::clear_model_from_cache(&app_state.app_data_dir, &model_id)
        .map_err(|e| CommandError {
            code: "CACHE_CLEAR_FAILED".to_string(),
            message: e.to_string(),
        })
}

/// Remove all models from cache.
#[tauri::command]
pub fn clear_all_model_cache(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    crate::model_cache::clear_all_cache(&app_state.app_data_dir)
        .map_err(|e| CommandError {
            code: "CACHE_CLEAR_FAILED".to_string(),
            message: e.to_string(),
        })
}

/// Get the resolved recording storage path.
#[tauri::command]
pub fn get_recording_path(app_state: State<'_, Arc<AppState>>) -> String {
    app_state.recording_path.to_string_lossy().to_string()
}

/// Extract a thumbnail (base64 JPEG) from the first frame of an episode's video.
///
/// Looks for video files at `{recording_path}/{dataset_path}/videos/chunk-000/*/episode_{N:06}.mp4`.
/// Uses ffmpeg to extract frame 0. Returns `data:image/jpeg;base64,...` or null if
/// the video file doesn't exist or ffmpeg fails.
///
/// Concurrent ffmpeg processes are limited to 3 via a semaphore, and results are
/// cached in memory to avoid redundant extraction.
#[tauri::command]
pub async fn get_episode_thumbnail(
    app_state: State<'_, Arc<AppState>>,
    dataset_path: String,
    episode_index: u32,
) -> Result<Option<String>, CommandError> {
    use std::collections::HashMap;
    use std::sync::OnceLock;
    use parking_lot::Mutex as SyncMutex;

    // Limit concurrent ffmpeg processes to prevent resource exhaustion
    static SEMAPHORE: OnceLock<tokio::sync::Semaphore> = OnceLock::new();
    let semaphore = SEMAPHORE.get_or_init(|| tokio::sync::Semaphore::new(3));

    // Cache extracted thumbnails so we don't re-run ffmpeg for the same episode
    static CACHE: OnceLock<SyncMutex<HashMap<(String, u32), Option<String>>>> = OnceLock::new();
    let cache = CACHE.get_or_init(|| SyncMutex::new(HashMap::new()));

    // Check cache first
    let cache_key = (dataset_path.clone(), episode_index);
    if let Some(cached) = cache.lock().get(&cache_key) {
        return Ok(cached.clone());
    }

    // Acquire semaphore permit (waits if 3 ffmpeg processes are already running)
    let _permit = semaphore.acquire().await.map_err(|_| CommandError {
        code: "THUMBNAIL_FAILED".to_string(),
        message: "Thumbnail semaphore closed".to_string(),
    })?;

    // Double-check cache after acquiring permit (another task may have filled it)
    if let Some(cached) = cache.lock().get(&cache_key) {
        return Ok(cached.clone());
    }

    let recording_root = app_state.recording_path.clone();
    let stem = format!("episode_{:06}", episode_index);

    let videos_dir = recording_root.join(&dataset_path).join("videos").join("chunk-000");

    let result = tokio::task::spawn_blocking(move || -> Option<String> {
        if !videos_dir.exists() {
            return None;
        }

        // Find first camera subdirectory with a matching episode mp4
        let mut video_path: Option<std::path::PathBuf> = None;
        if let Ok(entries) = std::fs::read_dir(&videos_dir) {
            for entry in entries.flatten() {
                let candidate = entry.path().join(format!("{}.mp4", stem));
                if candidate.exists() {
                    video_path = Some(candidate);
                    break;
                }
            }
        }

        let video_path = video_path?;

        // Use ffmpeg to extract first frame as JPEG to stdout
        let output = std::process::Command::new("ffmpeg")
            .args([
                "-i",
                video_path.to_str().unwrap_or_default(),
                "-vframes", "1",
                "-f", "image2pipe",
                "-vcodec", "mjpeg",
                "-q:v", "5",
                "-vf", "scale=320:-1",
                "pipe:1",
            ])
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::null())
            .output()
            .ok()?;

        if !output.status.success() || output.stdout.is_empty() {
            return None;
        }

        use base64::Engine;
        let b64 = base64::engine::general_purpose::STANDARD.encode(&output.stdout);
        Some(format!("data:image/jpeg;base64,{}", b64))
    })
    .await
    .map_err(|e| CommandError {
        code: "THUMBNAIL_FAILED".to_string(),
        message: format!("Thumbnail extraction panicked: {e}"),
    })?;

    // Store in cache
    cache.lock().insert(cache_key, result.clone());

    Ok(result)
}

/// Get disk usage for the volume containing `recording_path`.
///
/// Uses sysinfo to find the disk whose mount point is the longest prefix
/// of the given path, then computes usage stats and warning thresholds.
#[tauri::command]
pub fn get_disk_usage(recording_path: String) -> Result<DiskStatus, CommandError> {
    let disks = sysinfo::Disks::new_with_refreshed_list();
    let target = std::path::Path::new(&recording_path);

    let disk = disks
        .iter()
        .filter(|d| target.starts_with(d.mount_point()))
        .max_by_key(|d| d.mount_point().as_os_str().len())
        .ok_or_else(|| CommandError {
            code: "NO_DISK".to_string(),
            message: "No disk found for recording path".to_string(),
        })?;

    let total = disk.total_space();
    let available = disk.available_space();
    let used = total.saturating_sub(available);
    let used_percent = if total > 0 {
        (used as f64 / total as f64) * 100.0
    } else {
        0.0
    };

    Ok(DiskStatus {
        total_bytes: total,
        available_bytes: available,
        used_percent,
        warning: used_percent >= 90.0,
        critical: used_percent >= 95.0,
    })
}

// ---------------------------------------------------------------------------
// Hardware commands
// ---------------------------------------------------------------------------

/// Run a full hardware scan: enumerate CAN interfaces and discover cameras.
///
/// Runs in `spawn_blocking` because V4L2 and udev are blocking I/O.
/// Preserves existing camera_assignments whose device_id still exists in
/// the new scan results. Updates AppState and persists to disk.
#[tauri::command]
pub async fn scan_hardware(
    app_handle: AppHandle,
    app_state: State<'_, Arc<AppState>>,
) -> Result<HardwareProfile, CommandError> {
    // Stop all camera previews first to release V4L2 devices.
    // Grab-test needs exclusive access; previews would cause EBUSY.
    // Clear the frame cache too — device paths may shift during re-enumeration.
    {
        let state = Arc::clone(&app_state);
        let _ = tokio::task::spawn_blocking(move || {
            hardware::preview::stop_all_previews(
                &state.preview_threads,
                &state.preview_frames,
            );
        })
        .await;
    }

    // Collect device paths held by active Dora session (skip grab-test for these)
    let skip_paths: std::collections::HashSet<String> = {
        let session = app_state.dora_session.lock();
        match &*session {
            crate::dora_lifecycle::DoraSessionState::Running { .. }
            | crate::dora_lifecycle::DoraSessionState::Starting { .. } => {
                let profile = app_state.hardware_profile.lock();
                profile
                    .camera_assignments
                    .values()
                    .filter_map(|device_id| {
                        profile
                            .cameras
                            .iter()
                            .find(|c| &c.device_id == device_id)
                            .map(|c| c.device_path.clone())
                    })
                    .collect()
            }
            _ => std::collections::HashSet::new(),
        }
    };

    // Scan CAN interfaces asynchronously (non-blocking, parallel bitrate queries)
    let _ = app_handle.emit("hardware:scan_progress", serde_json::json!({
        "step": "scanning_can", "status": "in_progress"
    }));
    let can_interfaces = hardware::can::enumerate_can_interfaces_async().await;
    let _ = app_handle.emit("hardware:scan_progress", serde_json::json!({
        "step": "scanning_can", "status": "complete",
        "count": can_interfaces.len()
    }));

    // Run blocking camera discovery in a separate thread.
    // The second stop_all_previews catches any preview threads that were
    // spawned by concurrent start_camera_preview commands between the first
    // stop and now (race window while skip_paths was being collected).
    // Running it inside the same spawn_blocking as the grab tests ensures
    // no new previews can open V4L2 devices before discovery runs.
    let state_for_scan = Arc::clone(&app_state);
    let app_handle_clone = app_handle.clone();
    let app_data_dir_clone = app_state.app_data_dir.clone();
    let cameras = tokio::task::spawn_blocking(move || {
        hardware::preview::stop_all_previews(
            &state_for_scan.preview_threads,
            &state_for_scan.preview_frames,
        );
        let _ = app_handle_clone.emit("hardware:scan_progress", serde_json::json!({
            "step": "scanning_cameras", "status": "in_progress"
        }));
        let mut cameras = hardware::camera::discover_cameras_with_skip_and_cache(
            &skip_paths,
            Some(&app_data_dir_clone),
        );
        // Resolve RealSense SDK serials (differ from USB descriptor serials)
        let dora_dir = derive_project_root().join("backend/products/station/dora");
        hardware::camera::resolve_realsense_serials(&mut cameras, &dora_dir);
        let _ = app_handle_clone.emit("hardware:scan_progress", serde_json::json!({
            "step": "scanning_cameras", "status": "complete",
            "count": cameras.len()
        }));
        cameras
    })
    .await
    .map_err(|e| CommandError {
        code: "SCAN_FAILED".to_string(),
        message: format!("Hardware scan task panicked: {e}"),
    })?;

    // Infer robot type from CAN interface count
    let inferred_robot_type = match can_interfaces.len() {
        0 => None,
        1 => {
            log::warn!("Only 1 CAN interface found — need 2 for single arm (leader+follower pair)");
            None
        }
        2 => Some("single_arm".to_string()),
        3 => {
            log::warn!("3 CAN interfaces found — incomplete pair. Need 2 (single arm) or 4 (bimanual)");
            let _ = app_handle.emit("hardware:scan_warning", serde_json::json!({
                "message": "3 CAN interfaces detected — incomplete pair. Expected 2 (single arm) or 4 (bimanual). Check USB connections."
            }));
            None
        }
        _ => Some("bimanual".to_string()), // 4+
    };

    let app_data_dir = app_state.app_data_dir.clone();

    // Phase 1: Apply persisted identifications and overrides under the lock,
    // collect interfaces that need probe-based role detection, then release.
    let (mut can_interfaces, interfaces_to_probe) = {
        let mut guard = app_state.hardware_profile.lock();

        // Collect valid device IDs from the new scan
        let valid_device_ids: std::collections::HashSet<&str> =
            cameras.iter().map(|c| c.device_id.as_str()).collect();

        // Keep only assignments whose device_id still exists
        guard
            .camera_assignments
            .retain(|_role, device_id| valid_device_ids.contains(device_id.as_str()));

        // Keep only settings whose device_id still exists
        guard
            .camera_settings
            .retain(|device_id, _| valid_device_ids.contains(device_id.as_str()));

        // Apply saved arm identifications via USB port path matching
        let mut can_interfaces = can_interfaces;
        if !guard.arm_identifications.is_empty() {
            for iface in &mut can_interfaces {
                if let Some(ref usb_port) = iface.usb_port_path {
                    if let Some(saved) = guard.arm_identifications.iter().find(|a| &a.usb_port_path == usb_port) {
                        log::info!(
                            "Restoring arm identification for {} (USB port {}) → device_role={}, arm_role={}",
                            iface.name, usb_port, saved.device_role, saved.arm_role
                        );
                        iface.device_role = Some(saved.device_role.clone());
                        iface.arm_role = Some(saved.arm_role.clone());
                    }
                }
            }
        }

        // Apply user role overrides to CAN interfaces (overrides take precedence)
        for iface in &mut can_interfaces {
            if let Some(override_role) = guard.can_role_overrides.get(&iface.name) {
                log::info!("Applying role override for {}: {}", iface.name, override_role);
                iface.device_role = Some(override_role.clone());
            }
        }

        // Collect UP interfaces that need probe-based role detection.
        // Skip those already identified via USB port path or user override.
        let interfaces_to_probe: Vec<String> = can_interfaces
            .iter()
            .filter(|iface| {
                if iface.state != "up" {
                    return false;
                }
                if let Some(ref usb_port) = iface.usb_port_path {
                    if guard.arm_identifications.iter().any(|a| &a.usb_port_path == usb_port) {
                        return false;
                    }
                }
                if guard.can_role_overrides.contains_key(&iface.name) {
                    return false;
                }
                true
            })
            .map(|iface| iface.name.clone())
            .collect();

        (can_interfaces, interfaces_to_probe)
    }; // guard dropped here

    // Phase 2: Run quick role probes outside the lock (async, ~600ms per interface)
    if !interfaces_to_probe.is_empty() {
        let _ = app_handle.emit("hardware:scan_progress", serde_json::json!({
            "step": "probing_roles", "status": "in_progress"
        }));
        let probes = interfaces_to_probe.clone();
        let probe_results = tokio::task::spawn_blocking(move || {
            probes
                .iter()
                .map(|name| {
                    let role = hardware::can::quick_role_probe(name);
                    if let Some(ref r) = role {
                        log::info!("quick_role_probe({name}) → {r}");
                    } else {
                        log::debug!("quick_role_probe({name}) → ambiguous, using index fallback");
                    }
                    (name.clone(), role)
                })
                .collect::<Vec<_>>()
        })
        .await
        .unwrap_or_default();
        let _ = app_handle.emit("hardware:scan_progress", serde_json::json!({
            "step": "probing_roles", "status": "complete"
        }));

        // Apply probe results to the local can_interfaces vec
        for (name, probed_role) in &probe_results {
            if let Some(iface) = can_interfaces.iter_mut().find(|c| &c.name == name) {
                if let Some(role) = probed_role {
                    iface.device_role = Some(role.clone());
                }
            }
        }
    }

    // Phase 3: Re-acquire lock and commit final state
    let profile = {
        let mut guard = app_state.hardware_profile.lock();
        let old_robot_type = guard.inferred_robot_type.clone();
        guard.can_interfaces = can_interfaces;
        guard.cameras = cameras;
        guard.inferred_robot_type = inferred_robot_type;
        guard.on_robot_type_changed(&old_robot_type);

        guard.last_scan = Some(chrono::Utc::now().to_rfc3339());
        guard.clone()
    };

    // Persist to disk
    if let Err(e) = profile.save(&app_data_dir) {
        log::warn!("Failed to save hardware profile: {e}");
    }

    Ok(profile)
}

/// Scan a single camera by its device path without stopping other previews.
///
/// Used by hotplug connect events. Only probes device nodes sharing the
/// same USB port as `device_path`, then merges discovered cameras into
/// the existing profile. Existing assignments and settings are preserved.
#[tauri::command]
pub async fn scan_single_camera(
    device_path: String,
    app_handle: AppHandle,
    app_state: State<'_, Arc<AppState>>,
) -> Result<HardwareProfile, CommandError> {
    // Collect device paths held by active Dora session (skip grab-test for these)
    let skip_paths: std::collections::HashSet<String> = {
        let session = app_state.dora_session.lock();
        match &*session {
            crate::dora_lifecycle::DoraSessionState::Running { .. }
            | crate::dora_lifecycle::DoraSessionState::Starting { .. } => {
                let profile = app_state.hardware_profile.lock();
                profile
                    .camera_assignments
                    .values()
                    .filter_map(|device_id| {
                        profile
                            .cameras
                            .iter()
                            .find(|c| &c.device_id == device_id)
                            .map(|c| c.device_path.clone())
                    })
                    .collect()
            }
            _ => std::collections::HashSet::new(),
        }
    };

    let app_data_dir = app_state.app_data_dir.clone();
    let device_path_clone = device_path.clone();

    // Stop any stale preview thread for this device path before probing.
    // On quick unplug/replug, the disconnect handler's stopCameraPreview
    // may still be in flight — this ensures the V4L2 device is free for
    // the grab-test without affecting other cameras' previews.
    {
        let state_for_stop = Arc::clone(&app_state);
        let path_for_stop = device_path.clone();
        let _ = tokio::task::spawn_blocking(move || {
            hardware::preview::stop_preview(
                &path_for_stop,
                &state_for_stop.preview_threads,
                &state_for_stop.preview_frames,
            );
        })
        .await;
    }

    // Run discovery in spawn_blocking — NO stop_all_previews
    let discovered = tokio::task::spawn_blocking(move || {
        let mut cameras = hardware::camera::discover_single_camera(
            &device_path_clone,
            &skip_paths,
            Some(&app_data_dir),
        );
        // Resolve RealSense SDK serials for hotplugged Intel cameras
        let dora_dir = derive_project_root().join("backend/products/station/dora");
        hardware::camera::resolve_realsense_serials(&mut cameras, &dora_dir);
        cameras
    })
    .await
    .map_err(|e| CommandError {
        code: "SCAN_FAILED".to_string(),
        message: format!("Single camera scan panicked: {e}"),
    })?;

    // Merge discovered cameras into the existing profile
    let profile = {
        let mut guard = app_state.hardware_profile.lock();

        for cam in &discovered {
            if let Some(existing) = guard
                .cameras
                .iter_mut()
                .find(|c| c.device_id == cam.device_id)
            {
                // Update existing camera entry (may have moved device_path)
                existing.device_path = cam.device_path.clone();
                existing.grab_test_passed = true;
                existing.max_width = cam.max_width;
                existing.max_height = cam.max_height;
                existing.max_fps = cam.max_fps;
                existing.has_displayable_format = cam.has_displayable_format;
                log::info!(
                    "scan_single_camera: updated existing camera {} at {}",
                    cam.device_id,
                    cam.device_path
                );
            } else {
                // New camera — append
                guard.cameras.push(cam.clone());
                log::info!(
                    "scan_single_camera: added new camera {} at {}",
                    cam.device_id,
                    cam.device_path
                );
            }
        }

        guard.last_scan = Some(chrono::Utc::now().to_rfc3339());
        guard.clone()
    };

    // Persist to disk
    if let Err(e) = profile.save(&app_state.app_data_dir) {
        log::warn!("Failed to save hardware profile: {e}");
    }

    let _ = app_handle.emit(
        "hardware:scan_progress",
        serde_json::json!({
            "step": "single_camera_scan",
            "status": "complete",
            "device": device_path,
            "found": discovered.len(),
        }),
    );

    Ok(profile)
}

/// Lightweight hardware state refresh — no grab-tests, no preview stops.
///
/// Only does cheap operations:
/// 1. `enumerate_can_interfaces_async()` — `ip -j link show type can` (~2ms)
/// 2. Checks if each assigned camera's device path still exists (~μs per camera)
/// 3. Merges CAN state changes into the in-memory `HardwareProfile`
///
/// Returns the updated profile. The frontend can diff against its current state
/// to decide whether a re-render is needed.
#[tauri::command]
pub async fn refresh_hardware_state(
    app_state: State<'_, Arc<AppState>>,
) -> Result<HardwareProfile, CommandError> {
    // 1. Enumerate CAN interfaces (async, ~2ms)
    let live_can = hardware::can::enumerate_can_interfaces_async().await;

    // 2. Update the in-memory profile
    let profile = {
        let mut guard = app_state.hardware_profile.lock();

        // Update CAN interface states: match by name, update state + bitrate
        for existing in &mut guard.can_interfaces {
            if let Some(live) = live_can.iter().find(|c| c.name == existing.name) {
                existing.state = live.state.clone();
                existing.bitrate = live.bitrate;
            } else {
                // Interface disappeared (USB adapter unplugged)
                existing.state = "down".to_string();
                existing.bitrate = None;
            }
        }

        // Add any newly appeared CAN interfaces not already in the profile
        for live in &live_can {
            if !guard.can_interfaces.iter().any(|c| c.name == live.name) {
                let mut new_iface = live.clone();
                // Apply saved arm identifications via USB port path
                if let Some(ref usb_port) = new_iface.usb_port_path {
                    if let Some(saved) = guard.arm_identifications.iter().find(|a| &a.usb_port_path == usb_port) {
                        new_iface.device_role = Some(saved.device_role.clone());
                        new_iface.arm_role = Some(saved.arm_role.clone());
                    }
                }
                // Apply user role overrides
                if let Some(override_role) = guard.can_role_overrides.get(&new_iface.name) {
                    new_iface.device_role = Some(override_role.clone());
                }
                guard.can_interfaces.push(new_iface);
            }
        }

        // Remove CAN interfaces that no longer exist on the system
        let live_names: std::collections::HashSet<&str> =
            live_can.iter().map(|c| c.name.as_str()).collect();
        guard.can_interfaces.retain(|c| live_names.contains(c.name.as_str()));

        // 3. Re-infer robot type from current CAN count
        let old_robot_type = guard.inferred_robot_type.clone();
        let new_robot_type = match guard.can_interfaces.len() {
            0 => None,
            1 | 3 => None, // incomplete pair
            2 => Some("single_arm".to_string()),
            _ => Some("bimanual".to_string()),
        };
        guard.inferred_robot_type = new_robot_type;
        guard.on_robot_type_changed(&old_robot_type);

        // 4. Check camera device paths still exist (μs per camera)
        for cam in &mut guard.cameras {
            let exists = std::path::Path::new(&cam.device_path).exists();
            cam.grab_test_passed = exists;
        }

        guard.clone()
    };

    Ok(profile)
}

/// Bring up a CAN interface with the specified bitrate.
///
/// Uses async pkexec with 60s timeout so hung dialogs get killed cleanly.
#[tauri::command]
pub async fn enable_can_interface(
    interface_name: String,
    bitrate: u32,
) -> Result<(), CommandError> {
    hardware::can::bring_up_can_async(&interface_name, bitrate)
        .await
        .map_err(|e| CommandError {
            code: "CAN_ENABLE_FAILED".to_string(),
            message: e,
        })
}

/// Bring up multiple CAN interfaces in a single operation.
///
/// Each interface gets the same bitrate. Returns per-interface results.
#[tauri::command]
pub async fn enable_can_batch(
    interfaces: Vec<String>,
    bitrate: u32,
) -> Result<Vec<(String, Option<String>)>, CommandError> {
    let items: Vec<(String, u32)> = interfaces.into_iter().map(|n| (n, bitrate)).collect();
    let results = hardware::can::bring_up_can_batch_async(&items).await;

    // Convert to (name, optional_error) pairs
    Ok(results
        .into_iter()
        .map(|(name, result)| (name, result.err()))
        .collect())
}

/// Reset USB-CAN adapters and re-enumerate CAN interfaces.
///
/// Performs a software USB reset (deauthorize/reauthorize via sysfs) on all
/// known CAN adapter USB ports, simulating a physical unplug/replug cycle.
/// Useful when USB-CAN adapters become unresponsive after prolonged connection.
///
/// USB port paths are sourced from:
/// 1. Currently detected CAN interfaces (if any still visible)
/// 2. Saved arm identifications (persisted from previous sessions)
///
/// After reset, brings up all CAN interfaces at 1 Mbps and returns the
/// updated hardware profile.
#[tauri::command]
pub async fn reset_can_usb(
    app_handle: AppHandle,
    app_state: State<'_, Arc<AppState>>,
) -> Result<HardwareProfile, CommandError> {
    // Guard: reject if Dora session is active
    {
        let session_state = app_state.get_session_state();
        if !matches!(session_state, crate::dora_lifecycle::DoraSessionState::Idle) {
            return Err(CommandError {
                code: "SESSION_ACTIVE".to_string(),
                message: "Cannot reset USB while a Dora session is running".to_string(),
            });
        }
    }

    let _ = app_handle.emit("hardware:usb_reset", serde_json::json!({
        "status": "starting"
    }));

    // Collect USB port paths from current interfaces + saved identifications
    let usb_ports: Vec<String> = {
        let profile = app_state.hardware_profile.lock();
        let mut ports: std::collections::HashSet<String> = std::collections::HashSet::new();

        // From current CAN interfaces
        for iface in &profile.can_interfaces {
            if let Some(ref port) = iface.usb_port_path {
                ports.insert(port.clone());
            }
        }

        // From saved arm identifications (covers case where interfaces disappeared)
        for ident in &profile.arm_identifications {
            ports.insert(ident.usb_port_path.clone());
        }

        ports.into_iter().collect()
    };

    if usb_ports.is_empty() {
        return Err(CommandError {
            code: "NO_USB_PORTS".to_string(),
            message: "No USB-CAN adapter ports found. Run hardware scan first or check connections."
                .to_string(),
        });
    }

    log::info!("Resetting {} USB-CAN adapter port(s): {:?}", usb_ports.len(), usb_ports);

    let _ = app_handle.emit("hardware:usb_reset", serde_json::json!({
        "status": "resetting",
        "ports": usb_ports
    }));

    // Perform USB reset and re-enumerate
    let new_interfaces = hardware::can::reset_and_reenumerate(&usb_ports, 1_000_000)
        .await
        .map_err(|e| CommandError {
            code: "USB_RESET_FAILED".to_string(),
            message: e,
        })?;

    let _ = app_handle.emit("hardware:usb_reset", serde_json::json!({
        "status": "complete",
        "interfaces_found": new_interfaces.len()
    }));

    // Update profile with new CAN interfaces, restoring saved identifications
    let app_data_dir = app_state.app_data_dir.clone();
    let profile = {
        let mut guard = app_state.hardware_profile.lock();
        let old_robot_type = guard.inferred_robot_type.clone();

        // Restore saved arm identifications via USB port path
        let mut interfaces = new_interfaces;
        for iface in &mut interfaces {
            if let Some(ref usb_port) = iface.usb_port_path {
                if let Some(saved) = guard
                    .arm_identifications
                    .iter()
                    .find(|a| &a.usb_port_path == usb_port)
                {
                    log::info!(
                        "Restoring identification for {} (USB {}) → device_role={}, arm_role={}",
                        iface.name, usb_port, saved.device_role, saved.arm_role
                    );
                    iface.device_role = Some(saved.device_role.clone());
                    iface.arm_role = Some(saved.arm_role.clone());
                }
            }
        }

        guard.can_interfaces = interfaces;

        // Re-infer robot type
        guard.inferred_robot_type = match guard.can_interfaces.len() {
            0 | 1 => None,
            2 => Some("single_arm".to_string()),
            _ => Some("bimanual".to_string()),
        };
        guard.on_robot_type_changed(&old_robot_type);

        guard.last_scan = Some(chrono::Utc::now().to_rfc3339());
        guard.clone()
    };

    if let Err(e) = profile.save(&app_data_dir) {
        log::warn!("Failed to save hardware profile after USB reset: {e}");
    }

    Ok(profile)
}

/// Set or clear a CAN interface device role override.
///
/// `role` should be "leader", "follower", or empty string to clear the override.
#[tauri::command]
pub async fn set_can_role_override(
    interface_name: String,
    role: String,
    app_state: State<'_, Arc<AppState>>,
) -> Result<HardwareProfile, CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();
    let profile = {
        let mut guard = app_state.hardware_profile.lock();
        if role.is_empty() {
            guard.can_role_overrides.remove(&interface_name);
        } else {
            guard.can_role_overrides.insert(interface_name.clone(), role.clone());
        }
        // Apply override to current interface list
        let total = guard.can_interfaces.len();
        for iface in &mut guard.can_interfaces {
            if iface.name == interface_name {
                if role.is_empty() {
                    iface.device_role = hardware::can::infer_device_role_pub(&iface.name, total);
                } else {
                    iface.device_role = Some(role.clone());
                }
            }
        }
        guard.clone()
    };
    if let Err(e) = profile.save(&app_data_dir) {
        log::warn!("Failed to save hardware profile: {e}");
    }
    Ok(profile)
}

/// Persist the arm type confirmation flag.
#[tauri::command]
pub async fn confirm_arm_type(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();
    app_state.update_hardware_profile(|p| {
        p.arm_type_confirmed = true;
    });
    let profile = app_state.get_hardware_profile();
    profile.save(&app_data_dir).map_err(|e| CommandError {
        code: "SAVE_FAILED".to_string(),
        message: e,
    })
}

/// Set gripper type for a specific arm side.
#[tauri::command]
pub async fn set_gripper_type(
    side: String,
    gripper_type: String,
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();
    app_state.update_hardware_profile(|p| {
        match side.as_str() {
            "left" => p.gripper_type_left = Some(gripper_type.clone()),
            "right" => p.gripper_type_right = Some(gripper_type.clone()),
            _ => {
                // Single arm defaults to left
                p.gripper_type_left = Some(gripper_type.clone());
            }
        }
    });
    let profile = app_state.get_hardware_profile();
    profile.save(&app_data_dir).map_err(|e| CommandError {
        code: "SAVE_FAILED".to_string(),
        message: e,
    })
}

/// Set the arm platform (e.g. "so100", "yam", "franka"). Empty string clears to None.
#[tauri::command]
pub async fn set_arm_platform(
    platform: String,
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();
    app_state.update_hardware_profile(|p| {
        if platform.is_empty() {
            p.arm_platform = None;
        } else {
            p.arm_platform = Some(platform.clone());
        }
    });
    let profile = app_state.get_hardware_profile();
    profile.save(&app_data_dir).map_err(|e| CommandError {
        code: "SAVE_FAILED".to_string(),
        message: e,
    })
}

/// Quick setup: scan hardware, auto-assign cameras, enable CAN, mark complete.
///
/// One-click setup for stations that want sensible defaults without
/// stepping through the manual wizard. Steps:
/// 1. Scan hardware (CAN + cameras)
/// 2. Auto-enable all CAN interfaces at 1M baud
/// 3. Auto-assign cameras by heuristic (wrist cameras first, then env)
/// 4. Mark setup complete
#[tauri::command]
pub async fn quick_setup(
    app_handle: AppHandle,
    app_state: State<'_, Arc<AppState>>,
) -> Result<HardwareProfile, CommandError> {
    // Step 1: Scan hardware (reuse existing scan_hardware logic)
    let profile = scan_hardware(app_handle.clone(), app_state.clone()).await?;

    // Step 2: Auto-enable CAN interfaces that are down
    let down_interfaces: Vec<String> = profile
        .can_interfaces
        .iter()
        .filter(|c| c.state != "up")
        .map(|c| c.name.clone())
        .collect();

    if !down_interfaces.is_empty() {
        let _ = app_handle.emit("hardware:scan_progress", serde_json::json!({
            "step": "enabling_can", "status": "in_progress"
        }));
        let batch_items: Vec<(String, u32)> = down_interfaces
            .iter()
            .map(|n| (n.clone(), 1_000_000u32))
            .collect();
        let results = hardware::can::bring_up_can_batch_async(&batch_items).await;
        for (iface, result) in &results {
            if let Err(e) = result {
                log::warn!("Failed to bring up {iface}: {e}");
            }
        }
        let _ = app_handle.emit("hardware:scan_progress", serde_json::json!({
            "step": "enabling_can", "status": "complete"
        }));
    }

    // Step 3: Auto-assign cameras by heuristic
    let app_data_dir = app_state.app_data_dir.clone();

    // Refresh CAN states after enabling (async)
    let refreshed_can = if !down_interfaces.is_empty() {
        Some(hardware::can::enumerate_can_interfaces_async().await)
    } else {
        None
    };

    {
        let mut guard = app_state.hardware_profile.lock();

        if let Some(refreshed) = refreshed_can {
            guard.can_interfaces = refreshed;
        }

        // Only auto-assign if no assignments exist yet
        if guard.camera_assignments.is_empty() {
            let is_bimanual = guard.inferred_robot_type.as_deref() == Some("bimanual");
            let displayable_ids: Vec<String> = guard
                .cameras
                .iter()
                .filter(|c| c.has_displayable_format && c.grab_test_passed)
                .map(|c| c.device_id.clone())
                .collect();

            let roles: Vec<&str> = if is_bimanual {
                vec!["cam_left_wrist", "cam_right_wrist", "cam_env1"]
            } else {
                vec!["cam_wrist", "cam_env1"]
            };

            for (i, role) in roles.iter().enumerate() {
                if let Some(device_id) = displayable_ids.get(i) {
                    guard.camera_assignments.insert(
                        role.to_string(),
                        device_id.clone(),
                    );
                }
            }
        }

        // Step 4: Mark setup complete only if ALL active roles are assigned
        let active_roles = guard.active_camera_roles(&None);
        let all_assigned = active_roles
            .iter()
            .all(|r| guard.camera_assignments.contains_key(r));
        guard.setup_complete = all_assigned && !guard.camera_assignments.is_empty();
        guard.arm_type_confirmed = guard.setup_complete;

        if let Err(e) = guard.save(&app_data_dir) {
            log::warn!("Failed to save hardware profile after quick setup: {e}");
        }
    }

    let final_profile = app_state.get_hardware_profile();
    Ok(final_profile)
}

/// Check if the persisted hardware profile still matches current hardware.
///
/// Returns true if:
/// - Profile exists and is marked setup_complete
/// - Same number of CAN interfaces detected
/// - All assigned camera device_ids still correspond to connected cameras
#[tauri::command]
pub async fn check_hardware_unchanged(
    app_state: State<'_, Arc<AppState>>,
) -> Result<bool, CommandError> {
    let profile = app_state.get_hardware_profile();

    if !profile.setup_complete {
        return Ok(false);
    }

    // Quick CAN count check (no need for full scan)
    let current_can = hardware::can::enumerate_can_interfaces_async().await;
    if current_can.len() != profile.can_interfaces.len() {
        return Ok(false);
    }

    // Check that all assigned cameras are still physically present
    for (_role, device_id) in &profile.camera_assignments {
        let cam = profile.cameras.iter().find(|c| &c.device_id == device_id);
        if let Some(cam) = cam {
            if !std::path::Path::new(&cam.device_path).exists() {
                return Ok(false);
            }
        } else {
            return Ok(false);
        }
    }

    Ok(true)
}

/// Validate camera assignments before session start.
///
/// Returns a list of stale assignments (role names whose device_id
/// no longer corresponds to a connected camera).
#[tauri::command]
pub async fn validate_camera_assignments(
    app_state: State<'_, Arc<AppState>>,
) -> Result<Vec<String>, CommandError> {
    let profile = app_state.get_hardware_profile();
    let stale: Vec<String> = profile
        .camera_assignments
        .iter()
        .filter(|(_, device_id)| {
            // Check both: device_id exists in profile AND device_path still exists on disk
            match profile.cameras.iter().find(|c| &c.device_id == *device_id) {
                Some(cam) => !std::path::Path::new(&cam.device_path).exists(),
                None => true, // device_id not in profile at all
            }
        })
        .map(|(role, _)| role.clone())
        .collect();

    Ok(stale)
}

/// Assign a camera role (e.g. "cam_left_wrist") to a device_id.
///
/// Removes any existing assignment for the same device_id first to prevent
/// a single camera being assigned to multiple roles simultaneously.
/// Persists the change to disk while holding the lock to prevent races.
#[tauri::command]
pub async fn assign_camera_role(
    role: String,
    device_id: String,
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();
    let mut guard = app_state.hardware_profile.lock();
    // Remove any existing assignment pointing to this device_id to prevent
    // the same camera being assigned to multiple roles.
    guard
        .camera_assignments
        .retain(|_, existing_id| existing_id != &device_id);
    guard.camera_assignments.insert(role, device_id);
    guard.save(&app_data_dir).map_err(|e| CommandError {
        code: "SAVE_FAILED".to_string(),
        message: e,
    })
}

/// Remove a camera role assignment.
///
/// Persists the change to disk while holding the lock to prevent races.
#[tauri::command]
pub async fn unassign_camera_role(
    role: String,
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();
    let mut guard = app_state.hardware_profile.lock();
    guard.camera_assignments.remove(&role);
    guard.save(&app_data_dir).map_err(|e| CommandError {
        code: "SAVE_FAILED".to_string(),
        message: e,
    })
}

/// Atomically set (or clear) a camera assignment by device_id.
///
/// This removes any existing assignment for `device_id`, removes any device
/// currently assigned to `role`, then writes the new mapping and saves to
/// disk — all while holding the lock to prevent races with concurrent scans.
#[tauri::command]
pub async fn set_camera_assignment(
    device_id: String,
    role: Option<String>,
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();
    let mut guard = app_state.hardware_profile.lock();

    // Remove all assignments currently pointing at this device_id.
    guard
        .camera_assignments
        .retain(|_, existing_device_id| existing_device_id != &device_id);

    // If assigning a role, ensure that role maps to exactly this device.
    if let Some(new_role) = role {
        guard.camera_assignments.insert(new_role, device_id);
    }

    guard.save(&app_data_dir).map_err(|e| CommandError {
        code: "SAVE_FAILED".to_string(),
        message: e,
    })
}

/// Save capture settings for a specific camera (by device_id).
///
/// Persists the change to disk while holding the lock to prevent races.
#[tauri::command]
pub async fn save_camera_settings(
    device_id: String,
    settings: CameraSettings,
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();
    let mut guard = app_state.hardware_profile.lock();
    guard.camera_settings.insert(device_id, settings);
    guard.save(&app_data_dir).map_err(|e| CommandError {
        code: "SAVE_FAILED".to_string(),
        message: e,
    })
}

/// Generate and install udev rules for assigned cameras.
///
/// Uses pkexec to install the rules to /etc/udev/rules.d/.
#[tauri::command]
pub async fn install_udev_rules(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let profile = app_state.get_hardware_profile();

    let rules = hardware::udev_rules::generate_udev_rules(
        &profile.cameras,
        &profile.camera_assignments,
    );

    tokio::task::spawn_blocking(move || {
        hardware::udev_rules::install_udev_rules(&rules)
    })
    .await
    .map_err(|e| CommandError {
        code: "UDEV_INSTALL_FAILED".to_string(),
        message: format!("Udev install task panicked: {e}"),
    })?
    .map_err(|e| CommandError {
        code: "UDEV_INSTALL_FAILED".to_string(),
        message: e,
    })
}

/// Get the current hardware profile (non-blocking).
#[tauri::command]
pub fn get_hardware_profile(
    app_state: State<'_, Arc<AppState>>,
) -> Result<HardwareProfile, CommandError> {
    Ok(app_state.get_hardware_profile())
}

/// Mark hardware setup as complete and persist to disk.
///
/// This must be called before syncing to the API so that a subsequent
/// `loadProfile()` (which reads from disk) reflects the change.
#[tauri::command]
pub fn mark_setup_complete(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let app_data_dir = app_state.app_data_dir.clone();
    let mut guard = app_state.hardware_profile.lock();
    guard.setup_complete = true;
    guard.save(&app_data_dir).map_err(|e| CommandError {
        code: "SAVE_FAILED".to_string(),
        message: format!("Failed to save hardware profile: {e}"),
    })?;
    Ok(())
}

/// Sync the hardware profile to the API via PATCH /stations/{id}/hardware-config.
///
/// Uses station Ed25519 signature auth — any operator on the physical station
/// can trigger this without needing admin privileges.
#[tauri::command]
pub async fn sync_hardware_to_api(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let profile = app_state.get_hardware_profile();
    let api_client = app_state.get_api_client()?;

    // Get station_id from auth state
    let station_id = {
        let auth = app_state.auth_state.lock();
        auth.station_id()
            .map(|s| s.to_string())
            .ok_or_else(|| CommandError {
                code: "NOT_REGISTERED".to_string(),
                message: "Station is not registered".to_string(),
            })?
    };

    let api_config = profile.to_api_config();

    api_client
        .sync_hardware_config(&station_id, &api_config)
        .await
        .map_err(|e| CommandError {
            code: "SYNC_FAILED".to_string(),
            message: format!("Failed to sync hardware to API: {e}"),
        })?;

    Ok(())
}

// ---------------------------------------------------------------------------
// CAN diagnostics command
// ---------------------------------------------------------------------------

/// Run a full motor-level diagnostic probe on a CAN interface.
///
/// Probes motors 1-6, gripper (0x07), encoder (0x50E), and reads bus state.
/// Stores the result on the interface's `diagnostics` field and optionally
/// updates the device role if the probe inferred one and no user override exists.
///
/// Guards:
/// - Rejects if a Dora session is active (motors may be in use).
/// - Rejects if the interface is not found or not UP.
#[tauri::command]
pub async fn diagnose_can_interface(
    name: String,
    app_state: State<'_, Arc<AppState>>,
) -> Result<hardware::CanDiagnostics, CommandError> {
    // Guard: reject if Dora session is active
    {
        let session = app_state.dora_session.lock();
        if !matches!(*session, crate::dora_lifecycle::DoraSessionState::Idle) {
            return Err(CommandError {
                code: "SESSION_ACTIVE".to_string(),
                message: "Cannot run diagnostics while a Dora session is active. Stop the session first.".to_string(),
            });
        }
    }

    // Guard: check interface exists and is UP
    {
        let profile = app_state.hardware_profile.lock();
        let iface = profile.can_interfaces.iter().find(|c| c.name == name);
        match iface {
            None => {
                return Err(CommandError {
                    code: "NOT_FOUND".to_string(),
                    message: format!("CAN interface '{name}' not found in hardware profile"),
                });
            }
            Some(i) if i.state != "up" => {
                return Err(CommandError {
                    code: "INTERFACE_DOWN".to_string(),
                    message: format!("CAN interface '{name}' is not UP. Enable it first."),
                });
            }
            _ => {}
        }
    }

    // Run the full diagnostic probe in a blocking thread
    let name_clone = name.clone();
    let diagnostics = tokio::task::spawn_blocking(move || {
        hardware::can::diagnose_can_bus(&name_clone)
    })
    .await
    .map_err(|e| CommandError {
        code: "DIAGNOSE_FAILED".to_string(),
        message: format!("Diagnostic task panicked: {e}"),
    })?;

    // Store diagnostics on the interface and optionally update role
    let app_data_dir = app_state.app_data_dir.clone();
    {
        let mut profile = app_state.hardware_profile.lock();
        // Check override before taking mutable reference to the interface
        let has_override = profile.can_role_overrides.contains_key(&name);
        if let Some(iface) = profile.can_interfaces.iter_mut().find(|c| c.name == name) {
            // Update role if probe inferred one and no user override exists
            if let Some(ref inferred) = diagnostics.inferred_role {
                if !has_override {
                    iface.device_role = Some(inferred.clone());
                }
            }
            iface.diagnostics = Some(diagnostics.clone());
        }

        // Persist to disk
        if let Err(e) = profile.save(&app_data_dir) {
            log::warn!("Failed to save hardware profile after diagnostics: {e}");
        }
    }

    Ok(diagnostics)
}

// ---------------------------------------------------------------------------
// Trigger squeeze detection (pure Rust, replaces old Python can_probe.py)
// ---------------------------------------------------------------------------

/// Listen for a trigger squeeze on a CAN interface.
///
/// Opens a CAN socket, queries the encoder at 0x50E at ~50Hz, and detects
/// a squeeze via a state machine: first waits for release (position > 0.6),
/// then detects squeeze (position < 0.4).
///
/// Returns `Ok(true)` on squeeze detected, `Ok(false)` on timeout.
#[tauri::command]
pub async fn listen_trigger_squeeze(
    app_state: State<'_, Arc<AppState>>,
    interface: String,
    timeout: f64,
) -> Result<bool, CommandError> {
    // Guard: reject if Dora session is active
    {
        let session_state = app_state.get_session_state();
        if !matches!(session_state, crate::dora_lifecycle::DoraSessionState::Idle) {
            return Err(CommandError {
                code: "SESSION_ACTIVE".to_string(),
                message: "Cannot listen for trigger while a Dora session is running".to_string(),
            });
        }
    }

    // Validate interface exists and is UP
    {
        let profile = app_state.hardware_profile.lock();
        let iface = profile.can_interfaces.iter().find(|i| i.name == interface);
        match iface {
            None => {
                return Err(CommandError {
                    code: "INTERFACE_NOT_FOUND".to_string(),
                    message: format!("CAN interface '{interface}' not found"),
                });
            }
            Some(i) if i.state != "up" => {
                return Err(CommandError {
                    code: "INTERFACE_DOWN".to_string(),
                    message: format!("CAN interface '{interface}' is not UP"),
                });
            }
            _ => {}
        }
    }

    let timeout = if timeout <= 0.0 { 30.0 } else { timeout };

    let result = tokio::task::spawn_blocking(move || {
        hardware::can::listen_for_trigger_squeeze(&interface, timeout)
    })
    .await
    .map_err(|e| CommandError {
        code: "TRIGGER_LISTEN_FAILED".to_string(),
        message: format!("Trigger listen task panicked: {e}"),
    })?
    .map_err(|e| CommandError {
        code: "TRIGGER_LISTEN_ERROR".to_string(),
        message: e,
    })?;

    Ok(result)
}

// ---------------------------------------------------------------------------
// Bimanual leader identification (multi-interface trigger squeeze)
// ---------------------------------------------------------------------------

/// Identify the LEFT leader arm in a bimanual setup via trigger squeeze.
///
/// Listens on all provided leader interfaces simultaneously. The interface
/// where a trigger squeeze is detected is assigned the "left" arm role;
/// the other gets "right".
///
/// Returns the LEFT leader interface name, or None on timeout.
#[tauri::command]
pub async fn identify_bimanual_leaders(
    app_state: State<'_, Arc<AppState>>,
    leader_interfaces: Vec<String>,
    timeout: f64,
) -> Result<Option<String>, CommandError> {
    // Guard: reject if Dora session is active
    {
        let session_state = app_state.get_session_state();
        if !matches!(session_state, crate::dora_lifecycle::DoraSessionState::Idle) {
            return Err(CommandError {
                code: "SESSION_ACTIVE".to_string(),
                message: "Cannot identify arms while a Dora session is running".to_string(),
            });
        }
    }

    if leader_interfaces.len() < 2 {
        return Err(CommandError {
            code: "INVALID_ARGS".to_string(),
            message: "Need at least 2 leader interfaces for bimanual identification".to_string(),
        });
    }

    // Validate all interfaces exist and are UP
    {
        let profile = app_state.hardware_profile.lock();
        for iface_name in &leader_interfaces {
            let iface = profile.can_interfaces.iter().find(|i| &i.name == iface_name);
            match iface {
                None => {
                    return Err(CommandError {
                        code: "INTERFACE_NOT_FOUND".to_string(),
                        message: format!("CAN interface '{iface_name}' not found"),
                    });
                }
                Some(i) if i.state != "up" => {
                    return Err(CommandError {
                        code: "INTERFACE_DOWN".to_string(),
                        message: format!("CAN interface '{iface_name}' is not UP"),
                    });
                }
                _ => {}
            }
        }
    }

    let timeout = if timeout <= 0.0 { 30.0 } else { timeout };
    let interfaces = leader_interfaces.clone();

    let result = tokio::task::spawn_blocking(move || {
        hardware::can::listen_for_trigger_squeeze_multi(&interfaces, timeout)
    })
    .await
    .map_err(|e| CommandError {
        code: "TRIGGER_LISTEN_FAILED".to_string(),
        message: format!("Trigger listen task panicked: {e}"),
    })?
    .map_err(|e| CommandError {
        code: "TRIGGER_LISTEN_ERROR".to_string(),
        message: e,
    })?;

    if let Some(ref left_leader) = result {
        // Update profile: squeezed = left leader, other = right leader
        let app_data_dir = app_state.app_data_dir.clone();
        let mut p = app_state.hardware_profile.lock();
        for can_iface in &mut p.can_interfaces {
            if leader_interfaces.contains(&can_iface.name) {
                can_iface.device_role = Some("leader".to_string());
                if can_iface.name == *left_leader {
                    can_iface.arm_role = Some("left".to_string());
                } else {
                    can_iface.arm_role = Some("right".to_string());
                }
            }
        }
        p.rebuild_arm_identifications();
        if let Err(e) = p.save(&app_data_dir) {
            log::warn!("Failed to save profile after leader identification: {e}");
        }
    }

    Ok(result)
}

// ---------------------------------------------------------------------------
// Bimanual follower identification (multi-interface gripper squeeze)
// ---------------------------------------------------------------------------

/// Identify the LEFT follower arm in a bimanual setup via gripper squeeze.
///
/// Listens on all provided follower interfaces simultaneously. The interface
/// where a gripper squeeze is detected is assigned the "left" arm role;
/// the other gets "right". After identification, persists arm_identifications
/// (USB port → role) for all 4 interfaces.
///
/// Returns the LEFT follower interface name, or None on timeout.
#[tauri::command]
pub async fn identify_bimanual_followers(
    app_state: State<'_, Arc<AppState>>,
    follower_interfaces: Vec<String>,
    timeout: f64,
) -> Result<Option<String>, CommandError> {
    // Guard: reject if Dora session is active
    {
        let session_state = app_state.get_session_state();
        if !matches!(session_state, crate::dora_lifecycle::DoraSessionState::Idle) {
            return Err(CommandError {
                code: "SESSION_ACTIVE".to_string(),
                message: "Cannot identify arms while a Dora session is running".to_string(),
            });
        }
    }

    if follower_interfaces.len() < 2 {
        return Err(CommandError {
            code: "INVALID_ARGS".to_string(),
            message: "Need at least 2 follower interfaces for bimanual identification".to_string(),
        });
    }

    // Validate all interfaces exist and are UP
    {
        let profile = app_state.hardware_profile.lock();
        for iface_name in &follower_interfaces {
            let iface = profile.can_interfaces.iter().find(|i| &i.name == iface_name);
            match iface {
                None => {
                    return Err(CommandError {
                        code: "INTERFACE_NOT_FOUND".to_string(),
                        message: format!("CAN interface '{iface_name}' not found"),
                    });
                }
                Some(i) if i.state != "up" => {
                    return Err(CommandError {
                        code: "INTERFACE_DOWN".to_string(),
                        message: format!("CAN interface '{iface_name}' is not UP"),
                    });
                }
                _ => {}
            }
        }
    }

    let timeout = if timeout <= 0.0 { 30.0 } else { timeout };
    let interfaces = follower_interfaces.clone();

    let result = tokio::task::spawn_blocking(move || {
        hardware::can::listen_for_gripper_squeeze_multi(&interfaces, timeout)
    })
    .await
    .map_err(|e| CommandError {
        code: "GRIPPER_LISTEN_FAILED".to_string(),
        message: format!("Gripper listen task panicked: {e}"),
    })?
    .map_err(|e| CommandError {
        code: "GRIPPER_LISTEN_ERROR".to_string(),
        message: e,
    })?;

    if let Some(ref left_follower) = result {
        // Update profile: squeezed = left follower, other = right follower
        let app_data_dir = app_state.app_data_dir.clone();
        let mut p = app_state.hardware_profile.lock();
        for can_iface in &mut p.can_interfaces {
            if follower_interfaces.contains(&can_iface.name) {
                can_iface.device_role = Some("follower".to_string());
                if can_iface.name == *left_follower {
                    can_iface.arm_role = Some("left".to_string());
                } else {
                    can_iface.arm_role = Some("right".to_string());
                }
            }
        }

        p.rebuild_arm_identifications();
        p.arm_type_confirmed = true;

        if let Err(e) = p.save(&app_data_dir) {
            log::warn!("Failed to save profile after follower identification: {e}");
        }
    }

    Ok(result)
}

// ---------------------------------------------------------------------------
// Setup wizard command
// ---------------------------------------------------------------------------

/// One-button setup wizard: scan → enable CAN → diagnose all → suggest roles.
///
/// Flow:
/// 1. Enumerate CAN interfaces + discover cameras
/// 2. Enable any DOWN CAN interfaces at 1 Mbps
/// 3. Re-enumerate CAN after enabling
/// 4. Diagnose each UP CAN interface (motor probe + encoder + bus state)
/// 5. Infer roles from diagnostics, determine if trigger squeeze is needed
/// 6. For single arm (1 leader, 1 follower): auto-assign roles
/// 7. Suggest camera labels based on camera count + robot type
/// 8. Persist and return profile + diagnostics + suggested camera roles
///
/// Emits `setup:progress` events at each step.
#[tauri::command]
pub async fn run_setup_wizard(
    app_handle: AppHandle,
    app_state: State<'_, Arc<AppState>>,
) -> Result<hardware::SetupWizardResult, CommandError> {
    // Guard: reject if Dora session is active
    {
        let session_state = app_state.get_session_state();
        if !matches!(session_state, crate::dora_lifecycle::DoraSessionState::Idle) {
            return Err(CommandError {
                code: "SESSION_ACTIVE".to_string(),
                message: "Cannot run setup wizard while a Dora session is running".to_string(),
            });
        }
    }

    // Step 1: Scan hardware (CAN + cameras)
    let _ = app_handle.emit("setup:progress", serde_json::json!({ "step": "scanning" }));

    // Stop camera previews first (grab-test needs exclusive V4L2 access).
    // Clear the frame cache too — device paths may shift during re-enumeration.
    {
        let state = Arc::clone(&app_state);
        let _ = tokio::task::spawn_blocking(move || {
            hardware::preview::stop_all_previews(
                &state.preview_threads,
                &state.preview_frames,
            );
        })
        .await;
    }

    let mut can_interfaces = hardware::can::enumerate_can_interfaces_async().await;
    let app_data_dir = app_state.app_data_dir.clone();

    // Auto-retry with USB reset: if we found fewer CAN interfaces than expected
    // (based on saved arm identifications), try resetting the USB-CAN adapters.
    // This handles the common case where gs_usb adapters become unresponsive
    // after prolonged USB connection.
    {
        let saved_port_count = {
            let profile = app_state.hardware_profile.lock();
            profile.arm_identifications.len()
        };

        // We expect at least as many CAN interfaces as saved identifications.
        // If we have fewer, the adapters likely went stale.
        if can_interfaces.len() < saved_port_count && saved_port_count > 0 {
            log::warn!(
                "Expected {} CAN interfaces from saved identifications, found {}. Attempting USB reset.",
                saved_port_count,
                can_interfaces.len()
            );

            let _ = app_handle.emit("setup:progress", serde_json::json!({
                "step": "usb_reset",
                "reason": "fewer_interfaces_than_expected",
                "expected": saved_port_count,
                "found": can_interfaces.len()
            }));

            let usb_ports: Vec<String> = {
                let profile = app_state.hardware_profile.lock();
                profile
                    .arm_identifications
                    .iter()
                    .map(|a| a.usb_port_path.clone())
                    .collect()
            };

            match hardware::can::reset_and_reenumerate(&usb_ports, 1_000_000).await {
                Ok(new_interfaces) => {
                    log::info!(
                        "USB reset recovered {} CAN interface(s) (was {})",
                        new_interfaces.len(),
                        can_interfaces.len()
                    );
                    can_interfaces = new_interfaces;
                }
                Err(e) => {
                    log::warn!("USB reset failed, continuing with {} interface(s): {e}", can_interfaces.len());
                }
            }
        }
    }

    let cameras = {
        let skip: std::collections::HashSet<String> = std::collections::HashSet::new();
        let dir = app_data_dir.clone();
        tokio::task::spawn_blocking(move || {
            let mut cameras = hardware::camera::discover_cameras_with_skip_and_cache(&skip, Some(&dir));
            // Resolve RealSense SDK serials (differ from USB descriptor serials)
            let dora_dir = derive_project_root().join("backend/products/station/dora");
            hardware::camera::resolve_realsense_serials(&mut cameras, &dora_dir);
            cameras
        })
        .await
        .unwrap_or_default()
    };

    // Infer robot type
    let inferred_robot_type = match can_interfaces.len() {
        0 | 1 => None,
        2 => Some("single_arm".to_string()),
        _ => Some("bimanual".to_string()),
    };

    // Update profile
    {
        let mut p = app_state.hardware_profile.lock();
        let old_robot_type = p.inferred_robot_type.clone();

        // Clean up stale assignments whose device_id no longer exists in the
        // new camera list (mirrors the cleanup in scan_hardware).
        let valid_device_ids: std::collections::HashSet<&str> =
            cameras.iter().map(|c| c.device_id.as_str()).collect();
        p.camera_assignments
            .retain(|_role, device_id| valid_device_ids.contains(device_id.as_str()));
        p.camera_settings
            .retain(|device_id, _| valid_device_ids.contains(device_id.as_str()));

        p.can_interfaces = can_interfaces;
        p.cameras = cameras.clone();
        p.inferred_robot_type = inferred_robot_type.clone();
        p.on_robot_type_changed(&old_robot_type);

        p.last_scan = Some(chrono::Utc::now().to_rfc3339());
    }

    // Step 2: Enable DOWN CAN interfaces
    let down_interfaces: Vec<String> = {
        let p = app_state.hardware_profile.lock();
        p.can_interfaces
            .iter()
            .filter(|i| i.state == "down")
            .map(|i| i.name.clone())
            .collect()
    };

    if !down_interfaces.is_empty() {
        let _ = app_handle.emit(
            "setup:progress",
            serde_json::json!({ "step": "enabling_can", "interfaces": down_interfaces }),
        );
        let batch: Vec<(String, u32)> = down_interfaces
            .into_iter()
            .map(|name| (name, 1_000_000u32))
            .collect();
        let results = hardware::can::bring_up_can_batch_async(&batch).await;
        for (iface, result) in &results {
            if let Err(err) = result {
                log::warn!("Failed to enable CAN {iface}: {err}");
            }
        }

        // Re-enumerate to pick up newly enabled interfaces
        let can_interfaces = hardware::can::enumerate_can_interfaces_async().await;
        let mut p = app_state.hardware_profile.lock();
        p.can_interfaces = can_interfaces;
    }

    // Step 3: Diagnose all UP CAN interfaces
    let up_interfaces: Vec<String> = {
        let p = app_state.hardware_profile.lock();
        p.can_interfaces
            .iter()
            .filter(|i| i.state == "up")
            .map(|i| i.name.clone())
            .collect()
    };

    let mut all_diagnostics: Vec<(String, hardware::CanDiagnostics)> = Vec::new();

    for iface_name in &up_interfaces {
        let _ = app_handle.emit(
            "setup:progress",
            serde_json::json!({ "step": "diagnosing", "interface": iface_name }),
        );

        let iface = iface_name.clone();
        let diag = tokio::task::spawn_blocking(move || hardware::can::diagnose_can_bus(&iface))
            .await
            .map_err(|e| CommandError {
                code: "DIAGNOSE_FAILED".to_string(),
                message: format!("Diagnostics panicked: {e}"),
            })?;

        // Update profile with diagnostics
        {
            let mut p = app_state.hardware_profile.lock();
            let has_override = p.can_role_overrides.contains_key(iface_name);
            if let Some(can_iface) = p.can_interfaces.iter_mut().find(|i| &i.name == iface_name) {
                if let Some(ref inferred) = diag.inferred_role {
                    if !has_override {
                        can_iface.device_role = Some(inferred.clone());
                    }
                }
                can_iface.diagnostics = Some(diag.clone());
            }
        }

        all_diagnostics.push((iface_name.clone(), diag));
    }

    // Step 4: Determine leaders and whether trigger is needed
    let leaders: Vec<String> = all_diagnostics
        .iter()
        .filter(|(_, d)| d.inferred_role.as_deref() == Some("leader"))
        .map(|(name, _)| name.clone())
        .collect();

    let followers: Vec<String> = all_diagnostics
        .iter()
        .filter(|(_, d)| d.inferred_role.as_deref() == Some("follower"))
        .map(|(name, _)| name.clone())
        .collect();

    let needs_trigger = leaders.len() >= 2;
    let needs_gripper = followers.len() >= 2;

    // Step 5: Auto-assign roles for single arm (1 leader, 1 follower)
    if leaders.len() == 1 && followers.len() == 1 {
        let mut p = app_state.hardware_profile.lock();
        for can_iface in &mut p.can_interfaces {
            if can_iface.name == leaders[0] {
                can_iface.device_role = Some("leader".to_string());
                can_iface.arm_role = Some("single".to_string());
            } else if can_iface.name == followers[0] {
                can_iface.device_role = Some("follower".to_string());
                can_iface.arm_role = Some("single".to_string());
            }
        }
        p.rebuild_arm_identifications();
    }

    // Step 6: Suggest camera labels
    let (camera_count, cameras_for_suggest, robot_type) = {
        let p = app_state.hardware_profile.lock();
        (
            p.cameras.len(),
            p.cameras.clone(),
            p.inferred_robot_type.clone(),
        )
    };

    let suggested_camera_roles = hardware::suggest_camera_roles(
        camera_count,
        robot_type.as_deref(),
        &cameras_for_suggest,
    );

    // Step 7: Persist and return
    {
        let p = app_state.hardware_profile.lock();
        if let Err(e) = p.save(&app_data_dir) {
            log::warn!("Failed to save profile after wizard: {e}");
        }
    }

    let _ = app_handle.emit("setup:progress", serde_json::json!({ "step": "complete" }));
    let final_profile = app_state.hardware_profile.lock().clone();

    Ok(hardware::SetupWizardResult {
        profile: final_profile,
        needs_trigger,
        leader_interfaces: leaders,
        needs_gripper,
        follower_interfaces: followers,
        suggested_camera_roles,
        diagnostics: all_diagnostics,
    })
}

/// Start a camera preview stream for the given device path.
///
/// Spawns a background std::thread that captures V4L2 frames and emits
/// base64 JPEG images at ~10fps via Tauri events. Idempotent: returns Ok
/// if a preview is already running for this device.
#[tauri::command]
pub async fn start_camera_preview(
    device_path: String,
    app_handle: tauri::AppHandle,
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let state = Arc::clone(&app_state);

    // Look up camera settings for this device
    let settings = {
        let profile = state.hardware_profile.lock();
        // Find device_id by device_path, then look up settings
        profile
            .cameras
            .iter()
            .find(|c| c.device_path == device_path)
            .and_then(|cam| profile.camera_settings.get(&cam.device_id).cloned())
    };

    tokio::task::spawn_blocking(move || {
        // Hold lock for the full stop→start sequence to prevent races.
        let mut threads = state.preview_threads.lock();

        // Stop old preview if one exists for this device (with timeout)
        if let Some((flag, handle)) = threads.remove(&device_path) {
            flag.store(true, Ordering::Relaxed);
            // Use a shorter inline join — preview loop has poll timeout so
            // it should exit within ~2s. If stuck, detach and proceed.
            let (tx, rx) = std::sync::mpsc::channel();
            std::thread::spawn(move || {
                let _ = handle.join();
                let _ = tx.send(());
            });
            if rx.recv_timeout(std::time::Duration::from_secs(5)).is_err() {
                log::warn!("Preview thread for {device_path} did not exit in time, detaching");
            }
        }

        // Clear any stale cached frame so the frontend doesn't briefly
        // display it before the new thread produces its first real frame.
        state.preview_frames.write().remove(&device_path);

        // Spawn new preview thread with stagger to avoid USB contention.
        // Each additional active preview adds 300ms delay before opening
        // its V4L2 device.
        let stagger_delay_ms = (threads.len() as u64) * 300;
        let stop_flag = Arc::new(AtomicBool::new(false));
        let flag_clone = stop_flag.clone();
        let path_clone = device_path.clone();
        let cam_settings = settings.clone();
        let state_clone = state.clone();
        let handle = std::thread::spawn(move || {
            hardware::preview::start_preview(path_clone, app_handle, flag_clone, cam_settings, state_clone, stagger_delay_ms);
        });

        threads.insert(device_path, (stop_flag, handle));
    })
    .await
    .map_err(|e| CommandError {
        code: "PREVIEW_START_FAILED".to_string(),
        message: format!("Failed to start preview: {e}"),
    })?;

    Ok(())
}

/// Stop a running camera preview for the given device path.
#[tauri::command]
pub async fn stop_camera_preview(
    device_path: String,
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let state = Arc::clone(&app_state);
    tokio::task::spawn_blocking(move || {
        hardware::preview::stop_preview(&device_path, &state.preview_threads, &state.preview_frames);
    })
    .await
    .map_err(|e| CommandError {
        code: "PREVIEW_STOP_FAILED".to_string(),
        message: format!("Failed to stop preview: {e}"),
    })?;
    Ok(())
}

/// Stop all running camera previews.
///
/// Called when navigating away from the hardware setup page.
#[tauri::command]
pub async fn stop_all_camera_previews(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let state = Arc::clone(&app_state);
    tokio::task::spawn_blocking(move || {
        hardware::preview::stop_all_previews(
            &state.preview_threads,
            &state.preview_frames,
        );
    })
    .await
    .map_err(|e| CommandError {
        code: "PREVIEW_STOP_FAILED".to_string(),
        message: format!("Failed to stop previews: {e}"),
    })?;
    Ok(())
}

// ---------------------------------------------------------------------------
// Dora session lifecycle commands
// ---------------------------------------------------------------------------

/// Run pre-flight checks before starting a Dora session.
///
/// Returns a list of checks with pass/fail status, fix hints, and criticality.
#[tauri::command]
pub async fn run_preflight_checks(
    app_state: State<'_, Arc<AppState>>,
) -> Result<Vec<PreflightCheck>, CommandError> {
    let profile = app_state.get_hardware_profile();
    let task_context = app_state.task_context.lock().clone();
    let session_running = matches!(
        app_state.get_session_state(),
        dora_lifecycle::DoraSessionState::Running { .. }
    );

    // Filter camera assignments to only active roles (excludes stale assignments)
    let mut preflight_profile = profile.clone();
    preflight_profile.camera_assignments = profile.active_camera_assignments(&task_context);

    // Resolve operators directory
    let operators_dir = derive_project_root().join("backend/products/station/dora/operators/python");

    let checks = dora_lifecycle::preflight::run_preflight_checks(
        &preflight_profile,
        &task_context,
        &operators_dir,
        &app_state.recording_path,
        session_running,
    )
    .await;

    Ok(checks)
}

/// Start a Dora session (generates YAML, starts daemon, starts dataflow, connects IPC).
///
/// Emits `dora:session_progress` events at each step. On success, spawns the
/// health monitor background task.
#[tauri::command]
pub async fn start_dora_session(
    app_handle: AppHandle,
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    dora_lifecycle::session::start_session(&app_handle, &app_state)
        .await
        .map_err(|e| CommandError {
            code: "SESSION_START_FAILED".to_string(),
            message: e,
        })?;

    // Spawn health monitor with a new CancellationToken
    let health_cancel = CancellationToken::new();
    {
        let mut guard = app_state.health_cancel.lock();
        *guard = Some(health_cancel.clone());
    }

    let ah = app_handle.clone();
    let state_clone: Arc<AppState> = (*app_state).clone();
    tauri::async_runtime::spawn(async move {
        dora_lifecycle::health::health_monitor_loop(ah, state_clone, health_cancel).await;
    });

    Ok(())
}

/// Stop a running Dora session.
///
/// Cancels health monitor and log streams, then runs the session stop sequence.
#[tauri::command]
pub async fn stop_dora_session(
    app_handle: AppHandle,
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    // Cancel health monitor
    {
        let guard = app_state.health_cancel.lock();
        if let Some(ref token) = *guard {
            token.cancel();
        }
    }

    // Cancel log streams
    {
        let guard = app_state.log_cancel.lock();
        if let Some(ref token) = *guard {
            token.cancel();
        }
    }

    dora_lifecycle::session::stop_session(&app_handle, &app_state)
        .await
        .map_err(|e| CommandError {
            code: "SESSION_STOP_FAILED".to_string(),
            message: e,
        })
}

/// Restart a Dora session (stop then start), preserving task context.
///
/// Task context (collection, task, dataset) survives the restart because
/// `stop_session` only clears IPC/dataflow/YAML state, not the task context
/// stored in `AppState.task_context`. This means operators don't lose their
/// selected task when recovering from a crash or restarting the session.
#[tauri::command]
pub async fn restart_dora_session(
    app_handle: AppHandle,
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    // Snapshot task context to confirm it survives (defensive)
    let task_before = app_state.task_context.lock().clone();

    // Stop first (ignore errors if not running)
    let _ = stop_dora_session(app_handle.clone(), app_state.clone()).await;

    // Restore task context if it was cleared unexpectedly
    {
        let mut ctx = app_state.task_context.lock();
        if ctx.is_none() && task_before.is_some() {
            log::info!("Restoring task context after session restart");
            *ctx = task_before;
        }
    }

    // Start (no delay needed — stop does full cleanup via RPC + orphan kill)
    start_dora_session(app_handle, app_state).await
}

/// Get the current Dora session state.
#[tauri::command]
pub async fn get_session_state(
    app_state: State<'_, Arc<AppState>>,
) -> Result<serde_json::Value, CommandError> {
    let state = app_state.get_session_state();
    serde_json::to_value(&state).map_err(|e| CommandError {
        code: "SERIALIZE_FAILED".to_string(),
        message: format!("Failed to serialize session state: {e}"),
    })
}

/// Get the generated YAML for the current session (for "View dataflow" feature).
#[tauri::command]
pub async fn get_session_yaml(
    app_state: State<'_, Arc<AppState>>,
) -> Result<Option<String>, CommandError> {
    let yaml = app_state.session_yaml.lock().clone();
    Ok(yaml)
}

/// Extract node IDs from a Dora dataflow YAML string.
fn extract_node_ids_from_yaml(yaml: &str) -> Vec<String> {
    #[derive(serde::Deserialize)]
    struct DataflowYaml {
        nodes: Vec<NodeEntry>,
    }
    #[derive(serde::Deserialize)]
    struct NodeEntry {
        id: String,
    }

    match serde_yaml_ng::from_str::<DataflowYaml>(yaml) {
        Ok(df) => df.nodes.into_iter().map(|n| n.id).collect(),
        Err(e) => {
            log::error!("Failed to parse session YAML for node IDs: {e}");
            vec![]
        }
    }
}

/// Get the list of node IDs in the current session.
///
/// Returns node names extracted from the stored session YAML.
/// Empty list if no session YAML is stored (i.e. no session running).
#[tauri::command]
pub async fn get_node_list(
    app_state: State<'_, Arc<AppState>>,
) -> Result<Vec<String>, CommandError> {
    let yaml = app_state.session_yaml.lock().clone();
    match yaml {
        Some(ref y) => Ok(extract_node_ids_from_yaml(y)),
        None => Ok(vec![]),
    }
}

/// Start streaming logs from Dora nodes.
///
/// If `node` is None, streams logs from all nodes in the dataflow (one
/// `dora logs` subprocess per node, merged via the same event channel).
/// If `node` is specified, streams logs from that specific node.
#[tauri::command]
pub async fn start_log_stream(
    app_handle: AppHandle,
    app_state: State<'_, Arc<AppState>>,
    node: Option<String>,
) -> Result<(), CommandError> {
    // Cancel existing log stream if any
    {
        let guard = app_state.log_cancel.lock();
        if let Some(ref token) = *guard {
            token.cancel();
        }
    }

    // Resolve dora binary and env
    let dora_bin = dora_lifecycle::process::resolve_dora_binary().map_err(|e| CommandError {
        code: "DORA_NOT_FOUND".to_string(),
        message: e,
    })?;
    let project_root = derive_project_root();
    let env = dora_lifecycle::process::build_dora_env(&project_root);

    let cancel = CancellationToken::new();
    {
        let mut guard = app_state.log_cancel.lock();
        *guard = Some(cancel.clone());
    }

    let dataflow_name = "teleop_session".to_string();

    if let Some(node_name) = node {
        // Stream logs from a specific node
        let cancel_clone = cancel.clone();
        let ah = app_handle.clone();
        tauri::async_runtime::spawn(async move {
            dora_lifecycle::log_stream::stream_node_logs(
                &dora_bin,
                &env,
                &dataflow_name,
                &node_name,
                cancel_clone,
                ah,
            )
            .await;
        });
    } else {
        // Stream logs from all nodes by parsing node IDs from the session YAML
        let node_ids = {
            let yaml_guard = app_state.session_yaml.lock();
            match yaml_guard.as_ref() {
                Some(yaml) => extract_node_ids_from_yaml(yaml),
                None => vec![],
            }
        };

        if node_ids.is_empty() {
            return Err(CommandError {
                code: "NO_NODES".to_string(),
                message: "No nodes found in session YAML. Is a session running?".to_string(),
            });
        }

        for node_name in node_ids {
            let cancel_clone = cancel.clone();
            let ah = app_handle.clone();
            let dora_bin = dora_bin.clone();
            let env = env.clone();
            let dataflow_name = dataflow_name.clone();
            tauri::async_runtime::spawn(async move {
                dora_lifecycle::log_stream::stream_node_logs(
                    &dora_bin,
                    &env,
                    &dataflow_name,
                    &node_name,
                    cancel_clone,
                    ah,
                )
                .await;
            });
        }
    }

    Ok(())
}

/// Stop active log streams.
#[tauri::command]
pub async fn stop_log_stream(
    app_state: State<'_, Arc<AppState>>,
) -> Result<(), CommandError> {
    let guard = app_state.log_cancel.lock();
    if let Some(ref token) = *guard {
        token.cancel();
    }
    Ok(())
}

/// Get the current dataflow health (if a session is running).
#[tauri::command]
pub async fn get_dataflow_health(
    app_state: State<'_, Arc<AppState>>,
) -> Result<Option<DataflowHealth>, CommandError> {
    let session = app_state.get_session_state();
    match session {
        dora_lifecycle::DoraSessionState::Running { ref name, .. } => {
            match dora_lifecycle::rpc::list_dataflows().await {
                Ok(entries) => {
                    if let Some(entry) = entries
                        .iter()
                        .find(|e| e.id.name.as_deref() == Some(name.as_str()))
                    {
                        let (node_count, nodes) = {
                            let yaml = app_state.session_yaml.lock().clone();
                            match yaml {
                                Some(ref y) => {
                                    let ids = extract_node_ids_from_yaml(y);
                                    (Some(ids.len()), ids)
                                }
                                None => (None, vec![]),
                            }
                        };
                        Ok(Some(DataflowHealth {
                            uuid: entry.id.uuid.to_string(),
                            name: name.clone(),
                            status: format!("{:?}", entry.status),
                            node_count,
                            nodes,
                        }))
                    } else {
                        Ok(None)
                    }
                }
                Err(e) => {
                    log::warn!("Health check failed: {e}");
                    Ok(None)
                }
            }
        }
        _ => Ok(None),
    }
}

// ---------------------------------------------------------------------------
// Helpers for dora session commands
// ---------------------------------------------------------------------------

/// Derive the project root directory for dora CLI operations.
fn derive_project_root() -> std::path::PathBuf {
    if let Ok(root) = std::env::var("TELEOP_ROOT") {
        return std::path::PathBuf::from(root);
    }

    if let Ok(manifest_dir) = std::env::var("CARGO_MANIFEST_DIR") {
        if let Some(root) = std::path::Path::new(&manifest_dir)
            .parent()
            .and_then(|p| p.parent())
            .and_then(|p| p.parent())
        {
            return root.to_path_buf();
        }
    }

    if let Ok(home) = std::env::var("HOME") {
        let default = std::path::PathBuf::from(home).join("verlet-server/teleop-manager");
        if default.exists() {
            return default;
        }
    }

    std::env::current_dir().unwrap_or_else(|_| std::path::PathBuf::from("."))
}
