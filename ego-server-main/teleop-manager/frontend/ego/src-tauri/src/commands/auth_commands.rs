//! Auth-related Tauri commands for the ego recorder.
//!
//! Handles identity generation, registration, approval polling,
//! operator login/logout, and session restoration.

use std::sync::Arc;

use tauri::State;

use crate::api_client::models::RegisterRequest;
use crate::api_client::ApiClient;
use crate::auth::credentials::StorageCredentials;
use crate::auth::session_store::{CachedOperator, OperatorSession, SessionStore};
use crate::auth::state::{AuthStateSnapshot, StationAuthState};
use crate::auth::{login_operator, logout_operator, try_restore_session};
use crate::identity::{
    compute_hardware_fingerprint, load_signing_key, store_signing_key, IdentityConfig,
    StationKeypair,
};
use crate::state::AppState;

type CommandResult<T> = Result<T, String>;

/// Hydrate auth state on startup.
///
/// Checks for existing identity config + keypair, restores API client,
/// checks approval status, and tries to restore the last operator session.
#[tauri::command]
pub async fn initialize_auth(state: State<'_, Arc<AppState>>) -> CommandResult<AuthStateSnapshot> {
    let app_data_dir = state.app_data_dir.clone();

    // Migrate legacy session format
    if let Err(e) = SessionStore::migrate_from_legacy(&app_data_dir) {
        log::warn!("Legacy session migration failed: {e}");
    }

    // Load identity config
    let identity = match IdentityConfig::load(&app_data_dir) {
        Ok(Some(config)) => config,
        Ok(None) => {
            log::info!("No identity config found — station is unregistered");
            state.set_auth_state(StationAuthState::Unregistered);
            return Ok(state.get_auth_snapshot());
        }
        Err(e) => {
            log::error!("Failed to load identity config: {e}");
            state.set_auth_state(StationAuthState::Unregistered);
            return Ok(state.get_auth_snapshot());
        }
    };

    // Load keypair
    let key_bytes = match load_signing_key(&app_data_dir) {
        Ok(bytes) => bytes,
        Err(e) => {
            log::error!("Failed to load signing key: {e}");
            state.set_auth_state(StationAuthState::Unregistered);
            return Ok(state.get_auth_snapshot());
        }
    };
    let keypair = StationKeypair::from_bytes(&key_bytes).map_err(|e| e.to_string())?;

    // Create API client
    let api_client = Arc::new(ApiClient::new(
        identity.api_url.clone(),
        identity.station_id.clone(),
        keypair.signing_key(),
    ));
    *state.api_client.lock() = Some(Arc::clone(&api_client));
    *state.identity_config.write() = Some(identity.clone());

    // Check approval status
    let approval = match api_client
        .get_approval_status(&identity.station_id)
        .await
    {
        Ok(status) => status,
        Err(e) => {
            log::warn!("Failed to check approval status (offline?): {e}");
            // Assume pending if we can't reach the API
            "pending".to_string()
        }
    };

    if approval != "approved" {
        state.set_auth_state(StationAuthState::PendingApproval {
            station_id: identity.station_id.clone(),
            station_name: identity.station_name.clone(),
            fingerprint: identity.fingerprint.clone(),
        });
        return Ok(state.get_auth_snapshot());
    }

    // Approved — try to fetch storage credentials
    fetch_and_store_credentials(&state, &api_client, &identity.station_id).await;

    // Try to restore operator session
    let session_store = SessionStore::new(app_data_dir.clone());
    if let Ok(Some(active_id)) = session_store.get_active_operator() {
        if let Ok(Some(session)) = session_store.load_session(&active_id) {
            let session_file = crate::auth::SessionFile {
                refresh_token: session.refresh_token.clone(),
                operator_id: session.operator_id.clone(),
                operator_name: session.operator_name.clone(),
                operator_email: session.operator_email.clone(),
            };
            match try_restore_session(&api_client, &session_file).await {
                Ok(op_info) => {
                    state.set_auth_state(StationAuthState::OperatorLoggedIn {
                        station_id: identity.station_id.clone(),
                        station_name: identity.station_name.clone(),
                        fingerprint: identity.fingerprint.clone(),
                        operator_id: op_info.id,
                        operator_name: op_info.name,
                        operator_email: op_info.email,
                    });
                    return Ok(state.get_auth_snapshot());
                }
                Err(e) => {
                    log::warn!("Failed to restore session for {}: {e}", active_id);
                    session_store.remove_session(&active_id).ok();
                }
            }
        }
    }

    // Approved but no active operator session
    state.set_auth_state(StationAuthState::Registered {
        station_id: identity.station_id.clone(),
        station_name: identity.station_name.clone(),
        fingerprint: identity.fingerprint.clone(),
    });
    Ok(state.get_auth_snapshot())
}

