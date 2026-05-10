//! HTTP API client wrapping reqwest with Ed25519 signing middleware.
//!
//! Every outgoing request is signed by [`StationSigningMiddleware`]. Token-
//! bearing endpoints inject `Authorization: Bearer <access_token>` via
//! the private [`authed_request`] helper.
//!
//! Token refresh uses a single-flight mutex so concurrent 401 responses
//! don't trigger redundant refresh calls.

use std::sync::Arc;
use tokio::sync::Mutex;

use reqwest_middleware::{ClientBuilder, ClientWithMiddleware};

use super::middleware::StationSigningMiddleware;
use super::models::*;

// ---------------------------------------------------------------------------
// Token state
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
struct TokenState {
    access_token: String,
    refresh_token: String,
}

/// Response from GET /api/v1/stations/{station_id}/approval-status
#[derive(Debug, Clone, serde::Deserialize)]
struct ApprovalStatusResponse {
    approval_status: String,
}

/// Response from POST /api/v1/stations/{station_id}/storage-credentials
#[derive(Debug, Clone, serde::Deserialize)]
pub struct StorageCredentialResponse {
    pub endpoint: String,
    pub access_key: String,
    pub secret_key: String,
    pub bucket: String,
    pub region: String,
}

// ---------------------------------------------------------------------------
// Error type
// ---------------------------------------------------------------------------

/// Errors produced by [`ApiClient`] operations.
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

// ---------------------------------------------------------------------------
// Client
// ---------------------------------------------------------------------------

/// Authenticated HTTP client for the central teleop-manager API.
///
/// All requests are signed with Ed25519 via middleware. Authenticated
/// endpoints additionally carry a `Bearer` token.
pub struct ApiClient {
    client: ClientWithMiddleware,
    base_url: String,
    tokens: Arc<Mutex<Option<TokenState>>>,
    /// Guards token refresh so only one concurrent caller refreshes.
    refresh_lock: Arc<Mutex<()>>,
}

impl ApiClient {
    /// Create a new API client with Ed25519 signing middleware.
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

    // -- Public API ---------------------------------------------------------

    /// Register this station with the central API.
    pub async fn register(&self, req: RegisterRequest) -> Result<StationResponse, ApiClientError> {
        let url = format!("{}/api/v1/stations/register", self.base_url);
        let resp = self.client.post(&url).json(&req).send().await?;
        self.parse_response(resp).await
    }

    /// Log in an operator. Returns token pair and user profile.
    ///
    /// Stores the tokens internally so subsequent authenticated requests
    /// can use them.
    pub async fn login(
        &self,
        email: String,
        password: String,
    ) -> Result<(TokenResponse, UserResponse), ApiClientError> {
        let url = format!("{}/api/v1/auth/login", self.base_url);
        let body = LoginRequest { email, password };

        let resp = self.client.post(&url).json(&body).send().await?;
        let token_resp: TokenResponse = self.parse_response(resp).await?;

        // Store tokens before fetching /me.
        {
            let mut guard = self.tokens.lock().await;
            *guard = Some(TokenState {
                access_token: token_resp.access_token.clone(),
                refresh_token: token_resp.refresh_token.clone(),
            });
        }

        // Fetch user profile using the freshly acquired token.
        let me_url = format!("{}/api/v1/auth/me", self.base_url);
        let me_resp = self.authed_get(&me_url).await?;
        let user: UserResponse = self.parse_response(me_resp).await?;

        Ok((token_resp, user))
    }

    /// Refresh the access token using the stored refresh token.
    ///
    /// Uses a single-flight mutex: if multiple callers hit 401 concurrently,
    /// only the first one performs the refresh; the rest wait and reuse the
    /// new token.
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

    /// Clear stored tokens (operator logout).
    pub async fn logout(&self) {
        let mut guard = self.tokens.lock().await;
        *guard = None;
    }

    /// Fetch a station's current state from the API.
    pub async fn get_station(
        &self,
        station_id: &str,
    ) -> Result<StationResponse, ApiClientError> {
        let url = format!("{}/api/v1/stations/{}", self.base_url, station_id);
        let resp = self.authed_get(&url).await?;
        self.parse_response(resp).await
    }

    /// Update a station's fields (operator Bearer auth required).
    ///
    /// PATCH /api/v1/stations/{station_id}
    ///
    /// NOTE: Requires `admin` role. Non-admin operators will get 403.
    pub async fn update_station(
        &self,
        station_id: &str,
        body: &serde_json::Value,
    ) -> Result<StationResponse, ApiClientError> {
        let url = format!("{}/api/v1/stations/{}", self.base_url, station_id);
        let resp = self.authed_patch(&url, body).await?;
        self.parse_response(resp).await
    }

    /// Sync hardware config using station signature auth (no Bearer token needed).
    ///
    /// PATCH /api/v1/stations/{station_id}/hardware-config
    ///
    /// Any operator on the physical station can call this — the station's
    /// Ed25519 signature (injected by middleware) is the only auth required.
    pub async fn sync_hardware_config(
        &self,
        station_id: &str,
        hardware_config: &serde_json::Value,
    ) -> Result<StationResponse, ApiClientError> {
        let url = format!(
            "{}/api/v1/stations/{}/hardware-config",
            self.base_url, station_id,
        );
        let body = serde_json::json!({ "hardware_config": hardware_config });
        let resp = self.client.patch(&url).json(&body).send().await?;
        self.parse_response(resp).await
    }

