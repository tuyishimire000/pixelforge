//! Application state shared between the Tauri frontend and the IPC client task.
//!
//! - `parking_lot::Mutex` for status data (never poisons, microsecond lock durations)
//! - `parking_lot::RwLock` for camera frames (reads vastly outnumber writes)

use crate::api_client::ApiClient;
use crate::auth::{AuthStateSnapshot, StationAuthState};
use crate::dora_lifecycle::DoraSessionState;
use crate::error::{CommandError, IpcError};
use crate::gpu_detect::GpuStaticInfo;
use crate::hardware::HardwareProfile;
use crate::ipc_protocol::{
    CameraFrameItem, IpcMessage, OutgoingMessage, RecordingInfo, TeleopInfo,
};
use crate::task_context::TaskContext;
use tokio_rusqlite::Connection as DbConnection;
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use std::path::PathBuf;
use std::sync::atomic::AtomicBool;
use std::sync::Arc;
use parking_lot::Mutex;
use tokio::sync::{mpsc, oneshot};
use tokio_util::sync::CancellationToken;

// ---------------------------------------------------------------------------
// API connectivity state (updated by heartbeat background task)
// ---------------------------------------------------------------------------

/// Tracks whether the station can reach the central API.
///
/// Updated by the heartbeat loop: on success the failure counter resets,
/// on failure it increments.  After `>= 3` consecutive failures the
/// station is considered offline.
#[derive(Debug, Clone, Serialize)]
pub struct ApiConnectivity {
    pub online: bool,
    pub consecutive_failures: u32,
    pub last_success_at: Option<String>,
}

impl Default for ApiConnectivity {
    fn default() -> Self {
        ApiConnectivity {
            online: true,
            consecutive_failures: 0,
            last_success_at: None,
        }
    }
}

/// Maximum number of episodes to keep in the in-memory Vec.
/// SQLite is the authoritative source; this is a UI fallback cache.
pub const MAX_INMEMORY_EPISODES: usize = 500;

// ---------------------------------------------------------------------------
// Episode record (in-memory tracking of finalized episodes)
// ---------------------------------------------------------------------------

/// A finalized episode tracked locally in memory.
///
/// Created by `finalize_episode`, displayed in the episode history UI,
/// and deleted by `delete_episode`. The `upload_status` field is a
/// snapshot at creation time; the real-time upload status lives in the
/// SQLite upload queue.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EpisodeRecord {
    pub id: String,
    pub collection_id: String,
    pub episode_index: u32,
    pub dataset_path: String,
    pub duration_secs: f64,
    pub frame_count: u32,
    pub status: String,
    pub upload_status: String,
    pub created_at: String,
    /// Which station recorded this episode (for cross-station visibility).
    pub station_id: Option<String>,
    /// Dora session that produced this episode (for setup verification).
    pub session_id: Option<String>,
}

// ---------------------------------------------------------------------------
// IPC command channel types
// ---------------------------------------------------------------------------

/// Commands sent from Tauri commands to the IPC client task via mpsc channel.
pub enum IpcCommand {
    /// Send a request and receive the response on the oneshot channel.
    Send(
        OutgoingMessage,
        oneshot::Sender<Result<IpcMessage, IpcError>>,
    ),
    /// Connect to the Dora dataflow at the given Unix socket path.
    Connect(String),
    /// Disconnect from the Dora dataflow.
    Disconnect,
}

// ---------------------------------------------------------------------------
// Lease state
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Default)]
pub struct LeaseState {
    pub held: bool,
    pub lease_id: Option<String>,
    pub holder: Option<String>,
}

// ---------------------------------------------------------------------------
// Status state (protected by parking_lot::Mutex)
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize)]
pub struct StatusState {
    pub connection_status: String,
    pub reconnect_attempt: u32,
    pub lease: LeaseState,
    pub recording: RecordingInfo,
    pub teleop: TeleopInfo,
    pub available_cameras: Vec<String>,
    pub control_mode: String,
    pub model_loaded: bool,
    pub inference: Option<serde_json::Value>,
    pub motor_health: Option<serde_json::Value>,
    pub thermal_shutdown: bool,
    pub camera_health: Option<serde_json::Value>,
}

