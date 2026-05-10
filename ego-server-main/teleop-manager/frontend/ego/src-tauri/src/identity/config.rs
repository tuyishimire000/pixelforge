//! Station identity configuration persistence.

use std::path::Path;

use serde::{Deserialize, Serialize};

use super::IdentityError;

/// Persisted station identity configuration.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IdentityConfig {
    pub api_url: String,
    pub station_id: String,
    pub station_name: String,
    pub fingerprint: String,
    pub public_key_base64: String,
}

impl IdentityConfig {
    /// Load config from `{app_data_dir}/identity/config.json`.
    pub fn load(app_data_dir: &Path) -> Result<Option<Self>, IdentityError> {
        let config_path = app_data_dir.join("identity").join("config.json");

        if !config_path.exists() {
            return Ok(None);
        }

        let contents = std::fs::read_to_string(&config_path)
            .map_err(|e| IdentityError::Config(format!("Failed to read config: {e}")))?;

        let config: Self = serde_json::from_str(&contents)
            .map_err(|e| IdentityError::Config(format!("Failed to parse config: {e}")))?;

        Ok(Some(config))
    }

    /// Save config to `{app_data_dir}/identity/config.json`.
    pub fn save(&self, app_data_dir: &Path) -> Result<(), IdentityError> {
        let identity_dir = app_data_dir.join("identity");
        std::fs::create_dir_all(&identity_dir)
            .map_err(|e| IdentityError::Config(format!("Failed to create identity dir: {e}")))?;

        let config_path = identity_dir.join("config.json");
        let json = serde_json::to_string_pretty(self)
            .map_err(|e| IdentityError::Config(format!("Failed to serialize config: {e}")))?;

        std::fs::write(&config_path, json)
            .map_err(|e| IdentityError::Config(format!("Failed to write config: {e}")))?;

        log::info!("Identity config saved to {}", config_path.display());
        Ok(())
    }

    /// Read the API URL from the `TELEOP_API_URL` environment variable.
    pub fn api_url_from_env() -> Option<String> {
        std::env::var("TELEOP_API_URL").ok()
    }
}
