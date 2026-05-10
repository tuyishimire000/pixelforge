//! Local SQLite database for offline queue persistence.
//!
//! Provides persistent storage for:
//! - **Upload queue**: S3 upload jobs that survive app restarts
//! - **Pending API calls**: Offline-buffered API requests replayed on reconnect
//!
//! Uses WAL journal mode for concurrent read/write access (recording + uploading).

use crate::state::EpisodeRecord;
use serde::{Deserialize, Serialize};
use std::path::Path;
use tokio_rusqlite::Connection;
use tokio_rusqlite::rusqlite;

// ---------------------------------------------------------------------------
// Error type
// ---------------------------------------------------------------------------

/// Errors from offline queue operations.
#[derive(Debug, thiserror::Error)]
pub enum QueueError {
    #[error("SQLite error: {0}")]
    Sqlite(#[from] rusqlite::Error),

    #[error("tokio-rusqlite connection closed")]
    ConnectionClosed,

    #[error("JSON serialization error: {0}")]
    Json(#[from] serde_json::Error),
}

/// Convert a tokio_rusqlite Error<rusqlite::Error> into QueueError.
impl From<tokio_rusqlite::Error<rusqlite::Error>> for QueueError {
    fn from(err: tokio_rusqlite::Error<rusqlite::Error>) -> Self {
        match err {
            tokio_rusqlite::Error::ConnectionClosed => QueueError::ConnectionClosed,
            tokio_rusqlite::Error::Close((_, e)) => QueueError::Sqlite(e),
            tokio_rusqlite::Error::Error(e) => QueueError::Sqlite(e),
            _ => QueueError::ConnectionClosed,
        }
    }
}

type Result<T> = std::result::Result<T, QueueError>;

// ---------------------------------------------------------------------------
// Data structures
// ---------------------------------------------------------------------------

/// An item in the upload queue representing an episode to push to S3.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UploadQueueItem {
    pub id: String,
    pub episode_id: String,
    pub collection_id: String,
    /// Absolute local path to the dataset directory (e.g. `/home/user/recordings/pick-cup-batch-1`).
    pub dataset_root: String,
    /// Episode number within the dataset.
    pub episode_index: u32,
    pub s3_bucket: String,
    /// Logical dataset name used as the S3 key prefix (e.g. `pick-cup-batch-1`).
    pub s3_prefix: String,
    pub status: String,
    pub total_bytes: i64,
    pub transferred_bytes: i64,
    pub manifest: Option<String>,
    pub upload_id: Option<String>,
    pub attempt_count: i32,
    pub created_at: String,
    pub last_attempt_at: Option<String>,
    pub error_message: Option<String>,
}

/// An item in the deletion queue representing S3 objects to remove after local episode deletion.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DeletionQueueItem {
    pub id: String,
    pub s3_bucket: String,
    pub s3_prefix: String,
    pub episode_index: u32,
    pub status: String,
    pub attempt_count: i32,
    pub created_at: String,
    pub last_attempt_at: Option<String>,
    pub error_message: Option<String>,
}

/// A buffered API call to be replayed when the network is available.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PendingApiCall {
    pub id: String,
    pub op: String,
    pub idempotency_key: String,
    pub payload: serde_json::Value,
    pub queued_at: String,
    pub attempt_count: i32,
    pub last_attempt_at: Option<String>,
    pub error_message: Option<String>,
}

// ---------------------------------------------------------------------------
// Database initialization
// ---------------------------------------------------------------------------