impl Default for StatusState {
    fn default() -> Self {
        StatusState {
            connection_status: "disconnected".to_string(),
            reconnect_attempt: 0,
            lease: LeaseState::default(),
            recording: RecordingInfo::default(),
            teleop: TeleopInfo::default(),
            available_cameras: Vec::new(),
            control_mode: "teleop".to_string(),
            model_loaded: false,
            inference: None,
            motor_health: None,
            thermal_shutdown: false,
            camera_health: None,
        }
    }
}

// ---------------------------------------------------------------------------
// Status snapshot returned to the frontend
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize)]
pub struct StatusSnapshot {
    /// Serialized as "connection" to match the TypeScript DoraStatusPayload type.
    #[serde(rename = "connection")]
    pub connection_status: String,
    pub reconnect_attempt: u32,
    pub lease: LeaseState,
    pub recording: RecordingInfo,
    pub teleop: TeleopInfo,
    pub available_cameras: Vec<String>,
    pub control_mode: String,
    pub model_loaded: bool,
    pub inference: Option<serde_json::Value>,
    pub motor_health: Option<serde_json::Value>,
    pub thermal_shutdown: bool,
    pub camera_health: Option<serde_json::Value>,
}

// ---------------------------------------------------------------------------
// AppState
// ---------------------------------------------------------------------------

pub struct AppState {
    /// Connection status, lease, recording, and teleop state.
    pub status: Mutex<StatusState>,

    /// Latest camera frame per camera name. parking_lot::RwLock because
    /// camera reads are far more frequent than writes.
    pub camera_frames: parking_lot::RwLock<HashMap<String, CameraFrameItem>>,

    /// Channel sender for dispatching commands to the IPC client task.
    pub ipc_tx: Mutex<Option<mpsc::Sender<IpcCommand>>>,

    /// Auth state machine -- current station authentication state.
    pub auth_state: Mutex<StationAuthState>,

    /// API client -- initialized during setup or startup.
    /// Wrapped in Arc so it can be cloned out of the mutex for async use.
    pub api_client: Mutex<Option<std::sync::Arc<ApiClient>>>,

    /// Current task context (set when operator selects a task).
    pub task_context: Mutex<Option<TaskContext>>,

    /// Local SQLite connection for upload queue and offline API call persistence.
    /// `tokio_rusqlite::Connection` is Clone (Arc internally), so cloning is cheap.
    pub db: Mutex<Option<DbConnection>>,

    /// In-memory list of finalized episodes for the episode history UI.
    pub episodes: Mutex<Vec<EpisodeRecord>>,

    /// API connectivity state (updated by heartbeat background task).
    pub api_connectivity: Mutex<ApiConnectivity>,

    /// Static GPU info detected at startup (name, VRAM, CUDA version, etc.).
    pub gpu_info: Mutex<GpuStaticInfo>,

    /// Whether the GPU static info has been sent in a heartbeat.
    /// Reset to `false` on connectivity restore so the next heartbeat re-sends it.
    pub gpu_static_sent: AtomicBool,

    /// App data directory path (set during Tauri setup).
    pub app_data_dir: PathBuf,

    /// Resolved recording storage path (env override or app_data_dir/recordings).
    pub recording_path: PathBuf,

    /// Cancellation token for an active model download (if any).
    pub active_download: Mutex<Option<tokio_util::sync::CancellationToken>>,

    /// Hardware profile: detected CAN interfaces, cameras, assignments, settings.
    /// Persisted as JSON in app_data_dir/hardware/config.json.
    pub hardware_profile: Mutex<HardwareProfile>,

    /// Active camera preview threads: maps device_path -> (stop flag, join handle).
    /// Each preview thread checks the flag to know when to stop.
    pub preview_threads: Mutex<HashMap<String, (Arc<AtomicBool>, std::thread::JoinHandle<()>)>>,

    /// Latest preview frame per camera device_path. parking_lot::RwLock because
    /// reads (frontend polling via rAF) vastly outnumber writes (preview threads).
    pub preview_frames: parking_lot::RwLock<HashMap<String, CameraFrameItem>>,

