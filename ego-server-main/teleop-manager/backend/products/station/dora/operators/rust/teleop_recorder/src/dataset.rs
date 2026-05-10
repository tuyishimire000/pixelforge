//! Dataset Manager
//!
//! Manages LeRobot v2.1 dataset metadata files.

use std::collections::HashMap;
use std::fs::{self, File, OpenOptions};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};

use chrono::Utc;
use serde::{Deserialize, Serialize};
use tracing::debug;

use crate::RecorderError;

/// Dataset info.json structure
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DatasetInfo {
    pub codebase_version: String,
    pub robot_type: String,
    pub bimanual: bool,
    pub fps: u32,
    pub state_dim: usize,
    pub action_dim: usize,
    pub encoding: EncodingInfo,
    pub features: serde_json::Value,
    pub splits: Splits,
    pub data_path: String,
    pub video_path: String,
    pub total_episodes: u32,
    pub total_frames: u64,
    pub total_chunks: u32,
    pub total_tasks: u32,
    pub total_videos: u32,
    pub chunks_size: u32,
    pub task: String,
    pub cameras: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EncodingInfo {
    pub vcodec: String,
    pub pix_fmt: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Splits {
    pub train: String,
}

/// Episode metadata for episodes.jsonl
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EpisodeInfo {
    pub episode_index: u32,
    pub tasks: Vec<String>,
    pub length: u64,
    pub duration: f64,
    pub timestamp: String,
}

/// Task metadata for tasks.jsonl
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TaskInfo {
    pub task_index: u32,
    pub task: String,
}

/// Per-episode statistics for episodes_stats.jsonl
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EpisodeStats {
    pub episode_index: u32,
    pub stats: serde_json::Value,
}

/// Manages dataset metadata
pub struct DatasetManager {
    dataset_path: PathBuf,
    camera_names: Vec<String>,
    fps: u32,
    state_dim: usize,
    action_dim: usize,
    task_description: String,
    bimanual: bool,
    camera_resolutions: HashMap<String, (u32, u32)>,
}

impl DatasetManager {
    /// Create a new dataset manager
    pub fn new(
        dataset_path: &Path,
        camera_names: &[String],
        fps: u32,
        state_dim: usize,
        action_dim: usize,
        task_description: &str,
        bimanual: bool,
        camera_resolutions: Option<HashMap<String, (u32, u32)>>,
    ) -> Result<Self, RecorderError> {
        // Ensure directories exist
        let meta_dir = dataset_path.join("meta");
        let data_dir = dataset_path.join("data").join("chunk-000");

        fs::create_dir_all(&meta_dir)?;
        fs::create_dir_all(&data_dir)?;

        // Create video directories with dot-separated feature names (LeRobot v2.1)
        for camera in camera_names {
            let video_dir = dataset_path
                .join("videos")
                .join("chunk-000")
                .join(format!("observation.images.{}", camera));
            fs::create_dir_all(video_dir)?;
        }

        Ok(Self {
            dataset_path: dataset_path.to_path_buf(),
            camera_names: camera_names.to_vec(),
            fps,
            state_dim,
            action_dim,
            task_description: task_description.to_string(),
            bimanual,
            camera_resolutions: camera_resolutions.unwrap_or_default(),
        })
    }

    /// Get the next episode index
    pub fn get_next_episode_index(&self) -> Result<u32, RecorderError> {
        let max_index = self.get_max_episode_index()?;
        Ok(if max_index < 0 { 0 } else { (max_index + 1) as u32 })
    }

    /// Get the maximum episode index from existing parquet files, or -1 if none exist.
    fn get_max_episode_index(&self) -> Result<i64, RecorderError> {
        let data_dir = self.dataset_path.join("data").join("chunk-000");

        if !data_dir.exists() {
            return Ok(-1);
        }

        let mut max_index = -1i64;

        for entry in fs::read_dir(&data_dir)? {
            let entry = entry?;
            let name = entry.file_name();
            let name_str = name.to_string_lossy();

            if name_str.starts_with("episode_") && name_str.ends_with(".parquet") {
                // Parse episode_NNNNNN.parquet
                if let Some(index_str) = name_str
                    .strip_prefix("episode_")
                    .and_then(|s| s.strip_suffix(".parquet"))
                {
                    if let Ok(index) = index_str.parse::<i64>() {
                        max_index = max_index.max(index);
                    }
                }
            }
        }

        Ok(max_index)
    }

    /// Count the number of parquet episode files in data/chunk-000/.
    fn count_episode_parquets(&self) -> u32 {
        let data_dir = self.dataset_path.join("data").join("chunk-000");
        if !data_dir.exists() {
            return 0;
        }
        fs::read_dir(&data_dir)
            .map(|rd| {
                rd.filter_map(|e| e.ok())
                    .filter(|e| {
                        e.path()
                            .extension()
                            .map_or(false, |ext| ext == "parquet")
                    })
                    .count() as u32
            })
            .unwrap_or(0)
    }

    /// Get the total number of frames across all episodes from episodes.jsonl.
    /// Deduplicates by episode_index (last entry wins) so append-only writes
    /// are safe under concurrent finalization.
    pub fn get_total_frames(&self) -> u64 {
        Self::read_episodes_deduped(&self.dataset_path)
            .iter()
            .map(|ep| ep.length)
            .sum()
    }

    /// Read episodes.jsonl with deduplication (last entry per episode_index wins).
    /// This makes append-only writes safe: concurrent finalization threads can
    /// both append without read-modify-write races, and duplicates from
    /// delete+re-record are resolved by keeping the last entry.
    fn read_episodes_deduped(dataset_path: &Path) -> Vec<EpisodeInfo> {
        let episodes_path = dataset_path.join("meta").join("episodes.jsonl");
        if !episodes_path.exists() {
            return Vec::new();
        }
        let file = match File::open(&episodes_path) {
            Ok(f) => f,
            Err(_) => return Vec::new(),
        };
        // Use a map to dedup: last entry for each episode_index wins
        let mut map: HashMap<u32, EpisodeInfo> = HashMap::new();
        for line in BufReader::new(file).lines() {
            if let Ok(line) = line {
                if let Ok(ep) = serde_json::from_str::<EpisodeInfo>(&line) {
                    map.insert(ep.episode_index, ep);
                }
            }
        }
        let mut entries: Vec<_> = map.into_values().collect();
        entries.sort_by_key(|e| e.episode_index);
        entries
    }

    /// Look up or create the task in tasks.jsonl and return its task_index.
    pub fn get_or_create_task_index(&self) -> Result<u32, RecorderError> {
        let tasks_path = self.dataset_path.join("meta").join("tasks.jsonl");

        // Read existing tasks
        let mut existing_tasks: Vec<TaskInfo> = Vec::new();
        if tasks_path.exists() {
            let file = File::open(&tasks_path)?;
            let reader = BufReader::new(file);

            for line in reader.lines() {
                let line = line?;
                if !line.trim().is_empty() {
                    if let Ok(task) = serde_json::from_str(&line) {
                        existing_tasks.push(task);
                    }
                }
            }
        }

        // Check if task already exists
        if let Some(task) = existing_tasks
            .iter()
            .find(|t| t.task == self.task_description)
        {
            return Ok(task.task_index);
        }

        // Create new task
        let task_index = existing_tasks.len() as u32;
        let task_info = TaskInfo {
            task_index,
            task: self.task_description.clone(),
        };

        let mut file = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&tasks_path)?;

        let json = serde_json::to_string(&task_info)
            .map_err(|e| RecorderError::Config(format!("Failed to serialize task: {}", e)))?;

        writeln!(file, "{}", json)?;

        Ok(task_index)
    }

    /// Count total tasks in tasks.jsonl
    fn count_tasks(&self) -> u32 {
        let tasks_path = self.dataset_path.join("meta").join("tasks.jsonl");
        if !tasks_path.exists() {
            return 0;
        }
        let file = match File::open(&tasks_path) {
            Ok(f) => f,
            Err(_) => return 0,
        };
        BufReader::new(file)
            .lines()
            .filter_map(|l| l.ok())
            .filter(|l| !l.trim().is_empty())
            .count() as u32
    }

    /// Add an episode and update metadata
    pub fn add_episode(
        &mut self,
        episode_index: u32,
        frame_count: u64,
        duration: f64,
        state_stats: &serde_json::Value,
        action_stats: &serde_json::Value,
    ) -> Result<(), RecorderError> {
        // Append episode entry (atomic, concurrent-safe)
        self.append_episode_jsonl(episode_index, frame_count, duration)?;

        // Compact after append to resolve any duplicates from re-records.
        // Uses a per-episode temp file so concurrent compactions are harmless.
        self.compact_episodes_jsonl(episode_index)?;

        // Derive info.json totals from the compacted episodes.jsonl
        self.update_info_json(episode_index)?;

        // Update tasks.jsonl (idempotent)
        self.update_tasks_jsonl()?;

        // Append episode statistics (atomic, concurrent-safe)
        self.write_episode_stats(episode_index, state_stats, action_stats)?;

        debug!(
            "Updated dataset metadata for episode {} ({} frames, {:.2}s)",
            episode_index, frame_count, duration
        );

        Ok(())
    }

    /// Update or create info.json
    fn update_info_json(
        &self,
        episode_index: u32,
    ) -> Result<(), RecorderError> {
        let info_path = self.dataset_path.join("meta").join("info.json");

        let mut info = if info_path.exists() {
            let file = File::open(&info_path)?;
            let reader = BufReader::new(file);
            serde_json::from_reader(reader)
                .map_err(|e| RecorderError::Config(format!("Failed to parse info.json: {}", e)))?
        } else {
            self.create_default_info()
        };

        // Derive totals from episodes.jsonl (single source of truth)
        info.total_episodes = self.count_episode_parquets();
        info.total_frames = self.get_total_frames();
        info.total_tasks = self.count_tasks();
        info.total_videos = info.total_episodes * self.camera_names.len() as u32;

        // Use max index + 1 for the split range (covers all existing indices)
        let max_index = self.get_max_episode_index().unwrap_or(episode_index as i64);
        info.splits.train = format!("0:{}", max_index + 1);

        // Write back
        let file = File::create(&info_path)?;
        serde_json::to_writer_pretty(file, &info)
            .map_err(|e| RecorderError::Config(format!("Failed to write info.json: {}", e)))?;

        Ok(())
    }

    /// Create default info.json structure
    fn create_default_info(&self) -> DatasetInfo {
        let robot_type = if self.bimanual {
            "i2rt_yam_pro_bimanual"
        } else {
            "i2rt_yam_pro"
        };

        let features = self.build_features_schema();

        DatasetInfo {
            codebase_version: "v2.1".to_string(),
            robot_type: robot_type.to_string(),
            bimanual: self.bimanual,
            fps: self.fps,
            state_dim: self.state_dim,
            action_dim: self.action_dim,
            encoding: EncodingInfo {
                vcodec: "libx264".to_string(),
                pix_fmt: "yuv420p".to_string(),
            },
            features,
            splits: Splits {
                train: "0:1".to_string(),
            },
            data_path: "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet"
                .to_string(),
            video_path:
                "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4"
                    .to_string(),
            total_episodes: 1,
            total_frames: 0,
            total_chunks: 1,
            total_tasks: 1,
            total_videos: 0,
            chunks_size: 1000,
            task: self.task_description.clone(),
            cameras: self.camera_names.clone(),
        }
    }

    /// Build motor names for the features schema.
    ///
    /// Single-arm 7-DOF: `["joint_0", ..., "joint_5", "gripper"]`
    /// Bimanual 14-DOF: `["left_joint_0", ..., "left_gripper", "right_joint_0", ..., "right_gripper"]`
    fn build_motor_names(&self) -> Vec<String> {
        let arm_joints = self.state_dim / if self.bimanual { 2 } else { 1 };
        let build_arm = |prefix: &str| -> Vec<String> {
            (0..arm_joints)
                .map(|i| {
                    if i == arm_joints - 1 {
                        format!("{}gripper", prefix)
                    } else {
                        format!("{}joint_{}", prefix, i)
                    }
                })
                .collect()
        };

        if self.bimanual {
            let mut names = build_arm("left_");
            names.extend(build_arm("right_"));
            names
        } else {
            build_arm("")
        }
    }

    /// Build features schema for LeRobot v2.1
    fn build_features_schema(&self) -> serde_json::Value {
        let mut features = serde_json::Map::new();

        // Standard columns
        features.insert(
            "timestamp".to_string(),
            serde_json::json!({"dtype": "float32", "shape": [1]}),
        );
        features.insert(
            "frame_index".to_string(),
            serde_json::json!({"dtype": "int64", "shape": [1]}),
        );
        features.insert(
            "episode_index".to_string(),
            serde_json::json!({"dtype": "int64", "shape": [1]}),
        );
        features.insert(
            "index".to_string(),
            serde_json::json!({"dtype": "int64", "shape": [1]}),
        );
        features.insert(
            "task_index".to_string(),
            serde_json::json!({"dtype": "int64", "shape": [1]}),
        );
        features.insert(
            "next.done".to_string(),
            serde_json::json!({"dtype": "bool", "shape": [1]}),
        );

        // State and action as list features with motor names
        let motor_names = self.build_motor_names();
        features.insert(
            "observation.state".to_string(),
            serde_json::json!({
                "dtype": "float32",
                "shape": [self.state_dim],
                "names": {"motors": motor_names}
            }),
        );
        features.insert(
            "action".to_string(),
            serde_json::json!({
                "dtype": "float32",
                "shape": [self.action_dim],
                "names": {"motors": motor_names}
            }),
        );

        // Camera features with dynamic resolution
        for camera_name in &self.camera_names {
            let (height, width) = self
                .camera_resolutions
                .get(camera_name)
                .copied()
                .unwrap_or((480, 640));

            features.insert(
                format!("observation.images.{}", camera_name),
                serde_json::json!({
                    "dtype": "video",
                    "shape": [height, width, 3],
                    "names": ["height", "width", "channels"],
                    "video_info": {
                        "video.fps": self.fps as f64,
                        "video.codec": "h264",
                        "video.pix_fmt": "yuv420p",
                        "video.is_depth_map": false,
                        "has_audio": false
                    }
                }),
            );
        }

        serde_json::Value::Object(features)
    }

    /// Write episode info to episodes.jsonl.
    ///
    /// Uses atomic append (O_APPEND) instead of read-modify-write so concurrent
    /// finalization threads never race. Duplicates from delete+re-record are
    /// resolved at read time (last entry per episode_index wins).
    /// Single JSON lines are well under PIPE_BUF (4096), so append is atomic.
    fn append_episode_jsonl(
        &self,
        episode_index: u32,
        frame_count: u64,
        duration: f64,
    ) -> Result<(), RecorderError> {
        let episodes_path = self.dataset_path.join("meta").join("episodes.jsonl");

        let episode_info = EpisodeInfo {
            episode_index,
            tasks: vec![self.task_description.clone()],
            length: frame_count,
            duration,
            timestamp: Utc::now().to_rfc3339(),
        };

        let json = serde_json::to_string(&episode_info)
            .map_err(|e| RecorderError::Config(format!("Failed to serialize episode: {}", e)))?;

        // Atomic append — no read-modify-write, no temp files, no races.
        let mut file = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&episodes_path)?;
        writeln!(file, "{}", json)?;

        Ok(())
    }

    /// Compact episodes.jsonl by deduplicating entries (last entry per episode_index wins).
    /// Called after append to keep the file tidy. Uses temp+rename with a
    /// per-episode temp name to avoid collisions.
    fn compact_episodes_jsonl(&self, episode_index: u32) -> Result<(), RecorderError> {
        let episodes_path = self.dataset_path.join("meta").join("episodes.jsonl");
        let entries = Self::read_episodes_deduped(&self.dataset_path);

        let tmp_path = episodes_path.with_extension(format!("jsonl.compact.{}", episode_index));
        {
            let mut file = File::create(&tmp_path)?;
            for entry in &entries {
                let json = serde_json::to_string(entry).map_err(|e| {
                    RecorderError::Config(format!("Failed to serialize episode: {}", e))
                })?;
                writeln!(file, "{}", json)?;
            }
        }
        // Rename may clobber a concurrent compaction, but that's harmless —
        // both produce the same deduplicated content (modulo ordering of
        // concurrently-appended entries, which are both present).
        fs::rename(&tmp_path, &episodes_path)?;

        Ok(())
    }

    /// Update tasks.jsonl with the task description
    fn update_tasks_jsonl(&self) -> Result<(), RecorderError> {
        // Reuse the get_or_create method which is idempotent
        self.get_or_create_task_index()?;
        Ok(())
    }

    /// Write pre-computed per-episode statistics to episodes_stats.jsonl.
    ///
    /// Uses atomic append (same strategy as append_episode_jsonl) so concurrent
    /// finalization threads never race. Duplicates resolved at read time.
    fn write_episode_stats(
        &self,
        episode_index: u32,
        state_stats: &serde_json::Value,
        action_stats: &serde_json::Value,
    ) -> Result<(), RecorderError> {
        let stats_path = self.dataset_path.join("meta").join("episodes_stats.jsonl");

        let mut stats_map = serde_json::Map::new();

        if !state_stats.is_null() && state_stats.as_object().map_or(false, |o| !o.is_empty()) {
            stats_map.insert("observation.state".to_string(), state_stats.clone());
        }

        if !action_stats.is_null() && action_stats.as_object().map_or(false, |o| !o.is_empty()) {
            stats_map.insert("action".to_string(), action_stats.clone());
        }

        let new_entry = EpisodeStats {
            episode_index,
            stats: serde_json::Value::Object(stats_map),
        };

        let json = serde_json::to_string(&new_entry)
            .map_err(|e| RecorderError::Config(format!("Failed to serialize stats: {}", e)))?;

        // Atomic append — no read-modify-write, no races.
        let mut file = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&stats_path)?;
        writeln!(file, "{}", json)?;

        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::tempdir;

    #[test]
    fn test_dataset_manager_creation() {
        let temp_dir = tempdir().unwrap();
        let dataset_path = temp_dir.path().join("test_dataset");

        let manager = DatasetManager::new(
            &dataset_path,
            &["wrist".to_string(), "env1".to_string()],
            30,
            7,
            7,
            "test task",
            false,
            None,
        );

        assert!(manager.is_ok());

        // Check directories were created with dot-separated paths
        assert!(dataset_path.join("meta").exists());
        assert!(dataset_path.join("data").join("chunk-000").exists());
        assert!(dataset_path
            .join("videos")
            .join("chunk-000")
            .join("observation.images.wrist")
            .exists());
        assert!(dataset_path
            .join("videos")
            .join("chunk-000")
            .join("observation.images.env1")
            .exists());
    }

    #[test]
    fn test_get_next_episode_index() {
        let temp_dir = tempdir().unwrap();
        let dataset_path = temp_dir.path().join("test_dataset");

        let manager = DatasetManager::new(
            &dataset_path,
            &["wrist".to_string()],
            30,
            7,
            7,
            "test task",
            false,
            None,
        )
        .unwrap();

        let index = manager.get_next_episode_index().unwrap();
        assert_eq!(index, 0);
    }

    #[test]
    fn test_info_json_templates() {
        let temp_dir = tempdir().unwrap();
        let dataset_path = temp_dir.path().join("test_dataset");

        let manager = DatasetManager::new(
            &dataset_path,
            &["wrist".to_string()],
            30,
            7,
            7,
            "test task",
            false,
            None,
        )
        .unwrap();

        let info = manager.create_default_info();

        // Verify template variable names match LeRobot v2.1
        assert!(info.data_path.contains("episode_chunk"));
        assert!(info.data_path.contains("episode_index"));
        assert!(info.video_path.contains("episode_chunk"));
        assert!(info.video_path.contains("episode_index"));
        assert!(info.video_path.contains("video_key"));
    }

    #[test]
    fn test_info_json_has_required_fields() {
        let temp_dir = tempdir().unwrap();
        let dataset_path = temp_dir.path().join("test_dataset");

        let manager = DatasetManager::new(
            &dataset_path,
            &["wrist".to_string(), "env1".to_string()],
            30,
            7,
            7,
            "test task",
            false,
            None,
        )
        .unwrap();

        let info = manager.create_default_info();

        // Verify total_tasks and total_videos fields exist
        assert_eq!(info.total_tasks, 1);
        assert_eq!(info.total_videos, 0); // No episodes yet

        // Verify features include task_index
        let features = info.features.as_object().unwrap();
        assert!(features.contains_key("task_index"));
    }

    #[test]
    fn test_get_or_create_task_index() {
        let temp_dir = tempdir().unwrap();
        let dataset_path = temp_dir.path().join("test_dataset");

        let manager = DatasetManager::new(
            &dataset_path,
            &["wrist".to_string()],
            30,
            7,
            7,
            "pick up cup",
            false,
            None,
        )
        .unwrap();

        let idx1 = manager.get_or_create_task_index().unwrap();
        assert_eq!(idx1, 0);

        // Same task returns same index
        let idx2 = manager.get_or_create_task_index().unwrap();
        assert_eq!(idx2, 0);
    }

    #[test]
    fn test_episode_stats_written() {
        let temp_dir = tempdir().unwrap();
        let dataset_path = temp_dir.path().join("test_dataset");

        let mut manager = DatasetManager::new(
            &dataset_path,
            &["wrist".to_string()],
            30,
            7,
            7,
            "test task",
            false,
            None,
        )
        .unwrap();

        let state_stats = serde_json::json!({
            "mean": vec![0.2; 7],
            "std": vec![0.1; 7],
            "min": vec![0.1; 7],
            "max": vec![0.3; 7],
            "count": [3]
        });
        let action_stats = serde_json::json!({
            "mean": vec![0.5; 7],
            "std": vec![0.1; 7],
            "min": vec![0.4; 7],
            "max": vec![0.6; 7],
            "count": [3]
        });

        manager
            .add_episode(0, 3, 0.1, &state_stats, &action_stats)
            .unwrap();

        // Check episodes_stats.jsonl was created
        let stats_path = dataset_path.join("meta").join("episodes_stats.jsonl");
        assert!(stats_path.exists());

        let content = fs::read_to_string(&stats_path).unwrap();
        let stats: EpisodeStats = serde_json::from_str(content.trim()).unwrap();
        assert_eq!(stats.episode_index, 0);
        assert!(stats.stats.as_object().unwrap().contains_key("observation.state"));
        assert!(stats.stats.as_object().unwrap().contains_key("action"));
    }

    #[test]
    fn test_bimanual_features_schema() {
        let temp_dir = tempdir().unwrap();
        let dataset_path = temp_dir.path().join("test_dataset");

        let manager = DatasetManager::new(
            &dataset_path,
            &["left_wrist".to_string()],
            30,
            14,
            14,
            "bimanual task",
            true,
            None,
        )
        .unwrap();

        let info = manager.create_default_info();
        let features = info.features.as_object().unwrap();

        // Check motor names on observation.state
        let state_feature = &features["observation.state"];
        let names = state_feature["names"]["motors"].as_array().unwrap();
        assert_eq!(names.len(), 14);

        // Verify left/right prefixes
        assert_eq!(names[0].as_str().unwrap(), "left_joint_0");
        assert_eq!(names[5].as_str().unwrap(), "left_joint_5");
        assert_eq!(names[6].as_str().unwrap(), "left_gripper");
        assert_eq!(names[7].as_str().unwrap(), "right_joint_0");
        assert_eq!(names[12].as_str().unwrap(), "right_joint_5");
        assert_eq!(names[13].as_str().unwrap(), "right_gripper");

        // Same names on action
        let action_feature = &features["action"];
        let action_names = action_feature["names"]["motors"].as_array().unwrap();
        assert_eq!(action_names.len(), 14);
        assert_eq!(action_names[0].as_str().unwrap(), "left_joint_0");
    }

    #[test]
    fn test_single_arm_features_schema() {
        let temp_dir = tempdir().unwrap();
        let dataset_path = temp_dir.path().join("test_dataset");

        let manager = DatasetManager::new(
            &dataset_path,
            &["wrist".to_string()],
            30,
            7,
            7,
            "single arm task",
            false,
            None,
        )
        .unwrap();

        let info = manager.create_default_info();
        let features = info.features.as_object().unwrap();

        let state_feature = &features["observation.state"];
        let names = state_feature["names"]["motors"].as_array().unwrap();
        assert_eq!(names.len(), 7);

        // No left/right prefixes
        assert_eq!(names[0].as_str().unwrap(), "joint_0");
        assert_eq!(names[5].as_str().unwrap(), "joint_5");
        assert_eq!(names[6].as_str().unwrap(), "gripper");
    }

    #[test]
    fn test_camera_resolution_in_features() {
        let temp_dir = tempdir().unwrap();
        let dataset_path = temp_dir.path().join("test_dataset");

        let mut resolutions = HashMap::new();
        resolutions.insert("wrist".to_string(), (720u32, 1280u32));

        let manager = DatasetManager::new(
            &dataset_path,
            &["wrist".to_string()],
            30,
            7,
            7,
            "test task",
            false,
            Some(resolutions),
        )
        .unwrap();

        let info = manager.create_default_info();
        let features = info.features.as_object().unwrap();

        let cam_feature = &features["observation.images.wrist"];
        let shape = cam_feature["shape"].as_array().unwrap();
        assert_eq!(shape[0].as_u64().unwrap(), 720);
        assert_eq!(shape[1].as_u64().unwrap(), 1280);
        assert_eq!(shape[2].as_u64().unwrap(), 3);

        // Verify names field on camera feature
        let cam_names = cam_feature["names"].as_array().unwrap();
        assert_eq!(cam_names.len(), 3);
        assert_eq!(cam_names[0].as_str().unwrap(), "height");
        assert_eq!(cam_names[1].as_str().unwrap(), "width");
        assert_eq!(cam_names[2].as_str().unwrap(), "channels");
    }

    #[test]
    fn test_default_camera_resolution_fallback() {
        let temp_dir = tempdir().unwrap();
        let dataset_path = temp_dir.path().join("test_dataset");

        // No camera_resolutions provided — should fall back to 480x640
        let manager = DatasetManager::new(
            &dataset_path,
            &["wrist".to_string()],
            30,
            7,
            7,
            "test task",
            false,
            None,
        )
        .unwrap();

        let info = manager.create_default_info();
        let features = info.features.as_object().unwrap();

        let cam_feature = &features["observation.images.wrist"];
        let shape = cam_feature["shape"].as_array().unwrap();
        assert_eq!(shape[0].as_u64().unwrap(), 480);
        assert_eq!(shape[1].as_u64().unwrap(), 640);
        assert_eq!(shape[2].as_u64().unwrap(), 3);
    }
}
