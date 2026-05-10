//! API request/response types matching the central API's Python schemas.

use serde::{Deserialize, Serialize};

// ---------------------------------------------------------------------------
// Station registration
// ---------------------------------------------------------------------------

/// POST /api/v1/stations/register
#[derive(Debug, Serialize)]
pub struct RegisterRequest {
    pub name: String,
    pub public_key_ed25519: String,
    pub hardware_fingerprint: String,
    pub station_type: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub minio_endpoint: Option<String>,
}

/// Station response from the API (register, get station, etc.).
#[derive(Debug, Clone, Deserialize)]
pub struct StationResponse {
    pub id: String,
    pub name: String,
    pub station_type: String,
    pub status: String,
    #[serde(default = "default_pending")]
    pub approval_status: String,
    pub public_key_ed25519: Option<String>,
    pub hardware_fingerprint: Option<String>,
    pub description: Option<String>,
    pub current_operator_id: Option<String>,
    pub last_heartbeat: Option<String>,
    pub registered_at: Option<String>,
}

fn default_pending() -> String {
    "pending".to_string()
}

// ---------------------------------------------------------------------------
// Auth (login / token refresh)
// ---------------------------------------------------------------------------

/// POST /api/v1/auth/login
#[derive(Debug, Serialize)]
pub struct LoginRequest {
    pub email: String,
    pub password: String,
}

/// Token response from login or refresh.
#[derive(Debug, Clone, Deserialize)]
pub struct TokenResponse {
    pub access_token: String,
    pub refresh_token: String,
    pub token_type: String,
}

/// POST /api/v1/auth/refresh
#[derive(Debug, Serialize)]
pub struct RefreshRequest {
    pub refresh_token: String,
}

/// GET /api/v1/auth/me
#[derive(Debug, Clone, Deserialize)]
pub struct UserResponse {
    pub id: String,
    pub email: String,
    pub display_name: String,
    pub role: String,
    pub is_active: bool,
}

// ---------------------------------------------------------------------------
// Error envelope
// ---------------------------------------------------------------------------

/// Standard API error response `{ "detail": "..." }`.
#[derive(Debug, Clone, Deserialize)]
pub struct ApiErrorBody {
    pub detail: String,
}

// ---------------------------------------------------------------------------
// Collections
// ---------------------------------------------------------------------------

/// GET /api/v1/my/collections (list item)
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CollectionResponse {
    pub id: String,
    pub task_id: String,
    #[serde(default)]
    pub name: Option<String>,
    pub status: String,
    #[serde(default)]
    pub target_episodes: i64,
    #[serde(default)]
    pub completed_episodes: i64,
    #[serde(default)]
    pub assigned_operator_id: Option<String>,
    #[serde(default)]
    pub assigned_station_id: Option<String>,
    #[serde(default)]
    pub dataset_name: Option<String>,
    #[serde(default)]
    pub priority: i64,
    #[serde(default)]
    pub is_archived: bool,
    #[serde(default)]
    pub due_date: Option<String>,
    #[serde(default)]
    pub target_trials: Option<i64>,
    #[serde(default)]
    pub completed_trials: Option<i64>,
}

// ---------------------------------------------------------------------------
// Tasks
// ---------------------------------------------------------------------------

/// GET /api/v1/tasks/{task_id}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TaskResponse {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub description: Option<String>,
    #[serde(default)]
    pub task_type: String,
    #[serde(default)]
    pub objects_list: Option<Vec<String>>,
    #[serde(default)]
    pub expected_action_sequence: Option<Vec<String>>,
    #[serde(default)]
    pub setup_notes: Option<String>,
    #[serde(default)]
    pub robot_config: Option<serde_json::Value>,
    #[serde(default)]
    pub created_by: Option<String>,
    #[serde(default)]
    pub eval_criteria: Option<serde_json::Value>,
    #[serde(default)]
    pub model_id: Option<String>,
    #[serde(default)]
    pub demo_video_url: Option<String>,
}

// ---------------------------------------------------------------------------
// Episodes
// ---------------------------------------------------------------------------