    /// Current Dora session lifecycle state.
    pub dora_session: Mutex<DoraSessionState>,

    /// Generated YAML for the current session (for "View dataflow" feature).
    pub session_yaml: Mutex<Option<String>>,

    /// Cancellation token for active log streams.
    pub log_cancel: Mutex<Option<CancellationToken>>,

    /// Cancellation token for the health monitor loop.
    pub health_cancel: Mutex<Option<CancellationToken>>,
}

impl AppState {
    pub fn new(app_data_dir: PathBuf, recording_path: PathBuf) -> Self {
        AppState {
            status: Mutex::new(StatusState::default()),
            camera_frames: parking_lot::RwLock::new(HashMap::new()),
            ipc_tx: Mutex::new(None),
            auth_state: Mutex::new(StationAuthState::default()),
            api_client: Mutex::new(None),
            task_context: Mutex::new(None),
            db: Mutex::new(None),
            episodes: Mutex::new(Vec::new()),
            api_connectivity: Mutex::new(ApiConnectivity::default()),
            gpu_info: Mutex::new(GpuStaticInfo::default()),
            gpu_static_sent: AtomicBool::new(false),
            app_data_dir,
            recording_path,
            active_download: Mutex::new(None),
            hardware_profile: Mutex::new(HardwareProfile::default()),
            preview_threads: Mutex::new(HashMap::new()),
            preview_frames: parking_lot::RwLock::new(HashMap::new()),
            dora_session: Mutex::new(DoraSessionState::default()),
            session_yaml: Mutex::new(None),
            log_cancel: Mutex::new(None),
            health_cancel: Mutex::new(None),
        }
    }

    /// Lock, clone, and return the current Dora session state.
    pub fn get_session_state(&self) -> DoraSessionState {
        self.dora_session.lock().clone()
    }

    /// Lock and update the Dora session state.
    pub fn set_session_state(&self, state: DoraSessionState) {
        *self.dora_session.lock() = state;
    }

    /// Lock, clone, and return the current hardware profile.
    pub fn get_hardware_profile(&self) -> HardwareProfile {
        self.hardware_profile.lock().clone()
    }

    /// Lock the hardware profile and apply a mutation closure.
    pub fn update_hardware_profile(&self, f: impl FnOnce(&mut HardwareProfile)) {
        let mut guard = self.hardware_profile.lock();
        f(&mut guard);
    }

    /// Lock and update the auth state.
    pub fn set_auth_state(&self, state: StationAuthState) {
        let mut guard = self.auth_state.lock();
        *guard = state;
    }

    /// Lock, snapshot, and return the current auth state.
    pub fn get_auth_snapshot(&self) -> AuthStateSnapshot {
        let guard = self.auth_state.lock();
        guard.snapshot()
    }

    /// Get the SQLite connection, returning an error if not initialized.
    /// Cloning is cheap -- `tokio_rusqlite::Connection` is backed by an Arc.
    pub fn get_db(&self) -> Result<DbConnection, CommandError> {
        let guard = self.db.lock();
        guard.clone().ok_or_else(|| CommandError {
            code: "DB_NOT_INITIALIZED".to_string(),
            message: "Local database not initialized".to_string(),
        })
    }

    /// Get a shared reference to the API client, returning an error if not initialized.
    pub fn get_api_client(&self) -> Result<std::sync::Arc<ApiClient>, CommandError> {
        let guard = self.api_client.lock();
        guard.clone().ok_or_else(|| CommandError {
            code: "API_NOT_INITIALIZED".to_string(),
            message: "API client not initialized. Run setup or restart the app.".to_string(),
        })
    }

