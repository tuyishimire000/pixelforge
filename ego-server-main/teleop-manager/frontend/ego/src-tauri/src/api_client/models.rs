//! API request/response models for the ego recorder.

use serde::{Deserialize, Serialize};

// --- Station Registration ---

#[derive(Debug, Serialize)]
pub struct RegisterRequest {
    pub name: String,
    pub public_key_ed25519: String,
    pub hardware_fingerprint: String,
    pub station_type: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct StationResponse {
    pub id: String,
    pub name: String,
    pub station_type: String,
    pub status: String,
    pub approval_status: String,
}

// --- Auth ---

#[derive(Debug, Serialize)]
pub struct LoginRequest {
    pub email: String,
    pub password: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct TokenResponse {
    pub access_token: String,
    pub refresh_token: String,
    pub token_type: String,
}

#[derive(Debug, Serialize)]
pub struct RefreshRequest {
    pub refresh_token: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UserResponse {
    pub id: String,
    pub email: String,
    pub display_name: String,
    pub role: String,
    pub is_active: bool,
}

// --- Storage Credentials ---

#[derive(Debug, Clone, Deserialize)]
pub struct StorageCredentialResponse {
    pub endpoint: String,
    pub access_key: String,
    pub secret_key: String,
    pub bucket: String,
    pub region: String,
}

// --- Ego Datasets ---

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EgoDatasetResponse {
    pub id: String,
    pub name: String,
    pub description: Option<String>,
    pub tags: Option<Vec<String>>,
    pub station_id: Option<String>,
    pub target_episodes: Option<i64>,
    pub s3_bucket: Option<String>,
    pub s3_prefix: Option<String>,
    pub episode_count: i64,
    pub total_duration_s: f64,
    pub total_size_bytes: i64,
    pub status: String,
}

// --- Heartbeat ---

#[derive(Debug, Serialize)]
pub struct HeartbeatPayload {
    pub status: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub recording_status: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub disk_usage: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub upload_queue: Option<serde_json::Value>,
}

// --- Error ---

#[derive(Debug, Deserialize)]
pub struct ApiErrorBody {
    pub detail: String,
}
