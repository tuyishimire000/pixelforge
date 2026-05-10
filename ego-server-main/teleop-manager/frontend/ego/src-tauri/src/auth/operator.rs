//! Operator login, logout, and session restoration.

use crate::api_client::client::ApiClientError;
use crate::api_client::ApiClient;
use crate::auth::session::SessionFile;

#[derive(Debug, Clone)]
pub struct OperatorInfo {
    pub id: String,
    pub name: String,
    pub email: String,
}

#[derive(Debug, thiserror::Error)]
pub enum AuthError {
    #[error("Login failed: {0}")]
    LoginFailed(String),

    #[error("Session expired or invalid: {0}")]
    SessionInvalid(String),

    #[error("API error: {0}")]
    Api(#[from] ApiClientError),
}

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

pub async fn logout_operator(api_client: &ApiClient) {
    api_client.logout().await;
}

pub async fn try_restore_session(
    api_client: &ApiClient,
    session: &SessionFile,
) -> Result<OperatorInfo, AuthError> {
    api_client
        .set_tokens(String::new(), session.refresh_token.clone())
        .await;

    api_client.refresh_token().await.map_err(|e| {
        AuthError::SessionInvalid(format!("Token refresh failed: {e}"))
    })?;

    Ok(OperatorInfo {
        id: session.operator_id.clone(),
        name: session.operator_name.clone(),
        email: session.operator_email.clone(),
    })
}
