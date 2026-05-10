//! Task context -- stores the currently selected collection/task for recording.
//!
//! Set when an operator selects a task from the task queue. Cleared when they
//! finish or deselect. Used by recording commands to tag episodes with the
//! correct collection and task metadata.

use serde::{Deserialize, Serialize};

fn default_task_type() -> String {
    "data_collection".to_string()
}

/// Active task context for the current recording session.
#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct TaskContext {
    pub collection_id: String,
    pub task_id: String,
    pub dataset_name: String,
    pub task_description: String,
    pub target_episodes: u32,
    pub completed_episodes: u32,
    pub cameras: Vec<String>,
    pub setup_notes: Option<String>,
    pub objects_list: Option<Vec<String>>,
    pub expected_action_sequence: Option<Vec<String>>,
    #[serde(default = "default_task_type")]
    pub task_type: String,
    #[serde(default)]
    pub model_id: Option<String>,
    #[serde(default)]
    pub eval_criteria: Option<serde_json::Value>,
    #[serde(default)]
    pub target_trials: Option<u32>,
    #[serde(default)]
    pub completed_trials: Option<u32>,
    /// When true, RealSense cameras use pyrealsense2 SDK (raw BGR8 over USB).
    /// When false (default), they use V4L2 with MJPG (hardware-compressed, lower bandwidth).
    #[serde(default)]
    pub use_pyrealsense: bool,
}
