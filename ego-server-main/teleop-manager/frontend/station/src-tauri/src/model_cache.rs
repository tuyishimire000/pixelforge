//! Model checkpoint download and cache management.
//!
//! Supports two download sources:
//! - **MinIO (S3):** Streams objects from S3-compatible storage with per-MB progress events.
//! - **HuggingFace Hub:** Shells out to `huggingface-cli download` as a subprocess.
//!
//! After download, an optional SHA-256 integrity check runs against the
//! expected hash. A `.complete` marker file prevents re-downloads. A
//! `manifest.json` stores cached model metadata for cache status reporting.

use crate::api_client::ModelResponse;
use crate::s3_pusher::S3Config;

use aws_config::Region;
use aws_sdk_s3::config::{BehaviorVersion, Credentials, SharedCredentialsProvider};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use tauri::Emitter;
use tokio_util::sync::CancellationToken;

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

/// Event name emitted to the Tauri frontend during model downloads.
const DOWNLOAD_PROGRESS_EVENT: &str = "model:download-progress";

/// Minimum required free disk space as a multiplier of checkpoint size.
/// Research pitfall #4: require 2x to avoid running out mid-download.
const DISK_SPACE_MULTIPLIER: u64 = 2;

/// Progress emission interval in bytes (1 MB).
const PROGRESS_INTERVAL_BYTES: u64 = 1024 * 1024;

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/// Progress payload emitted to the Tauri frontend via the "model:download-progress" event.
#[derive(Clone, Serialize)]
pub struct DownloadProgress {
    pub model_id: String,
    pub model_name: String,
    pub model_version: String,
    pub downloaded_bytes: u64,
    pub total_bytes: u64,
    /// One of: "downloading", "verifying", "complete", "failed", "cancelled"
    pub status: String,
    pub error_message: Option<String>,
}

/// Metadata for a cached model stored in `manifest.json`.
#[derive(Clone, Serialize, Deserialize)]
pub struct CachedModel {
    pub model_id: String,
    pub model_name: String,
    pub version: String,
    pub path: String,
    pub size_bytes: u64,
    pub sha256: Option<String>,
    pub downloaded_at: String,
}

/// Summary of all cached models and total cache size.
#[derive(Clone, Serialize)]
pub struct CacheStatus {
    pub models: Vec<CachedModel>,
    pub total_size_bytes: u64,
}

