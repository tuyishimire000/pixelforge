//! HTTP API client for the ego recorder.

use std::sync::Arc;
use tokio::sync::Mutex;

use reqwest_middleware::{ClientBuilder, ClientWithMiddleware};

use super::middleware::StationSigningMiddleware;
use super::models::*;

#[derive(Debug, Clone)]
struct TokenState {
    access_token: String,
    refresh_token: String,
}

#[derive(Debug, Clone, serde::Deserialize)]
struct ApprovalStatusResponse {
    approval_status: String,
}

#[derive(Debug, thiserror::Error)]
pub enum ApiClientError {
    #[error("Network error: {0}")]
    Network(#[from] reqwest_middleware::Error),

    #[error("API error (HTTP {status}): {detail}")]
    Api { status: u16, detail: String },

    #[error("Access token expired")]
    TokenExpired,

    #[error("Unauthorized (no tokens available)")]
    Unauthorized,

    #[error("Deserialization error: {0}")]
    Deserialization(String),
}

pub struct ApiClient {
    client: ClientWithMiddleware,
    base_url: String,
    tokens: Arc<Mutex<Option<TokenState>>>,
    refresh_lock: Arc<Mutex<()>>,
}

impl ApiClient {
    pub fn new(
        base_url: String,
        station_id: String,
        signing_key: ed25519_dalek::SigningKey,
    ) -> Self {
        let raw = reqwest::Client::new();
        let client = ClientBuilder::new(raw)
            .with(StationSigningMiddleware::new(station_id, signing_key))
            .build();

        Self {
            client,
            base_url,
            tokens: Arc::new(Mutex::new(None)),
            refresh_lock: Arc::new(Mutex::new(())),
        }
    }

    // -- Station Registration ---

    pub async fn register(&self, req: RegisterRequest) -> Result<StationResponse, ApiClientError> {
        let url = format!("{}/api/v1/stations/register", self.base_url);
        let resp = self.client.post(&url).json(&req).send().await?;
        self.parse_response(resp).await
    }

    // -- Operator Auth ---

    pub async fn login(
        &self,
        email: String,
        password: String,
    ) -> Result<(TokenResponse, UserResponse), ApiClientError> {
        let url = format!("{}/api/v1/auth/login", self.base_url);
        let body = LoginRequest { email, password };

        let resp = self.client.post(&url).json(&body).send().await?;
        let token_resp: TokenResponse = self.parse_response(resp).await?;

        {
            let mut guard = self.tokens.lock().await;
            *guard = Some(TokenState {
                access_token: token_resp.access_token.clone(),
                refresh_token: token_resp.refresh_token.clone(),
            });
        }

        let me_url = format!("{}/api/v1/auth/me", self.base_url);
        let me_resp = self.authed_get(&me_url).await?;
        let user: UserResponse = self.parse_response(me_resp).await?;

        Ok((token_resp, user))
    }

    pub async fn refresh_token(&self) -> Result<(), ApiClientError> {
        let _guard = self.refresh_lock.lock().await;

        let current_refresh = {
            let guard = self.tokens.lock().await;
            guard
                .as_ref()
                .map(|t| t.refresh_token.clone())
                .ok_or(ApiClientError::Unauthorized)?
        };

        let url = format!("{}/api/v1/auth/refresh", self.base_url);
        let body = RefreshRequest {
            refresh_token: current_refresh,
        };

        let resp = self.client.post(&url).json(&body).send().await?;
        let token_resp: TokenResponse = self.parse_response(resp).await?;

        {
            let mut guard = self.tokens.lock().await;
            *guard = Some(TokenState {
                access_token: token_resp.access_token,
                refresh_token: token_resp.refresh_token,
            });
        }

        Ok(())
    }

    pub async fn logout(&self) {
        let mut guard = self.tokens.lock().await;
        *guard = None;
    }

    pub async fn set_tokens(&self, access: String, refresh: String) {
        let mut guard = self.tokens.lock().await;
        *guard = Some(TokenState {
            access_token: access,
            refresh_token: refresh,
        });
    }

    pub async fn get_access_token(&self) -> Option<String> {
        let guard = self.tokens.lock().await;
        guard.as_ref().map(|t| t.access_token.clone())
    }

    pub async fn get_refresh_token(&self) -> Option<String> {
        let guard = self.tokens.lock().await;
        guard.as_ref().map(|t| t.refresh_token.clone())
    }

    // -- Approval Status ---

    pub async fn get_approval_status(
        &self,
        station_id: &str,
    ) -> Result<String, ApiClientError> {
        let url = format!(
            "{}/api/v1/stations/{}/approval-status",
            self.base_url, station_id,
        );
        let resp = self.client.get(&url).send().await?;
        let parsed: ApprovalStatusResponse = self.parse_response(resp).await?;
        Ok(parsed.approval_status)
    }

