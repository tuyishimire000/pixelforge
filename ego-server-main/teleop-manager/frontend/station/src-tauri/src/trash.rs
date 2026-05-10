//! Recoverable trash and dataset metadata updates for episode deletion.
//!
//! Provides per-dataset `.trash/` directories with manifest files for future
//! restoration, and updates LeRobot metadata (`episodes.jsonl`, `info.json`)
//! after an episode is removed.

use serde::{Deserialize, Serialize};
use std::path::Path;

// ---------------------------------------------------------------------------
// Trash manifest types
// ---------------------------------------------------------------------------

/// Metadata preserved when an episode is trashed, enabling future restoration.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TrashManifest {
    pub episode_id: String,
    pub collection_id: String,
    pub episode_index: u32,
    pub dataset_path: String,
    pub duration_secs: f64,
    pub frame_count: u32,
    pub created_at: String,
    pub trashed_at: String,
    pub files: Vec<TrashedFile>,
}

/// A single file that was moved into the trash directory.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TrashedFile {
    pub original_relative_path: String,
}

// ---------------------------------------------------------------------------
// episodes.jsonl entry (mirrors dora recorder EpisodeInfo)
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize)]
struct EpisodeJsonlEntry {
    episode_index: u32,
    tasks: Vec<String>,
    length: u64,
    duration: f64,
    timestamp: String,
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/// Write the trash manifest JSON into the trash episode directory.
pub async fn write_trash_manifest(
    trash_episode_dir: &str,
    manifest: &TrashManifest,
) -> Result<(), String> {
    let manifest_path = format!("{}/trash_manifest.json", trash_episode_dir);
    let json = serde_json::to_string_pretty(manifest)
        .map_err(|e| format!("Failed to serialize trash manifest: {e}"))?;
    tokio::fs::write(&manifest_path, json)
        .await
        .map_err(|e| format!("Failed to write trash manifest: {e}"))?;
    Ok(())
}

/// Update `meta/episodes.jsonl` and `meta/info.json` after deleting an episode.
///
/// - Removes the line matching `deleted_episode_index` from `episodes.jsonl`
/// - Recomputes `total_episodes`, `total_frames`, and `splits.train` in `info.json`
///
/// Both writes use write-to-temp-then-rename for atomicity.
pub async fn update_dataset_metadata_after_deletion(
    resolved_dataset: &str,
    deleted_episode_index: u32,
) -> Result<(), String> {
    let meta_dir = format!("{}/meta", resolved_dataset);

    // --- episodes.jsonl ---
    let episodes_path = format!("{}/episodes.jsonl", meta_dir);
    let remaining_episodes = if Path::new(&episodes_path).exists() {
        let content = tokio::fs::read_to_string(&episodes_path)
            .await
            .map_err(|e| format!("Failed to read episodes.jsonl: {e}"))?;

        let mut remaining: Vec<EpisodeJsonlEntry> = Vec::new();
        for line in content.lines() {
            let trimmed = line.trim();
            if trimmed.is_empty() {
                continue;
            }
            match serde_json::from_str::<EpisodeJsonlEntry>(trimmed) {
                Ok(entry) => {
                    if entry.episode_index != deleted_episode_index {
                        remaining.push(entry);
                    }
                }
                Err(e) => {
                    log::warn!("Skipping malformed episodes.jsonl line: {e}");
                }
            }
        }

        // Write remaining lines via temp file + rename
        let tmp_path = format!("{}.tmp", episodes_path);
        let mut lines = String::new();
        for entry in &remaining {
            let json = serde_json::to_string(entry)
                .map_err(|e| format!("Failed to serialize episode entry: {e}"))?;
            lines.push_str(&json);
            lines.push('\n');
        }
        tokio::fs::write(&tmp_path, &lines)
            .await
            .map_err(|e| format!("Failed to write episodes.jsonl temp: {e}"))?;
        tokio::fs::rename(&tmp_path, &episodes_path)
            .await
            .map_err(|e| format!("Failed to rename episodes.jsonl temp: {e}"))?;

        remaining
    } else {
        Vec::new()
    };

    // --- info.json ---
    let info_path = format!("{}/info.json", meta_dir);
    if Path::new(&info_path).exists() {
        let content = tokio::fs::read_to_string(&info_path)
            .await
            .map_err(|e| format!("Failed to read info.json: {e}"))?;

        let mut info: serde_json::Value = serde_json::from_str(&content)
            .map_err(|e| format!("Failed to parse info.json: {e}"))?;

        // Compute totals from remaining episodes
        let total_episodes = remaining_episodes.len() as u64;
        let total_frames: u64 = remaining_episodes.iter().map(|e| e.length).sum();

        // Compute splits.train range: 0:{max_remaining_index + 1}
        let max_index = remaining_episodes
            .iter()
            .map(|e| e.episode_index)
            .max()
            .unwrap_or(0);
        let train_range = if remaining_episodes.is_empty() {
            "0:0".to_string()
        } else {
            format!("0:{}", max_index + 1)
        };

        // Update fields in the JSON value (preserves all other fields)
        info["total_episodes"] = serde_json::json!(total_episodes);
        info["total_frames"] = serde_json::json!(total_frames);
        if let Some(splits) = info.get_mut("splits") {
            splits["train"] = serde_json::json!(train_range);
        }

        // Write via temp file + rename
        let tmp_path = format!("{}.tmp", info_path);
        let pretty = serde_json::to_string_pretty(&info)
            .map_err(|e| format!("Failed to serialize info.json: {e}"))?;
        tokio::fs::write(&tmp_path, &pretty)
            .await
            .map_err(|e| format!("Failed to write info.json temp: {e}"))?;
        tokio::fs::rename(&tmp_path, &info_path)
            .await
            .map_err(|e| format!("Failed to rename info.json temp: {e}"))?;
    }

    Ok(())
}