/// Generate a new identity and register with the API.
#[tauri::command]
pub async fn generate_identity(
    state: State<'_, Arc<AppState>>,
    api_url: String,
    station_name: String,
) -> CommandResult<AuthStateSnapshot> {
    let app_data_dir = state.app_data_dir.clone();

    // Generate keypair
    let keypair = StationKeypair::generate();
    let fingerprint = compute_hardware_fingerprint().map_err(|e| e.to_string())?;

    // Store private key
    store_signing_key(&keypair.private_key_bytes(), &app_data_dir)
        .map_err(|e| e.to_string())?;

    // Create temporary API client for registration
    let api_client = Arc::new(ApiClient::new(
        api_url.clone(),
        String::new(), // no station_id yet
        keypair.signing_key(),
    ));

    // Register with API
    let register_req = RegisterRequest {
        name: station_name.clone(),
        public_key_ed25519: keypair.public_key_base64(),
        hardware_fingerprint: fingerprint.clone(),
        station_type: "ego".to_string(),
    };

    let station_resp = api_client
        .register(register_req)
        .await
        .map_err(|e| format!("Registration failed: {e}"))?;

    // Save identity config
    let identity = IdentityConfig {
        api_url: api_url.clone(),
        station_id: station_resp.id.clone(),
        station_name: station_name.clone(),
        fingerprint: fingerprint.clone(),
        public_key_base64: keypair.public_key_base64(),
    };
    identity.save(&app_data_dir).map_err(|e| e.to_string())?;

    // Create real API client with station_id
    let real_client = Arc::new(ApiClient::new(
        api_url,
        station_resp.id.clone(),
        keypair.signing_key(),
    ));
    *state.api_client.lock() = Some(Arc::clone(&real_client));
    *state.identity_config.write() = Some(identity.clone());

    // Set auth state based on approval
    if station_resp.approval_status == "approved" {
        fetch_and_store_credentials(&state, &real_client, &station_resp.id).await;
        state.set_auth_state(StationAuthState::Registered {
            station_id: station_resp.id,
            station_name,
            fingerprint,
        });
    } else {
        state.set_auth_state(StationAuthState::PendingApproval {
            station_id: station_resp.id,
            station_name,
            fingerprint,
        });
    }

    Ok(state.get_auth_snapshot())
}

/// Poll the API for approval status.
#[tauri::command]
pub async fn check_approval_status(
    state: State<'_, Arc<AppState>>,
) -> CommandResult<AuthStateSnapshot> {
    let api_client = state
        .get_api_client()
        .ok_or("Not registered")?;

    let identity = state
        .identity_config
        .read()
        .clone()
        .ok_or("No identity config")?;

    let approval = api_client
        .get_approval_status(&identity.station_id)
        .await
        .map_err(|e| format!("Failed to check approval: {e}"))?;

    if approval == "approved" {
        fetch_and_store_credentials(&state, &api_client, &identity.station_id).await;

        // Only transition to Registered if we were PendingApproval
        let current = state.get_auth_snapshot();
        match current {
            AuthStateSnapshot::PendingApproval { .. } => {
                state.set_auth_state(StationAuthState::Registered {
                    station_id: identity.station_id,
                    station_name: identity.station_name,
                    fingerprint: identity.fingerprint,
                });
            }
            _ => {}
        }
    }

    Ok(state.get_auth_snapshot())
}

/// Log in an operator with email and password.
#[tauri::command]
pub async fn operator_login(
    state: State<'_, Arc<AppState>>,
    email: String,
    password: String,
) -> CommandResult<AuthStateSnapshot> {
    let api_client = state
        .get_api_client()
        .ok_or("Not registered")?;

    let identity = state
        .identity_config
        .read()
        .clone()
        .ok_or("No identity config")?;

    let op_info = login_operator(&api_client, &email, &password)
        .await
        .map_err(|e| format!("Login failed: {e}"))?;

    // Save session
    let session_store = SessionStore::new(state.app_data_dir.clone());
    let refresh_token = api_client
        .get_refresh_token()
        .await
        .unwrap_or_default();

    let session = OperatorSession {
        refresh_token,
        operator_id: op_info.id.clone(),
        operator_name: op_info.name.clone(),
        operator_email: op_info.email.clone(),
        last_used_at: chrono::Utc::now().to_rfc3339(),
    };
    session_store
        .save_session(&session)
        .map_err(|e| e.to_string())?;
    session_store
        .set_active_operator(&op_info.id)
        .map_err(|e| e.to_string())?;

    state.set_auth_state(StationAuthState::OperatorLoggedIn {
        station_id: identity.station_id,
        station_name: identity.station_name,
        fingerprint: identity.fingerprint,
        operator_id: op_info.id,
        operator_name: op_info.name,
        operator_email: op_info.email,
    });

    Ok(state.get_auth_snapshot())
}