/// Errors that can occur during model download.
#[derive(Debug, thiserror::Error)]
pub enum DownloadError {
    #[error("IO error: {0}")]
    Io(#[from] std::io::Error),

    #[error("S3 error: {0}")]
    S3(String),

    #[error("HuggingFace CLI error: {0}")]
    HuggingFace(String),

    #[error("SHA-256 mismatch: expected {expected}, got {actual}")]
    IntegrityCheck { expected: String, actual: String },

    #[error("Insufficient disk space: need {need_mb}MB, have {have_mb}MB")]
    InsufficientDisk { need_mb: u64, have_mb: u64 },

    #[error("Download cancelled")]
    Cancelled,

    #[error("Configuration error: {0}")]
    Config(String),
}

// ---------------------------------------------------------------------------
// Cache directory helpers
// ---------------------------------------------------------------------------

/// Returns the root model cache directory (`{app_data_dir}/model_cache/`),
/// creating it if it does not exist.
pub fn cache_dir(app_data_dir: &Path) -> PathBuf {
    let dir = app_data_dir.join("model_cache");
    std::fs::create_dir_all(&dir).ok();
    dir
}

/// Returns the cache directory for a specific model (`{cache_dir}/{model_id}/`).
pub fn model_cache_path(app_data_dir: &Path, model_id: &str) -> PathBuf {
    cache_dir(app_data_dir).join(model_id)
}

/// Check if a model is fully cached (`.complete` marker exists).
pub fn is_model_cached(app_data_dir: &Path, model_id: &str) -> bool {
    model_cache_path(app_data_dir, model_id)
        .join(".complete")
        .exists()
}

// ---------------------------------------------------------------------------
// Main download entry point
// ---------------------------------------------------------------------------

/// Download a model checkpoint to the local cache.
///
/// Dispatches to MinIO or HuggingFace based on `model.checkpoint_source`.
/// After download, verifies SHA-256 integrity if a hash is provided.
/// Writes `manifest.json` and `.complete` marker on success.
///
/// Emits `model:download-progress` Tauri events throughout the process.
/// On error or cancellation, cleans up partial downloads.
pub async fn download_model_checkpoint(
    app_handle: &tauri::AppHandle,
    app_data_dir: &Path,
    model: &ModelResponse,
    cancel: CancellationToken,
) -> Result<PathBuf, DownloadError> {
    let dest = model_cache_path(app_data_dir, &model.id);
    let version = model.version.clone().unwrap_or_else(|| "latest".to_string());

    // Check disk space if checkpoint_size_bytes is known
    if let Some(size_bytes) = model.checkpoint_size_bytes {
        let size = size_bytes as u64;
        check_disk_space(app_data_dir, size)?;
    }

    // Create download directory
    std::fs::create_dir_all(&dest)?;

    // Dispatch to source-specific downloader
    let result = match model.checkpoint_source.as_str() {
        "huggingface" | "hf" => {
            download_from_hf(app_handle, &dest, model, &version, cancel.clone()).await
        }
        _ => {
            // Default to MinIO/S3
            download_from_minio(app_handle, &dest, model, &version, cancel.clone()).await
        }
    };

    // Handle errors: clean up partial download
    match result {
        Ok(()) => {}
        Err(DownloadError::Cancelled) => {
            cleanup_partial(&dest);
            emit_progress(app_handle, model, &version, 0, 0, "cancelled", None);
            return Err(DownloadError::Cancelled);
        }
        Err(e) => {
            cleanup_partial(&dest);
            emit_progress(
                app_handle,
                model,
                &version,
                0,
                0,
                "failed",
                Some(e.to_string()),
            );
            return Err(e);
        }
    }

    // Verify SHA-256 if expected hash is provided
    if let Some(ref expected_hash) = model.checkpoint_sha256 {
        emit_progress(app_handle, model, &version, 0, 0, "verifying", None);
        let actual_hash = compute_sha256(&dest).await?;
        if actual_hash != *expected_hash {
            cleanup_partial(&dest);
            let err = DownloadError::IntegrityCheck {
                expected: expected_hash.clone(),
                actual: actual_hash,
            };
            emit_progress(
                app_handle,
                model,
                &version,
                0,
                0,
                "failed",
                Some(err.to_string()),
            );
            return Err(err);
        }
        log::info!(
            "SHA-256 verification passed for model {} ({})",
            model.name,
            expected_hash
        );
    }

    // Calculate total size
    let total_size = dir_size(&dest);

    // Write manifest.json
    let cached = CachedModel {
        model_id: model.id.clone(),
        model_name: model.name.clone(),
        version: version.clone(),
        path: dest.to_string_lossy().to_string(),
        size_bytes: total_size,
        sha256: model.checkpoint_sha256.clone(),
        downloaded_at: chrono::Utc::now().to_rfc3339(),
    };
    let manifest_json = serde_json::to_string_pretty(&cached).unwrap_or_default();
    std::fs::write(dest.join("manifest.json"), manifest_json)?;

    // Write .complete marker
    std::fs::write(dest.join(".complete"), "")?;

    // Emit completion
    emit_progress(
        app_handle,
        model,
        &version,
        total_size,
        total_size,
        "complete",
        None,
    );

    log::info!(
        "Model checkpoint cached: {} v{} ({} bytes) at {}",
        model.name,
        version,
        total_size,
        dest.display()
    );

    Ok(dest)
}

// ---------------------------------------------------------------------------
// MinIO/S3 download
// ---------------------------------------------------------------------------

/// Download model checkpoint files from MinIO/S3.
///
/// If `checkpoint_path` is a key prefix, lists and downloads all objects
/// under it. Emits progress events every 1 MB.
async fn download_from_minio(
    app_handle: &tauri::AppHandle,
    dest: &Path,
    model: &ModelResponse,
    version: &str,
    cancel: CancellationToken,
) -> Result<(), DownloadError> {
    let checkpoint_path = model.checkpoint_path.as_deref().ok_or_else(|| {
        DownloadError::Config("Model has no checkpoint_path for MinIO download".to_string())
    })?;

    let s3_config = S3Config::from_env();
    let client = create_s3_client(&s3_config);

    // List objects under the checkpoint_path prefix
    let mut keys: Vec<(String, i64)> = Vec::new();
    let mut continuation_token: Option<String> = None;

    loop {
        let mut req = client
            .list_objects_v2()
            .bucket(&s3_config.bucket)
            .prefix(checkpoint_path);

        if let Some(ref token) = continuation_token {
            req = req.continuation_token(token);
        }

        let resp = req
            .send()
            .await
            .map_err(|e| DownloadError::S3(format!("list_objects_v2 failed: {e}")))?;

        for obj in resp.contents() {
            if let Some(key) = obj.key() {
                let size = obj.size().unwrap_or(0);
                keys.push((key.to_string(), size));
            }
        }

        if resp.is_truncated() == Some(true) {
            continuation_token = resp.next_continuation_token().map(|s| s.to_string());
        } else {
            break;
        }
    }

    if keys.is_empty() {
        return Err(DownloadError::S3(format!(
            "No objects found under prefix: {}",
            checkpoint_path
        )));
    }

    let total_bytes: u64 = keys.iter().map(|(_, s)| *s as u64).sum();
    let mut downloaded_bytes: u64 = 0;

    for (key, _size) in &keys {
        // Check cancellation before each file
        if cancel.is_cancelled() {
            return Err(DownloadError::Cancelled);
        }

        // Determine local file path: strip prefix from key
        let relative = key
            .strip_prefix(checkpoint_path)
            .unwrap_or(key)
            .trim_start_matches('/');
        let local_path = if relative.is_empty() {
            // Single-file checkpoint: use the key's filename
            let filename = key.rsplit('/').next().unwrap_or("checkpoint");
            dest.join(filename)
        } else {
            dest.join(relative)
        };

        // Create parent directories
        if let Some(parent) = local_path.parent() {
            std::fs::create_dir_all(parent)?;
        }

        // Download the object with streaming body
        let get_resp = client
            .get_object()
            .bucket(&s3_config.bucket)
            .key(key)
            .send()
            .await
            .map_err(|e| DownloadError::S3(format!("get_object failed for {key}: {e}")))?;

        let mut body = get_resp.body;
        let mut file = tokio::fs::File::create(&local_path).await?;
        let mut bytes_since_emit: u64 = 0;

        loop {
            tokio::select! {
                _ = cancel.cancelled() => {
                    return Err(DownloadError::Cancelled);
                }
                chunk = body.next() => {
                    match chunk {
                        Some(Ok(data)) => {
                            use tokio::io::AsyncWriteExt;
                            file.write_all(&data).await?;
                            let len = data.len() as u64;
                            downloaded_bytes += len;
                            bytes_since_emit += len;

                            // Emit progress every PROGRESS_INTERVAL_BYTES
                            if bytes_since_emit >= PROGRESS_INTERVAL_BYTES {
                                emit_progress(
                                    app_handle,
                                    model,
                                    version,
                                    downloaded_bytes,
                                    total_bytes,
                                    "downloading",
                                    None,
                                );
                                bytes_since_emit = 0;
                            }
                        }
                        Some(Err(e)) => {
                            return Err(DownloadError::S3(format!("Stream error: {e}")));
                        }
                        None => break, // EOF
                    }
                }
            }
        }

        // Final progress emit for this file
        emit_progress(
            app_handle,
            model,
            version,
            downloaded_bytes,
            total_bytes,
            "downloading",
            None,
        );
    }

    Ok(())
}

/// Create an S3 client configured for MinIO (path-style addressing).
/// Reuses the same pattern as s3_pusher.rs.
fn create_s3_client(config: &S3Config) -> aws_sdk_s3::Client {
    let credentials = Credentials::new(
        &config.access_key,
        &config.secret_key,
        None,
        None,
        "teleop-model-cache",
    );

    let s3_config = aws_sdk_s3::Config::builder()
        .behavior_version(BehaviorVersion::latest())
        .region(Region::new(config.region.clone()))
        .endpoint_url(&config.endpoint)
        .force_path_style(true)
        .credentials_provider(SharedCredentialsProvider::new(credentials))
        .build();

    aws_sdk_s3::Client::from_conf(s3_config)
}

// ---------------------------------------------------------------------------
// HuggingFace Hub download
// ---------------------------------------------------------------------------

/// Download model checkpoint from HuggingFace Hub via `huggingface-cli`.
///
/// Spawns `huggingface-cli download {repo_id} --local-dir {dest}` as a
/// child process. Parses stderr for tqdm-style progress (best-effort).
/// Kills the child process on cancellation.
async fn download_from_hf(
    app_handle: &tauri::AppHandle,
    dest: &Path,
    model: &ModelResponse,
    version: &str,
    cancel: CancellationToken,
) -> Result<(), DownloadError> {
    let repo_id = model.hf_repo_id.as_deref().ok_or_else(|| {
        DownloadError::Config("Model has no hf_repo_id for HuggingFace download".to_string())
    })?;

    let mut cmd = tokio::process::Command::new("huggingface-cli");
    cmd.arg("download")
        .arg(repo_id)
        .arg("--local-dir")
        .arg(dest);

    if let Some(ref revision) = model.hf_revision {
        cmd.arg("--revision").arg(revision);
    }

    cmd.stdout(std::process::Stdio::piped());
    cmd.stderr(std::process::Stdio::piped());

    let mut child = cmd.spawn().map_err(|e| {
        DownloadError::HuggingFace(format!(
            "Failed to spawn huggingface-cli (is it installed?): {e}"
        ))
    })?;

    let stderr = child
        .stderr
        .take()
        .ok_or_else(|| DownloadError::HuggingFace("Failed to capture stderr".to_string()))?;

    let total_bytes = model.checkpoint_size_bytes.map(|s| s as u64).unwrap_or(0);

    // Read stderr in a background task for progress parsing
    let model_id = model.id.clone();
    let model_name = model.name.clone();
    let version_clone = version.to_string();
    let app_handle_clone = app_handle.clone();

    let stderr_task = tokio::spawn(async move {
        use tokio::io::{AsyncBufReadExt, BufReader};
        let reader = BufReader::new(stderr);
        let mut lines = reader.lines();

        while let Ok(Some(line)) = lines.next_line().await {
            // Best-effort tqdm progress parsing: look for patterns like "50%|...| 500M/1.0G"
            if let Some(pct) = parse_tqdm_percent(&line) {
                let downloaded = if total_bytes > 0 {
                    (total_bytes as f64 * pct / 100.0) as u64
                } else {
                    0
                };
                let progress = DownloadProgress {
                    model_id: model_id.clone(),
                    model_name: model_name.clone(),
                    model_version: version_clone.clone(),
                    downloaded_bytes: downloaded,
                    total_bytes,
                    status: "downloading".to_string(),
                    error_message: None,
                };
                let _ = app_handle_clone.emit(DOWNLOAD_PROGRESS_EVENT, &progress);
            }
        }
    });

    // Wait for completion or cancellation
    tokio::select! {
        _ = cancel.cancelled() => {
            // Kill the child process
            child.kill().await.ok();
            child.wait().await.ok();
            stderr_task.abort();
            return Err(DownloadError::Cancelled);
        }
        status = child.wait() => {
            stderr_task.abort();
            let status = status.map_err(|e| {
                DownloadError::HuggingFace(format!("Failed to wait for huggingface-cli: {e}"))
            })?;
            if !status.success() {
                let code = status.code().unwrap_or(-1);
                return Err(DownloadError::HuggingFace(format!(
                    "huggingface-cli exited with code {code}"
                )));
            }
        }
    }

    Ok(())
}

/// Best-effort parsing of tqdm-style progress percentage from a line.
/// Looks for patterns like `50%|`, returns the percentage as f64.
fn parse_tqdm_percent(line: &str) -> Option<f64> {
    // Pattern: " 50%|" or "100%|"
    let pct_pos = line.find('%')?;
    // Walk backwards from '%' to find the number start
    let before = &line[..pct_pos];
    let num_start = before.rfind(|c: char| !c.is_ascii_digit() && c != '.')?;
    let num_str = before[num_start + 1..].trim();
    num_str.parse::<f64>().ok()
}

// ---------------------------------------------------------------------------
// SHA-256 verification
// ---------------------------------------------------------------------------

/// Compute SHA-256 of the model checkpoint.
///
/// For directory checkpoints: hashes the largest `.safetensors` or `.bin`
/// file. For single-file checkpoints: hashes the file directly.
async fn compute_sha256(path: &Path) -> Result<String, DownloadError> {
    let path = path.to_owned();
    let hash = tokio::task::spawn_blocking(move || -> Result<String, std::io::Error> {
        // Find the file to hash
        let target = find_hashable_file(&path);
        let target = target.as_deref().unwrap_or(&path);

        if !target.is_file() {
            return Err(std::io::Error::new(
                std::io::ErrorKind::NotFound,
                format!("No hashable file found in {}", path.display()),
            ));
        }

        use std::io::Read;
        let mut file = std::fs::File::open(target)?;
        let mut hasher = Sha256::new();
        let mut buf = [0u8; 65536]; // 64 KB buffer for large model files
        loop {
            let n = file.read(&mut buf)?;
            if n == 0 {
                break;
            }
            hasher.update(&buf[..n]);
        }
        Ok(hex::encode(hasher.finalize()))
    })
    .await
    .map_err(|e| DownloadError::Io(std::io::Error::new(std::io::ErrorKind::Other, e)))??;

    Ok(hash)
}

/// Find the primary hashable file in a model directory.
///
/// Looks for the largest `.safetensors` or `.bin` file. If none found,
/// returns the largest file in the directory (excluding `.complete` and
/// `manifest.json`).
fn find_hashable_file(dir: &Path) -> Option<PathBuf> {
    if dir.is_file() {
        return Some(dir.to_owned());
    }

    let mut best: Option<(PathBuf, u64)> = None;
    let mut fallback: Option<(PathBuf, u64)> = None;

    for entry in walkdir::WalkDir::new(dir)
        .min_depth(1)
        .into_iter()
        .filter_map(|e| e.ok())
    {
        if !entry.file_type().is_file() {
            continue;
        }
        let name = entry.file_name().to_string_lossy();
        // Skip marker files
        if name == ".complete" || name == "manifest.json" {
            continue;
        }
        let size = entry.metadata().map(|m| m.len()).unwrap_or(0);

        // Prefer .safetensors and .bin files
        if name.ends_with(".safetensors") || name.ends_with(".bin") {
            if best.as_ref().map_or(true, |(_, s)| size > *s) {
                best = Some((entry.into_path(), size));
            }
        } else if fallback.as_ref().map_or(true, |(_, s)| size > *s) {
            fallback = Some((entry.into_path(), size));
        }
    }

    best.or(fallback).map(|(p, _)| p)
}

// ---------------------------------------------------------------------------
// Cache management
// ---------------------------------------------------------------------------

/// Get the status of all cached models.
pub fn get_cache_status(app_data_dir: &Path) -> CacheStatus {
    let root = cache_dir(app_data_dir);
    let mut models = Vec::new();
    let mut total_size_bytes: u64 = 0;

    if let Ok(entries) = std::fs::read_dir(&root) {
        for entry in entries.flatten() {
            if !entry.file_type().map(|ft| ft.is_dir()).unwrap_or(false) {
                continue;
            }
            let manifest_path = entry.path().join("manifest.json");
            if let Ok(data) = std::fs::read_to_string(&manifest_path) {
                if let Ok(cached) = serde_json::from_str::<CachedModel>(&data) {
                    total_size_bytes += cached.size_bytes;
                    models.push(cached);
                }
            }
        }
    }

    CacheStatus {
        models,
        total_size_bytes,
    }
}

/// Remove a specific model from the cache.
pub fn clear_model_from_cache(app_data_dir: &Path, model_id: &str) -> Result<(), std::io::Error> {
    let path = model_cache_path(app_data_dir, model_id);
    if path.exists() {
        std::fs::remove_dir_all(&path)?;
        log::info!("Cleared model cache: {}", path.display());
    }
    Ok(())
}

/// Remove all models from the cache.
pub fn clear_all_cache(app_data_dir: &Path) -> Result<(), std::io::Error> {
    let root = cache_dir(app_data_dir);
    if root.exists() {
        std::fs::remove_dir_all(&root)?;
        std::fs::create_dir_all(&root)?;
        log::info!("Cleared all model cache");
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/// Check disk space: require `DISK_SPACE_MULTIPLIER * size_bytes` available.
fn check_disk_space(app_data_dir: &Path, size_bytes: u64) -> Result<(), DownloadError> {
    let disks = sysinfo::Disks::new_with_refreshed_list();
    let target = app_data_dir;

    let disk = disks
        .iter()
        .filter(|d| target.starts_with(d.mount_point()))
        .max_by_key(|d| d.mount_point().as_os_str().len());

    if let Some(disk) = disk {
        let available = disk.available_space();
        let required = size_bytes * DISK_SPACE_MULTIPLIER;
        if available < required {
            return Err(DownloadError::InsufficientDisk {
                need_mb: required / (1024 * 1024),
                have_mb: available / (1024 * 1024),
            });
        }
    }
    // If we can't determine disk space, proceed anyway (best-effort)
    Ok(())
}

/// Remove a partial download directory.
fn cleanup_partial(dir: &Path) {
    if dir.exists() {
        if let Err(e) = std::fs::remove_dir_all(dir) {
            log::warn!("Failed to clean up partial download at {}: {e}", dir.display());
        }
    }
}

/// Calculate total size of all files in a directory.
fn dir_size(dir: &Path) -> u64 {
    walkdir::WalkDir::new(dir)
        .into_iter()
        .filter_map(|e| e.ok())
        .filter(|e| e.file_type().is_file())
        .map(|e| e.metadata().map(|m| m.len()).unwrap_or(0))
        .sum()
}

/// Emit a download progress event to the Tauri frontend.
fn emit_progress(
    app_handle: &tauri::AppHandle,
    model: &ModelResponse,
    version: &str,
    downloaded_bytes: u64,
    total_bytes: u64,
    status: &str,
    error_message: Option<String>,
) {
    let progress = DownloadProgress {
        model_id: model.id.clone(),
        model_name: model.name.clone(),
        model_version: version.to_string(),
        downloaded_bytes,
        total_bytes,
        status: status.to_string(),
        error_message,
    };
    let _ = app_handle.emit(DOWNLOAD_PROGRESS_EVENT, &progress);
}