    // -- Storage Credentials ---

    pub async fn get_storage_credentials(
        &self,
        station_id: &str,
    ) -> Result<StorageCredentialResponse, ApiClientError> {
        let url = format!(
            "{}/api/v1/stations/{}/storage-credentials",
            self.base_url, station_id,
        );
        let resp = self.client.post(&url).send().await?;
        self.parse_response(resp).await
    }

    // -- Ego Datasets ---

    pub async fn list_ego_datasets(
        &self,
        station_id: &str,
    ) -> Result<Vec<EgoDatasetResponse>, ApiClientError> {
        let url = format!(
            "{}/api/v1/ego/my/datasets?station_id={}",
            self.base_url, station_id,
        );
        let resp = self.authed_get(&url).await?;
        self.parse_response(resp).await
    }

    // -- Episode Sync ---

    pub async fn sync_episode(
        &self,
        payload: &serde_json::Value,
    ) -> Result<serde_json::Value, ApiClientError> {
        let url = format!("{}/api/v1/ego/internal/episode-sync", self.base_url);
        let resp = self.client.post(&url).json(payload).send().await?;
        self.parse_response(resp).await
    }

    // -- Heartbeat ---

    pub async fn send_heartbeat(
        &self,
        station_id: &str,
        payload: &HeartbeatPayload,
    ) -> Result<(), ApiClientError> {
        let url = format!(
            "{}/api/v1/stations/{}/heartbeat",
            self.base_url, station_id,
        );
        let resp = self.client.post(&url).json(payload).send().await?;
        let status = resp.status().as_u16();
        if resp.status().is_success() {
            Ok(())
        } else {
            let detail = resp
                .json::<ApiErrorBody>()
                .await
                .map(|e| e.detail)
                .unwrap_or_else(|_| "Heartbeat failed".to_string());
            Err(ApiClientError::Api { status, detail })
        }
    }

    // -- Private helpers ---

    async fn authed_get(&self, url: &str) -> Result<reqwest::Response, ApiClientError> {
        let resp = self.raw_authed_get(url).await?;

        if resp.status().as_u16() == 401 {
            match self.refresh_token().await {
                Ok(()) => self.raw_authed_get(url).await,
                Err(_) => Err(ApiClientError::TokenExpired),
            }
        } else {
            Ok(resp)
        }
    }

    #[allow(dead_code)]
    async fn authed_post<T: serde::Serialize>(
        &self,
        url: &str,
        body: &T,
    ) -> Result<reqwest::Response, ApiClientError> {
        let resp = self.raw_authed_post(url, body).await?;

        if resp.status().as_u16() == 401 {
            match self.refresh_token().await {
                Ok(()) => self.raw_authed_post(url, body).await,
                Err(_) => Err(ApiClientError::TokenExpired),
            }
        } else {
            Ok(resp)
        }
    }

    async fn raw_authed_get(&self, url: &str) -> Result<reqwest::Response, ApiClientError> {
        let access = self.require_access_token().await?;
        let resp = self
            .client
            .get(url)
            .header("Authorization", format!("Bearer {}", access))
            .send()
            .await?;
        Ok(resp)
    }

    async fn raw_authed_post<T: serde::Serialize>(
        &self,
        url: &str,
        body: &T,
    ) -> Result<reqwest::Response, ApiClientError> {
        let access = self.require_access_token().await?;
        let resp = self
            .client
            .post(url)
            .header("Authorization", format!("Bearer {}", access))
            .json(body)
            .send()
            .await?;
        Ok(resp)
    }

    async fn require_access_token(&self) -> Result<String, ApiClientError> {
        let guard = self.tokens.lock().await;
        guard
            .as_ref()
            .map(|t| t.access_token.clone())
            .ok_or(ApiClientError::Unauthorized)
    }

    async fn parse_response<T: serde::de::DeserializeOwned>(
        &self,
        resp: reqwest::Response,
    ) -> Result<T, ApiClientError> {
        let status = resp.status().as_u16();

        if resp.status().is_success() {
            let text = resp
                .text()
                .await
                .map_err(|e| ApiClientError::Deserialization(e.to_string()))?;
            serde_json::from_str::<T>(&text)
                .map_err(|e| ApiClientError::Deserialization(format!("{e}: {text}")))
        } else if status == 401 {
            let detail = resp
                .json::<ApiErrorBody>()
                .await
                .map(|e| e.detail)
                .unwrap_or_else(|_| "Unauthorized".to_string());
            Err(ApiClientError::Api { status, detail })
        } else {
            let detail = resp
                .json::<ApiErrorBody>()
                .await
                .map(|e| e.detail)
                .unwrap_or_else(|_| "Unknown error".to_string());
            Err(ApiClientError::Api { status, detail })
        }
    }
}
