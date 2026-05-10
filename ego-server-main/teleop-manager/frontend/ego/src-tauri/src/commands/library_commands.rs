use crate::library::{
    extract_dataset, scan_egorec_files, EgorecListItem, FileDetailResponse,
    FilesResponse, WatcherCommand,
};
use crate::state::AppState;
use serde::{Deserialize, Serialize};
use std::path::PathBuf;
use std::sync::Arc;
use tauri::{Emitter, State};

#[tauri::command]
pub async fn discover_files(
    dir: String,
    state: State<'_, Arc<AppState>>,
) -> Result<FilesResponse, String> {
    let dir_path = std::path::PathBuf::from(&dir);
    if !dir_path.is_dir() {
        return Err(format!("Not a directory: {}", dir));
    }

    // Scan in blocking task BEFORE touching the index.
    // This avoids a race where the index is cleared but the scan hasn't completed yet.
    let entries =
        tokio::task::spawn_blocking(move || scan_egorec_files(&dir_path))
            .await
            .map_err(|e| format!("Task error: {}", e))?;

    // Build items and new index from scan results, then swap atomically
    let mut items = Vec::new();
    let mut new_index = std::collections::HashMap::new();

    for entry in entries {
        let list_item = EgorecListItem {
            name: entry.name.clone(),
            dataset: extract_dataset(&entry.name),
            session_name: entry.metadata.session_name.clone(),
            rgb_codec: entry.metadata.rgb_codec,
            color_width: entry.metadata.color_width,
            color_height: entry.metadata.color_height,
            fps: entry.metadata.fps,
            total_frames: entry.metadata.total_frames,
            duration_s: entry.metadata.duration_s,
            size_bytes: entry.size_bytes,
            conversion_status: entry.conversion_status,
            has_imu: entry.metadata.has_imu,
        };
        new_index.insert(entry.name.clone(), entry);
        items.push(list_item);
    }

    // Atomic swap — index is never empty during the scan
    *state.file_index.write() = new_index;

    items.sort_by(|a, b| a.name.cmp(&b.name));

    Ok(FilesResponse { dir, files: items })
}

#[tauri::command]
pub fn get_file_metadata(
    file_name: String,
    state: State<'_, Arc<AppState>>,
) -> Result<FileDetailResponse, String> {
    let index = state.file_index.read();
    let entry = index
        .get(&file_name)
        .ok_or_else(|| format!("File not found: {}", file_name))?;
    Ok(FileDetailResponse {
        name: entry.name.clone(),
        metadata: entry.metadata.clone(),
        size_bytes: entry.size_bytes,
        conversion_status: entry.conversion_status,
    })
}

#[tauri::command]
pub fn get_video_server_port(state: State<'_, Arc<AppState>>) -> Option<u16> {
    *state.video_server_port.read()
}

#[tauri::command]
pub fn get_stream_url(
    file_name: String,
    state: State<'_, Arc<AppState>>,
) -> Result<String, String> {
    let port = state
        .video_server_port
        .read()
        .ok_or("Video server not running")?;
    let encoded = urlencoding::encode(&file_name);
    Ok(format!("http://localhost:{}/stream/{}", port, encoded))
}

#[tauri::command]
pub async fn watch_directory(
    dir: String,
    state: State<'_, Arc<AppState>>,
) -> Result<(), String> {
    let path = PathBuf::from(&dir);
    if !path.is_dir() {
        return Err(format!("Not a directory: {}", dir));
    }

    let tx = state.watcher_cmd_tx.lock().await;
    if let Some(ref tx) = *tx {
        tx.send(WatcherCommand::Watch(path))
            .await
            .map_err(|_| "Watcher task not running".to_string())?;
    }

    Ok(())
}

#[tauri::command]
pub fn get_watched_dir(state: State<'_, Arc<AppState>>) -> Option<String> {
    state.watched_dir.read().clone()
}

