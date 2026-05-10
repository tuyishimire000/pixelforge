//! Legacy single-operator session persistence.
//!
//! **Superseded by [`session_store`] for new code.** This module is kept
//! for backward compatibility and the legacy migration path in
//! `SessionStore::migrate_from_legacy()`.
//!
//! Stores the operator's refresh token and profile in a JSON file at
//! `{app_data_dir}/auth/session.json`. The access token is kept in memory
//! only (via [`ApiClient`]) and never written to disk.

use std::path::Path;

use serde::{Deserialize, Serialize};

/// Persisted session data written after successful operator login.
///
/// On app startup the session file is loaded and used to restore the
/// operator's logged-in state by refreshing the access token.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SessionFile {
    pub refresh_token: String,
    pub operator_id: String,
    pub operator_name: String,
    pub operator_email: String,
}

impl SessionFile {
    /// Save session to `{app_data_dir}/auth/session.json`.
    ///
    /// Creates the `auth/` directory if needed.
    pub fn save(&self, app_data_dir: &Path) -> Result<(), SessionError> {
        let auth_dir = app_data_dir.join("auth");
        std::fs::create_dir_all(&auth_dir).map_err(|e| {
            SessionError::Io(format!("Failed to create auth dir: {e}"))
        })?;

        let session_path = auth_dir.join("session.json");
        let json = serde_json::to_string_pretty(self).map_err(|e| {
            SessionError::Io(format!("Failed to serialize session: {e}"))
        })?;

        std::fs::write(&session_path, json).map_err(|e| {
            SessionError::Io(format!("Failed to write session file: {e}"))
        })?;

        log::info!("Session saved to {}", session_path.display());
        Ok(())
    }

    /// Load session from `{app_data_dir}/auth/session.json`.
    ///
    /// Returns `Ok(None)` if the file does not exist (no active session).
    /// Returns `Err` if the file exists but cannot be read or parsed.
    pub fn load(app_data_dir: &Path) -> Result<Option<Self>, SessionError> {
        let session_path = app_data_dir.join("auth").join("session.json");

        if !session_path.exists() {
            return Ok(None);
        }

        let contents = std::fs::read_to_string(&session_path).map_err(|e| {
            SessionError::Io(format!("Failed to read session file: {e}"))
        })?;

        let session: Self = serde_json::from_str(&contents).map_err(|e| {
            SessionError::Io(format!("Failed to parse session file: {e}"))
        })?;

        Ok(Some(session))
    }

    /// Delete session file if it exists.
    pub fn delete(app_data_dir: &Path) -> Result<(), SessionError> {
        let session_path = app_data_dir.join("auth").join("session.json");

        if session_path.exists() {
            std::fs::remove_file(&session_path).map_err(|e| {
                SessionError::Io(format!("Failed to delete session file: {e}"))
            })?;
            log::info!("Session file deleted");
        }

        Ok(())
    }
}

/// Errors from session file operations.
#[derive(Debug, thiserror::Error)]
pub enum SessionError {
    #[error("Session I/O error: {0}")]
    Io(String),
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    fn sample_session() -> SessionFile {
        SessionFile {
            refresh_token: "refresh-tok-123".to_string(),
            operator_id: "op-001".to_string(),
            operator_name: "Alice".to_string(),
            operator_email: "alice@example.com".to_string(),
        }
    }

    #[test]
    fn save_and_load_roundtrip() {
        let dir = TempDir::new().unwrap();
        let session = sample_session();

        session.save(dir.path()).unwrap();
        let loaded = SessionFile::load(dir.path()).unwrap().unwrap();

        assert_eq!(loaded.refresh_token, session.refresh_token);
        assert_eq!(loaded.operator_id, session.operator_id);
        assert_eq!(loaded.operator_name, session.operator_name);
        assert_eq!(loaded.operator_email, session.operator_email);
    }

    #[test]
    fn load_returns_none_when_missing() {
        let dir = TempDir::new().unwrap();
        let result = SessionFile::load(dir.path()).unwrap();
        assert!(result.is_none());
    }

    #[test]
    fn delete_removes_file() {
        let dir = TempDir::new().unwrap();
        let session = sample_session();

        session.save(dir.path()).unwrap();
        assert!(dir.path().join("auth").join("session.json").exists());

        SessionFile::delete(dir.path()).unwrap();
        assert!(!dir.path().join("auth").join("session.json").exists());
    }

    #[test]
    fn delete_is_noop_when_missing() {
        let dir = TempDir::new().unwrap();
        // Should not error even if file doesn't exist
        SessionFile::delete(dir.path()).unwrap();
    }
}