    /// Update status state from a StatusBroadcast.
    ///
    /// When the set of available cameras changes, stale entries are evicted
    /// from the camera_frames buffer to prevent unbounded growth from
    /// disconnected cameras.
    pub fn update_from_status(
        &self,
        recording: RecordingInfo,
        teleop: TeleopInfo,
        available_cameras: Vec<String>,
        control_mode: String,
        model_loaded: bool,
        inference: Option<serde_json::Value>,
        motor_health: Option<serde_json::Value>,
        thermal_shutdown: bool,
        camera_health: Option<serde_json::Value>,
    ) {
        let mut status = self.status.lock();
        // Evict stale camera frames when the camera set changes
        if status.available_cameras != available_cameras {
            let active: HashSet<&str> = available_cameras.iter().map(|s| s.as_str()).collect();
            self.camera_frames.write().retain(|k, _| active.contains(k.as_str()));
        }
        status.recording = recording;
        status.teleop = teleop;
        status.available_cameras = available_cameras;
        status.control_mode = control_mode;
        status.model_loaded = model_loaded;
        status.inference = inference;
        status.motor_health = motor_health;
        status.thermal_shutdown = thermal_shutdown;
        status.camera_health = camera_health;
    }

    /// Update camera frame buffer (latest frame per camera).
    pub fn update_camera_frames(&self, frames: Vec<CameraFrameItem>) {
        let mut map = self.camera_frames.write();
        for frame in frames {
            map.insert(frame.camera.clone(), frame);
        }
    }

    /// Clear all cached camera frames.
    ///
    /// Called on IPC disconnect and Dora session stop to prevent stale frames
    /// from a previous session being shown when a new session starts with
    /// different cameras.
    ///
    /// Lock order: `status` then `camera_frames` — must match
    /// `update_from_status` to avoid deadlock.
    pub fn clear_camera_frames(&self) {
        self.status.lock().available_cameras.clear();
        self.camera_frames.write().clear();
    }

    /// Update lease state when a lease is granted.
    pub fn set_lease_granted(&self, lease_id: String) {
        let mut status = self.status.lock();
        status.lease.held = true;
        status.lease.lease_id = Some(lease_id.clone());
        status.lease.holder = Some("self".to_string());
    }

    /// Update lease state when a lease is denied.
    pub fn set_lease_denied(&self, current_holder: Option<String>) {
        let mut status = self.status.lock();
        status.lease.held = false;
        status.lease.lease_id = None;
        status.lease.holder = current_holder;
    }

    /// Update lease state from a LeaseChangedBroadcast.
    pub fn update_lease_changed(&self, lease_id: String, holder: Option<String>) {
        let mut status = self.status.lock();
        // If we are the holder, mark as held
        if holder.as_deref() == Some("self") || status.lease.lease_id.as_deref() == Some(&lease_id)
        {
            status.lease.held = true;
        }
        status.lease.lease_id = Some(lease_id);
        status.lease.holder = holder;
    }

    /// Clear lease state (lease released).
    pub fn clear_lease(&self, _reason: &str) {
        let mut status = self.status.lock();
        status.lease.held = false;
        status.lease.lease_id = None;
        status.lease.holder = None;
    }

    /// Update control mode from a ControlModeChangedBroadcast.
    pub fn set_control_mode(&self, mode: String, _reason: String) {
        let mut status = self.status.lock();
        status.control_mode = mode;
    }

    /// Set connection status string.
    pub fn set_connection_status(&self, status_str: &str) {
        let mut status = self.status.lock();
        status.connection_status = status_str.to_string();
    }

    /// Set reconnect attempt counter.
    pub fn set_reconnect_attempt(&self, attempt: u32) {
        let mut status = self.status.lock();
        status.reconnect_attempt = attempt;
    }

    /// Get a snapshot of the current status for Tauri commands.
    pub fn get_status_snapshot(&self) -> StatusSnapshot {
        let status = self.status.lock();
        StatusSnapshot {
            connection_status: status.connection_status.clone(),
            reconnect_attempt: status.reconnect_attempt,
            lease: status.lease.clone(),
            recording: status.recording.clone(),
            teleop: status.teleop.clone(),
            available_cameras: status.available_cameras.clone(),
            control_mode: status.control_mode.clone(),
            model_loaded: status.model_loaded,
            inference: status.inference.clone(),
            motor_health: status.motor_health.clone(),
            thermal_shutdown: status.thermal_shutdown,
            camera_health: status.camera_health.clone(),
        }
    }
}