/// Log out the current operator.
#[tauri::command]
pub async fn operator_logout(
    state: State<'_, Arc<AppState>>,
) -> CommandResult<AuthStateSnapshot> {
    let api_client = state
        .get_api_client()
        .ok_or("Not registered")?;

    let identity = state
        .identity_config
        .read()
        .clone()
        .ok_or("No identity config")?;

    logout_operator(&api_client).await;

    // Clear active operator
    let session_store = SessionStore::new(state.app_data_dir.clone());
    session_store.clear_active_operator().ok();

    state.set_auth_state(StationAuthState::Registered {
        station_id: identity.station_id,
        station_name: identity.station_name,
        fingerprint: identity.fingerprint,
    });

    Ok(state.get_auth_snapshot())
}

/// Get the current auth state snapshot.
#[tauri::command]
pub async fn get_auth_state(
    state: State<'_, Arc<AppState>>,
) -> CommandResult<AuthStateSnapshot> {
    Ok(state.get_auth_snapshot())
}

/// List cached operators for the quick-switch UI.
#[tauri::command]
pub async fn get_cached_operators(
    state: State<'_, Arc<AppState>>,
) -> CommandResult<Vec<CachedOperator>> {
    let session_store = SessionStore::new(state.app_data_dir.clone());
    session_store
        .list_cached_operators()
        .map_err(|e| e.to_string())
}

/// Switch to a previously cached operator.
#[tauri::command]
pub async fn switch_operator(
    state: State<'_, Arc<AppState>>,
    operator_id: String,
) -> CommandResult<AuthStateSnapshot> {
    let api_client = state
        .get_api_client()
        .ok_or("Not registered")?;

    let identity = state
        .identity_config
        .read()
        .clone()
        .ok_or("No identity config")?;

    let session_store = SessionStore::new(state.app_data_dir.clone());
    let session = session_store
        .load_session(&operator_id)
        .map_err(|e| e.to_string())?
        .ok_or("Session not found")?;

    let session_file = crate::auth::SessionFile {
        refresh_token: session.refresh_token,
        operator_id: session.operator_id.clone(),
        operator_name: session.operator_name.clone(),
        operator_email: session.operator_email.clone(),
    };

    match try_restore_session(&api_client, &session_file).await {
        Ok(op_info) => {
            // Update last_used_at
            let refresh_token = api_client
                .get_refresh_token()
                .await
                .unwrap_or_default();
            let updated = OperatorSession {
                refresh_token,
                operator_id: op_info.id.clone(),
                operator_name: op_info.name.clone(),
                operator_email: op_info.email.clone(),
                last_used_at: chrono::Utc::now().to_rfc3339(),
            };
            session_store.save_session(&updated).ok();
            session_store.set_active_operator(&op_info.id).ok();

            state.set_auth_state(StationAuthState::OperatorLoggedIn {
                station_id: identity.station_id,
                station_name: identity.station_name,
                fingerprint: identity.fingerprint,
                operator_id: op_info.id,
                operator_name: op_info.name,
                operator_email: op_info.email,
            });
            Ok(state.get_auth_snapshot())
        }
        Err(e) => {
            log::warn!("Failed to restore session for {}: {e}", operator_id);
            session_store.remove_session(&operator_id).ok();
            Err(format!("Session expired: {e}"))
        }
    }
}

/// Fetch storage credentials and store in app state.
async fn fetch_and_store_credentials(
    state: &AppState,
    api_client: &ApiClient,
    station_id: &str,
) {
    match api_client.get_storage_credentials(station_id).await {
        Ok(creds) => {
            *state.storage_credentials.write() = Some(StorageCredentials {
                endpoint: creds.endpoint,
                access_key: creds.access_key,
                secret_key: creds.secret_key,
                bucket: creds.bucket,
                region: creds.region,
            });
            log::info!("Storage credentials provisioned");
        }
        Err(e) => {
            log::warn!("Failed to fetch storage credentials: {e}");
        }
    }
}