/// Open (or create) the local SQLite database and ensure tables exist.
///
/// Enables WAL journal mode for concurrent read/write access so that
/// recording can continue while uploads are in progress.
pub async fn init_db(
    db_path: &Path,
) -> std::result::Result<Connection, Box<dyn std::error::Error + Send + Sync>> {
    let conn = Connection::open(db_path).await?;

    conn.call(|conn| -> std::result::Result<(), rusqlite::Error> {
        // WAL mode: concurrent readers + single writer without blocking
        conn.pragma_update(None, "journal_mode", "WAL")?;

        // Create upload queue and pending API calls tables
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS upload_queue (
                id TEXT PRIMARY KEY,
                episode_id TEXT NOT NULL,
                collection_id TEXT NOT NULL,
                local_directory TEXT NOT NULL DEFAULT '',
                dataset_root TEXT NOT NULL DEFAULT '',
                episode_index INTEGER NOT NULL DEFAULT 0,
                s3_bucket TEXT NOT NULL,
                s3_prefix TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                total_bytes INTEGER NOT NULL DEFAULT 0,
                transferred_bytes INTEGER NOT NULL DEFAULT 0,
                manifest TEXT,
                upload_id TEXT,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                last_attempt_at TEXT,
                error_message TEXT
            );

            CREATE TABLE IF NOT EXISTS pending_api_calls (
                id TEXT PRIMARY KEY,
                op TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                payload TEXT NOT NULL,
                queued_at TEXT NOT NULL,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                last_attempt_at TEXT,
                error_message TEXT
            );

            CREATE TABLE IF NOT EXISTS episodes (
                id TEXT PRIMARY KEY,
                collection_id TEXT NOT NULL,
                episode_index INTEGER NOT NULL,
                dataset_path TEXT NOT NULL,
                duration_secs REAL NOT NULL DEFAULT 0.0,
                frame_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'completed',
                upload_status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            );

            CREATE UNIQUE INDEX IF NOT EXISTS idx_episodes_collection_index
              ON episodes(collection_id, episode_index);

            CREATE TABLE IF NOT EXISTS deletion_queue (
                id TEXT PRIMARY KEY,
                s3_bucket TEXT NOT NULL,
                s3_prefix TEXT NOT NULL,
                episode_index INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                attempt_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                last_attempt_at TEXT,
                error_message TEXT
            );

            CREATE TABLE IF NOT EXISTS file_upload_progress (
                upload_id TEXT NOT NULL,
                s3_key TEXT NOT NULL,
                s3_upload_id TEXT NOT NULL,
                parts_json TEXT NOT NULL DEFAULT '[]',
                bytes_uploaded INTEGER NOT NULL DEFAULT 0,
                total_bytes INTEGER NOT NULL DEFAULT 0,
                chunk_size INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                PRIMARY KEY (upload_id, s3_key)
            );

            CREATE TABLE IF NOT EXISTS cached_collections (
                id TEXT PRIMARY KEY,
                data TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cached_task_details (
                task_id TEXT PRIMARY KEY,
                data TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );",
        )?;

        // Migrate old schema: add dataset_root and episode_index columns if missing,
        // and purge broken uploads (all existing ones fail with directory-not-found).
        let has_dataset_root: bool = {
            let mut stmt = conn.prepare("PRAGMA table_info(upload_queue)")?;
            let cols: Vec<String> = stmt.query_map([], |row| row.get::<_, String>(1))?
                .filter_map(|r| r.ok())
                .collect();
            cols.iter().any(|c| c == "dataset_root")
        };
        if !has_dataset_root {
            conn.execute_batch(
                "ALTER TABLE upload_queue ADD COLUMN dataset_root TEXT NOT NULL DEFAULT '';
                 ALTER TABLE upload_queue ADD COLUMN episode_index INTEGER NOT NULL DEFAULT 0;
                 DELETE FROM upload_queue WHERE status != 'completed';",
            )?;
            log::info!("Migrated upload_queue schema: added dataset_root, episode_index; purged broken uploads");
        }

        // Migrate episodes table: add station_id column if missing (idempotent).
        let has_station_id: bool = {
            let mut stmt = conn.prepare("PRAGMA table_info(episodes)")?;
            let cols: Vec<String> = stmt.query_map([], |row| row.get::<_, String>(1))?
                .filter_map(|r| r.ok())
                .collect();
            cols.iter().any(|c| c == "station_id")
        };
        if !has_station_id {
            conn.execute_batch("ALTER TABLE episodes ADD COLUMN station_id TEXT")?;
            log::info!("Migrated episodes schema: added station_id column");
        }

        // Migrate episodes table: add session_id column if missing (idempotent).
        let has_session_id: bool = {
            let mut stmt = conn.prepare("PRAGMA table_info(episodes)")?;
            let cols: Vec<String> = stmt.query_map([], |row| row.get::<_, String>(1))?
                .filter_map(|r| r.ok())
                .collect();
            cols.iter().any(|c| c == "session_id")
        };
        if !has_session_id {
            conn.execute_batch("ALTER TABLE episodes ADD COLUMN session_id TEXT")?;
            log::info!("Migrated episodes schema: added session_id column");
        }

        Ok(())
    })
    .await?;

    Ok(conn)
}

// ---------------------------------------------------------------------------
// Upload queue CRUD
// ---------------------------------------------------------------------------

