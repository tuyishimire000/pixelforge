//! Multi-operator session persistence with LRU eviction.
//!
//! Supersedes `session.rs` for new code. Stores per-operator refresh tokens
//! in separate JSON files under `{app_data_dir}/auth/sessions/`, tracks the
//! active operator in `{app_data_dir}/auth/active_operator.json`, and limits
//! cached operators to 10 (LRU eviction by `last_used_at`).
//!
//! Storage layout:
//! ```text
//! {app_data_dir}/auth/
//! +-- active_operator.json    # {"operator_id": "op-123"}
//! +-- sessions/
//!     +-- {operator_id_1}.json  # OperatorSession
//!     +-- {operator_id_2}.json  # OperatorSession
//!     +-- ...
//! ```

use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use super::session::SessionFile;

/// Maximum number of cached operator sessions. When exceeded, the least
/// recently used session (oldest `last_used_at`) is evicted.
const MAX_CACHED_OPERATORS: usize = 10;

// ---------------------------------------------------------------------------
// Per-operator session (persisted to disk)
// ---------------------------------------------------------------------------

/// Per-operator session data persisted to `sessions/{operator_id}.json`.
///
/// Contains the refresh token and operator profile. Access tokens are
/// never written to disk -- they live only in [`ApiClient`] memory.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OperatorSession {
    pub refresh_token: String,
    pub operator_id: String,
    pub operator_name: String,
    pub operator_email: String,
    /// ISO 8601 UTC timestamp of the last login or switch to this operator.
    pub last_used_at: String,
}

// ---------------------------------------------------------------------------
// Lightweight cached operator (exposed to frontend, no refresh token)
// ---------------------------------------------------------------------------

/// Lightweight operator entry for the operator picker UI.
///
/// Same fields as [`OperatorSession`] minus the `refresh_token` --
/// the frontend should never see raw tokens.
#[derive(Debug, Clone, Serialize)]
pub struct CachedOperator {
    pub operator_id: String,
    pub operator_name: String,
    pub operator_email: String,
    pub last_used_at: String,
}

// ---------------------------------------------------------------------------
// Active operator pointer
// ---------------------------------------------------------------------------

#[derive(Debug, Serialize, Deserialize)]
struct ActiveOperator {
    operator_id: String,
}

// ---------------------------------------------------------------------------
// SessionStore
// ---------------------------------------------------------------------------

/// Multi-operator session store backed by per-operator JSON files.
///
/// All methods are synchronous filesystem I/O -- they should be called from
/// a context where brief blocking is acceptable (Tauri command handlers
/// already run on the async runtime and can tolerate microsecond-level I/O).
pub struct SessionStore {
    /// Base directory: `{app_data_dir}/auth`.
    auth_dir: PathBuf,
}

impl SessionStore {
    /// Create a new session store rooted at `{app_data_dir}/auth`.
    pub fn new(app_data_dir: PathBuf) -> Self {
        Self {
            auth_dir: app_data_dir.join("auth"),
        }
    }

    /// Directory containing per-operator session files.
    fn sessions_dir(&self) -> PathBuf {
        self.auth_dir.join("sessions")
    }

    /// Path to the active operator pointer file.
    fn active_operator_path(&self) -> PathBuf {
        self.auth_dir.join("active_operator.json")
    }

    /// Path to a specific operator's session file.
    fn session_path(&self, operator_id: &str) -> PathBuf {
        self.sessions_dir().join(format!("{}.json", operator_id))
    }

    // -- CRUD operations ---------------------------------------------------

    /// Save (create or update) a session for the given operator.
    ///
    /// Creates the `sessions/` directory if it does not exist. If saving
    /// this session would bring the total above [`MAX_CACHED_OPERATORS`],
    /// the least recently used session is evicted first.
    pub fn save_session(&self, session: &OperatorSession) -> Result<(), SessionStoreError> {
        let sessions_dir = self.sessions_dir();
        std::fs::create_dir_all(&sessions_dir).map_err(|e| {
            SessionStoreError::Io(format!("Failed to create sessions dir: {e}"))
        })?;

        // Atomic write: write to .tmp then rename (crash-safe on same filesystem)
        let path = self.session_path(&session.operator_id);
        let tmp_path = path.with_extension("json.tmp");
        let json = serde_json::to_string_pretty(session).map_err(|e| {
            SessionStoreError::Io(format!("Failed to serialize session: {e}"))
        })?;
        std::fs::write(&tmp_path, &json).map_err(|e| {
            SessionStoreError::Io(format!("Failed to write temp session file: {e}"))
        })?;
        std::fs::rename(&tmp_path, &path).map_err(|e| {
            // Clean up temp file on rename failure
            std::fs::remove_file(&tmp_path).ok();
            SessionStoreError::Io(format!("Failed to rename session file: {e}"))
        })?;

        // Enforce LRU eviction
        self.enforce_cache_limit()?;

        log::info!(
            "Session saved for operator {} ({})",
            session.operator_id,
            session.operator_name
        );
        Ok(())
    }

