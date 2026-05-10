//! Serde types matching all 20 Python IPC message types from `teleop_ipc/ipc_protocol.py`.
//!
//! Wire format:
//! - Outbound (client -> server): Newline-delimited JSON
//! - Inbound (server -> client): Length-prefixed (4-byte big-endian u32) JSON

use serde::{Deserialize, Serialize};
use std::time::{SystemTime, UNIX_EPOCH};
use uuid::Uuid;

// ---------------------------------------------------------------------------
// Nested types (used by broadcasts)
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct CameraRecordingStats {
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub frames_pushed: u64,
    #[serde(default)]
    pub frames_written: u64,
    #[serde(default)]
    pub frames_dropped: u64,
    #[serde(default)]
    pub queue_depth: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct RecordingInfo {
    #[serde(default)]
    pub state: String,
    #[serde(default)]
    pub is_recording: bool,
    #[serde(default)]
    pub episode_index: u32,
    #[serde(default)]
    pub dataset_path: String,
    #[serde(default)]
    pub frame_count: u32,
    #[serde(default)]
    pub duration_secs: f64,
    #[serde(default)]
    pub memory_mb: f64,
    #[serde(default)]
    pub state_count: u32,
    #[serde(default)]
    pub action_count: u32,
    #[serde(default)]
    pub encoding_progress: Option<f64>,
    #[serde(default)]
    pub error: Option<String>,
    #[serde(default)]
    pub camera_stats: Vec<CameraRecordingStats>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct ArmInfo {
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub leader_connected: bool,
    #[serde(default)]
    pub follower_connected: bool,
    #[serde(default)]
    pub tracking_error: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct TeleopInfo {
    #[serde(default)]
    pub enabled: bool,
    #[serde(default)]
    pub leader_connected: bool,
    #[serde(default)]
    pub follower_connected: bool,
    #[serde(default)]
    pub tracking_error: f64,
    #[serde(default)]
    pub bimanual: bool,
    #[serde(default)]
    pub arms: Vec<ArmInfo>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CameraFrameItem {
    pub camera: String,
    /// Base64 data URI, e.g. "data:image/jpeg;base64,..."
    pub image: String,
    pub width: u32,
    pub height: u32,
    #[serde(default = "default_fps")]
    pub fps: u32,
}

fn default_fps() -> u32 {
    30
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct RobotStateInfo {
    #[serde(default)]
    pub timestamp_ns: i64,
    #[serde(default)]
    pub position: Vec<f64>,
    #[serde(default)]
    pub velocity: Vec<f64>,
    #[serde(default)]
    pub effort: Vec<f64>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct RobotActionInfo {
    #[serde(default)]
    pub timestamp_ns: i64,
    #[serde(default)]
    pub position: Vec<f64>,
}

// ---------------------------------------------------------------------------
// Inbound message enum (server -> client): length-prefixed JSON
// All 20 message types in a single discriminated union.
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "type")]
pub enum IpcMessage {
    // -- Requests (10) --
    #[serde(rename = "acquire_lease")]
    AcquireLeaseRequest {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        #[serde(default)]
        client_name: Option<String>,
    },

    #[serde(rename = "release_lease")]
    ReleaseLeaseRequest {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
    },

    #[serde(rename = "enable_teleop")]
    EnableTeleopRequest {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        #[serde(default = "default_true")]
        enable: bool,
    },

    #[serde(rename = "emergency_stop")]
    EmergencyStopRequest {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
    },

    #[serde(rename = "start_recording")]
    StartRecordingRequest {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        #[serde(default)]
        dataset_path: String,
        #[serde(default)]
        task: String,
        #[serde(default)]
        cameras: Vec<String>,
        #[serde(default)]
        episode_index: u32,
    },

    #[serde(rename = "stop_recording")]
    StopRecordingRequest {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
    },

    #[serde(rename = "discard_recording")]
    DiscardRecordingRequest {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
    },

    #[serde(rename = "get_status")]
    GetStatusRequest {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
    },

    #[serde(rename = "enable_robot_forwarding")]
    EnableRobotForwardingRequest {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        #[serde(default = "default_true")]
        enable: bool,
    },

    #[serde(rename = "set_control_mode")]
    SetControlModeRequest {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        mode: String,
    },

    // -- Responses (4) --
    #[serde(rename = "lease_granted")]
    LeaseGrantedResponse {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        lease_id: String,
        #[serde(default = "default_ttl")]
        ttl_secs: u32,
    },

    #[serde(rename = "lease_denied")]
    LeaseDeniedResponse {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        #[serde(default)]
        current_holder: Option<String>,
        #[serde(default)]
        reason: String,
    },

    #[serde(rename = "ack")]
    AckResponse {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        command: String,
        #[serde(default = "default_true")]
        success: bool,
        #[serde(default)]
        error: Option<String>,
    },

    #[serde(rename = "error")]
    ErrorResponse {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        code: String,
        #[serde(default)]
        message: String,
    },

    // -- Broadcasts (6) --
    #[serde(rename = "lease_changed")]
    LeaseChangedBroadcast {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        lease_id: String,
        #[serde(default)]
        holder: Option<String>,
    },

    #[serde(rename = "lease_released")]
    LeaseReleasedBroadcast {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        #[serde(default)]
        reason: String,
    },

    #[serde(rename = "control_mode_changed")]
    ControlModeChangedBroadcast {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        mode: String,
        #[serde(default)]
        reason: String,
    },

    #[serde(rename = "status")]
    StatusBroadcast {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        #[serde(default)]
        recording: RecordingInfo,
        #[serde(default)]
        teleop: TeleopInfo,
        #[serde(default)]
        available_cameras: Option<Vec<String>>,
        #[serde(default)]
        timestamp_ns: i64,
        #[serde(default = "default_control_mode")]
        control_mode: String,
        #[serde(default)]
        model_loaded: bool,
        #[serde(default)]
        inference: Option<serde_json::Value>,
        #[serde(default)]
        motor_health: Option<serde_json::Value>,
        #[serde(default)]
        thermal_shutdown: bool,
        #[serde(default)]
        camera_health: Option<serde_json::Value>,
    },

    #[serde(rename = "camera_frames")]
    CameraFramesBroadcast {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        #[serde(default)]
        frames: Vec<CameraFrameItem>,
    },

    #[serde(rename = "robot_frame")]
    RobotFrameBroadcast {
        #[serde(default = "default_version")]
        v: u32,
        #[serde(default)]
        id: Option<String>,
        #[serde(default)]
        ts: i64,
        #[serde(default)]
        state: Option<RobotStateInfo>,
        #[serde(default)]
        action: Option<RobotActionInfo>,
    },
}

// ---------------------------------------------------------------------------
// Outgoing messages (client -> server): newline-delimited JSON
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize)]
#[serde(tag = "type")]
pub enum OutgoingMessage {
    #[serde(rename = "acquire_lease")]
    AcquireLease {
        v: u32,
        id: String,
        ts: i64,
        #[serde(skip_serializing_if = "Option::is_none")]
        client_name: Option<String>,
    },

    #[serde(rename = "release_lease")]
    ReleaseLease { v: u32, id: String, ts: i64 },

    #[serde(rename = "enable_teleop")]
    EnableTeleop {
        v: u32,
        id: String,
        ts: i64,
        enable: bool,
    },

    #[serde(rename = "emergency_stop")]
    EmergencyStop { v: u32, id: String, ts: i64 },

    #[serde(rename = "start_recording")]
    StartRecording {
        v: u32,
        id: String,
        ts: i64,
        dataset_path: String,
        task: String,
        cameras: Vec<String>,
        episode_index: u32,
    },

    #[serde(rename = "stop_recording")]
    StopRecording { v: u32, id: String, ts: i64 },

    #[serde(rename = "discard_recording")]
    DiscardRecording { v: u32, id: String, ts: i64 },

    #[serde(rename = "get_status")]
    GetStatus { v: u32, id: String, ts: i64 },

    #[serde(rename = "enable_robot_forwarding")]
    EnableRobotForwarding {
        v: u32,
        id: String,
        ts: i64,
        enable: bool,
    },

    #[serde(rename = "set_control_mode")]
    SetControlMode {
        v: u32,
        id: String,
        ts: i64,
        mode: String,
    },

    #[serde(rename = "set_task_context")]
    SetTaskContext {
        v: u32,
        id: String,
        ts: i64,
        task_id: String,
        dataset_name: String,
        task_description: String,
        target_episodes: u32,
        cameras: Vec<String>,
    },

    #[serde(rename = "load_model")]
    LoadModel {
        v: u32,
        id: String,
        ts: i64,
        policy_path: String,
        #[serde(skip_serializing_if = "String::is_empty")]
        device: String,
        #[serde(skip_serializing_if = "String::is_empty")]
        task_instruction: String,
    },

    #[serde(rename = "unload_model")]
    UnloadModel { v: u32, id: String, ts: i64 },

    #[serde(rename = "reset_policy")]
    ResetPolicy { v: u32, id: String, ts: i64 },
}

// ---------------------------------------------------------------------------
// Default value helpers
// ---------------------------------------------------------------------------

fn default_version() -> u32 {
    1
}

fn default_true() -> bool {
    true
}

fn default_ttl() -> u32 {
    60
}

fn default_control_mode() -> String {
    "teleop".to_string()
}

// ---------------------------------------------------------------------------
// Helper: current timestamp in milliseconds since epoch
// ---------------------------------------------------------------------------

pub fn now_ms() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as i64
}

// ---------------------------------------------------------------------------
// Helper: generate a new request ID
// ---------------------------------------------------------------------------

pub fn new_request_id() -> String {
    Uuid::new_v4().to_string()
}

// ---------------------------------------------------------------------------
// Helper: extract the `id` field from an IpcMessage (for correlation)
// ---------------------------------------------------------------------------

impl IpcMessage {
    pub fn id(&self) -> Option<&str> {
        match self {
            IpcMessage::AcquireLeaseRequest { id, .. }
            | IpcMessage::ReleaseLeaseRequest { id, .. }
            | IpcMessage::EnableTeleopRequest { id, .. }
            | IpcMessage::EmergencyStopRequest { id, .. }
            | IpcMessage::StartRecordingRequest { id, .. }
            | IpcMessage::StopRecordingRequest { id, .. }
            | IpcMessage::DiscardRecordingRequest { id, .. }
            | IpcMessage::GetStatusRequest { id, .. }
            | IpcMessage::EnableRobotForwardingRequest { id, .. }
            | IpcMessage::SetControlModeRequest { id, .. }
            | IpcMessage::LeaseGrantedResponse { id, .. }
            | IpcMessage::LeaseDeniedResponse { id, .. }
            | IpcMessage::AckResponse { id, .. }
            | IpcMessage::ErrorResponse { id, .. }
            | IpcMessage::LeaseChangedBroadcast { id, .. }
            | IpcMessage::LeaseReleasedBroadcast { id, .. }
            | IpcMessage::ControlModeChangedBroadcast { id, .. }
            | IpcMessage::StatusBroadcast { id, .. }
            | IpcMessage::CameraFramesBroadcast { id, .. }
            | IpcMessage::RobotFrameBroadcast { id, .. } => id.as_deref(),
        }
    }
}

// ---------------------------------------------------------------------------
// Helper: extract the `id` field from an OutgoingMessage
// ---------------------------------------------------------------------------

impl OutgoingMessage {
    pub fn id(&self) -> &str {
        match self {
            OutgoingMessage::AcquireLease { id, .. }
            | OutgoingMessage::ReleaseLease { id, .. }
            | OutgoingMessage::EnableTeleop { id, .. }
            | OutgoingMessage::EmergencyStop { id, .. }
            | OutgoingMessage::StartRecording { id, .. }
            | OutgoingMessage::StopRecording { id, .. }
            | OutgoingMessage::DiscardRecording { id, .. }
            | OutgoingMessage::GetStatus { id, .. }
            | OutgoingMessage::EnableRobotForwarding { id, .. }
            | OutgoingMessage::SetControlMode { id, .. }
            | OutgoingMessage::SetTaskContext { id, .. }
            | OutgoingMessage::LoadModel { id, .. }
            | OutgoingMessage::UnloadModel { id, .. }
            | OutgoingMessage::ResetPolicy { id, .. } => id,
        }
    }

    /// Serialize to newline-delimited JSON bytes (the outbound wire format).
    pub fn to_wire_bytes(&self) -> Result<Vec<u8>, serde_json::Error> {
        let mut buf = serde_json::to_vec(self)?;
        buf.push(b'\n');
        Ok(buf)
    }
}

// ---------------------------------------------------------------------------
// Convenience constructors for OutgoingMessage
// ---------------------------------------------------------------------------

impl OutgoingMessage {
    pub fn acquire_lease(client_name: Option<String>) -> Self {
        OutgoingMessage::AcquireLease {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
            client_name,
        }
    }

    pub fn release_lease() -> Self {
        OutgoingMessage::ReleaseLease {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
        }
    }

    pub fn enable_teleop(enable: bool) -> Self {
        OutgoingMessage::EnableTeleop {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
            enable,
        }
    }

    pub fn emergency_stop() -> Self {
        OutgoingMessage::EmergencyStop {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
        }
    }

    pub fn start_recording(
        dataset_path: String,
        task: String,
        cameras: Vec<String>,
        episode_index: u32,
    ) -> Self {
        OutgoingMessage::StartRecording {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
            dataset_path,
            task,
            cameras,
            episode_index,
        }
    }

    pub fn stop_recording() -> Self {
        OutgoingMessage::StopRecording {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
        }
    }

    pub fn discard_recording() -> Self {
        OutgoingMessage::DiscardRecording {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
        }
    }

    pub fn get_status() -> Self {
        OutgoingMessage::GetStatus {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
        }
    }

    pub fn enable_robot_forwarding(enable: bool) -> Self {
        OutgoingMessage::EnableRobotForwarding {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
            enable,
        }
    }

    pub fn set_control_mode(mode: String) -> Self {
        OutgoingMessage::SetControlMode {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
            mode,
        }
    }

    pub fn set_task_context(
        task_id: String,
        dataset_name: String,
        task_description: String,
        target_episodes: u32,
        cameras: Vec<String>,
    ) -> Self {
        OutgoingMessage::SetTaskContext {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
            task_id,
            dataset_name,
            task_description,
            target_episodes,
            cameras,
        }
    }

    pub fn load_model(policy_path: String, device: String, task_instruction: String) -> Self {
        OutgoingMessage::LoadModel {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
            policy_path,
            device,
            task_instruction,
        }
    }

    pub fn unload_model() -> Self {
        OutgoingMessage::UnloadModel {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
        }
    }

    pub fn reset_policy() -> Self {
        OutgoingMessage::ResetPolicy {
            v: 1,
            id: new_request_id(),
            ts: now_ms(),
        }
    }
}