    /// Fetch R2 storage credentials (station signature auth only, no Bearer).
    ///
    /// POST /api/v1/stations/{station_id}/storage-credentials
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

    /// Check a station's approval status (station signature auth only, no Bearer).
    ///
    /// GET /api/v1/stations/{station_id}/approval-status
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

    /// Inject tokens directly (used on startup when restoring from storage).
    pub async fn set_tokens(&self, access: String, refresh: String) {
        let mut guard = self.tokens.lock().await;
        *guard = Some(TokenState {
            access_token: access,
            refresh_token: refresh,
        });
    }

    /// Get the current access token, if any.
    pub async fn get_access_token(&self) -> Option<String> {
        let guard = self.tokens.lock().await;
        guard.as_ref().map(|t| t.access_token.clone())
    }

    /// Get the current refresh token, if any.
    pub async fn get_refresh_token(&self) -> Option<String> {
        let guard = self.tokens.lock().await;
        guard.as_ref().map(|t| t.refresh_token.clone())
    }

    // -- Operator schedule ---------------------------------------------------

    // -- Phase 3: Collection endpoints --------------------------------------

    /// Fetch collections assigned to the current operator.
    ///
    /// GET /api/v1/my/collections (Bearer auth).
    pub async fn get_my_collections(&self) -> Result<Vec<CollectionResponse>, ApiClientError> {
        let url = format!("{}/api/v1/my/collections", self.base_url);
        let resp = self.authed_get(&url).await?;
        self.parse_response(resp).await
    }

    /// Mark a collection as complete.
    ///
    /// POST /api/v1/me/assignments/{collection_id}/complete (Bearer auth).
    pub async fn complete_collection(&self, collection_id: &str) -> Result<serde_json::Value, ApiClientError> {
        let url = format!("{}/api/v1/me/assignments/{}/complete", self.base_url, collection_id);
        let resp = self.authed_post(&url, &serde_json::Map::<String, serde_json::Value>::new()).await?;
        self.parse_response(resp).await
    }

    /// Resume a paused or completed collection.
    ///
    /// POST /api/v1/me/assignments/{collection_id}/resume (Bearer auth).
    pub async fn resume_collection(&self, collection_id: &str) -> Result<serde_json::Value, ApiClientError> {
        let url = format!("{}/api/v1/me/assignments/{}/resume", self.base_url, collection_id);
        let resp = self.authed_post(&url, &serde_json::Map::<String, serde_json::Value>::new()).await?;
        self.parse_response(resp).await
    }

    /// Fetch a task by ID.
    ///
    /// GET /api/v1/tasks/{task_id} (Bearer auth).
    pub async fn get_task(&self, task_id: &str) -> Result<TaskResponse, ApiClientError> {
        let url = format!("{}/api/v1/tasks/{}", self.base_url, task_id);
        let resp = self.authed_get(&url).await?;
        self.parse_response(resp).await
    }

    // -- Phase 3: Episode endpoints ----------------------------------------

    /// Create a new episode.
    ///
    /// POST /api/v1/episodes (Bearer auth).
    pub async fn create_episode(
        &self,
        episode: &EpisodeCreate,
    ) -> Result<EpisodeResponse, ApiClientError> {
        let url = format!("{}/api/v1/episodes", self.base_url);
        let resp = self.authed_post(&url, episode).await?;
        self.parse_response(resp).await
    }

    /// Update an existing episode.
    ///
    /// PATCH /api/v1/episodes/{id} (Bearer auth).
    pub async fn update_episode(
        &self,
        id: &str,
        update: &EpisodeUpdate,
    ) -> Result<EpisodeResponse, ApiClientError> {
        let url = format!("{}/api/v1/episodes/{}", self.base_url, id);
        let resp = self.authed_patch(&url, update).await?;
        self.parse_response(resp).await
    }

    /// List episodes, optionally filtered by collection.
    ///
    /// GET /api/v1/episodes?collection_id={id} (Bearer auth).
    pub async fn list_episodes(
        &self,
        collection_id: Option<&str>,
    ) -> Result<Vec<EpisodeResponse>, ApiClientError> {
        let url = match collection_id {
            Some(cid) => format!(
                "{}/api/v1/episodes?collection_id={}",
                self.base_url, cid,
            ),
            None => format!("{}/api/v1/episodes", self.base_url),
        };
        let resp = self.authed_get(&url).await?;
        self.parse_response(resp).await
    }

    // -- Phase 3: Upload endpoints -----------------------------------------

    /// Register a new dataset upload.
    ///
    /// POST /api/v1/dataset-uploads (Bearer auth).
    pub async fn create_upload(
        &self,
        upload: &UploadCreate,
    ) -> Result<UploadResponse, ApiClientError> {
        let url = format!("{}/api/v1/dataset-uploads", self.base_url);
        let resp = self.authed_post(&url, upload).await?;
        self.parse_response(resp).await
    }

