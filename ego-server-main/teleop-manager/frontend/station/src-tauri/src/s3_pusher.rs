//! Background S3 multipart upload engine.
//!
//! Runs as a long-lived tokio task spawned during app setup. Polls the local
//! SQLite upload queue every 5 seconds, computes SHA-256 manifests, uploads
//! episode directories to Cloudflare R2 (or any S3-compatible storage) via
//! multipart upload, and emits per-chunk progress events to the Tauri frontend.
//!
//! Recording-aware throttling:
//! - During active recording: 1 concurrent file, 5 MB chunks
//! - When idle: 3 concurrent files, 10 MB chunks

use crate::api_client::{UploadCreate, UploadUpdate};
use crate::offline_queue::{self, DeletionQueueItem, UploadQueueItem};
use crate::state::AppState;

use aws_config::Region;
use aws_sdk_s3::config::{BehaviorVersion, Credentials, SharedCredentialsProvider};
use aws_sdk_s3::primitives::ByteStream;
use aws_sdk_s3::types::{CompletedMultipartUpload, CompletedPart};
use serde::{Deserialize, Serialize};
use tauri::Emitter;
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio_util::sync::CancellationToken;

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

/// How often the upload loop polls for new work (seconds).
const UPLOAD_POLL_INTERVAL_SECS: u64 = 5;

/// How often the deletion loop polls for pending deletions (seconds).
const DELETION_POLL_INTERVAL_SECS: u64 = 10;

/// Concurrent file uploads during active recording.
const RECORDING_CONCURRENT_FILES: u32 = 1;
/// Chunk size during active recording (5 MB).
const RECORDING_CHUNK_SIZE: u64 = 5 * 1024 * 1024;

/// Concurrent file uploads when idle.
const IDLE_CONCURRENT_FILES: u32 = 3;
/// Chunk size when idle (10 MB).
const IDLE_CHUNK_SIZE: u64 = 10 * 1024 * 1024;

/// Maximum auto-retries for transient upload errors (connection/timeout)
/// before marking as permanently failed. At 5s poll interval, 10 retries ≈ 50s.
const MAX_AUTO_RETRIES: i32 = 10;

/// Returns `true` for error categories that are likely transient (network issues)
/// and should be auto-retried rather than immediately marked as failed.
fn is_retriable_error(category: &str) -> bool {
    matches!(category, "connection" | "timeout" | "unknown")
}

// ---------------------------------------------------------------------------
// Configuration
// ---------------------------------------------------------------------------

/// S3-compatible storage configuration (R2, MinIO, or AWS S3).
#[derive(Debug, Clone, PartialEq)]
pub struct S3Config {
    /// Endpoint URL (e.g. "https://xxx.r2.cloudflarestorage.com").
    pub endpoint: String,
    /// Access key ID.
    pub access_key: String,
    /// Secret access key.
    pub secret_key: String,
    /// Bucket name.
    pub bucket: String,
    /// Region (default "us-east-1").
    pub region: String,
}

impl S3Config {
    /// Read S3 configuration, checking persisted `StorageConfig` first,
    /// then falling back to environment variables.
    ///
    /// The `app_data_dir` parameter enables loading from
    /// `{app_data_dir}/storage/config.json`. Pass `None` to skip the
    /// persisted config lookup (env-only mode).
    ///
    /// Env-var fallback chain (R2 preferred, MINIO for legacy):
    /// - `R2_ENDPOINT_URL` / `MINIO_ENDPOINT`
    /// - `R2_ACCESS_KEY_ID` / `MINIO_ACCESS_KEY`
    /// - `R2_SECRET_ACCESS_KEY` / `MINIO_SECRET_KEY`
    /// - `R2_BUCKET_NAME` / `MINIO_BUCKET`
    /// - `R2_REGION` / `MINIO_REGION` (default: "auto")
    ///
    /// If no env vars are set and no persisted config exists, all fields
    /// (except region) default to empty strings. Use [`is_configured()`]
    /// to check whether the config is usable before attempting uploads.
    pub fn load(app_data_dir: Option<&std::path::Path>) -> Self {
        // Try persisted StorageConfig first
        if let Some(dir) = app_data_dir {
            match crate::storage_config::StorageConfig::load(dir) {
                Ok(Some(sc)) if sc.is_complete() => {
                    log::info!("S3 config loaded from persisted storage config");
                    return S3Config {
                        endpoint: sc.endpoint,
                        access_key: sc.access_key,
                        secret_key: sc.secret_key,
                        bucket: sc.bucket,
                        region: sc.region,
                    };
                }
                Ok(_) => {} // No config or incomplete — fall through to env
                Err(e) => {
                    log::warn!("Failed to load persisted storage config, falling back to env: {e}");
                }
            }
        }

        Self::from_env()
    }

    /// Read S3 configuration from environment variables only.
    ///
    /// Checks R2_* vars first (direct-to-cloud), falls back to MINIO_*
    /// (legacy/dev). If neither is set, fields default to empty strings
    /// so that stations without explicit config are forced to provision
    /// via the API (auto-provision on approval) or set env vars.
    pub fn from_env() -> Self {
        S3Config {
            endpoint: std::env::var("R2_ENDPOINT_URL")
                .or_else(|_| std::env::var("MINIO_ENDPOINT"))
                .unwrap_or_default(),
            access_key: std::env::var("R2_ACCESS_KEY_ID")
                .or_else(|_| std::env::var("MINIO_ACCESS_KEY"))
                .unwrap_or_default(),
            secret_key: std::env::var("R2_SECRET_ACCESS_KEY")
                .or_else(|_| std::env::var("MINIO_SECRET_KEY"))
                .unwrap_or_default(),
            bucket: std::env::var("R2_BUCKET_NAME")
                .or_else(|_| std::env::var("MINIO_BUCKET"))
                .unwrap_or_default(),
            region: std::env::var("R2_REGION")
                .or_else(|_| std::env::var("MINIO_REGION"))
                .unwrap_or_else(|_| "auto".to_string()),
        }
    }

    /// Returns `true` if all required fields (endpoint, access key, secret
    /// key, bucket) are non-empty — i.e. the config is usable for uploads.
    pub fn is_configured(&self) -> bool {
        !self.endpoint.is_empty()
            && !self.access_key.is_empty()
            && !self.secret_key.is_empty()
            && !self.bucket.is_empty()
    }
}

/// Auto-provision R2 storage credentials from the central API.
///
/// Calls the station's `storage-credentials` endpoint (Ed25519 auth only —
/// no operator Bearer token needed), saves the result to the persisted
/// `StorageConfig`, and returns the corresponding `S3Config`.
///
/// Shared between the `provision_storage` Tauri command and the upload
/// loop's auto-provision logic so the provisioning code lives in one place.
pub async fn auto_provision_storage(
    api_client: &crate::api_client::ApiClient,
    station_id: &str,
    app_data_dir: &std::path::Path,
) -> Result<S3Config, String> {
    let creds = api_client
        .get_storage_credentials(station_id)
        .await
        .map_err(|e| format!("Failed to fetch storage credentials: {e}"))?;

    let sc = crate::storage_config::StorageConfig {
        endpoint: creds.endpoint.clone(),
        access_key: creds.access_key.clone(),
        secret_key: creds.secret_key.clone(),
        bucket: creds.bucket.clone(),
        region: creds.region.clone(),
        api_url: None,
        auto_cleanup: true,
        cleanup_threshold_pct: 85,
        cleanup_target_pct: 70,
        min_retention_hours: 24,
    };

    sc.save(app_data_dir).map_err(|e| format!("Failed to save storage config: {e}"))?;
    log::info!(
        "R2 storage provisioned: endpoint={}, bucket={}",
        creds.endpoint, creds.bucket,
    );

    Ok(S3Config {
        endpoint: creds.endpoint,
        access_key: creds.access_key,
        secret_key: creds.secret_key,
        bucket: creds.bucket,
        region: creds.region,
    })
}

