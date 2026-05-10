//! Legacy single-operator session file.

use std::path::Path;

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SessionFile {
    pub refresh_token: String,
    pub operator_id: String,
    pub operator_name: String,
    pub operator_email: String,
}

#[derive(Debug, thiserror::Error)]
pub enum SessionError {
    #[error("Session I/O error: {0}")]
    Io(String),
}

impl SessionFile {
    pub fn save(&self, app_data_dir: &Path) -> Result<(), SessionError> {
        let auth_dir = app_data_dir.join("auth");
        std::fs::create_dir_all(&auth_dir)
            .map_err(|e| SessionError::Io(format!("Failed to create auth dir: {e}")))?;

        let path = auth_dir.join("session.json");
        let json = serde_json::to_string_pretty(self)
            .map_err(|e| SessionError::Io(format!("Failed to serialize session: {e}")))?;

        std::fs::write(&path, json)
            .map_err(|e| SessionError::Io(format!("Failed to write session file: {e}")))?;
        Ok(())
    }

    pub fn load(app_data_dir: &Path) -> Result<Option<Self>, SessionError> {
        let path = app_data_dir.join("auth").join("session.json");
        if !path.exists() {
            return Ok(None);
        }

        let contents = std::fs::read_to_string(&path)
            .map_err(|e| SessionError::Io(format!("Failed to read session file: {e}")))?;
        let session: Self = serde_json::from_str(&contents)
            .map_err(|e| SessionError::Io(format!("Failed to parse session file: {e}")))?;
        Ok(Some(session))
    }

    pub fn delete(app_data_dir: &Path) -> Result<(), SessionError> {
        let path = app_data_dir.join("auth").join("session.json");
        if path.exists() {
            std::fs::remove_file(&path)
                .map_err(|e| SessionError::Io(format!("Failed to delete session file: {e}")))?;
        }
        Ok(())
    }
}