#[tauri::command]
pub async fn delete_library_file(
    file_name: String,
    state: State<'_, Arc<AppState>>,
) -> Result<(), String> {
    let file_path = {
        let index = state.file_index.read();
        let entry = index
            .get(&file_name)
            .ok_or_else(|| format!("File not in index: {}", file_name))?;
        entry.path.clone()
    };

    if !file_path.exists() {
        // Remove from index even if file is already gone
        state.file_index.write().remove(&file_name);
        return Err(format!("File not found on disk: {}", file_path.display()));
    }

    tokio::fs::remove_file(&file_path)
        .await
        .map_err(|e| format!("Failed to delete {}: {}", file_path.display(), e))?;

    state.file_index.write().remove(&file_name);
    // Evict from MP4 cache if present
    state.mp4_cache.write().remove(&file_name);

    log::info!("Deleted library file: {}", file_path.display());
    Ok(())
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BulkDeleteResult {
    pub deleted: Vec<String>,
    pub failed: Vec<BulkDeleteError>,
    pub total_bytes_freed: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct BulkDeleteError {
    pub filename: String,
    pub error: String,
}

/// Delete multiple library files in a single operation. Processes files one-by-one
/// so partial failures don't abort the entire batch. Returns detailed results.
#[tauri::command]
pub async fn bulk_delete_files(
    file_names: Vec<String>,
    state: State<'_, Arc<AppState>>,
    app_handle: tauri::AppHandle,
) -> Result<BulkDeleteResult, String> {
    if file_names.is_empty() {
        return Ok(BulkDeleteResult {
            deleted: Vec::new(),
            failed: Vec::new(),
            total_bytes_freed: 0,
        });
    }

    // Collect paths and sizes from the index before entering the blocking task.
    // We snapshot first so we don't hold the lock during deletion.
    let mut file_infos: Vec<(String, PathBuf, u64)> = Vec::new();
    {
        let index = state.file_index.read();
        for name in &file_names {
            if let Some(entry) = index.get(name) {
                file_infos.push((name.clone(), entry.path.clone(), entry.size_bytes));
            } else {
                // Not in index — try to resolve from output dir
                file_infos.push((name.clone(), PathBuf::new(), 0));
            }
        }
    }

    // Delete files in a blocking task to avoid blocking the async runtime
    let results = tokio::task::spawn_blocking(move || {
        let mut deleted = Vec::new();
        let mut failed = Vec::new();
        let mut total_bytes_freed: u64 = 0;

        for (name, path, size) in &file_infos {
            if path.as_os_str().is_empty() {
                failed.push(BulkDeleteError {
                    filename: name.clone(),
                    error: "File not in index".to_string(),
                });
                continue;
            }
            if !path.exists() {
                // File already gone — count as deleted, will clean up index
                deleted.push((name.clone(), *size));
                continue;
            }
            match std::fs::remove_file(path) {
                Ok(()) => {
                    deleted.push((name.clone(), *size));
                    total_bytes_freed = total_bytes_freed.saturating_add(*size);
                }
                Err(e) => {
                    failed.push(BulkDeleteError {
                        filename: name.clone(),
                        error: format!("{}", e),
                    });
                }
            }
        }

        (deleted, failed, total_bytes_freed)
    })
    .await
    .map_err(|e| format!("Task error: {}", e))?;

    let (deleted, failed, total_bytes_freed) = results;

    // Clean up caches and emit events for each deleted file
    {
        let mut index = state.file_index.write();
        let mut cache = state.mp4_cache.write();
        for (name, _) in &deleted {
            index.remove(name);
            cache.remove(name);
        }
    }

    for (name, _) in &deleted {
        let _ = app_handle.emit("library:file-removed", name);
    }

    let deleted_names: Vec<String> = deleted.into_iter().map(|(name, _)| name).collect();
    log::info!(
        "Bulk delete: {} deleted, {} failed, {:.1} MB freed",
        deleted_names.len(),
        failed.len(),
        total_bytes_freed as f64 / (1024.0 * 1024.0),
    );

    Ok(BulkDeleteResult {
        deleted: deleted_names,
        failed,
        total_bytes_freed,
    })
}
