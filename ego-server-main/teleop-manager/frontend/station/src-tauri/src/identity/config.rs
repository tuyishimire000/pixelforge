//! Station identity configuration persistence.
//!
//! Stores and loads the station's identity metadata (API URL, station ID,
//! station name, fingerprint, public key) as a JSON file in the app data
//! directory.

use std::path::Path;

use serde::{Deserialize, Serialize};

use super::IdentityError;

/// Persisted station identity configuration.
///
/// Written after successful API registration; read on every subsequent launch
/// to determine auth state (registered vs unregistered).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct IdentityConfig {
    /// URL of the teleop API server (e.g. `https://api.example.com`).
    pub api_url: String,
    /// UUID assigned by the API during registration.
    pub station_id: String,
    /// Human-readable station name (defaults to hostname, overrideable in wizard).
    pub station_name: String,
    /// Hardware fingerprint (64-char hex SHA-256).
    pub fingerprint: String,
    /// Base64-encoded Ed25519 public key.
    pub public_key_base64: String,
}

impl IdentityConfig {
    /// Load config from `{app_data_dir}/identity/config.json`.
    ///
    /// Returns `Ok(None)` if the file does not exist (first launch).
    /// Returns `Err` if the file exists but cannot be read or parsed.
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
    ///
    /// Creates the identity directory if it does not exist.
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
    ///
    /// Returns `None` if the variable is not set.
    pub fn api_url_from_env() -> Option<String> {
        std::env::var("TELEOP_API_URL").ok()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    fn sample_config() -> IdentityConfig {
        IdentityConfig {
            api_url: "https://api.example.com".to_string(),
            station_id: "station-001".to_string(),
            station_name: "Lab Station Alpha".to_string(),
            fingerprint: "a".repeat(64),
            public_key_base64: "dGVzdHB1YmtleQ==".to_string(),
        }
    }

    #[test]
    fn save_and_load_roundtrip() {
        let dir = TempDir::new().unwrap();
        let config = sample_config();

        config.save(dir.path()).unwrap();
        let loaded = IdentityConfig::load(dir.path()).unwrap().unwrap();

        assert_eq!(loaded.api_url, config.api_url);
        assert_eq!(loaded.station_id, config.station_id);
        assert_eq!(loaded.station_name, config.station_name);
        assert_eq!(loaded.fingerprint, config.fingerprint);
        assert_eq!(loaded.public_key_base64, config.public_key_base64);
    }

    #[test]
    fn load_returns_none_when_missing() {
        let dir = TempDir::new().unwrap();
        let result = IdentityConfig::load(dir.path()).unwrap();
        assert!(result.is_none());
    }

    #[test]
    fn load_returns_error_on_invalid_json() {
        let dir = TempDir::new().unwrap();
        let identity_dir = dir.path().join("identity");
        std::fs::create_dir_all(&identity_dir).unwrap();
        std::fs::write(identity_dir.join("config.json"), "not valid json").unwrap();

        let result = IdentityConfig::load(dir.path());
        assert!(result.is_err());
    }

    #[test]
    fn api_url_from_env_reads_variable() {
        // This test is inherently environment-dependent; just ensure it doesn't panic.
        let _result = IdentityConfig::api_url_from_env();
    }
}
