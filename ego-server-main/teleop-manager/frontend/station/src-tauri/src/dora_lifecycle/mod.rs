//! Dora lifecycle management: YAML generation, RPC client, session orchestration.
//!
//! This module provides:
//! - `yaml_gen`: Generate valid Dora dataflow YAML from a HardwareProfile
//! - `rpc`: Direct TCP RPC client for the coordinator (replaces most CLI subprocesses)
//! - `process`: Daemon bootstrap (`dora up`) and orphan cleanup (only subprocess callers)
//! - `preflight`: Pre-flight validation checks before session start
//! - `health`: Periodic health monitoring of running dataflows via RPC
//! - `session`: Session start/stop orchestration with progress events
//! - `log_stream`: Dora node log streaming with line parsing
//! - `DoraSessionState`: Enum tracking the current lifecycle state of a Dora session

pub mod health;
pub mod log_stream;
pub mod preflight;
pub mod process;
pub mod rpc;
pub mod session;
pub mod yaml_gen;

use serde::Serialize;

// Re-export key types for convenient access
pub use process::{
    build_dora_env, cleanup_stale, kill_orphan_processes, resolve_dora_binary, resolve_uv_binary,
    start_daemon,
};
pub use yaml_gen::generate_dataflow;
pub use health::{ArmHealthEvent, CanHealthEvent, DataflowHealth};
pub use log_stream::LogEntry;
pub use preflight::{PreflightCheck, PreflightStatus};
pub use session::SessionProgress;

// ---------------------------------------------------------------------------
// Session state
// ---------------------------------------------------------------------------

/// Tracks the current lifecycle state of a Dora session.
///
/// Transitions:
///   Idle -> Starting -> Running -> Stopping -> Idle
///                   \-> Crashed -> Idle (after cleanup)
#[derive(Debug, Clone, Serialize, Default)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum DoraSessionState {
    /// No session running.
    #[default]
    Idle,

    /// Session startup in progress.
    Starting {
        /// Current startup step description (e.g. "generating_yaml", "starting_daemon").
        step: String,
    },

    /// Session is running normally.
    Running {
        /// Dataflow name passed to `dora start --name`.
        name: String,
        /// ISO 8601 timestamp when the session started.
        started_at: String,
        /// Unique ID for this session — stamped onto every episode recorded during it.
        session_id: String,
    },

    /// Graceful shutdown in progress.
    Stopping,

    /// Session crashed or encountered an unrecoverable error.
    Crashed {
        /// Human-readable error description.
        error: String,
        /// Whether a recording was active when the crash occurred.
        had_active_recording: bool,
    },
}