/// Create an S3-compatible client (works with R2, MinIO, and AWS S3).
/// Public wrapper for use by commands (e.g. `upload_dataset_meta`).
pub fn create_s3_client_pub(config: &S3Config) -> aws_sdk_s3::Client {
    create_s3_client(config)
}

/// Create an S3-compatible client with path-style addressing.
fn create_s3_client(config: &S3Config) -> aws_sdk_s3::Client {
    let credentials = Credentials::new(
        &config.access_key,
        &config.secret_key,
        None,   // session token
        None,   // expiry
        "teleop-station",
    );

    let s3_config = aws_sdk_s3::Config::builder()
        .behavior_version(BehaviorVersion::latest())
        .region(Region::new(config.region.clone()))
        .endpoint_url(&config.endpoint)
        .force_path_style(true) // Required for MinIO and R2 path-style access
        .credentials_provider(SharedCredentialsProvider::new(credentials))
        .build();

    aws_sdk_s3::Client::from_conf(s3_config)
}

/// Verify that S3 credentials are valid by checking bucket access.
///
/// Called once at upload loop startup to fail fast on misconfigured credentials
/// rather than silently failing on every upload attempt.
async fn verify_s3_credentials(client: &aws_sdk_s3::Client, config: &S3Config) -> Result<(), String> {
    match client.head_bucket().bucket(&config.bucket).send().await {
        Ok(_) => {
            log::info!(
                "S3 credential check passed: bucket '{}' accessible at {}",
                config.bucket, config.endpoint,
            );
            Ok(())
        }
        Err(e) => {
            let raw = format!("{e}");
            let lower = raw.to_lowercase();
            if lower.contains("invalidaccesskeyid") || lower.contains("signaturedoesnotmatch") {
                Err(format!(
                    "Storage credential check failed: invalid credentials for bucket '{}' at {}. \
                     Check Settings > Storage or re-provision credentials. \
                     Raw error: {e}",
                    config.bucket, config.endpoint,
                ))
            } else if lower.contains("nosuchbucket") {
                Err(format!(
                    "Storage credential check failed: bucket '{}' does not exist at {}. \
                     Raw error: {e}",
                    config.bucket, config.endpoint,
                ))
            } else if lower.contains("connection refused") || lower.contains("connect error") || lower.contains("dispatch failure") {
                Err(format!(
                    "Storage credential check failed: cannot connect to {}. \
                     Raw error: {e}",
                    config.endpoint,
                ))
            } else {
                Err(format!(
                    "S3 credential check failed for bucket '{}' at {}: {e}",
                    config.bucket, config.endpoint,
                ))
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Upload error classification
// ---------------------------------------------------------------------------

/// Event payload emitted when an upload fails, providing a classified error.
#[derive(Clone, Serialize)]
pub struct UploadErrorEvent {
    pub episode_id: String,
    pub episode_index: u32,
    pub error_message: String,
    pub error_category: String,
    pub s3_endpoint: String,
    pub s3_bucket: String,
    pub attempt_count: i32,
}

/// Classify a raw S3 SDK error string into a human-readable message and category.
fn classify_upload_error(raw: &str, endpoint: &str, bucket: &str) -> (String, String) {
    let lower = raw.to_lowercase();

    if lower.contains("connection refused")
        || lower.contains("connection reset")
        || lower.contains("connection error")
        || lower.contains("connectorerror")
        || lower.contains("dispatch failure")
        || lower.contains("dns error")
        || lower.contains("connect error")
    {
        (
            format!("Cannot connect to storage at {endpoint}. Check network connection."),
            "connection".into(),
        )
    } else if lower.contains("403")
        || lower.contains("accessdenied")
        || lower.contains("invalidaccesskeyid")
        || lower.contains("signaturedoesnotmatch")
    {
        (
            format!("Storage rejected credentials for bucket '{bucket}'. Re-provision in Settings > Storage."),
            "auth".into(),
        )
    } else if lower.contains("nosuchbucket") {
        (
            format!("Bucket '{bucket}' does not exist on {endpoint}."),
            "bucket".into(),
        )
    } else if lower.contains("timeout") || lower.contains("timed out") {
        (
            format!("Connection to storage at {endpoint} timed out. Check network."),
            "timeout".into(),
        )
    } else if lower.contains("incomplete recording") {
        (
            raw.to_string(),
            "incomplete_recording".into(),
        )
    } else if lower.contains("does not exist")
        || lower.contains("no such file")
        || lower.contains("not found")
    {
        (
            format!("File not found: {raw}"),
            "file_not_found".into(),
        )
    } else {
        (
            format!("S3 upload error: {raw} (endpoint: {endpoint}, bucket: {bucket})"),
            "unknown".into(),
        )
    }
}

// ---------------------------------------------------------------------------
// SHA-256 manifest
// ---------------------------------------------------------------------------

/// Per-file hash entry in an episode manifest.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ManifestEntry {
    /// Path relative to the episode directory.
    pub relative_path: String,
    /// File size in bytes.
    pub size: u64,
    /// Hex-encoded SHA-256 digest.
    pub sha256: String,
}

/// SHA-256 manifest for an entire episode directory.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EpisodeManifest {
    /// All files in the episode with their hashes.
    pub files: Vec<ManifestEntry>,
    /// Total size across all files.
    pub total_bytes: u64,
}

/// Errors that can occur during manifest computation.
#[derive(Debug, thiserror::Error)]
pub enum ManifestError {
    #[error("IO error: {0}")]
    Io(#[from] std::io::Error),

    #[error("Walk error: {0}")]
    Walk(#[from] walkdir::Error),

    #[error("Join error: {0}")]
    Join(#[from] tokio::task::JoinError),
}

/// Compute SHA-256 hashes for every file in an episode directory.
///
/// Uses `spawn_blocking` for hash computation to avoid blocking the tokio
/// runtime on synchronous file I/O.
///
/// Note: Retained for potential future use (e.g. full-directory uploads).
/// Current per-episode uploads use [`compute_episode_manifest_from_files`] instead.
#[allow(dead_code)]
pub async fn compute_episode_manifest(
    episode_dir: &Path,
) -> Result<EpisodeManifest, ManifestError> {
    let mut files = Vec::new();
    let mut total_bytes: u64 = 0;

    // Collect file paths first (walkdir is sync)
    let dir = episode_dir.to_owned();
    let file_list: Vec<(PathBuf, String, u64)> =
        tokio::task::spawn_blocking(move || -> Result<Vec<(PathBuf, String, u64)>, ManifestError> {
            let mut entries = Vec::new();
            for entry in walkdir::WalkDir::new(&dir).min_depth(1) {
                let entry = entry?;
                if entry.file_type().is_file() {
                    let abs_path = entry.path().to_owned();
                    let rel_path = entry
                        .path()
                        .strip_prefix(&dir)
                        .unwrap_or(entry.path())
                        .to_string_lossy()
                        .to_string();
                    let size = entry.metadata()?.len();
                    entries.push((abs_path, rel_path, size));
                }
            }
            Ok(entries)
        })
        .await??;

    // Compute SHA-256 for each file in spawn_blocking
    for (abs_path, rel_path, size) in file_list {
        let hash = compute_file_sha256(&abs_path).await?;
        total_bytes += size;
        files.push(ManifestEntry {
            relative_path: rel_path,
            size,
            sha256: hash,
        });
    }

    Ok(EpisodeManifest { files, total_bytes })
}

/// Compute SHA-256 hash of a single file using 8 KB read buffer.
///
/// Runs in `spawn_blocking` to avoid blocking tokio on synchronous file I/O.
async fn compute_file_sha256(path: &Path) -> Result<String, ManifestError> {
    let path = path.to_owned();
    let hash = tokio::task::spawn_blocking(move || -> Result<String, std::io::Error> {
        use std::io::Read;
        let mut file = std::fs::File::open(&path)?;
        let mut hasher = Sha256::new();
        let mut buf = [0u8; 8192];
        loop {
            let n = file.read(&mut buf)?;
            if n == 0 {
                break;
            }
            hasher.update(&buf[..n]);
        }
        Ok(hex::encode(hasher.finalize()))
    })
    .await??;
    Ok(hash)
}

/// Gather all files belonging to a single episode from the flat LeRobot v2.1 layout.
///
/// Finds:
/// - `data/chunk-000/episode_{N:06d}.parquet` (mandatory)
/// - `videos/chunk-000/{camera}/episode_{N:06d}.mp4` (one per camera subdir)
///
/// Returns `(absolute_path, relative_path_from_dataset_root)` pairs.
pub async fn gather_episode_files(
    dataset_root: &Path,
    episode_index: u32,
) -> Result<Vec<(PathBuf, String)>, ManifestError> {
    let stem = format!("episode_{:06}", episode_index);
    let root = dataset_root.to_owned();
    let stem_clone = stem.clone();

    tokio::task::spawn_blocking(move || -> Result<Vec<(PathBuf, String)>, ManifestError> {
        let mut files = Vec::new();

        // 1. Parquet file (mandatory)
        let parquet_rel = format!("data/chunk-000/{}.parquet", stem_clone);
        let parquet_abs = root.join(&parquet_rel);
        if !parquet_abs.exists() {
            return Err(ManifestError::Io(std::io::Error::new(
                std::io::ErrorKind::NotFound,
                format!("Parquet file does not exist: {}", parquet_abs.display()),
            )));
        }
        files.push((parquet_abs, parquet_rel));

        // 2. Video files: scan videos/chunk-000/*/
        let video_chunk_dir = root.join("videos/chunk-000");
        if video_chunk_dir.is_dir() {
            if let Ok(entries) = std::fs::read_dir(&video_chunk_dir) {
                for entry in entries.flatten() {
                    if entry.file_type().map(|ft| ft.is_dir()).unwrap_or(false) {
                        let camera_name = entry.file_name();
                        let video_rel = format!(
                            "videos/chunk-000/{}/{}.mp4",
                            camera_name.to_string_lossy(),
                            stem_clone
                        );
                        let video_abs = root.join(&video_rel);
                        if video_abs.exists() {
                            files.push((video_abs, video_rel));
                        }
                    }
                }
            }
        }

        // 3. Edge QC stats file (optional — computed by qc_analysis before upload)
        //    Per-episode file avoids the old bug where a shared meta/qc_stats.json
        //    was overwritten by whichever episode ran last.
        let qc_rel = format!("meta/qc_stats/episode_{:06}.json", episode_index);
        let qc_abs = root.join(&qc_rel);
        if qc_abs.exists() {
            files.push((qc_abs, qc_rel));
        }

        if files.len() == 1 {
            log::warn!("No video files found for {} in {}", stem_clone, root.display());
        }

        // Validate: reject empty or corrupt files (incomplete recordings)
        // Parquet minimum is 8 bytes (4-byte magic + 4-byte footer).
        // A 4-byte file means only the PAR1 header was written — no data.
        let mut bad_files = Vec::new();
        for (abs_path, rel_path) in &files {
            match std::fs::metadata(abs_path) {
                Ok(meta) => {
                    let size = meta.len();
                    if size == 0 {
                        bad_files.push(format!("{} (0 bytes)", rel_path));
                    } else if rel_path.ends_with(".parquet") && size < 8 {
                        bad_files.push(format!("{} ({} bytes — no data rows)", rel_path, size));
                    }
                }
                _ => {}
            }
        }
        if !bad_files.is_empty() {
            return Err(ManifestError::Io(std::io::Error::new(
                std::io::ErrorKind::InvalidData,
                format!(
                    "Incomplete recording: no arm data was captured (check arm connection). Bad file(s): {}",
                    bad_files.join(", "),
                ),
            )));
        }

        Ok(files)
    })
    .await?
}

/// Compute SHA-256 manifest from pre-gathered `(absolute_path, relative_path)` pairs.
///
/// Like [`compute_episode_manifest`] but works with flat file layouts instead of
/// walking a directory tree.
pub async fn compute_episode_manifest_from_files(
    files: &[(PathBuf, String)],
) -> Result<EpisodeManifest, ManifestError> {
    let mut entries = Vec::new();
    let mut total_bytes: u64 = 0;

    for (abs_path, rel_path) in files {
        let metadata = tokio::fs::metadata(abs_path).await?;
        let size = metadata.len();
        let hash = compute_file_sha256(abs_path).await?;
        total_bytes += size;
        entries.push(ManifestEntry {
            relative_path: rel_path.clone(),
            size,
            sha256: hash,
        });
    }

    Ok(EpisodeManifest {
        files: entries,
        total_bytes,
    })
}

// ---------------------------------------------------------------------------
// Upload progress event
// ---------------------------------------------------------------------------

/// Progress payload emitted to the Tauri frontend via the "upload:progress" event.
#[derive(Clone, Serialize)]
pub struct UploadProgress {
    pub episode_id: String,
    pub file_name: String,
    pub bytes_transferred: u64,
    pub total_bytes: u64,
    pub files_completed: u32,
    pub total_files: u32,
    pub transfer_speed_bps: u64,
}

// ---------------------------------------------------------------------------
// Upload errors
// ---------------------------------------------------------------------------

/// Errors that can occur during S3 upload operations.
#[derive(Debug, thiserror::Error)]
pub enum UploadError {
    #[error("S3 error: {0}")]
    S3(String),

    #[error("IO error: {0}")]
    Io(#[from] std::io::Error),

    #[error("Multipart upload not initialized")]
    NoUploadId,
}

// ---------------------------------------------------------------------------
// HeadObject check for skip logic
// ---------------------------------------------------------------------------

/// Check if a file already exists in S3 with the expected size.
/// Returns true if the file exists and size matches (skip upload).
async fn file_exists_in_s3(
    client: &aws_sdk_s3::Client,
    bucket: &str,
    key: &str,
    expected_size: u64,
) -> bool {
    match client.head_object().bucket(bucket).key(key).send().await {
        Ok(resp) => resp.content_length() == Some(expected_size as i64),
        Err(_) => false,
    }
}

// ---------------------------------------------------------------------------
// Multipart upload
// ---------------------------------------------------------------------------

/// Minimum file size to enable resumable uploads (files smaller than this
/// just restart from scratch — the overhead of checkpointing isn't worth it).
const RESUME_MIN_FILE_SIZE: u64 = 10 * 1024 * 1024; // 10 MB

/// A completed part with its metadata, serializable for SQLite persistence.
#[derive(Debug, Clone, Serialize, Deserialize)]
struct PersistedPart {
    part_number: i32,
    e_tag: String,
    offset: u64,
    length: u64,
}

/// Upload a single file to S3 using multipart upload with per-chunk progress.
///
/// For files >= RESUME_MIN_FILE_SIZE, progress is checkpointed to SQLite after
/// each part so uploads can resume from the last successful part on retry.
///
/// Emits an "upload:progress" Tauri event after each chunk completes.
/// Returns the S3 multipart upload ID on success.
async fn upload_file_multipart(
    client: &aws_sdk_s3::Client,
    bucket: &str,
    key: &str,
    local_path: &Path,
    app_handle: &tauri::AppHandle,
    episode_id: &str,
    file_name: &str,
    chunk_size: u64,
    files_completed: u32,
    total_files: u32,
    total_episode_bytes: u64,
    episode_transferred: &mut u64,
    db: &tokio_rusqlite::Connection,
    queue_upload_id: &str,
) -> Result<String, UploadError> {
    let file_size = tokio::fs::metadata(local_path)
        .await
        .map_err(UploadError::Io)?
        .len();

    let resumable = file_size >= RESUME_MIN_FILE_SIZE;

    // Try to resume from saved progress
    let saved = if resumable {
        offline_queue::get_file_upload_progress(db, queue_upload_id, key)
            .await
            .unwrap_or(None)
    } else {
        None
    };

    let (upload_id, mut completed_parts, mut offset, mut part_number, mut already_transferred) =
        if let Some(ref progress) = saved {
            // Validate the S3 multipart upload still exists
            let valid = match client
                .list_parts()
                .bucket(bucket)
                .key(key)
                .upload_id(&progress.s3_upload_id)
                .send()
                .await
            {
                Ok(_) => true,
                Err(e) => {
                    log::warn!(
                        "Saved multipart upload {} no longer valid ({}), starting fresh",
                        progress.s3_upload_id, e
                    );
                    false
                }
            };

            if valid && progress.chunk_size == chunk_size as i64 {
                // Resume from saved state
                let parts: Vec<PersistedPart> = serde_json::from_str(&progress.parts_json)
                    .unwrap_or_default();
                let restored_parts: Vec<CompletedPart> = parts
                    .iter()
                    .map(|p| {
                        CompletedPart::builder()
                            .part_number(p.part_number)
                            .e_tag(&p.e_tag)
                            .build()
                    })
                    .collect();
                let next_offset = progress.bytes_uploaded as u64;
                let next_part = parts.last().map(|p| p.part_number + 1).unwrap_or(1);
                let already = progress.bytes_uploaded as u64;

                log::info!(
                    "Resuming upload of {} from part {} ({}/{} bytes, {} parts saved)",
                    key, next_part, next_offset, file_size, restored_parts.len()
                );

                (
                    progress.s3_upload_id.clone(),
                    restored_parts,
                    next_offset,
                    next_part,
                    already,
                )
            } else {
                // Saved upload is stale — abort it and start fresh
                if valid {
                    abort_multipart_upload(client, bucket, key, &progress.s3_upload_id).await;
                }
                let _ = offline_queue::delete_file_upload_progress(db, queue_upload_id, key).await;
                // Fall through to create new
                create_new_multipart(client, bucket, key).await?
            }
        } else {
            create_new_multipart(client, bucket, key).await?
        };

    // Track persisted parts for checkpointing
    let mut persisted_parts: Vec<PersistedPart> = if let Some(ref saved_state) = saved {
        if offset > 0 {
            serde_json::from_str(&saved_state.parts_json).unwrap_or_default()
        } else {
            Vec::new()
        }
    } else {
        Vec::new()
    };

    // Account for already-transferred bytes in the episode total
    *episode_transferred += already_transferred;

    let upload_start = Instant::now();

    // Upload remaining parts
    while offset < file_size {
        let length = std::cmp::min(chunk_size, file_size - offset);

        let body = ByteStream::read_from()
            .path(local_path)
            .offset(offset)
            .length(aws_smithy_types::byte_stream::Length::Exact(length))
            .build()
            .await
            .map_err(|e| UploadError::S3(format!("ByteStream build failed: {e}")))?;

        let upload_part_resp = match client
            .upload_part()
            .bucket(bucket)
            .key(key)
            .upload_id(&upload_id)
            .part_number(part_number)
            .body(body)
            .content_length(length as i64)
            .send()
            .await
        {
            Ok(resp) => resp,
            Err(e) => {
                // Save progress for resumption instead of aborting
                if resumable && !persisted_parts.is_empty() {
                    let progress = offline_queue::FileUploadProgress {
                        upload_id: queue_upload_id.to_string(),
                        s3_key: key.to_string(),
                        s3_upload_id: upload_id.clone(),
                        parts_json: serde_json::to_string(&persisted_parts).unwrap_or_default(),
                        bytes_uploaded: offset as i64,
                        total_bytes: file_size as i64,
                        chunk_size: chunk_size as i64,
                    };
                    let _ = offline_queue::save_file_upload_progress(db, &progress).await;
                    log::info!(
                        "Saved upload progress for {}: {} parts, {} bytes — will resume on retry",
                        key, persisted_parts.len(), offset
                    );
                } else {
                    // Small file or no parts completed — abort and restart next time
                    abort_multipart_upload(client, bucket, key, &upload_id).await;
                }
                return Err(UploadError::S3(format!("UploadPart {part_number} failed: {e}")));
            }
        };

        let e_tag = upload_part_resp
            .e_tag()
            .unwrap_or_default()
            .to_string();

        completed_parts.push(
            CompletedPart::builder()
                .part_number(part_number)
                .e_tag(&e_tag)
                .build(),
        );

        persisted_parts.push(PersistedPart {
            part_number,
            e_tag: e_tag.clone(),
            offset,
            length,
        });

        offset += length;
        *episode_transferred += length;

        // Checkpoint progress to SQLite periodically (every part for resumable files)
        if resumable {
            let progress = offline_queue::FileUploadProgress {
                upload_id: queue_upload_id.to_string(),
                s3_key: key.to_string(),
                s3_upload_id: upload_id.clone(),
                parts_json: serde_json::to_string(&persisted_parts).unwrap_or_default(),
                bytes_uploaded: offset as i64,
                total_bytes: file_size as i64,
                chunk_size: chunk_size as i64,
            };
            let _ = offline_queue::save_file_upload_progress(db, &progress).await;
        }

        // Emit per-chunk progress event
        let elapsed = upload_start.elapsed().as_secs_f64();
        let speed_bps = if elapsed > 1.0 {
            // Only count bytes transferred in this session for speed calculation
            let session_bytes = offset - already_transferred;
            (session_bytes as f64 / elapsed) as u64
        } else {
            0
        };

        let progress = UploadProgress {
            episode_id: episode_id.to_string(),
            file_name: file_name.to_string(),
            bytes_transferred: *episode_transferred,
            total_bytes: total_episode_bytes,
            files_completed,
            total_files,
            transfer_speed_bps: speed_bps,
        };

        let _ = app_handle.emit("upload:progress", &progress);

        part_number += 1;
    }

    // Complete multipart upload
    let completed_upload = CompletedMultipartUpload::builder()
        .set_parts(Some(completed_parts))
        .build();

    match client
        .complete_multipart_upload()
        .bucket(bucket)
        .key(key)
        .upload_id(&upload_id)
        .multipart_upload(completed_upload)
        .send()
        .await
    {
        Ok(_) => {}
        Err(e) => {
            // Abort — CompleteMultipartUpload failure means something is wrong
            // with the parts, no point saving progress
            log::warn!("CompleteMultipartUpload failed, aborting multipart upload {upload_id}");
            abort_multipart_upload(client, bucket, key, &upload_id).await;
            let _ = offline_queue::delete_file_upload_progress(db, queue_upload_id, key).await;
            return Err(UploadError::S3(format!("CompleteMultipartUpload failed: {e}")));
        }
    }

    // Clean up progress record on success
    let _ = offline_queue::delete_file_upload_progress(db, queue_upload_id, key).await;

    Ok(upload_id)
}

/// Create a new S3 multipart upload and return (upload_id, empty_parts, offset=0, part=1, transferred=0).
async fn create_new_multipart(
    client: &aws_sdk_s3::Client,
    bucket: &str,
    key: &str,
) -> Result<(String, Vec<CompletedPart>, u64, i32, u64), UploadError> {
    let create_resp = client
        .create_multipart_upload()
        .bucket(bucket)
        .key(key)
        .send()
        .await
        .map_err(|e| UploadError::S3(format!("CreateMultipartUpload failed: {e}")))?;

    let upload_id = create_resp
        .upload_id()
        .ok_or(UploadError::NoUploadId)?
        .to_string();

    Ok((upload_id, Vec::new(), 0, 1, 0))
}

/// Abort a multipart upload that was left incomplete (e.g. after a crash).
/// Retries up to 3 times with 1-second delays to handle transient network errors.
async fn abort_multipart_upload(
    client: &aws_sdk_s3::Client,
    bucket: &str,
    key: &str,
    upload_id: &str,
) {
    for attempt in 0..3u32 {
        match client
            .abort_multipart_upload()
            .bucket(bucket)
            .key(key)
            .upload_id(upload_id)
            .send()
            .await
        {
            Ok(_) => return,
            Err(e) if attempt < 2 => {
                log::warn!(
                    "Failed to abort multipart upload {upload_id} (attempt {}): {e}, retrying...",
                    attempt + 1,
                );
                tokio::time::sleep(Duration::from_secs(1)).await;
            }
            Err(e) => {
                log::warn!(
                    "Failed to abort multipart upload {upload_id} after 3 attempts: {e}",
                );
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Background upload loop
// ---------------------------------------------------------------------------

/// Stats returned by a successful upload.
struct UploadStats {
    total_bytes: u64,
    speed_bps: u64,
}

/// Process a single upload queue item: gather episode files, compute manifest,
/// upload all files, update SQLite status. Returns upload stats.
async fn process_upload(
    client: &aws_sdk_s3::Client,
    bucket: &str,
    item: &UploadQueueItem,
    app_handle: &tauri::AppHandle,
    db: &tokio_rusqlite::Connection,
    chunk_size: u64,
) -> Result<UploadStats, String> {
    let dataset_root = PathBuf::from(&item.dataset_root);

    if !dataset_root.exists() {
        // Local recording directory was removed (reset, manual delete, etc.)
        // Cancel the upload — it can never succeed without local files.
        log::warn!(
            "Cancelling upload {}: dataset root does not exist: {}",
            item.id,
            dataset_root.display()
        );
        offline_queue::update_upload_status(
            db,
            &item.id,
            "cancelled",
            Some(&format!(
                "Dataset root does not exist: {}",
                dataset_root.display()
            )),
        )
        .await
        .map_err(|e| format!("Failed to cancel upload: {e}"))?;

        // Also update the episodes table upload_status to keep it in sync
        offline_queue::update_episode_upload_status(db, &item.episode_id, "cancelled")
            .await
            .ok();

        return Err(format!(
            "CANCELLED: Dataset root does not exist: {}",
            dataset_root.display()
        ));
    }

    let upload_start = std::time::Instant::now();

    // Mark as in_progress
    offline_queue::update_upload_progress(db, &item.id, item.transferred_bytes, "in_progress")
        .await
        .map_err(|e| format!("Failed to update status: {e}"))?;

    // 1. Compute manifest if not already computed
    // MANDATORY: Upload cannot proceed without a valid manifest
    let manifest = if let Some(ref manifest_json) = item.manifest {
        // Manifest already computed on a previous attempt - validate it
        serde_json::from_str::<EpisodeManifest>(manifest_json)
            .map_err(|e| format!("CRITICAL: Stored manifest is invalid, upload cannot proceed: {e}"))?
    } else {
        // Gather episode files from flat LeRobot v2.1 layout
        let episode_files = gather_episode_files(&dataset_root, item.episode_index)
            .await
            .map_err(|e| {
                let msg = e.to_string();
                if msg.contains("Incomplete recording") {
                    msg
                } else {
                    format!("Failed to gather episode files: {msg}")
                }
            })?;

        if episode_files.is_empty() {
            return Err("Incomplete recording: no files found for episode. The recording may have been interrupted before any data was written.".to_string());
        }

        let manifest = compute_episode_manifest_from_files(&episode_files)
            .await
            .map_err(|e| format!("CRITICAL: Manifest computation failed, upload cannot proceed: {e}"))?;

        if manifest.files.is_empty() {
            return Err("CRITICAL: Generated manifest is empty, upload cannot proceed".to_string());
        }

        // Store manifest in SQLite for crash recovery
        let manifest_json = serde_json::to_string(&manifest)
            .map_err(|e| format!("CRITICAL: Failed to serialize manifest, upload cannot proceed: {e}"))?;
        let id = item.id.clone();
        let total = manifest.total_bytes as i64;
        let mj = manifest_json.clone();
        db.call(move |conn| -> std::result::Result<(), tokio_rusqlite::rusqlite::Error> {
            conn.execute(
                "UPDATE upload_queue SET manifest = ?1, total_bytes = ?2 WHERE id = ?3",
                tokio_rusqlite::rusqlite::params![mj, total, id],
            )?;
            Ok(())
        })
        .await
        .map_err(|e| format!("CRITICAL: Failed to store manifest in database, upload cannot proceed: {e}"))?;

        log::info!("Successfully generated and stored manifest for episode {} with {} files ({} bytes)", 
                   item.episode_index, manifest.files.len(), manifest.total_bytes);

        manifest
    };

    // Additional validation: ensure manifest is not empty
    if manifest.files.is_empty() || manifest.total_bytes == 0 {
        return Err("Incomplete recording: episode has no data (0 bytes). The recording may have been interrupted before any frames were saved.".to_string());
    }

    let total_files = manifest.files.len() as u32;
    let total_bytes = manifest.total_bytes;
    let mut files_completed: u32 = 0;
    let mut episode_transferred: u64 = 0;

    // 2. Upload each file via multipart upload
    for entry in &manifest.files {
        // Files are stored with paths relative to dataset_root
        let local_file = dataset_root.join(&entry.relative_path);
        // S3 key: {dataset_name}/{relative_path} e.g. pick-cup/data/chunk-000/episode_000002.parquet
        let s3_key = format!("{}/{}", item.s3_prefix, entry.relative_path);

        // Skip files already uploaded (crash recovery / retry)
        if file_exists_in_s3(client, bucket, &s3_key, entry.size).await {
            log::info!("Skipping already-uploaded file: {}", entry.relative_path);
            files_completed += 1;
            episode_transferred += entry.size;
            let _ = offline_queue::update_upload_progress(
                db, &item.id, episode_transferred as i64, "in_progress",
            ).await;
            continue;
        }

        match upload_file_multipart(
            client,
            bucket,
            &s3_key,
            &local_file,
            app_handle,
            &item.episode_id,
            &entry.relative_path,
            chunk_size,
            files_completed,
            total_files,
            total_bytes,
            &mut episode_transferred,
            db,
            &item.id,
        )
        .await
        {
            Ok(_upload_id) => {
                files_completed += 1;
                let _ = offline_queue::update_upload_progress(
                    db,
                    &item.id,
                    episode_transferred as i64,
                    "in_progress",
                )
                .await;
            }
            Err(e) => {
                return Err(format!(
                    "Upload failed for {}: {e}",
                    entry.relative_path
                ));
            }
        }
    }

    // 3. Upload the manifest as a per-episode JSON file
    let manifest_json = serde_json::to_string_pretty(&manifest)
        .map_err(|e| format!("Failed to serialize manifest: {e}"))?;
    let manifest_key = format!(
        "{}/manifests/episode_{:06}.json",
        item.s3_prefix, item.episode_index
    );
    let manifest_bytes = manifest_json.into_bytes();
    let body = ByteStream::from(manifest_bytes);

    client
        .put_object()
        .bucket(bucket)
        .key(&manifest_key)
        .body(body)
        .content_type("application/json")
        .send()
        .await
        .map_err(|e| format!("Failed to upload manifest: {e}"))?;

    // 4. Clean up file progress records and mark as completed
    let _ = offline_queue::delete_all_file_progress_for_upload(db, &item.id).await;
    offline_queue::update_upload_progress(db, &item.id, total_bytes as i64, "completed")
        .await
        .map_err(|e| format!("Failed to mark completed: {e}"))?;

    // Also update the episodes table upload_status to keep it in sync
    offline_queue::update_episode_upload_status(db, &item.episode_id, "completed")
        .await
        .ok();

    // Compute average speed
    let elapsed = upload_start.elapsed().as_secs_f64();
    let avg_speed_bps = if elapsed > 0.0 {
        (total_bytes as f64 / elapsed) as u64
    } else {
        0
    };

    // Emit final progress event
    let progress = UploadProgress {
        episode_id: item.episode_id.clone(),
        file_name: "complete".to_string(),
        bytes_transferred: total_bytes,
        total_bytes,
        files_completed: total_files,
        total_files,
        transfer_speed_bps: avg_speed_bps,
    };
    let _ = app_handle.emit("upload:progress", &progress);

    log::info!(
        "Upload complete: episode={} files={} bytes={} speed={:.1} MB/s",
        item.episode_id,
        total_files,
        total_bytes,
        avg_speed_bps as f64 / 1_000_000.0,
    );

    Ok(UploadStats {
        total_bytes,
        speed_bps: avg_speed_bps,
    })
}

/// Main background upload loop.
///
/// Runs continuously, polling the SQLite upload queue every 5 seconds.
/// Automatically throttles during active recording:
/// - Recording active: 1 file at a time, 5 MB chunks
/// - Idle: up to 3 files, 10 MB chunks
///
/// Failed uploads are marked as `"failed"` immediately (no auto-retry).
/// The user can trigger a manual retry via the "Retry All Failed" button.
pub async fn run_upload_loop(
    app_handle: tauri::AppHandle,
    state: Arc<AppState>,
    cancel: CancellationToken,
) {
    log::info!("S3 upload loop started");

    // Pre-flight: verify S3 credentials before entering the poll loop.
    // Retries every 30s until credentials work or the loop is cancelled,
    // so the station can start before storage is fully ready.
    // Re-reads persisted config on each retry so re-enrollment takes effect
    // without restarting the app.
    //
    // When no config is present (empty defaults), the loop attempts
    // auto-provisioning from the cloud API before each credential check.
    let mut verified = false;
    let mut auto_provision_logged = false;
    while !verified {
        let mut s3_config = S3Config::load(Some(&state.app_data_dir));

        // If storage is not configured, try auto-provisioning from the API
        if !s3_config.is_configured() {
            if let Ok(api_client) = state.get_api_client() {
                let station_id = {
                    let auth = state.auth_state.lock();
                    auth.station_id().map(|s| s.to_string())
                };
                if let Some(sid) = station_id {
                    if !auto_provision_logged {
                        log::info!("Storage not configured, attempting auto-provision from cloud API...");
                        auto_provision_logged = true;
                    }
                    match auto_provision_storage(&api_client, &sid, &state.app_data_dir).await {
                        Ok(config) => {
                            log::info!("Auto-provisioned R2 storage credentials");
                            s3_config = config;
                        }
                        Err(e) => {
                            log::warn!("Auto-provision failed: {e}");
                        }
                    }
                }
            }

            // Still not configured — wait and retry
            if !s3_config.is_configured() {
                if !auto_provision_logged {
                    log::warn!(
                        "Storage not configured — waiting for R2/MinIO credentials \
                         (env vars, Settings UI, or API auto-provision)"
                    );
                    auto_provision_logged = true;
                }
                tokio::select! {
                    _ = cancel.cancelled() => {
                        log::info!("S3 upload loop cancelled while awaiting storage config");
                        return;
                    }
                    _ = tokio::time::sleep(Duration::from_secs(30)) => {}
                }
                continue;
            }
        }

        let client = create_s3_client(&s3_config);
        tokio::select! {
            _ = cancel.cancelled() => {
                log::info!("S3 upload loop cancelled during credential check");
                return;
            }
            result = verify_s3_credentials(&client, &s3_config) => {
                match result {
                    Ok(()) => { verified = true; }
                    Err(e) => {
                        log::error!("{e}");
                        log::info!("Retrying S3 credential check in 30s...");
                        tokio::select! {
                            _ = cancel.cancelled() => {
                                log::info!("S3 upload loop cancelled during credential retry wait");
                                return;
                            }
                            _ = tokio::time::sleep(Duration::from_secs(30)) => {}
                        }
                    }
                }
            }
        }
    }

    let mut interval = tokio::time::interval(Duration::from_secs(UPLOAD_POLL_INTERVAL_SECS));
    // Don't try to catch up if we fall behind
    interval.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);

    // Reuse one S3 client across ticks to avoid connection-pool churn
    // (creating a fresh hyper client + TLS context every 5s leaks TCP
    // connections in TIME_WAIT and wastes CPU/memory on weak hardware).
    // Reload config + rebuild client only when the persisted config changes.
    // Time-gated: only re-read from disk every 60s to avoid unnecessary I/O.
    let mut current_s3_config = S3Config::load(Some(&state.app_data_dir));
    let mut client = create_s3_client(&current_s3_config);
    let mut s3_config_loaded_at = Instant::now();

    loop {
        tokio::select! {
            _ = cancel.cancelled() => {
                log::info!("S3 upload loop cancelled, shutting down");
                break;
            }
            _ = interval.tick() => {
                // 1. Check if recording is active
                let is_recording = {
                    let status = state.status.lock();
                    status.recording.is_recording
                };

                // 2. Set throttle params based on recording state
                let (max_concurrent, chunk_size): (u32, u64) = if is_recording {
                    (RECORDING_CONCURRENT_FILES, RECORDING_CHUNK_SIZE)
                } else {
                    (IDLE_CONCURRENT_FILES, IDLE_CHUNK_SIZE)
                };

                // 3. Get S3 config — only re-read from disk every 60s, rebuild client on change
                if s3_config_loaded_at.elapsed().as_secs() > 60 {
                    let fresh_config = S3Config::load(Some(&state.app_data_dir));
                    s3_config_loaded_at = Instant::now();
                    if fresh_config != current_s3_config {
                        log::info!("S3 config changed, rebuilding client");
                        current_s3_config = fresh_config;
                        client = create_s3_client(&current_s3_config);
                    }
                }

                // 4. Read pending uploads from SQLite
                let db = match state.get_db() {
                    Ok(db) => db,
                    Err(_) => continue,
                };

                let pending = match offline_queue::get_pending_uploads(&db).await {
                    Ok(p) => p,
                    Err(e) => {
                        log::warn!("Failed to read upload queue: {e}");
                        continue;
                    }
                };

                if pending.is_empty() {
                    continue;
                }

                // 5. Process up to max_concurrent uploads
                for item in pending.iter().take(max_concurrent as usize) {
                    // 5a. Resolve missing upload_id: if the API record was created
                    // via offline sync after this queue item was enqueued, upload_id
                    // will be None. Re-call create_upload (idempotent) to get the ID.
                    let mut resolved_upload_id = item.upload_id.clone();
                    if resolved_upload_id.is_none() {
                        if let Ok(api_client) = state.get_api_client() {
                            let upload_create = UploadCreate {
                                episode_id: item.episode_id.clone(),
                                station_id: None,
                                local_directory: Some(item.dataset_root.clone()),
                                s3_bucket: Some(item.s3_bucket.clone()),
                                s3_prefix: Some(item.s3_prefix.clone()),
                                total_bytes: None,
                                manifest: None,
                                idempotency_key: Some(format!(
                                    "upload:{}:{}", item.collection_id, item.episode_index
                                )),
                                cloud_sync_status: Some("direct".to_string()),
                            };
                            match api_client.create_upload(&upload_create).await {
                                Ok(resp) => {
                                    log::info!(
                                        "Resolved missing upload_id for episode {}: {}",
                                        item.episode_id, resp.id,
                                    );
                                    resolved_upload_id = Some(resp.id.clone());
                                    // Persist to SQLite so future ticks don't need to re-resolve
                                    let _ = offline_queue::set_upload_api_id(
                                        &db, &item.id, &resp.id,
                                    ).await;
                                }
                                Err(e) => {
                                    log::warn!(
                                        "Failed to resolve upload_id for episode {}: {e}",
                                        item.episode_id,
                                    );
                                }
                            }
                        }
                    }

                    // 5b. Update API upload status to uploading (pending → uploading)
                    if let Some(ref api_upload_id) = resolved_upload_id {
                        if let Ok(api_client) = state.get_api_client() {
                            let started_at = chrono::Utc::now().to_rfc3339();
                            let mut api_ok = false;
                            for attempt in 0..3u32 {
                                match api_client.update_upload(
                                    api_upload_id,
                                    &UploadUpdate {
                                        status: Some("uploading".to_string()),
                                        started_at: Some(started_at.clone()),
                                        ..Default::default()
                                    },
                                ).await {
                                    Ok(_) => { api_ok = true; break; }
                                    Err(e) if attempt < 2 => {
                                        log::warn!(
                                            "API upload status update attempt {} failed: {e}, retrying...",
                                            attempt + 1,
                                        );
                                        tokio::time::sleep(Duration::from_secs(1)).await;
                                    }
                                    Err(e) => {
                                        log::warn!(
                                            "Failed to update API upload {} to 'uploading' after 3 attempts: {e}",
                                            api_upload_id,
                                        );
                                    }
                                }
                            }
                            if !api_ok {
                                let idem_key = format!("upload_status:{}:uploading", api_upload_id);
                                let payload = serde_json::json!({
                                    "upload_id": api_upload_id,
                                    "status": "uploading",
                                    "started_at": started_at,
                                });
                                let _ = offline_queue::enqueue_api_call(
                                    &db, "update_upload", &idem_key, &payload,
                                ).await;
                            }
                        }
                    }

                    match process_upload(
                        &client,
                        &current_s3_config.bucket,
                        item,
                        &app_handle,
                        &db,
                        chunk_size,
                    )
                    .await
                    {
                        Ok(stats) => {
                            log::info!("Upload {} completed successfully", item.id);

                            // 5c. Update API upload status (uploading → completed)
                            if let Some(ref api_upload_id) = resolved_upload_id {
                                if let Ok(api_client) = state.get_api_client() {
                                    let completed_at = chrono::Utc::now().to_rfc3339();
                                    let mut api_ok = false;
                                    for attempt in 0..3u32 {
                                        match api_client.update_upload(
                                            api_upload_id,
                                            &UploadUpdate {
                                                status: Some("completed".to_string()),
                                                completed_at: Some(completed_at.clone()),
                                                total_bytes: Some(stats.total_bytes as i64),
                                                transferred_bytes: Some(stats.total_bytes as i64),
                                                transfer_speed_bps: Some(stats.speed_bps as i64),
                                                ..Default::default()
                                            },
                                        ).await {
                                            Ok(_) => { api_ok = true; break; }
                                            Err(e) if attempt < 2 => {
                                                log::warn!(
                                                    "API upload status update attempt {} failed: {e}, retrying...",
                                                    attempt + 1,
                                                );
                                                tokio::time::sleep(Duration::from_secs(1)).await;
                                            }
                                            Err(e) => {
                                                log::error!(
                                                    "Failed to update API upload {} to 'completed' after 3 attempts: {e}",
                                                    api_upload_id,
                                                );
                                            }
                                        }
                                    }
                                    if !api_ok {
                                        // CRITICAL: Data is in R2 but API doesn't know.
                                        // Queue for offline sync so it eventually gets updated.
                                        let idem_key = format!("upload_status:{}:completed", api_upload_id);
                                        let payload = serde_json::json!({
                                            "upload_id": api_upload_id,
                                            "status": "completed",
                                            "completed_at": completed_at,
                                            "total_bytes": stats.total_bytes as i64,
                                            "transferred_bytes": stats.total_bytes as i64,
                                            "transfer_speed_bps": stats.speed_bps as i64,
                                        });
                                        let _ = offline_queue::enqueue_api_call(
                                            &db, "update_upload", &idem_key, &payload,
                                        ).await;
                                    }
                                }
                            }
                        }
                        Err(e) => {
                            // Already cancelled inside process_upload — skip
                            // double-updating to "failed".
                            if e.starts_with("CANCELLED:") {
                                log::warn!("Upload {} cancelled: {e}", item.id);

                                // Emit upload:error for cancelled (missing dataset root)
                                let _ = app_handle.emit(
                                    "upload:error",
                                    &UploadErrorEvent {
                                        episode_id: item.episode_id.clone(),
                                        episode_index: item.episode_index as u32,
                                        error_message: e.clone(),
                                        error_category: "file_not_found".into(),
                                        s3_endpoint: current_s3_config.endpoint.clone(),
                                        s3_bucket: current_s3_config.bucket.clone(),
                                        attempt_count: item.attempt_count + 1,
                                    },
                                );

                                // Also update API status to cancelled
                                if let Some(ref api_upload_id) = resolved_upload_id {
                                    if let Ok(api_client) = state.get_api_client() {
                                        if let Err(api_err) = api_client.update_upload(
                                            api_upload_id,
                                            &UploadUpdate {
                                                status: Some("cancelled".to_string()),
                                                error_message: Some(e.clone()),
                                                ..Default::default()
                                            },
                                        ).await {
                                            log::warn!(
                                                "Failed to update API upload {} to 'cancelled': {api_err}",
                                                api_upload_id,
                                            );
                                            let idem_key = format!("upload_status:{}:cancelled", api_upload_id);
                                            let payload = serde_json::json!({
                                                "upload_id": api_upload_id,
                                                "status": "cancelled",
                                                "error_message": e,
                                            });
                                            let _ = offline_queue::enqueue_api_call(
                                                &db, "update_upload", &idem_key, &payload,
                                            ).await;
                                        }
                                    }
                                }
                                continue;
                            }

                            let (classified_msg, category) =
                                classify_upload_error(&e, &current_s3_config.endpoint, &current_s3_config.bucket);

                            let next_attempt = item.attempt_count + 1;

                            // Auto-retry transient errors (connection/timeout) up to MAX_AUTO_RETRIES.
                            // Non-retriable errors (auth, bucket, file_not_found) fail immediately.
                            if is_retriable_error(&category) && next_attempt < MAX_AUTO_RETRIES {
                                log::warn!(
                                    "Upload {} transient error (attempt {}/{}), will auto-retry: {classified_msg}",
                                    item.id,
                                    next_attempt,
                                    MAX_AUTO_RETRIES,
                                );

                                // Keep as "pending" so next poll cycle retries it
                                let _ = offline_queue::update_upload_status(
                                    &db,
                                    &item.id,
                                    "pending",
                                    Some(&classified_msg),
                                )
                                .await;

                                // Emit event for UI visibility but don't mark as failed
                                let _ = app_handle.emit(
                                    "upload:error",
                                    &UploadErrorEvent {
                                        episode_id: item.episode_id.clone(),
                                        episode_index: item.episode_index as u32,
                                        error_message: classified_msg.clone(),
                                        error_category: category,
                                        s3_endpoint: current_s3_config.endpoint.clone(),
                                        s3_bucket: current_s3_config.bucket.clone(),
                                        attempt_count: next_attempt,
                                    },
                                );
                            } else {
                                log::warn!(
                                    "Upload {} failed (attempt {}): {classified_msg} [raw: {e}]",
                                    item.id,
                                    next_attempt,
                                );

                                let _ = offline_queue::update_upload_status(
                                    &db,
                                    &item.id,
                                    "failed",
                                    Some(&classified_msg),
                                )
                                .await;

                                // Also update the episodes table upload_status to keep it in sync
                                offline_queue::update_episode_upload_status(
                                    &db, &item.episode_id, "failed",
                                )
                                .await
                                .ok();

                                // Emit upload:error event for real-time UI notification
                                let _ = app_handle.emit(
                                    "upload:error",
                                    &UploadErrorEvent {
                                        episode_id: item.episode_id.clone(),
                                        episode_index: item.episode_index as u32,
                                        error_message: classified_msg.clone(),
                                        error_category: category,
                                        s3_endpoint: current_s3_config.endpoint.clone(),
                                        s3_bucket: current_s3_config.bucket.clone(),
                                        attempt_count: next_attempt,
                                    },
                                );

                                // 5d. Update API upload status to failed
                                if let Some(ref api_upload_id) = resolved_upload_id {
                                    if let Ok(api_client) = state.get_api_client() {
                                        if let Err(api_err) = api_client.update_upload(
                                            api_upload_id,
                                            &UploadUpdate {
                                                status: Some("failed".to_string()),
                                                error_message: Some(classified_msg.clone()),
                                                attempt_count: Some(next_attempt as i64),
                                                ..Default::default()
                                            },
                                        ).await {
                                            log::warn!(
                                                "Failed to update API upload {} to 'failed': {api_err}",
                                                api_upload_id,
                                            );
                                            // Queue for offline sync (Change 3)
                                            let idem_key = format!("upload_status:{}:failed", api_upload_id);
                                            let payload = serde_json::json!({
                                                "upload_id": api_upload_id,
                                                "status": "failed",
                                                "error_message": classified_msg,
                                                "attempt_count": next_attempt,
                                            });
                                            let _ = offline_queue::enqueue_api_call(
                                                &db, "update_upload", &idem_key, &payload,
                                            ).await;
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    log::info!("S3 upload loop exited");
}

// ---------------------------------------------------------------------------
// Background S3 deletion loop
// ---------------------------------------------------------------------------

/// Event payload emitted to the frontend when an S3 deletion completes or fails.
#[derive(Clone, Serialize)]
pub struct DeletionEvent {
    pub episode_index: u32,
    pub s3_prefix: String,
    pub status: String,
    pub objects_deleted: u32,
    pub error: Option<String>,
}

/// Process a single deletion queue item: list S3 objects matching the episode
/// stem under targeted prefixes, then batch-delete them.
async fn process_deletion(
    client: &aws_sdk_s3::Client,
    item: &DeletionQueueItem,
    db: &tokio_rusqlite::Connection,
) -> Result<u32, String> {
    let stem = format!("episode_{:06}", item.episode_index);

    // Mark as in_progress
    offline_queue::update_deletion_status(db, &item.id, "in_progress", None)
        .await
        .map_err(|e| format!("Failed to update deletion status: {e}"))?;

    // List objects under targeted prefixes filtered by episode stem
    let prefixes = [
        format!("{}/data/", item.s3_prefix),
        format!("{}/videos/", item.s3_prefix),
        format!("{}/manifests/{}", item.s3_prefix, stem),
    ];

    let mut keys_to_delete: Vec<String> = Vec::new();

    for prefix in &prefixes {
        let mut continuation_token: Option<String> = None;
        loop {
            let mut req = client
                .list_objects_v2()
                .bucket(&item.s3_bucket)
                .prefix(prefix);

            if let Some(token) = &continuation_token {
                req = req.continuation_token(token);
            }

            let resp = req.send().await.map_err(|e| {
                format!("list_objects_v2 failed for prefix {prefix}: {e}")
            })?;

            for obj in resp.contents() {
                if let Some(key) = obj.key() {
                    // Filter: key must contain the episode stem
                    if key.contains(&stem) {
                        keys_to_delete.push(key.to_string());
                    }
                }
            }

            if resp.is_truncated() == Some(true) {
                continuation_token = resp.next_continuation_token().map(|s| s.to_string());
            } else {
                break;
            }
        }
    }

    if keys_to_delete.is_empty() {
        // Nothing to delete — mark completed
        offline_queue::update_deletion_status(db, &item.id, "completed", None)
            .await
            .map_err(|e| format!("Failed to mark deletion completed: {e}"))?;
        return Ok(0);
    }

    // Batch delete (S3 supports up to 1000 keys per call)
    let total_deleted = keys_to_delete.len() as u32;
    for chunk in keys_to_delete.chunks(1000) {
        let objects: Vec<aws_sdk_s3::types::ObjectIdentifier> = chunk
            .iter()
            .filter_map(|key| {
                aws_sdk_s3::types::ObjectIdentifier::builder()
                    .key(key)
                    .build()
                    .ok()
            })
            .collect();

        let delete = aws_sdk_s3::types::Delete::builder()
            .set_objects(Some(objects))
            .quiet(true)
            .build()
            .map_err(|e| format!("Failed to build Delete request: {e}"))?;

        client
            .delete_objects()
            .bucket(&item.s3_bucket)
            .delete(delete)
            .send()
            .await
            .map_err(|e| format!("delete_objects failed: {e}"))?;
    }

    // Mark completed
    offline_queue::update_deletion_status(db, &item.id, "completed", None)
        .await
        .map_err(|e| format!("Failed to mark deletion completed: {e}"))?;

    Ok(total_deleted)
}

/// Background loop that processes S3 deletion jobs.
///
/// Polls the deletion queue every 10 seconds (lower priority than uploads).
/// Processes one deletion at a time. Emits "deletion:complete" events to the
/// frontend on success/failure.
pub async fn run_deletion_loop(
    app_handle: tauri::AppHandle,
    state: Arc<AppState>,
    cancel: CancellationToken,
) {
    log::info!("S3 deletion loop started");

    let mut interval = tokio::time::interval(Duration::from_secs(DELETION_POLL_INTERVAL_SECS));
    interval.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);

    loop {
        tokio::select! {
            _ = cancel.cancelled() => {
                log::info!("S3 deletion loop cancelled, shutting down");
                break;
            }
            _ = interval.tick() => {
                let s3_config = S3Config::load(Some(&state.app_data_dir));
                if !s3_config.is_configured() {
                    continue; // No storage configured — skip deletion cycle
                }
                let client = create_s3_client(&s3_config);

                let db = match state.get_db() {
                    Ok(db) => db,
                    Err(_) => continue,
                };

                let pending = match offline_queue::get_pending_deletions(&db).await {
                    Ok(p) => p,
                    Err(e) => {
                        log::warn!("Failed to read deletion queue: {e}");
                        continue;
                    }
                };

                if pending.is_empty() {
                    continue;
                }

                // Process one deletion at a time
                let item = &pending[0];
                match process_deletion(&client, item, &db).await {
                    Ok(count) => {
                        log::info!(
                            "S3 deletion complete: prefix={} episode={:06} objects={}",
                            item.s3_prefix, item.episode_index, count
                        );
                        let _ = app_handle.emit("deletion:complete", &DeletionEvent {
                            episode_index: item.episode_index,
                            s3_prefix: item.s3_prefix.clone(),
                            status: "completed".to_string(),
                            objects_deleted: count,
                            error: None,
                        });
                    }
                    Err(e) => {
                        log::warn!(
                            "S3 deletion failed for {}/episode_{:06}: {e}",
                            item.s3_prefix, item.episode_index
                        );
                        let _ = offline_queue::update_deletion_status(
                            &db, &item.id, "failed", Some(&e),
                        ).await;
                        let _ = app_handle.emit("deletion:complete", &DeletionEvent {
                            episode_index: item.episode_index,
                            s3_prefix: item.s3_prefix.clone(),
                            status: "failed".to_string(),
                            objects_deleted: 0,
                            error: Some(e),
                        });
                    }
                }
            }
        }
    }

    log::info!("S3 deletion loop exited");
}