    /// Load a specific operator's session file.
    ///
    /// Returns `Ok(None)` if the file does not exist.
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

    /// List all cached operators, sorted by `last_used_at` descending
    /// (most recent first).
    ///
    /// Returns lightweight [`CachedOperator`] structs (no refresh tokens).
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

        // Sort by last_used_at descending (most recent first)
        operators.sort_by(|a, b| b.last_used_at.cmp(&a.last_used_at));
        Ok(operators)
    }

    /// Remove an operator's session file.
    ///
    /// If the removed operator is the active one, also clears the active
    /// operator pointer.
    pub fn remove_session(&self, operator_id: &str) -> Result<(), SessionStoreError> {
        let path = self.session_path(operator_id);
        if path.exists() {
            std::fs::remove_file(&path).map_err(|e| {
                SessionStoreError::Io(format!("Failed to delete session file: {e}"))
            })?;
            log::info!("Removed cached session for operator {}", operator_id);
        }

        // If this was the active operator, clear the pointer
        if let Ok(Some(active_id)) = self.get_active_operator() {
            if active_id == operator_id {
                self.clear_active_operator()?;
            }
        }

        Ok(())
    }

    // -- Active operator pointer -------------------------------------------

    /// Set the active operator ID.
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

        // Atomic write: write to .tmp then rename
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

    /// Get the currently active operator's ID, if any.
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

    /// Clear the active operator pointer (delete the file).
    pub fn clear_active_operator(&self) -> Result<(), SessionStoreError> {
        let path = self.active_operator_path();
        if path.exists() {
            std::fs::remove_file(&path).map_err(|e| {
                SessionStoreError::Io(format!("Failed to delete active operator file: {e}"))
            })?;
        }
        Ok(())
    }

    // -- Legacy migration --------------------------------------------------

    /// Migrate from the old single `session.json` format to per-operator files.
    ///
    /// Checks if `{app_data_dir}/auth/session.json` exists. If so, reads it
    /// as a [`SessionFile`], converts to [`OperatorSession`], saves it via
    /// `save_session`, sets the operator as active, and deletes the old file.
    ///
    /// If the `sessions/` directory already has files, migration is skipped
    /// (the store has already been initialized).
    pub fn migrate_from_legacy(app_data_dir: &Path) -> Result<(), SessionStoreError> {
        let store = Self::new(app_data_dir.to_path_buf());

        // Skip if sessions/ dir already has entries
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

        // Check for legacy session.json
        let legacy_path = app_data_dir.join("auth").join("session.json");
        if !legacy_path.exists() {
            return Ok(());
        }

        // Read legacy session
        let legacy = SessionFile::load(app_data_dir).map_err(|e| {
            SessionStoreError::Io(format!("Failed to read legacy session: {e}"))
        })?;

        let legacy = match legacy {
            Some(s) => s,
            None => return Ok(()),
        };

        // Convert to OperatorSession
        let session = OperatorSession {
            refresh_token: legacy.refresh_token,
            operator_id: legacy.operator_id.clone(),
            operator_name: legacy.operator_name,
            operator_email: legacy.operator_email,
            last_used_at: chrono::Utc::now().to_rfc3339(),
        };

        // Save as per-operator file and set as active
        store.save_session(&session)?;
        store.set_active_operator(&session.operator_id)?;

        // Delete legacy file
        std::fs::remove_file(&legacy_path).map_err(|e| {
            SessionStoreError::Io(format!("Failed to delete legacy session file: {e}"))
        })?;

        log::info!(
            "Migrated legacy session.json to per-operator format for {}",
            session.operator_id
        );

        Ok(())
    }

    // -- Internal helpers --------------------------------------------------

    /// Enforce the cache limit by evicting the oldest session(s).
    ///
    /// The currently active operator is never evicted, even if they have
    /// the oldest `last_used_at` timestamp.
    fn enforce_cache_limit(&self) -> Result<(), SessionStoreError> {
        let mut sessions = self.load_all_sessions()?;
        if sessions.len() <= MAX_CACHED_OPERATORS {
            return Ok(());
        }

        let active_id = self.get_active_operator().ok().flatten();

        // Sort by last_used_at ascending (oldest first)
        sessions.sort_by(|a, b| a.last_used_at.cmp(&b.last_used_at));

        // Evict oldest until we're at the limit, skipping the active operator
        let mut evicted = 0;
        let to_evict = sessions.len() - MAX_CACHED_OPERATORS;
        for session in &sessions {
            if evicted >= to_evict {
                break;
            }
            // Never evict the active operator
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

    /// Load all session files (full OperatorSession, including refresh token).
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

// ---------------------------------------------------------------------------
// Error type
// ---------------------------------------------------------------------------

/// Errors from session store operations.
#[derive(Debug, thiserror::Error)]
pub enum SessionStoreError {
    #[error("Session store I/O error: {0}")]
    Io(String),
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    fn make_session(id: &str, name: &str, email: &str, timestamp: &str) -> OperatorSession {
        OperatorSession {
            refresh_token: format!("refresh-{}", id),
            operator_id: id.to_string(),
            operator_name: name.to_string(),
            operator_email: email.to_string(),
            last_used_at: timestamp.to_string(),
        }
    }

    #[test]
    fn save_and_load_roundtrip() {
        let dir = TempDir::new().unwrap();
        let store = SessionStore::new(dir.path().to_path_buf());

        let session = make_session("op-001", "Alice", "alice@example.com", "2026-02-10T12:00:00Z");
        store.save_session(&session).unwrap();

        let loaded = store.load_session("op-001").unwrap().unwrap();
        assert_eq!(loaded.refresh_token, session.refresh_token);
        assert_eq!(loaded.operator_id, session.operator_id);
        assert_eq!(loaded.operator_name, session.operator_name);
        assert_eq!(loaded.operator_email, session.operator_email);
        assert_eq!(loaded.last_used_at, session.last_used_at);
    }

    #[test]
    fn load_returns_none_for_missing() {
        let dir = TempDir::new().unwrap();
        let store = SessionStore::new(dir.path().to_path_buf());

        let result = store.load_session("nonexistent").unwrap();
        assert!(result.is_none());
    }

    #[test]
    fn list_returns_sorted_by_recency() {
        let dir = TempDir::new().unwrap();
        let store = SessionStore::new(dir.path().to_path_buf());

        store
            .save_session(&make_session(
                "op-001", "Alice", "alice@ex.com", "2026-02-10T10:00:00Z",
            ))
            .unwrap();
        store
            .save_session(&make_session(
                "op-002", "Bob", "bob@ex.com", "2026-02-10T12:00:00Z",
            ))
            .unwrap();
        store
            .save_session(&make_session(
                "op-003", "Charlie", "charlie@ex.com", "2026-02-10T11:00:00Z",
            ))
            .unwrap();

        let list = store.list_cached_operators().unwrap();
        assert_eq!(list.len(), 3);
        assert_eq!(list[0].operator_id, "op-002"); // most recent
        assert_eq!(list[1].operator_id, "op-003");
        assert_eq!(list[2].operator_id, "op-001"); // oldest

        // Verify no refresh tokens are exposed
        // (CachedOperator doesn't have refresh_token field -- compile-time guarantee)
    }

    #[test]
    fn lru_eviction_at_10() {
        let dir = TempDir::new().unwrap();
        let store = SessionStore::new(dir.path().to_path_buf());

        // Save 11 operators with increasing timestamps
        for i in 0..11 {
            let session = make_session(
                &format!("op-{:03}", i),
                &format!("Operator {}", i),
                &format!("op{}@ex.com", i),
                &format!("2026-02-10T{:02}:00:00Z", i),
            );
            store.save_session(&session).unwrap();
        }

        let list = store.list_cached_operators().unwrap();
        assert_eq!(list.len(), 10);

        // The oldest (op-000, timestamp 00:00:00) should have been evicted
        assert!(
            list.iter().all(|op| op.operator_id != "op-000"),
            "op-000 should have been evicted"
        );

        // The most recent (op-010, timestamp 10:00:00) should still be present
        assert!(
            list.iter().any(|op| op.operator_id == "op-010"),
            "op-010 should still be present"
        );
    }

    #[test]
    fn remove_clears_active_if_matching() {
        let dir = TempDir::new().unwrap();
        let store = SessionStore::new(dir.path().to_path_buf());

        let session = make_session("op-001", "Alice", "alice@ex.com", "2026-02-10T12:00:00Z");
        store.save_session(&session).unwrap();
        store.set_active_operator("op-001").unwrap();

        // Verify active is set
        assert_eq!(
            store.get_active_operator().unwrap(),
            Some("op-001".to_string())
        );

        // Remove the active operator
        store.remove_session("op-001").unwrap();

        // Active should be cleared
        assert_eq!(store.get_active_operator().unwrap(), None);

        // Session file should be gone
        assert!(store.load_session("op-001").unwrap().is_none());
    }

    #[test]
    fn remove_does_not_clear_active_if_different() {
        let dir = TempDir::new().unwrap();
        let store = SessionStore::new(dir.path().to_path_buf());

        store
            .save_session(&make_session(
                "op-001", "Alice", "alice@ex.com", "2026-02-10T12:00:00Z",
            ))
            .unwrap();
        store
            .save_session(&make_session(
                "op-002", "Bob", "bob@ex.com", "2026-02-10T13:00:00Z",
            ))
            .unwrap();
        store.set_active_operator("op-002").unwrap();

        // Remove op-001 (not the active one)
        store.remove_session("op-001").unwrap();

        // Active should still be op-002
        assert_eq!(
            store.get_active_operator().unwrap(),
            Some("op-002".to_string())
        );
    }

    #[test]
    fn migrate_from_legacy() {
        let dir = TempDir::new().unwrap();

        // Write a legacy session.json
        let legacy = SessionFile {
            refresh_token: "legacy-refresh-tok".to_string(),
            operator_id: "op-legacy".to_string(),
            operator_name: "Legacy User".to_string(),
            operator_email: "legacy@example.com".to_string(),
        };
        legacy.save(dir.path()).unwrap();

        // Verify legacy file exists
        assert!(dir.path().join("auth").join("session.json").exists());

        // Run migration
        SessionStore::migrate_from_legacy(dir.path()).unwrap();

        // Legacy file should be deleted
        assert!(!dir.path().join("auth").join("session.json").exists());

        // New per-operator file should exist
        let store = SessionStore::new(dir.path().to_path_buf());
        let loaded = store.load_session("op-legacy").unwrap().unwrap();
        assert_eq!(loaded.refresh_token, "legacy-refresh-tok");
        assert_eq!(loaded.operator_name, "Legacy User");
        assert_eq!(loaded.operator_email, "legacy@example.com");

        // Active operator should be set
        assert_eq!(
            store.get_active_operator().unwrap(),
            Some("op-legacy".to_string())
        );
    }

    #[test]
    fn lru_eviction_protects_active_operator() {
        let dir = TempDir::new().unwrap();
        let store = SessionStore::new(dir.path().to_path_buf());

        // Save 10 operators, set the oldest as active
        for i in 0..10 {
            let session = make_session(
                &format!("op-{:03}", i),
                &format!("Operator {}", i),
                &format!("op{}@ex.com", i),
                &format!("2026-02-10T{:02}:00:00Z", i),
            );
            store.save_session(&session).unwrap();
        }
        // Set the oldest operator as active
        store.set_active_operator("op-000").unwrap();

        // Save an 11th operator — this should trigger eviction
        store
            .save_session(&make_session(
                "op-010", "Operator 10", "op10@ex.com", "2026-02-10T10:00:00Z",
            ))
            .unwrap();

        let list = store.list_cached_operators().unwrap();
        assert_eq!(list.len(), 10);

        // op-000 is the oldest but is active — should NOT be evicted
        assert!(
            list.iter().any(|op| op.operator_id == "op-000"),
            "active operator op-000 should not have been evicted"
        );

        // op-001 is the next oldest non-active — should be evicted instead
        assert!(
            list.iter().all(|op| op.operator_id != "op-001"),
            "op-001 should have been evicted as the oldest non-active operator"
        );
    }

    #[test]
    fn migrate_skips_if_sessions_exist() {
        let dir = TempDir::new().unwrap();

        // Create sessions dir with a file first
        let store = SessionStore::new(dir.path().to_path_buf());
        store
            .save_session(&make_session(
                "op-existing", "Existing", "existing@ex.com", "2026-02-10T12:00:00Z",
            ))
            .unwrap();

        // Write a legacy session.json
        let legacy = SessionFile {
            refresh_token: "legacy-tok".to_string(),
            operator_id: "op-legacy".to_string(),
            operator_name: "Legacy".to_string(),
            operator_email: "legacy@ex.com".to_string(),
        };
        legacy.save(dir.path()).unwrap();

        // Migration should skip
        SessionStore::migrate_from_legacy(dir.path()).unwrap();

        // Legacy file should still exist (not deleted because migration was skipped)
        assert!(dir.path().join("auth").join("session.json").exists());

        // Only the existing session should be in the store
        let list = store.list_cached_operators().unwrap();
        assert_eq!(list.len(), 1);
        assert_eq!(list[0].operator_id, "op-existing");
    }
}
