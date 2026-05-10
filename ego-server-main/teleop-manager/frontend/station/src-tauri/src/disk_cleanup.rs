//! Background disk cleanup loop.
//!
//! Evicts local episode files after they have been verified in R2 storage.
//! Runs as a long-lived tokio task alongside the upload and deletion loops.
//! Only activates when disk usage exceeds the configured threshold.

use std::sync::Arc;
use std::time::Duration;

use tokio_util::sync::CancellationToken;

use crate::offline_queue;
use crate::s3_pusher::{create_s3_client_pub, S3Config};
use crate::state::AppState;
use crate::storage_config::StorageConfig;

/// How often the cleanup loop checks disk usage (seconds).
const CLEANUP_POLL_INTERVAL_SECS: u64 = 60;

/// Run the disk cleanup background loop.
///
/// Checks disk usage every 60 seconds. When usage exceeds the configured
/// threshold, evicts the oldest verified episodes until usage drops below
/// the target percentage.
pub async fn run_disk_cleanup_loop(
    state: Arc<AppState>,
    cancel: CancellationToken,
) {
    log::info!("Disk cleanup loop started");

    loop {
        tokio::select! {
            _ = cancel.cancelled() => {
                log::info!("Disk cleanup loop cancelled");
                return;
            }
            _ = tokio::time::sleep(Duration::from_secs(CLEANUP_POLL_INTERVAL_SECS)) => {}
        }

        if let Err(e) = run_cleanup_tick(&state).await {
            log::error!("Disk cleanup tick failed: {e}");
        }
    }
}

async fn run_cleanup_tick(state: &AppState) -> Result<(), String> {
    // Load cleanup config
    let config = match StorageConfig::load(&state.app_data_dir) {
        Ok(Some(sc)) => sc,
        Ok(None) => return Ok(()), // No config yet
        Err(e) => return Err(format!("Failed to load storage config: {e}")),
    };

    if !config.auto_cleanup {
        return Ok(());
    }

    // Check disk usage of recording path
    let recording_path = state.recording_path.to_string_lossy().to_string();

    let used_pct = get_disk_used_pct(&recording_path).ok_or("Could not read disk usage")?;

    if used_pct < config.cleanup_threshold_pct as f64 {
        return Ok(());
    }

    log::info!(
        "Disk usage {used_pct:.1}% exceeds threshold {}%, starting cleanup",
        config.cleanup_threshold_pct,
    );

    // Get eligible episodes (completed uploads, older than retention period)
    let conn = state.get_db().map_err(|e| format!("{e}"))?;

    let candidates = offline_queue::get_cleanup_eligible(&conn, config.min_retention_hours)
        .await
        .map_err(|e| format!("Failed to query eligible episodes: {e}"))?;

    if candidates.is_empty() {
        log::info!("Disk cleanup: no eligible episodes to evict");
        return Ok(());
    }

    // Build S3 client for verification HEAD requests
    let s3_config = S3Config::load(Some(&state.app_data_dir));
    let s3_client = create_s3_client_pub(&s3_config);

    let mut cleaned = 0u32;
    for candidate in &candidates {
        // Re-check disk usage — stop if we've freed enough
        if let Some(pct) = get_disk_used_pct(&recording_path) {
            if pct < config.cleanup_target_pct as f64 {
                log::info!(
                    "Disk usage {pct:.1}% below target {}%, stopping cleanup",
                    config.cleanup_target_pct,
                );
                break;
            }
        }

        // Safety: verify the episode exists in R2 before deleting locally
        let parquet_key = format!(
            "{}/data/chunk-000/episode_{:06}.parquet",
            candidate.s3_prefix, candidate.episode_index,
        );
        match s3_client
            .head_object()
            .bucket(&s3_config.bucket)
            .key(&parquet_key)
            .send()
            .await
        {
            Ok(_) => {}
            Err(e) => {
                log::warn!(
                    "Disk cleanup: skipping episode {} — R2 verification failed: {e}",
                    candidate.episode_id,
                );
                continue;
            }
        }

        // Delete local episode files
        let dataset_root = std::path::Path::new(&candidate.dataset_root);
        let ep_idx = candidate.episode_index;

        // Delete parquet
        let parquet_path = dataset_root
            .join("data")
            .join("chunk-000")
            .join(format!("episode_{ep_idx:06}.parquet"));
        if parquet_path.exists() {
            if let Err(e) = std::fs::remove_file(&parquet_path) {
                log::warn!("Disk cleanup: failed to delete {}: {e}", parquet_path.display());
            }
        }

        // Delete video files for all cameras
        let videos_dir = dataset_root.join("videos").join("chunk-000");
        if videos_dir.exists() {
            if let Ok(entries) = std::fs::read_dir(&videos_dir) {
                for entry in entries.flatten() {
                    if entry.path().is_dir() {
                        let video_path =
                            entry.path().join(format!("episode_{ep_idx:06}.mp4"));
                        if video_path.exists() {
                            if let Err(e) = std::fs::remove_file(&video_path) {
                                log::warn!(
                                    "Disk cleanup: failed to delete {}: {e}",
                                    video_path.display(),
                                );
                            }
                        }
                    }
                }
            }
        }

        // Mark as cleaned in the queue DB
        if let Err(e) = offline_queue::mark_cleaned(&conn, &candidate.episode_id).await {
            log::warn!(
                "Disk cleanup: failed to mark episode {} as cleaned: {e}",
                candidate.episode_id,
            );
        }

        cleaned += 1;
        log::info!(
            "Disk cleanup: evicted episode {} (index {}) from {}",
            candidate.episode_id, ep_idx, candidate.dataset_root,
        );
    }

    if cleaned > 0 {
        log::info!("Disk cleanup: evicted {cleaned} episodes total");
    }

    Ok(())
}

/// Get current disk usage percentage for the partition containing `path`.
fn get_disk_used_pct(path: &str) -> Option<f64> {
    let disks = sysinfo::Disks::new_with_refreshed_list();
    let target = std::path::Path::new(path);

    let disk = disks
        .iter()
        .filter(|d| target.starts_with(d.mount_point()))
        .max_by_key(|d| d.mount_point().as_os_str().len())?;

    let total = disk.total_space();
    if total == 0 {
        return None;
    }
    let available = disk.available_space();
    let used = total.saturating_sub(available);
    Some((used as f64 / total as f64) * 100.0)
}
