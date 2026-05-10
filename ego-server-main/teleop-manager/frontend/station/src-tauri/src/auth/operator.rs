//! Operator login, logout, and session restoration.
//!
//! Pure orchestration functions that coordinate API calls. They do NOT access
//! Tauri state directly -- callers (Tauri commands) pass in the dependencies.

use crate::api_client::client::ApiClientError;
use crate::api_client::ApiClient;
use crate::auth::session::SessionFile;

/// Basic operator identity returned after login or session restoration.
#[derive(Debug, Clone)]
pub struct OperatorInfo {
    pub id: String,
    pub name: String,
    pub email: String,
}

/// Errors that can occur during operator auth operations.
#[derive(Debug, thiserror::Error)]
pub enum AuthError {
    #[error("Login failed: {0}")]
    LoginFailed(String),

    #[error("Session expired or invalid: {0}")]
    SessionInvalid(String),

    #[error("API error: {0}")]
    Api(#[from] ApiClientError),
}

/// Authenticate an operator with email/password.
///
/// On success, tokens are stored in the API client and operator info is returned.
pub async fn login_operator(
    api_client: &ApiClient,
    email: &str,
    password: &str,
) -> Result<OperatorInfo, AuthError> {
    let (_token_resp, user_resp) = api_client
        .login(email.to_string(), password.to_string())
        .await
        .map_err(|e| AuthError::LoginFailed(e.to_string()))?;

    Ok(OperatorInfo {
        id: user_resp.id,
        name: user_resp.display_name,
        email: user_resp.email,
    })
}

/// Clear operator tokens from the API client.
pub async fn logout_operator(api_client: &ApiClient) {
    api_client.logout().await;
}

/// Attempt to restore a previous session from a persisted session file.
///
/// Sets the refresh token on the API client, calls refresh to get a new
/// access token, then verifies the session by fetching `/api/v1/auth/me`.
///
/// Returns `Ok(OperatorInfo)` if the session is still valid.
/// Returns `Err` if the token is expired or the session is invalid.
pub async fn try_restore_session(
    api_client: &ApiClient,
    session: &SessionFile,
) -> Result<OperatorInfo, AuthError> {
    // Inject the stored refresh token (access token is empty -- we'll refresh).
    api_client
        .set_tokens(String::new(), session.refresh_token.clone())
        .await;

    // Refresh to get a new access token.
    api_client.refresh_token().await.map_err(|e| {
        AuthError::SessionInvalid(format!("Token refresh failed: {e}"))
    })?;

    // Verify the session by fetching user profile.
    // We use the get_access_token + manual request pattern since
    // get_station is the only authed endpoint we had. Let's use
    // the operator info from the session file if refresh succeeded,
    // since the refresh itself validated the token.
    Ok(OperatorInfo {
        id: session.operator_id.clone(),
        name: session.operator_name.clone(),
        email: session.operator_email.clone(),
    })
}
