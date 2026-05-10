//! Multi-operator session persistence with LRU eviction.

use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use super::session::SessionFile;

const MAX_CACHED_OPERATORS: usize = 10;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OperatorSession {
    pub refresh_token: String,
    pub operator_id: String,
    pub operator_name: String,
    pub operator_email: String,
    pub last_used_at: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct CachedOperator {
    pub operator_id: String,
    pub operator_name: String,
    pub operator_email: String,
    pub last_used_at: String,
}

#[derive(Debug, Serialize, Deserialize)]
struct ActiveOperator {
    operator_id: String,
}

pub struct SessionStore {
    auth_dir: PathBuf,
}

impl SessionStore {
    pub fn new(app_data_dir: PathBuf) -> Self {
        Self {
            auth_dir: app_data_dir.join("auth"),
        }
    }

    fn sessions_dir(&self) -> PathBuf {
        self.auth_dir.join("sessions")
    }

    fn active_operator_path(&self) -> PathBuf {
        self.auth_dir.join("active_operator.json")
    }

    fn session_path(&self, operator_id: &str) -> PathBuf {
        self.sessions_dir().join(format!("{}.json", operator_id))
    }

    pub fn save_session(&self, session: &OperatorSession) -> Result<(), SessionStoreError> {
        let sessions_dir = self.sessions_dir();
        std::fs::create_dir_all(&sessions_dir).map_err(|e| {
            SessionStoreError::Io(format!("Failed to create sessions dir: {e}"))
        })?;

        let path = self.session_path(&session.operator_id);
        let tmp_path = path.with_extension("json.tmp");
        let json = serde_json::to_string_pretty(session).map_err(|e| {
            SessionStoreError::Io(format!("Failed to serialize session: {e}"))
        })?;
        std::fs::write(&tmp_path, &json).map_err(|e| {
            SessionStoreError::Io(format!("Failed to write temp session file: {e}"))
        })?;
        std::fs::rename(&tmp_path, &path).map_err(|e| {
            std::fs::remove_file(&tmp_path).ok();
            SessionStoreError::Io(format!("Failed to rename session file: {e}"))
        })?;

        self.enforce_cache_limit()?;

        log::info!(
            "Session saved for operator {} ({})",
            session.operator_id,
            session.operator_name
        );
        Ok(())
    }

    pub fn load_session(&self, operator_id: &str) -> Result<Option<OperatorSession>, SessionStoreError> {
        let path = self.session_path(operator_id);
        if !path.exists() {
            return Ok(None);
        }

        let contents = std::fs::read_to_string(&path).map_err(|e| {
            SessionStoreError::Io(format!("Failed to read session file: {e}"))
        })?;
        let session: OperatorSession = serde_json::from_str(&contents).map_err(|e| {
            SessionStoreError::Io(format!("Failed to parse session file: {e}"))
        })?;

        Ok(Some(session))
    }

    pub fn list_cached_operators(&self) -> Result<Vec<CachedOperator>, SessionStoreError> {
        let sessions_dir = self.sessions_dir();
        if !sessions_dir.exists() {
            return Ok(Vec::new());
        }

        let mut operators = Vec::new();
        for entry in std::fs::read_dir(&sessions_dir).map_err(|e| {
            SessionStoreError::Io(format!("Failed to read sessions dir: {e}"))
        })? {
            let entry = entry.map_err(|e| {
                SessionStoreError::Io(format!("Failed to read dir entry: {e}"))
            })?;
            if entry.path().extension().map_or(false, |ext| ext == "json") {
                let contents = match std::fs::read_to_string(entry.path()) {
                    Ok(c) => c,
                    Err(e) => {
                        log::warn!("Skipping unreadable session file {:?}: {e}", entry.path());
                        continue;
                    }
                };
                let session: OperatorSession = match serde_json::from_str(&contents) {
                    Ok(s) => s,
                    Err(e) => {
                        log::warn!("Skipping unparsable session file {:?}: {e}", entry.path());
                        continue;
                    }
                };
                operators.push(CachedOperator {
                    operator_id: session.operator_id,
                    operator_name: session.operator_name,
                    operator_email: session.operator_email,
                    last_used_at: session.last_used_at,
                });
            }
        }

        operators.sort_by(|a, b| b.last_used_at.cmp(&a.last_used_at));
        Ok(operators)
    }

    pub fn remove_session(&self, operator_id: &str) -> Result<(), SessionStoreError> {
        let path = self.session_path(operator_id);
        if path.exists() {
            std::fs::remove_file(&path).map_err(|e| {
                SessionStoreError::Io(format!("Failed to delete session file: {e}"))
            })?;
            log::info!("Removed cached session for operator {}", operator_id);
        }

        if let Ok(Some(active_id)) = self.get_active_operator() {
            if active_id == operator_id {
                self.clear_active_operator()?;
            }
        }

        Ok(())
    }

    pub fn set_active_operator(&self, operator_id: &str) -> Result<(), SessionStoreError> {
        std::fs::create_dir_all(&self.auth_dir).map_err(|e| {
            SessionStoreError::Io(format!("Failed to create auth dir: {e}"))
        })?;

        let active = ActiveOperator {
            operator_id: operator_id.to_string(),
        };
        let json = serde_json::to_string_pretty(&active).map_err(|e| {
            SessionStoreError::Io(format!("Failed to serialize active operator: {e}"))
        })?;

        let path = self.active_operator_path();
        let tmp_path = path.with_extension("json.tmp");
        std::fs::write(&tmp_path, &json).map_err(|e| {
            SessionStoreError::Io(format!("Failed to write temp active operator file: {e}"))
        })?;
        std::fs::rename(&tmp_path, &path).map_err(|e| {
            std::fs::remove_file(&tmp_path).ok();
            SessionStoreError::Io(format!("Failed to rename active operator file: {e}"))
        })?;

        Ok(())
    }

    pub fn get_active_operator(&self) -> Result<Option<String>, SessionStoreError> {
        let path = self.active_operator_path();
        if !path.exists() {
            return Ok(None);
        }

        let contents = std::fs::read_to_string(&path).map_err(|e| {
            SessionStoreError::Io(format!("Failed to read active operator file: {e}"))
        })?;
        let active: ActiveOperator = serde_json::from_str(&contents).map_err(|e| {
            SessionStoreError::Io(format!("Failed to parse active operator file: {e}"))
        })?;

        Ok(Some(active.operator_id))
    }

    pub fn clear_active_operator(&self) -> Result<(), SessionStoreError> {
        let path = self.active_operator_path();
        if path.exists() {
            std::fs::remove_file(&path).map_err(|e| {
                SessionStoreError::Io(format!("Failed to delete active operator file: {e}"))
            })?;
        }
        Ok(())
    }

    pub fn migrate_from_legacy(app_data_dir: &Path) -> Result<(), SessionStoreError> {
        let store = Self::new(app_data_dir.to_path_buf());

        let sessions_dir = store.sessions_dir();
        if sessions_dir.exists() {
            let has_entries = std::fs::read_dir(&sessions_dir)
                .map(|mut rd| rd.next().is_some())
                .unwrap_or(false);
            if has_entries {
                log::debug!("Session store already populated, skipping legacy migration");
                return Ok(());
            }
        }

        let legacy_path = app_data_dir.join("auth").join("session.json");
        if !legacy_path.exists() {
            return Ok(());
        }

        let legacy = SessionFile::load(app_data_dir).map_err(|e| {
            SessionStoreError::Io(format!("Failed to read legacy session: {e}"))
        })?;

        let legacy = match legacy {
            Some(s) => s,
            None => return Ok(()),
        };

        let session = OperatorSession {
            refresh_token: legacy.refresh_token,
            operator_id: legacy.operator_id.clone(),
            operator_name: legacy.operator_name,
            operator_email: legacy.operator_email,
            last_used_at: chrono::Utc::now().to_rfc3339(),
        };

        store.save_session(&session)?;
        store.set_active_operator(&session.operator_id)?;

        std::fs::remove_file(&legacy_path).map_err(|e| {
            SessionStoreError::Io(format!("Failed to delete legacy session file: {e}"))
        })?;

        log::info!(
            "Migrated legacy session.json to per-operator format for {}",
            session.operator_id
        );

        Ok(())
    }

    fn enforce_cache_limit(&self) -> Result<(), SessionStoreError> {
        let mut sessions = self.load_all_sessions()?;
        if sessions.len() <= MAX_CACHED_OPERATORS {
            return Ok(());
        }

        let active_id = self.get_active_operator().ok().flatten();

        sessions.sort_by(|a, b| a.last_used_at.cmp(&b.last_used_at));

        let mut evicted = 0;
        let to_evict = sessions.len() - MAX_CACHED_OPERATORS;
        for session in &sessions {
            if evicted >= to_evict {
                break;
            }
            if active_id.as_deref() == Some(&session.operator_id) {
                continue;
            }
            let path = self.session_path(&session.operator_id);
            if path.exists() {
                std::fs::remove_file(&path).ok();
                log::info!(
                    "Evicted cached session for operator {} (LRU)",
                    session.operator_id
                );
                evicted += 1;
            }
        }

        Ok(())
    }

    fn load_all_sessions(&self) -> Result<Vec<OperatorSession>, SessionStoreError> {
        let sessions_dir = self.sessions_dir();
        if !sessions_dir.exists() {
            return Ok(Vec::new());
        }

        let mut sessions = Vec::new();
        for entry in std::fs::read_dir(&sessions_dir).map_err(|e| {
            SessionStoreError::Io(format!("Failed to read sessions dir: {e}"))
        })? {
            let entry = entry.map_err(|e| {
                SessionStoreError::Io(format!("Failed to read dir entry: {e}"))
            })?;
            if entry.path().extension().map_or(false, |ext| ext == "json") {
                if let Ok(contents) = std::fs::read_to_string(entry.path()) {
                    if let Ok(session) = serde_json::from_str::<OperatorSession>(&contents) {
                        sessions.push(session);
                    }
                }
            }
        }

        Ok(sessions)
    }
}

#[derive(Debug, thiserror::Error)]
pub enum SessionStoreError {
    #[error("Session store I/O error: {0}")]
    Io(String),
}