/// Insert a new upload job into the queue.
pub async fn enqueue_upload(conn: &Connection, item: &UploadQueueItem) -> Result<()> {
    let item = item.clone();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "INSERT INTO upload_queue
                (id, episode_id, collection_id, local_directory, dataset_root, episode_index,
                 s3_bucket, s3_prefix,
                 status, total_bytes, transferred_bytes, manifest, upload_id,
                 attempt_count, created_at, last_attempt_at, error_message)
             VALUES (?1, ?2, ?3, '', ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14, ?15, ?16)",
            rusqlite::params![
                item.id,
                item.episode_id,
                item.collection_id,
                item.dataset_root,
                item.episode_index,
                item.s3_bucket,
                item.s3_prefix,
                item.status,
                item.total_bytes,
                item.transferred_bytes,
                item.manifest,
                item.upload_id,
                item.attempt_count,
                item.created_at,
                item.last_attempt_at,
                item.error_message,
            ],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Return all uploads ordered by creation time (all statuses, for the frontend UI).
pub async fn get_all_uploads(conn: &Connection) -> Result<Vec<UploadQueueItem>> {
    let items = conn
        .call(|conn| -> std::result::Result<Vec<UploadQueueItem>, rusqlite::Error> {
            let mut stmt = conn.prepare(
                "SELECT id, episode_id, collection_id, dataset_root, episode_index,
                        s3_bucket, s3_prefix,
                        status, total_bytes, transferred_bytes, manifest, upload_id,
                        attempt_count, created_at, last_attempt_at, error_message
                 FROM upload_queue
                 ORDER BY created_at ASC",
            )?;
            let rows = stmt
                .query_map([], |row| {
                    Ok(UploadQueueItem {
                        id: row.get(0)?,
                        episode_id: row.get(1)?,
                        collection_id: row.get(2)?,
                        dataset_root: row.get(3)?,
                        episode_index: row.get(4)?,
                        s3_bucket: row.get(5)?,
                        s3_prefix: row.get(6)?,
                        status: row.get(7)?,
                        total_bytes: row.get(8)?,
                        transferred_bytes: row.get(9)?,
                        manifest: row.get(10)?,
                        upload_id: row.get(11)?,
                        attempt_count: row.get(12)?,
                        created_at: row.get(13)?,
                        last_attempt_at: row.get(14)?,
                        error_message: row.get(15)?,
                    })
                })?
                .collect::<std::result::Result<Vec<_>, _>>()?;
            Ok(rows)
        })
        .await?;
    Ok(items)
}

/// Return all uploads with status = 'pending' or 'in_progress', ordered by creation time.
pub async fn get_pending_uploads(conn: &Connection) -> Result<Vec<UploadQueueItem>> {
    let items = conn
        .call(|conn| -> std::result::Result<Vec<UploadQueueItem>, rusqlite::Error> {
            let mut stmt = conn.prepare(
                "SELECT id, episode_id, collection_id, dataset_root, episode_index,
                        s3_bucket, s3_prefix,
                        status, total_bytes, transferred_bytes, manifest, upload_id,
                        attempt_count, created_at, last_attempt_at, error_message
                 FROM upload_queue
                 WHERE status IN ('pending', 'in_progress')
                 ORDER BY created_at ASC",
            )?;
            let rows = stmt
                .query_map([], |row| {
                    Ok(UploadQueueItem {
                        id: row.get(0)?,
                        episode_id: row.get(1)?,
                        collection_id: row.get(2)?,
                        dataset_root: row.get(3)?,
                        episode_index: row.get(4)?,
                        s3_bucket: row.get(5)?,
                        s3_prefix: row.get(6)?,
                        status: row.get(7)?,
                        total_bytes: row.get(8)?,
                        transferred_bytes: row.get(9)?,
                        manifest: row.get(10)?,
                        upload_id: row.get(11)?,
                        attempt_count: row.get(12)?,
                        created_at: row.get(13)?,
                        last_attempt_at: row.get(14)?,
                        error_message: row.get(15)?,
                    })
                })?
                .collect::<std::result::Result<Vec<_>, _>>()?;
            Ok(rows)
        })
        .await?;
    Ok(items)
}

/// Update progress counters for an in-flight upload.
pub async fn update_upload_progress(
    conn: &Connection,
    id: &str,
    transferred: i64,
    status: &str,
) -> Result<()> {
    let id = id.to_owned();
    let status = status.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "UPDATE upload_queue SET transferred_bytes = ?1, status = ?2, last_attempt_at = ?3 WHERE id = ?4",
            rusqlite::params![transferred, status, chrono::Utc::now().to_rfc3339(), id],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Update the status (and optionally error message) for an upload.
pub async fn update_upload_status(
    conn: &Connection,
    id: &str,
    status: &str,
    error: Option<&str>,
) -> Result<()> {
    let id = id.to_owned();
    let status = status.to_owned();
    let error = error.map(|e| e.to_owned());
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "UPDATE upload_queue
             SET status = ?1, error_message = ?2, last_attempt_at = ?3,
                 attempt_count = attempt_count + 1
             WHERE id = ?4",
            rusqlite::params![status, error, chrono::Utc::now().to_rfc3339(), id],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Set the API upload ID on a queue item (backfills upload_id when the record
/// was created via offline sync after the queue item was already enqueued).
pub async fn set_upload_api_id(conn: &Connection, queue_id: &str, api_upload_id: &str) -> Result<()> {
    let queue_id = queue_id.to_owned();
    let api_upload_id = api_upload_id.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "UPDATE upload_queue SET upload_id = ?1 WHERE id = ?2",
            rusqlite::params![api_upload_id, queue_id],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Delete a completed or cancelled upload from the queue.
pub async fn delete_upload(conn: &Connection, id: &str) -> Result<()> {
    let id = id.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute("DELETE FROM upload_queue WHERE id = ?1", rusqlite::params![id])?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Return the number of uploads that are not yet complete.
pub async fn get_upload_queue_depth(conn: &Connection) -> Result<u32> {
    let count = conn
        .call(|conn| -> std::result::Result<u32, rusqlite::Error> {
            let count: u32 = conn.query_row(
                "SELECT COUNT(*) FROM upload_queue WHERE status IN ('pending', 'in_progress')",
                [],
                |row| row.get(0),
            )?;
            Ok(count)
        })
        .await?;
    Ok(count)
}

// ---------------------------------------------------------------------------
// Pending API calls CRUD
// ---------------------------------------------------------------------------

/// Buffer an API call for later replay.
pub async fn enqueue_api_call(
    conn: &Connection,
    op: &str,
    idempotency_key: &str,
    payload: &serde_json::Value,
) -> Result<()> {
    let id = uuid::Uuid::new_v4().to_string();
    let op = op.to_owned();
    let idempotency_key = idempotency_key.to_owned();
    let payload_str = serde_json::to_string(payload)?;
    let queued_at = chrono::Utc::now().to_rfc3339();

    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "INSERT INTO pending_api_calls (id, op, idempotency_key, payload, queued_at)
             VALUES (?1, ?2, ?3, ?4, ?5)",
            rusqlite::params![id, op, idempotency_key, payload_str, queued_at],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Retrieve the oldest pending API calls, up to `limit`.
pub async fn get_pending_api_calls(
    conn: &Connection,
    limit: u32,
) -> Result<Vec<PendingApiCall>> {
    let items = conn
        .call(move |conn| -> std::result::Result<Vec<PendingApiCall>, rusqlite::Error> {
            let mut stmt = conn.prepare(
                "SELECT id, op, idempotency_key, payload, queued_at, attempt_count,
                        last_attempt_at, error_message
                 FROM pending_api_calls
                 ORDER BY queued_at ASC
                 LIMIT ?1",
            )?;
            let rows = stmt
                .query_map(rusqlite::params![limit], |row| {
                    let payload_str: String = row.get(3)?;
                    let payload: serde_json::Value =
                        serde_json::from_str(&payload_str).unwrap_or(serde_json::Value::Null);
                    Ok(PendingApiCall {
                        id: row.get(0)?,
                        op: row.get(1)?,
                        idempotency_key: row.get(2)?,
                        payload,
                        queued_at: row.get(4)?,
                        attempt_count: row.get(5)?,
                        last_attempt_at: row.get(6)?,
                        error_message: row.get(7)?,
                    })
                })?
                .collect::<std::result::Result<Vec<_>, _>>()?;
            Ok(rows)
        })
        .await?;
    Ok(items)
}

/// Record a sync error on an API call (increment attempt_count, set error).
pub async fn update_api_call_error(conn: &Connection, id: &str, error: &str) -> Result<()> {
    let id = id.to_owned();
    let error = error.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "UPDATE pending_api_calls
             SET attempt_count = attempt_count + 1,
                 error_message = ?1,
                 last_attempt_at = ?2
             WHERE id = ?3",
            rusqlite::params![error, chrono::Utc::now().to_rfc3339(), id],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Delete a successfully replayed API call.
pub async fn delete_api_call(conn: &Connection, id: &str) -> Result<()> {
    let id = id.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "DELETE FROM pending_api_calls WHERE id = ?1",
            rusqlite::params![id],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Return the number of buffered API calls waiting to be replayed.
pub async fn get_pending_api_call_count(conn: &Connection) -> Result<u32> {
    let count = conn
        .call(|conn| -> std::result::Result<u32, rusqlite::Error> {
            let count: u32 =
                conn.query_row("SELECT COUNT(*) FROM pending_api_calls", [], |row| {
                    row.get(0)
                })?;
            Ok(count)
        })
        .await?;
    Ok(count)
}

/// Count pending `create_episode` API calls for a specific collection.
///
/// These are episodes recorded offline that haven't been synced to the server
/// yet. Used to augment the server's `completed_episodes` count so the UI
/// doesn't regress when offline.
pub async fn count_pending_episode_creates(
    conn: &Connection,
    collection_id: &str,
) -> Result<u32> {
    let cid = collection_id.to_owned();
    let count = conn
        .call(move |conn| -> std::result::Result<u32, rusqlite::Error> {
            let count: u32 = conn.query_row(
                "SELECT COUNT(*) FROM pending_api_calls
                 WHERE op = 'create_episode'
                   AND json_extract(payload, '$.collection_id') = ?1",
                rusqlite::params![cid],
                |row| row.get(0),
            )?;
            Ok(count)
        })
        .await?;
    Ok(count)
}

/// Return the set of episode IDs that are pending discard (deleted locally,
/// not yet confirmed by the server). Used to filter them out of merged views.
pub async fn get_pending_discard_episode_ids(conn: &Connection) -> Result<Vec<String>> {
    let ids = conn
        .call(|conn| -> std::result::Result<Vec<String>, rusqlite::Error> {
            let mut stmt = conn.prepare(
                "SELECT json_extract(payload, '$.episode_id') FROM pending_api_calls
                 WHERE op = 'update_episode'
                   AND json_extract(payload, '$.status') = 'discarded'",
            )?;
            let ids = stmt
                .query_map([], |row| row.get::<_, String>(0))?
                .filter_map(|r| r.ok())
                .collect();
            Ok(ids)
        })
        .await?;
    Ok(ids)
}

/// Count pending `update_episode` API calls that mark episodes as discarded
/// for a specific collection.
///
/// These are episodes deleted locally but not yet acknowledged by the server.
/// Used to reduce the server's `completed_episodes` count so the UI doesn't
/// show deleted episodes as still counted.
pub async fn count_pending_episode_discards(
    conn: &Connection,
    collection_id: &str,
) -> Result<u32> {
    let cid = collection_id.to_owned();
    let count = conn
        .call(move |conn| -> std::result::Result<u32, rusqlite::Error> {
            let count: u32 = conn.query_row(
                "SELECT COUNT(*) FROM pending_api_calls
                 WHERE op = 'update_episode'
                   AND json_extract(payload, '$.status') = 'discarded'
                   AND json_extract(payload, '$.collection_id') = ?1",
                rusqlite::params![cid],
                |row| row.get(0),
            )?;
            Ok(count)
        })
        .await?;
    Ok(count)
}

// ---------------------------------------------------------------------------
// Episode records CRUD
// ---------------------------------------------------------------------------

/// Insert a finalized episode record into the local database.
pub async fn insert_episode(conn: &Connection, record: &EpisodeRecord) -> Result<()> {
    let record = record.clone();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "INSERT INTO episodes
                (id, collection_id, episode_index, dataset_path, duration_secs,
                 frame_count, status, upload_status, created_at, station_id)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10)",
            rusqlite::params![
                record.id,
                record.collection_id,
                record.episode_index,
                record.dataset_path,
                record.duration_secs,
                record.frame_count,
                record.status,
                record.upload_status,
                record.created_at,
                record.station_id,
            ],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Insert an episode record idempotently (INSERT OR IGNORE).
///
/// Returns `true` if a new row was inserted, `false` if it already existed
/// (matching collection_id + episode_index via the UNIQUE INDEX).
pub async fn insert_episode_idempotent(conn: &Connection, record: &EpisodeRecord) -> Result<bool> {
    let record = record.clone();
    let inserted = conn
        .call(move |conn| -> std::result::Result<bool, rusqlite::Error> {
            conn.execute(
                "INSERT OR IGNORE INTO episodes
                    (id, collection_id, episode_index, dataset_path, duration_secs,
                     frame_count, status, upload_status, created_at, station_id, session_id)
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11)",
                rusqlite::params![
                    record.id,
                    record.collection_id,
                    record.episode_index,
                    record.dataset_path,
                    record.duration_secs,
                    record.frame_count,
                    record.status,
                    record.upload_status,
                    record.created_at,
                    record.station_id,
                    record.session_id,
                ],
            )?;
            Ok(conn.changes() > 0)
        })
        .await?;
    Ok(inserted)
}

/// Reconcile the upload queue on app startup.
///
/// - Resets all `in_progress` uploads to `pending` with `attempt_count = 0`
///   and `transferred_bytes = 0` (the app crashed mid-upload; restart from
///   scratch since multipart upload IDs are no longer valid).
///   However, first verifies that the dataset directory still exists - if not,
///   marks the upload as failed with a clear error message.
/// - Deletes `completed` uploads older than 7 days to keep the queue clean.
/// - `failed` uploads stay failed until the user clicks "Retry All Failed".
pub async fn reconcile_upload_queue(conn: &Connection) -> Result<()> {
    let (reset_count, failed_count, cleaned_count, expired_failed) = conn
        .call(|conn| -> std::result::Result<(u64, u64, u64, u64), rusqlite::Error> {
            // First, get all in_progress uploads to check dataset directories
            let mut stmt = conn.prepare(
                "SELECT id, dataset_root FROM upload_queue WHERE status = 'in_progress'"
            )?;
            let in_progress_uploads: Vec<(String, String)> = stmt
                .query_map([], |row| Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?)))?
                .filter_map(|r| r.ok())
                .collect();

            let mut reset_count = 0u64;
            let mut failed_count = 0u64;

            for (id, dataset_root) in in_progress_uploads {
                if std::path::Path::new(&dataset_root).exists() {
                    // Dataset still exists, reset to pending
                    conn.execute(
                        "UPDATE upload_queue SET status = 'pending', attempt_count = 0, transferred_bytes = 0
                         WHERE id = ?1",
                        rusqlite::params![id],
                    )?;
                    reset_count += 1;
                } else {
                    // Dataset directory no longer exists, mark as failed
                    let error_msg = format!("Dataset directory no longer exists: {}", dataset_root);
                    conn.execute(
                        "UPDATE upload_queue 
                         SET status = 'failed', 
                             error_message = ?1, 
                             last_attempt_at = ?2,
                             attempt_count = attempt_count + 1
                         WHERE id = ?3",
                        rusqlite::params![error_msg, chrono::Utc::now().to_rfc3339(), id],
                    )?;
                    failed_count += 1;
                }
            }

            // Clean up old completed uploads (older than 7 days)
            conn.execute(
                "DELETE FROM upload_queue
                 WHERE status = 'completed'
                   AND created_at < datetime('now', '-7 days')",
                [],
            )?;
            let cleaned = conn.changes();

            // Expire failed uploads older than 30 days — these are unlikely to
            // ever succeed and just accumulate noise in the queue.
            conn.execute(
                "DELETE FROM upload_queue
                 WHERE status = 'failed'
                   AND datetime(created_at) < datetime('now', '-30 days')",
                [],
            )?;
            let expired_failed = conn.changes();

            Ok((reset_count, failed_count, cleaned, expired_failed))
        })
        .await?;

    if reset_count > 0 {
        log::info!("Reconciled upload queue: reset {reset_count} stale in_progress uploads to pending");
    }
    if failed_count > 0 {
        log::info!("Reconciled upload queue: marked {failed_count} uploads as failed due to missing dataset directories");
    }
    if cleaned_count > 0 {
        log::info!("Reconciled upload queue: cleaned up {cleaned_count} old completed uploads");
    }
    if expired_failed > 0 {
        log::info!("Reconciled upload queue: expired {expired_failed} failed uploads older than 30 days");
    }

    Ok(())
}

/// Re-enqueue orphaned episodes that have `upload_status = 'pending'` in the
/// episodes table but no corresponding row in `upload_queue`.
///
/// This handles episodes finalized before a schema migration that purged broken
/// upload queue rows. For each orphan, inserts a fresh `upload_queue` row.
///
/// Returns the number of orphaned episodes re-enqueued.
pub async fn reenqueue_orphaned_episodes(
    conn: &Connection,
    recording_path: &std::path::Path,
    s3_bucket: &str,
) -> Result<u32> {
    let recording_path = recording_path.to_string_lossy().to_string();
    let s3_bucket = s3_bucket.to_owned();

    let count = conn
        .call(move |conn| -> std::result::Result<u32, rusqlite::Error> {
            // Find episodes with upload_status='pending' that have no upload_queue row
            let mut stmt = conn.prepare(
                "SELECT e.id, e.collection_id, e.episode_index, e.dataset_path
                 FROM episodes e
                 LEFT JOIN upload_queue uq ON uq.episode_id = e.id
                 WHERE e.upload_status = 'pending'
                   AND uq.id IS NULL",
            )?;

            let orphans: Vec<(String, String, u32, String)> = stmt
                .query_map([], |row| {
                    Ok((
                        row.get::<_, String>(0)?,
                        row.get::<_, String>(1)?,
                        row.get::<_, u32>(2)?,
                        row.get::<_, String>(3)?,
                    ))
                })?
                .filter_map(|r| r.ok())
                .collect();

            let mut enqueued = 0u32;
            let now = chrono::Utc::now().to_rfc3339();

            for (episode_id, collection_id, episode_index, dataset_path) in &orphans {
                // Resolve dataset_root: if dataset_path is absolute use it, otherwise join with recording_path
                let dataset_root = if std::path::Path::new(dataset_path).is_absolute() {
                    dataset_path.clone()
                } else {
                    format!("{}/{}", recording_path, dataset_path)
                };

                let id = uuid::Uuid::new_v4().to_string();
                // Namespace under collections/{id} to match finalize_episode prefix
                let s3_prefix = format!("collections/{}/{}", collection_id, dataset_path);
                conn.execute(
                    "INSERT INTO upload_queue
                        (id, episode_id, collection_id, local_directory, dataset_root, episode_index,
                         s3_bucket, s3_prefix,
                         status, total_bytes, transferred_bytes, manifest, upload_id,
                         attempt_count, created_at, last_attempt_at, error_message)
                     VALUES (?1, ?2, ?3, '', ?4, ?5, ?6, ?7, 'pending', 0, 0, NULL, NULL, 0, ?8, NULL, NULL)",
                    rusqlite::params![
                        id,
                        episode_id,
                        collection_id,
                        dataset_root,
                        episode_index,
                        s3_bucket,
                        s3_prefix,
                        now,
                    ],
                )?;
                enqueued += 1;
            }

            Ok(enqueued)
        })
        .await?;

    if count > 0 {
        log::info!("Re-enqueued {count} orphaned episodes for upload");
    }

    Ok(count)
}

/// Get API upload IDs for all failed uploads that have one.
///
/// Used by `retry_failed_uploads` to sync the API state before resetting SQLite.
pub async fn get_failed_upload_api_ids(conn: &Connection) -> Result<Vec<String>> {
    let ids = conn
        .call(|conn| -> std::result::Result<Vec<String>, rusqlite::Error> {
            let mut stmt = conn.prepare(
                "SELECT upload_id FROM upload_queue
                 WHERE status = 'failed' AND upload_id IS NOT NULL",
            )?;
            let ids = stmt
                .query_map([], |row| row.get::<_, String>(0))?
                .filter_map(|r| r.ok())
                .collect();
            Ok(ids)
        })
        .await?;
    Ok(ids)
}

/// Reset all `failed` upload queue rows to `pending` for manual retry.
///
/// Zeroes `attempt_count` and `transferred_bytes`, clears `error_message` and
/// `manifest` so the upload starts fresh. Returns the number of retried items.
pub async fn retry_all_failed_uploads(conn: &Connection) -> Result<u32> {
    let count = conn
        .call(|conn| -> std::result::Result<u32, rusqlite::Error> {
            conn.execute(
                "UPDATE upload_queue
                 SET status = 'pending',
                     attempt_count = 0,
                     transferred_bytes = 0,
                     error_message = NULL,
                     manifest = NULL
                 WHERE status = 'failed'",
                [],
            )?;
            Ok(conn.changes() as u32)
        })
        .await?;

    if count > 0 {
        log::info!("Reset {count} failed uploads to pending for retry");
    }

    Ok(count)
}

/// Retrieve episode records, optionally filtered by collection_id.
///
/// If `collection_id` is Some, returns only episodes for that collection.
/// Results are ordered by creation time ascending.
pub async fn get_episodes(
    conn: &Connection,
    collection_id: Option<&str>,
) -> Result<Vec<EpisodeRecord>> {
    let collection_id = collection_id.map(|s| s.to_owned());
    let items = conn
        .call(move |conn| -> std::result::Result<Vec<EpisodeRecord>, rusqlite::Error> {
            if let Some(cid) = collection_id {
                let mut stmt = conn.prepare(
                    "SELECT id, collection_id, episode_index, dataset_path, duration_secs,
                            frame_count, status, upload_status, created_at, station_id, session_id
                     FROM episodes
                     WHERE collection_id = ?1
                     ORDER BY created_at ASC",
                )?;
                let rows = stmt.query_map(rusqlite::params![cid], |row| {
                    Ok(EpisodeRecord {
                        id: row.get(0)?,
                        collection_id: row.get(1)?,
                        episode_index: row.get(2)?,
                        dataset_path: row.get(3)?,
                        duration_secs: row.get(4)?,
                        frame_count: row.get(5)?,
                        status: row.get(6)?,
                        upload_status: row.get(7)?,
                        created_at: row.get(8)?,
                        station_id: row.get(9)?,
                        session_id: row.get(10)?,
                    })
                })?
                .collect::<std::result::Result<Vec<_>, _>>()?;
                Ok(rows)
            } else {
                let mut stmt = conn.prepare(
                    "SELECT id, collection_id, episode_index, dataset_path, duration_secs,
                            frame_count, status, upload_status, created_at, station_id, session_id
                     FROM episodes
                     ORDER BY created_at ASC",
                )?;
                let rows = stmt.query_map([], |row| {
                    Ok(EpisodeRecord {
                        id: row.get(0)?,
                        collection_id: row.get(1)?,
                        episode_index: row.get(2)?,
                        dataset_path: row.get(3)?,
                        duration_secs: row.get(4)?,
                        frame_count: row.get(5)?,
                        status: row.get(6)?,
                        upload_status: row.get(7)?,
                        created_at: row.get(8)?,
                        station_id: row.get(9)?,
                        session_id: row.get(10)?,
                    })
                })?
                .collect::<std::result::Result<Vec<_>, _>>()?;
                Ok(rows)
            }
        })
        .await?;
    Ok(items)
}

/// Delete an episode record from the local database.
pub async fn delete_episode_record(conn: &Connection, id: &str) -> Result<()> {
    let id = id.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute("DELETE FROM episodes WHERE id = ?1", rusqlite::params![id])?;
        Ok(())
    })
    .await?;
    Ok(())
}

// ---------------------------------------------------------------------------
// Deletion queue CRUD
// ---------------------------------------------------------------------------

/// Insert a new S3 deletion job into the queue.
pub async fn enqueue_deletion(conn: &Connection, item: &DeletionQueueItem) -> Result<()> {
    let item = item.clone();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "INSERT INTO deletion_queue
                (id, s3_bucket, s3_prefix, episode_index, status,
                 attempt_count, created_at, last_attempt_at, error_message)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)",
            rusqlite::params![
                item.id,
                item.s3_bucket,
                item.s3_prefix,
                item.episode_index,
                item.status,
                item.attempt_count,
                item.created_at,
                item.last_attempt_at,
                item.error_message,
            ],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Return all deletions with status = 'pending' or 'in_progress', ordered by creation time.
pub async fn get_pending_deletions(conn: &Connection) -> Result<Vec<DeletionQueueItem>> {
    let items = conn
        .call(|conn| -> std::result::Result<Vec<DeletionQueueItem>, rusqlite::Error> {
            let mut stmt = conn.prepare(
                "SELECT id, s3_bucket, s3_prefix, episode_index,
                        status, attempt_count, created_at, last_attempt_at, error_message
                 FROM deletion_queue
                 WHERE status IN ('pending', 'in_progress')
                 ORDER BY created_at ASC",
            )?;
            let rows = stmt
                .query_map([], |row| {
                    Ok(DeletionQueueItem {
                        id: row.get(0)?,
                        s3_bucket: row.get(1)?,
                        s3_prefix: row.get(2)?,
                        episode_index: row.get(3)?,
                        status: row.get(4)?,
                        attempt_count: row.get(5)?,
                        created_at: row.get(6)?,
                        last_attempt_at: row.get(7)?,
                        error_message: row.get(8)?,
                    })
                })?
                .collect::<std::result::Result<Vec<_>, _>>()?;
            Ok(rows)
        })
        .await?;
    Ok(items)
}

/// Update the status (and optionally error message) for a deletion job.
pub async fn update_deletion_status(
    conn: &Connection,
    id: &str,
    status: &str,
    error: Option<&str>,
) -> Result<()> {
    let id = id.to_owned();
    let status = status.to_owned();
    let error = error.map(|e| e.to_owned());
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "UPDATE deletion_queue
             SET status = ?1, error_message = ?2, last_attempt_at = ?3,
                 attempt_count = attempt_count + 1
             WHERE id = ?4",
            rusqlite::params![status, error, chrono::Utc::now().to_rfc3339(), id],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Delete a completed deletion job from the queue.
pub async fn delete_deletion_item(conn: &Connection, id: &str) -> Result<()> {
    let id = id.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "DELETE FROM deletion_queue WHERE id = ?1",
            rusqlite::params![id],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Reconcile the deletion queue on app startup.
///
/// - Resets all `in_progress` deletions to `pending` (app crashed mid-deletion).
/// - Deletes `completed` deletions older than 24 hours.
/// - Deletes `failed` deletions older than 30 days (no longer useful for inspection).
pub async fn reconcile_deletion_queue(conn: &Connection) -> Result<()> {
    let (reset_count, cleaned_count, expired_failed) = conn
        .call(|conn| -> std::result::Result<(u64, u64, u64), rusqlite::Error> {
            conn.execute(
                "UPDATE deletion_queue SET status = 'pending', attempt_count = 0
                 WHERE status = 'in_progress'",
                [],
            )?;
            let reset = conn.changes();

            conn.execute(
                "DELETE FROM deletion_queue
                 WHERE status = 'completed'
                   AND created_at < datetime('now', '-1 day')",
                [],
            )?;
            let cleaned = conn.changes();

            // Expire failed deletions older than 30 days — these are unlikely to
            // ever succeed and just accumulate noise in the queue.
            conn.execute(
                "DELETE FROM deletion_queue
                 WHERE status = 'failed'
                   AND datetime(created_at) < datetime('now', '-30 days')",
                [],
            )?;
            let expired = conn.changes();

            Ok((reset, cleaned, expired))
        })
        .await?;

    if reset_count > 0 {
        log::info!("Reconciled deletion queue: reset {reset_count} stale in_progress deletions to pending");
    }
    if cleaned_count > 0 {
        log::info!("Reconciled deletion queue: cleaned up {cleaned_count} old completed deletions");
    }
    if expired_failed > 0 {
        log::info!("Reconciled deletion queue: expired {expired_failed} failed deletions older than 30 days");
    }

    Ok(())
}

// ---------------------------------------------------------------------------
// File upload progress (for resumable multipart uploads)
// ---------------------------------------------------------------------------

/// Saved state of a partially uploaded file's multipart upload.
#[derive(Debug, Clone)]
pub struct FileUploadProgress {
    pub upload_id: String,
    pub s3_key: String,
    pub s3_upload_id: String,
    pub parts_json: String,
    pub bytes_uploaded: i64,
    pub total_bytes: i64,
    pub chunk_size: i64,
}

/// Load saved progress for a file upload (if any).
pub async fn get_file_upload_progress(
    conn: &Connection,
    upload_id: &str,
    s3_key: &str,
) -> Result<Option<FileUploadProgress>> {
    let upload_id = upload_id.to_owned();
    let s3_key = s3_key.to_owned();
    conn.call(move |conn| -> std::result::Result<Option<FileUploadProgress>, rusqlite::Error> {
        let mut stmt = conn.prepare(
            "SELECT upload_id, s3_key, s3_upload_id, parts_json, bytes_uploaded, total_bytes, chunk_size
             FROM file_upload_progress WHERE upload_id = ?1 AND s3_key = ?2"
        )?;
        let result = stmt.query_row(rusqlite::params![upload_id, s3_key], |row| {
            Ok(FileUploadProgress {
                upload_id: row.get(0)?,
                s3_key: row.get(1)?,
                s3_upload_id: row.get(2)?,
                parts_json: row.get(3)?,
                bytes_uploaded: row.get(4)?,
                total_bytes: row.get(5)?,
                chunk_size: row.get(6)?,
            })
        });
        match result {
            Ok(p) => Ok(Some(p)),
            Err(rusqlite::Error::QueryReturnedNoRows) => Ok(None),
            Err(e) => Err(e),
        }
    })
    .await
    .map_err(Into::into)
}

/// Save or update progress for a file upload.
pub async fn save_file_upload_progress(
    conn: &Connection,
    progress: &FileUploadProgress,
) -> Result<()> {
    let p = progress.clone();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "INSERT INTO file_upload_progress (upload_id, s3_key, s3_upload_id, parts_json, bytes_uploaded, total_bytes, chunk_size, created_at)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)
             ON CONFLICT(upload_id, s3_key) DO UPDATE SET
               s3_upload_id = excluded.s3_upload_id,
               parts_json = excluded.parts_json,
               bytes_uploaded = excluded.bytes_uploaded,
               total_bytes = excluded.total_bytes,
               chunk_size = excluded.chunk_size",
            rusqlite::params![
                p.upload_id, p.s3_key, p.s3_upload_id, p.parts_json,
                p.bytes_uploaded, p.total_bytes, p.chunk_size,
                chrono::Utc::now().to_rfc3339()
            ],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Delete progress for a specific file (after successful upload).
pub async fn delete_file_upload_progress(
    conn: &Connection,
    upload_id: &str,
    s3_key: &str,
) -> Result<()> {
    let upload_id = upload_id.to_owned();
    let s3_key = s3_key.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "DELETE FROM file_upload_progress WHERE upload_id = ?1 AND s3_key = ?2",
            rusqlite::params![upload_id, s3_key],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Delete all progress records for an upload (after full upload completes).
pub async fn delete_all_file_progress_for_upload(
    conn: &Connection,
    upload_id: &str,
) -> Result<()> {
    let upload_id = upload_id.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "DELETE FROM file_upload_progress WHERE upload_id = ?1",
            rusqlite::params![upload_id],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

// ---------------------------------------------------------------------------
// Disk cleanup queries
// ---------------------------------------------------------------------------

/// An episode eligible for local disk cleanup.
pub struct CleanupCandidate {
    pub episode_id: String,
    pub dataset_root: String,
    pub episode_index: u32,
    pub s3_prefix: String,
}

/// Get episodes eligible for disk cleanup: uploaded successfully and older
/// than `min_age_hours`. Returns oldest first.
pub async fn get_cleanup_eligible(
    conn: &Connection,
    min_age_hours: u32,
) -> Result<Vec<CleanupCandidate>> {
    let min_age = min_age_hours;
    let items = conn.call(move |conn| -> std::result::Result<Vec<CleanupCandidate>, rusqlite::Error> {
        let mut stmt = conn.prepare(
            "SELECT e.id, u.dataset_root, e.episode_index, u.s3_prefix
             FROM episodes e
             JOIN upload_queue u ON u.episode_id = e.id
             WHERE u.status = 'completed'
               AND e.upload_status != 'cleaned'
               AND e.status != 'recording'
               AND datetime(e.created_at) < datetime('now', '-' || ?1 || ' hours')
             ORDER BY e.created_at ASC",
        )?;
        let rows = stmt
            .query_map(rusqlite::params![min_age], |row| {
                Ok(CleanupCandidate {
                    episode_id: row.get(0)?,
                    dataset_root: row.get(1)?,
                    episode_index: row.get(2)?,
                    s3_prefix: row.get(3)?,
                })
            })?
            .collect::<std::result::Result<Vec<_>, _>>()?;
        Ok(rows)
    })
    .await?;
    Ok(items)
}

/// Mark an episode as cleaned (local files evicted after verified upload).
pub async fn mark_cleaned(conn: &Connection, episode_id: &str) -> Result<()> {
    let id = episode_id.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "UPDATE episodes SET upload_status = 'cleaned' WHERE id = ?1",
            rusqlite::params![id],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Update the upload_status field for an episode record.
pub async fn update_episode_upload_status(
    conn: &Connection,
    id: &str,
    upload_status: &str,
) -> Result<()> {
    let id = id.to_owned();
    let upload_status = upload_status.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "UPDATE episodes SET upload_status = ?1 WHERE id = ?2",
            rusqlite::params![upload_status, id],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

// ---------------------------------------------------------------------------
// Collection cache (offline task list)
// ---------------------------------------------------------------------------

/// Cache the full collections list as a single JSON blob.
pub async fn cache_collections(conn: &Connection, data: &str) -> Result<()> {
    let data = data.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "INSERT OR REPLACE INTO cached_collections (id, data, updated_at)
             VALUES ('current', ?1, ?2)",
            rusqlite::params![data, chrono::Utc::now().to_rfc3339()],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Retrieve the cached collections JSON (returns None if no cache exists).
pub async fn get_cached_collections(conn: &Connection) -> Result<Option<String>> {
    let data = conn
        .call(|conn| -> std::result::Result<Option<String>, rusqlite::Error> {
            let mut stmt = conn.prepare(
                "SELECT data FROM cached_collections WHERE id = 'current'",
            )?;
            let result = stmt
                .query_row([], |row| row.get::<_, String>(0))
                .ok();
            Ok(result)
        })
        .await?;
    Ok(data)
}

/// Cache task details for a single task.
pub async fn cache_task_details(conn: &Connection, task_id: &str, data: &str) -> Result<()> {
    let task_id = task_id.to_owned();
    let data = data.to_owned();
    conn.call(move |conn| -> std::result::Result<(), rusqlite::Error> {
        conn.execute(
            "INSERT OR REPLACE INTO cached_task_details (task_id, data, updated_at)
             VALUES (?1, ?2, ?3)",
            rusqlite::params![task_id, data, chrono::Utc::now().to_rfc3339()],
        )?;
        Ok(())
    })
    .await?;
    Ok(())
}

/// Retrieve cached task details (returns None if not cached).
pub async fn get_cached_task_details(conn: &Connection, task_id: &str) -> Result<Option<String>> {
    let task_id = task_id.to_owned();
    let data = conn
        .call(move |conn| -> std::result::Result<Option<String>, rusqlite::Error> {
            let mut stmt = conn.prepare(
                "SELECT data FROM cached_task_details WHERE task_id = ?1",
            )?;
            let result = stmt
                .query_row(rusqlite::params![task_id], |row| row.get::<_, String>(0))
                .ok();
            Ok(result)
        })
        .await?;
    Ok(data)
}
