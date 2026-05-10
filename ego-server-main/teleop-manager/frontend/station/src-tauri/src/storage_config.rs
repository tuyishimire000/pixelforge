//! Storage (S3-compatible: R2, MinIO) configuration persistence.
//!
//! Stores and loads storage credentials as a JSON file in the app data
//! directory, following the same pattern as `identity/config.rs`.

use std::path::Path;

use serde::{Deserialize, Serialize};

use crate::error::CommandError;

/// Persisted storage configuration for S3-compatible uploads (R2, MinIO).
///
/// Written from the Settings > Storage UI, auto-provisioned from cloud API,
/// or via `update_storage_config`. Read by `S3Config::load()` as a
/// higher-priority source than env vars.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StorageConfig {
    /// S3-compatible endpoint URL (e.g. `https://xxx.r2.cloudflarestorage.com`).
    pub endpoint: String,
    /// Access key ID (service account).
    pub access_key: String,
    /// Secret access key.
    pub secret_key: String,
    /// Bucket name.
    pub bucket: String,
    /// Region (default "us-east-1").
    pub region: String,
    /// Optional API URL (e.g. `http://10.0.1.5:8000`).
    /// Parsed from `TELEOP_API_URL` in pasted credential blocks.
    #[serde(default)]
    pub api_url: Option<String>,

    // --- Disk cleanup settings ---

    /// Automatically delete local episode files after verified upload.
    #[serde(default = "default_true")]
    pub auto_cleanup: bool,
    /// Start cleanup when disk usage exceeds this percentage (0-100).
    #[serde(default = "default_cleanup_threshold")]
    pub cleanup_threshold_pct: u8,
    /// Stop cleanup when disk usage drops below this percentage (0-100).
    #[serde(default = "default_cleanup_target")]
    pub cleanup_target_pct: u8,
    /// Minimum hours to retain local files after upload completes.
    #[serde(default = "default_retention_hours")]
    pub min_retention_hours: u32,
}

fn default_true() -> bool { true }
fn default_cleanup_threshold() -> u8 { 85 }
fn default_cleanup_target() -> u8 { 70 }
fn default_retention_hours() -> u32 { 24 }

impl StorageConfig {
    /// Load config from `{app_data_dir}/storage/config.json`.
    ///
    /// Returns `Ok(None)` if the file does not exist (not yet configured).
    /// Returns `Err` if the file exists but cannot be read or parsed.
    pub fn load(app_data_dir: &Path) -> Result<Option<Self>, CommandError> {
        let config_path = app_data_dir.join("storage").join("config.json");

        if config_path.exists() {
            let contents = std::fs::read_to_string(&config_path).map_err(|e| CommandError {
                code: "CONFIG_ERROR".to_string(),
                message: format!("Failed to read storage config: {e}"),
            })?;

            let config: Self = serde_json::from_str(&contents).map_err(|e| CommandError {
                code: "CONFIG_ERROR".to_string(),
                message: format!("Failed to parse storage config: {e}"),
            })?;

            return Ok(Some(config));
        }

        // Fall back to R2/MinIO env vars (set by station-launch wrapper)
        if let Ok(endpoint) = std::env::var("R2_ENDPOINT_URL") {
            let config = Self {
                endpoint,
                access_key: std::env::var("R2_ACCESS_KEY_ID").unwrap_or_default(),
                secret_key: std::env::var("R2_SECRET_ACCESS_KEY").unwrap_or_default(),
                bucket: std::env::var("R2_BUCKET_NAME").unwrap_or_else(|_| "robotics-datasets".to_string()),
                region: std::env::var("R2_REGION").unwrap_or_else(|_| "auto".to_string()),
                api_url: std::env::var("TELEOP_API_URL").ok(),
                auto_cleanup: true,
                cleanup_threshold_pct: default_cleanup_threshold(),
                cleanup_target_pct: default_cleanup_target(),
                min_retention_hours: default_retention_hours(),
            };
            if config.is_complete() {
                return Ok(Some(config));
            }
        }

        Ok(None)
    }

    /// Save config to `{app_data_dir}/storage/config.json`.
    ///
    /// Creates the storage directory if it does not exist.
    pub fn save(&self, app_data_dir: &Path) -> Result<(), CommandError> {
        let storage_dir = app_data_dir.join("storage");
        std::fs::create_dir_all(&storage_dir).map_err(|e| CommandError {
            code: "CONFIG_ERROR".to_string(),
            message: format!("Failed to create storage dir: {e}"),
        })?;

        let config_path = storage_dir.join("config.json");
        let json = serde_json::to_string_pretty(self).map_err(|e| CommandError {
            code: "CONFIG_ERROR".to_string(),
            message: format!("Failed to serialize storage config: {e}"),
        })?;

        std::fs::write(&config_path, json).map_err(|e| CommandError {
            code: "CONFIG_ERROR".to_string(),
            message: format!("Failed to write storage config: {e}"),
        })?;

        log::info!("Storage config saved to {}", config_path.display());
        Ok(())
    }

    /// Returns true if all fields are non-empty (i.e. a valid config).
    pub fn is_complete(&self) -> bool {
        !self.endpoint.is_empty()
            && !self.access_key.is_empty()
            && !self.secret_key.is_empty()
            && !self.bucket.is_empty()
            && !self.region.is_empty()
    }
}