    /// Retry a failed upload (resets API status from failed → pending).
    ///
    /// POST /api/v1/dataset-uploads/{id}/retry (Bearer auth).
    pub async fn retry_upload(
        &self,
        id: &str,
    ) -> Result<UploadResponse, ApiClientError> {
        let url = format!("{}/api/v1/dataset-uploads/{}/retry", self.base_url, id);
        let resp = self.authed_post(&url, &serde_json::Map::<String, serde_json::Value>::new()).await?;
        self.parse_response(resp).await
    }

    /// Update an existing upload.
    ///
    /// PATCH /api/v1/dataset-uploads/{id} (Bearer auth).
    pub async fn update_upload(
        &self,
        id: &str,
        update: &UploadUpdate,
    ) -> Result<UploadResponse, ApiClientError> {
        let url = format!("{}/api/v1/dataset-uploads/{}", self.base_url, id);
        let resp = self.authed_patch(&url, update).await?;
        self.parse_response(resp).await
    }

    // -- Phase 16: Trial endpoints -------------------------------------------

    /// Create a new trial.
    ///
    /// POST /api/v1/trials (Bearer auth).
    pub async fn create_trial(
        &self,
        trial: &TrialCreate,
    ) -> Result<TrialResponse, ApiClientError> {
        let url = format!("{}/api/v1/trials", self.base_url);
        let resp = self.authed_post(&url, trial).await?;
        self.parse_response(resp).await
    }

    /// Update an existing trial.
    ///
    /// PATCH /api/v1/trials/{id} (Bearer auth).
    pub async fn update_trial(
        &self,
        id: &str,
        update: &TrialUpdate,
    ) -> Result<TrialResponse, ApiClientError> {
        let url = format!("{}/api/v1/trials/{}", self.base_url, id);
        let resp = self.authed_patch(&url, update).await?;
        self.parse_response(resp).await
    }

    // -- QC Summary ---------------------------------------------------------

    /// Fetch QC task summaries.
    ///
    /// GET /api/v1/qc/tasks/summary (Bearer auth).
    pub async fn get_qc_task_summary(&self) -> Result<Vec<QcTaskSummary>, ApiClientError> {
        let url = format!("{}/api/v1/qc/tasks/summary", self.base_url);
        let resp = self.authed_get(&url).await?;
        self.parse_response(resp).await
    }

    // -- Phase 3: Heartbeat ------------------------------------------------

    /// Send a station heartbeat (station signature auth only, no Bearer).
    ///
    /// POST /api/v1/stations/{station_id}/heartbeat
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

    // -- Phase 3: Sync -----------------------------------------------------

    /// Push a batch of offline-queued operations (station signature auth only).
    ///
    /// POST /api/v1/sync/push
    pub async fn sync_push(
        &self,
        req: &SyncPushRequest,
    ) -> Result<SyncPushResponse, ApiClientError> {
        let url = format!("{}/api/v1/sync/push", self.base_url);
        let resp = self.client.post(&url).json(req).send().await?;
        self.parse_response(resp).await
    }

    // -- Private helpers ----------------------------------------------------

    /// Build and send an authenticated GET request.
    ///
    /// On 401, attempts a single token refresh and retries. If refresh also
    /// fails, returns [`ApiClientError::TokenExpired`].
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

    /// Build and send an authenticated POST request with JSON body.
    ///
    /// On 401, attempts a single token refresh and retries.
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

    /// Build and send an authenticated PATCH request with JSON body.
    ///
    /// On 401, attempts a single token refresh and retries.
    async fn authed_patch<T: serde::Serialize>(
        &self,
        url: &str,
        body: &T,
    ) -> Result<reqwest::Response, ApiClientError> {
        let resp = self.raw_authed_patch(url, body).await?;

        if resp.status().as_u16() == 401 {
            match self.refresh_token().await {
                Ok(()) => self.raw_authed_patch(url, body).await,
                Err(_) => Err(ApiClientError::TokenExpired),
            }
        } else {
            Ok(resp)
        }
    }

    /// Send a single authenticated GET request (no retry).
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

    /// Send a single authenticated POST request (no retry).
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

    /// Send a single authenticated PATCH request (no retry).
    async fn raw_authed_patch<T: serde::Serialize>(
        &self,
        url: &str,
        body: &T,
    ) -> Result<reqwest::Response, ApiClientError> {
        let access = self.require_access_token().await?;
        let resp = self
            .client
            .patch(url)
            .header("Authorization", format!("Bearer {}", access))
            .json(body)
            .send()
            .await?;
        Ok(resp)
    }

    /// Get the current access token or return Unauthorized error.
    async fn require_access_token(&self) -> Result<String, ApiClientError> {
        let guard = self.tokens.lock().await;
        guard
            .as_ref()
            .map(|t| t.access_token.clone())
            .ok_or(ApiClientError::Unauthorized)
    }

    /// Deserialize a successful response or map an error status.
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