/// POST /api/v1/episodes
#[derive(Debug, Clone, Serialize)]
pub struct EpisodeCreate {
    /// Client-generated episode ID. When provided, the API (both direct and
    /// sync/push paths) will use this ID instead of generating a new one.
    /// This ensures the same UUID is used whether the episode is created
    /// online or replayed from the offline queue.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub id: Option<String>,
    pub collection_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub station_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub operator_id: Option<String>,
    #[serde(default)]
    pub episode_index: i64,
    #[serde(default = "default_recording")]
    pub status: String,
    #[serde(default)]
    pub frame_count: i64,
    #[serde(default)]
    pub duration_secs: f64,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub task_description: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub dataset_path: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub session_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub camera_config: Option<serde_json::Value>,
}

fn default_recording() -> String {
    "recording".to_string()
}

/// PATCH /api/v1/episodes/{id}
#[derive(Debug, Clone, Serialize)]
pub struct EpisodeUpdate {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub status: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub frame_count: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub duration_secs: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub parquet_path: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub video_paths: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub quality_score: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub review_notes: Option<String>,
}

/// Episode response from the API.
#[derive(Debug, Clone, Deserialize)]
pub struct EpisodeResponse {
    pub id: String,
    pub collection_id: String,
    #[serde(default)]
    pub station_id: Option<String>,
    #[serde(default)]
    pub operator_id: Option<String>,
    #[serde(default)]
    pub episode_index: i64,
    pub status: String,
    #[serde(default)]
    pub frame_count: i64,
    #[serde(default)]
    pub duration_secs: f64,
    #[serde(default)]
    pub task_description: Option<String>,
    #[serde(default)]
    pub dataset_path: Option<String>,
    #[serde(default)]
    pub video_paths: Option<serde_json::Value>,
    #[serde(default)]
    pub session_id: Option<String>,
}

// ---------------------------------------------------------------------------
// Trials
// ---------------------------------------------------------------------------

/// POST /api/v1/trials
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TrialCreate {
    pub collection_id: String,
    pub model_id: String,
    pub trial_index: i32,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub station_id: Option<String>,
}

/// PATCH /api/v1/trials/{id}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TrialUpdate {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub result: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub duration_secs: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub metrics: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub intervention_count: Option<i32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub intervention_events: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub progress: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub notes: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub episode_id: Option<String>,
}

/// Trial response from the API.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TrialResponse {
    pub id: String,
    #[serde(default)]
    pub collection_id: Option<String>,
    #[serde(default)]
    pub episode_id: Option<String>,
    #[serde(default)]
    pub station_id: Option<String>,
    #[serde(default)]
    pub operator_id: Option<String>,
    #[serde(default)]
    pub model_id: Option<String>,
    #[serde(default)]
    pub trial_index: i32,
    #[serde(default)]
    pub result: Option<String>,
    #[serde(default)]
    pub duration_secs: Option<f64>,
    #[serde(default)]
    pub metrics: Option<serde_json::Value>,
    #[serde(default)]
    pub intervention_count: Option<i32>,
    #[serde(default)]
    pub progress: Option<f64>,
    #[serde(default)]
    pub intervention_events: Option<serde_json::Value>,
    #[serde(default)]
    pub notes: Option<String>,
}

// ---------------------------------------------------------------------------
// Uploads
// ---------------------------------------------------------------------------

/// POST /api/v1/dataset-uploads
#[derive(Debug, Clone, Serialize)]
pub struct UploadCreate {
    pub episode_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub station_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub local_directory: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub s3_bucket: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub s3_prefix: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub total_bytes: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub manifest: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub idempotency_key: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub cloud_sync_status: Option<String>,
}

/// PATCH /api/v1/dataset-uploads/{id}
#[derive(Debug, Clone, Default, Serialize)]
pub struct UploadUpdate {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub status: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub transferred_bytes: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub transfer_speed_bps: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub total_bytes: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub manifest: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub attempt_count: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error_message: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub started_at: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub completed_at: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub last_progress_at: Option<String>,
}

/// Upload response from the API.
#[derive(Debug, Clone, Deserialize)]
pub struct UploadResponse {
    pub id: String,
    pub episode_id: String,
    #[serde(default)]
    pub station_id: Option<String>,
    #[serde(default)]
    pub local_directory: Option<String>,
    #[serde(default)]
    pub s3_bucket: Option<String>,
    #[serde(default)]
    pub s3_prefix: Option<String>,
    pub status: String,
    #[serde(default)]
    pub total_bytes: Option<i64>,
    #[serde(default)]
    pub transferred_bytes: Option<i64>,
    #[serde(default)]
    pub transfer_speed_bps: Option<i64>,
    #[serde(default)]
    pub manifest: Option<serde_json::Value>,
    #[serde(default)]
    pub attempt_count: i64,
    #[serde(default)]
    pub last_attempt_at: Option<String>,
    #[serde(default)]
    pub last_progress_at: Option<String>,
    #[serde(default)]
    pub idempotency_key: Option<String>,
    #[serde(default)]
    pub error_message: Option<String>,
    #[serde(default)]
    pub started_at: Option<String>,
    #[serde(default)]
    pub completed_at: Option<String>,
    #[serde(default)]
    pub created_at: Option<String>,
}

// ---------------------------------------------------------------------------
// Models
// ---------------------------------------------------------------------------

/// Model response from GET /api/v1/models and /for-station/{station_id}.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ModelResponse {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub version: Option<String>,
    #[serde(default)]
    pub description: Option<String>,
    pub model_type: String,
    #[serde(default = "default_minio")]
    pub checkpoint_source: String,
    #[serde(default)]
    pub checkpoint_path: Option<String>,
    #[serde(default)]
    pub hf_repo_id: Option<String>,
    #[serde(default)]
    pub hf_revision: Option<String>,
    #[serde(default)]
    pub checkpoint_sha256: Option<String>,
    #[serde(default)]
    pub checkpoint_size_bytes: Option<i64>,
    #[serde(default)]
    pub min_vram_mb: Option<i64>,
    #[serde(default)]
    pub tags: Option<Vec<String>>,
    #[serde(default)]
    pub config: Option<serde_json::Value>,
    #[serde(default)]
    pub is_active: bool,
}

fn default_minio() -> String {
    "minio".to_string()
}

// ---------------------------------------------------------------------------
// QC Summary
// ---------------------------------------------------------------------------

/// GET /api/v1/qc/tasks/summary
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct QcTaskSummary {
    pub task_id: String,
    pub task_name: String,
    #[serde(default)]
    pub task_description: Option<String>,
    #[serde(default)]
    pub total_episodes: i64,
    #[serde(default)]
    pub pending_count: i64,
    #[serde(default)]
    pub flagged_count: i64,
    #[serde(default)]
    pub needs_review_count: i64,
    #[serde(default)]
    pub approved_count: i64,
    #[serde(default)]
    pub rejected_count: i64,
    #[serde(default)]
    pub human_reviewed: i64,
    #[serde(default)]
    pub pass_rate: Option<f64>,
    #[serde(default)]
    pub needs_attention: i64,
}

// ---------------------------------------------------------------------------
// Heartbeat
// ---------------------------------------------------------------------------

/// POST /api/v1/stations/{station_id}/heartbeat
#[derive(Debug, Clone, Serialize)]
pub struct HeartbeatPayload {
    #[serde(default = "default_active")]
    pub status: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub teleop_status: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub recording_status: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub disk_usage: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub upload_queue: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub gpu_status: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub connected_hardware: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub operator: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub current_task_context: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub app_version: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub dora_session: Option<serde_json::Value>,
}

fn default_active() -> String {
    "active".to_string()
}

// ---------------------------------------------------------------------------
// Sync (batch offline push)
// ---------------------------------------------------------------------------

/// A single offline-queued operation.
#[derive(Debug, Clone, Serialize)]
pub struct SyncOperation {
    /// Operation type: "create_episode", "update_episode", "create_upload".
    pub op: String,
    /// Client-generated idempotency key for dedup.
    pub idempotency_key: String,
    /// Operation payload (varies by op type).
    pub payload: serde_json::Value,
    /// ISO timestamp when the operation was queued locally.
    pub queued_at: String,
}

/// POST /api/v1/sync/push
#[derive(Debug, Clone, Serialize)]
pub struct SyncPushRequest {
    pub station_id: String,
    pub operations: Vec<SyncOperation>,
}

/// Response from POST /api/v1/sync/push
#[derive(Debug, Clone, Deserialize)]
pub struct SyncPushResponse {
    #[serde(default)]
    pub applied: u32,
    #[serde(default)]
    pub skipped: u32,
    #[serde(default)]
    pub errors: Vec<serde_json::Value>,
}
