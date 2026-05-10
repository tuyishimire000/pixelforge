//! Direct TCP RPC client for the Dora coordinator.
//!
//! Replaces dora CLI subprocess calls with direct TCP communication using the
//! coordinator's length-prefixed JSON protocol (dora-message v0.7.0 wire format).
//!
//! Wire format: `[8 bytes: u64 LE length][N bytes: JSON payload]`
//! Default port: 6012 (configurable via `DORA_COORDINATOR_PORT` env var)

use serde::{Deserialize, Serialize};
use std::time::Duration;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpStream;
use uuid::Uuid;

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const DEFAULT_COORDINATOR_PORT: u16 = 6012;
const REQUEST_TIMEOUT: Duration = Duration::from_secs(5);
/// Maximum RPC frame size (64 MB) — reject oversized frames before allocating.
const MAX_RPC_FRAME_SIZE: usize = 64 * 1024 * 1024;

// ---------------------------------------------------------------------------
// Local type definitions (mirrors dora-message, avoids crate dependency)
// ---------------------------------------------------------------------------

/// Requests we send to the coordinator. Only the variants we actually use.
#[derive(Debug, Serialize)]
#[allow(dead_code)]
enum ControlRequest {
    Start {
        build_id: Option<Uuid>,
        session_id: Uuid,
        dataflow: serde_json::Value,
        name: Option<String>,
        local_working_dir: Option<String>,
        uv: bool,
        write_events_to: Option<String>,
    },
    StopByName {
        name: String,
        grace_duration: Option<Duration>,
        force: bool,
    },
    Destroy,
    List,
    DaemonConnected,
}

/// Replies from the coordinator. Only the variants we handle.
#[derive(Debug, Deserialize)]
#[allow(dead_code)]
enum ControlRequestReply {
    Error(String),
    DataflowStartTriggered { uuid: Uuid },
    DataflowStopped {
        uuid: Uuid,
        #[allow(dead_code)]
        result: serde_json::Value,
    },
    DataflowList(DataflowList),
    DestroyOk,
    CoordinatorStopped,
    DaemonConnected(bool),
    /// Catch-all for variants we don't use (DataflowSpawned, Logs, etc.)
    #[serde(other)]
    Unknown,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct DataflowList(pub Vec<DataflowListEntry>);

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct DataflowListEntry {
    pub id: DataflowIdAndName,
    pub status: DataflowStatus,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct DataflowIdAndName {
    pub uuid: Uuid,
    pub name: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
pub enum DataflowStatus {
    Running,
    Finished,
    Failed,
}

// ---------------------------------------------------------------------------
// Wire protocol helpers
// ---------------------------------------------------------------------------

fn coordinator_addr() -> String {
    let port = std::env::var("DORA_COORDINATOR_PORT")
        .ok()
        .and_then(|v| v.parse::<u16>().ok())
        .unwrap_or(DEFAULT_COORDINATOR_PORT);
    format!("127.0.0.1:{port}")
}

async fn tcp_send(stream: &mut TcpStream, payload: &[u8]) -> Result<(), String> {
    let len_bytes = (payload.len() as u64).to_le_bytes();
    stream
        .write_all(&len_bytes)
        .await
        .map_err(|e| format!("TCP send length failed: {e}"))?;
    stream
        .write_all(payload)
        .await
        .map_err(|e| format!("TCP send payload failed: {e}"))?;
    stream
        .flush()
        .await
        .map_err(|e| format!("TCP flush failed: {e}"))?;
    Ok(())
}

async fn tcp_receive(stream: &mut TcpStream) -> Result<Vec<u8>, String> {
    let mut len_buf = [0u8; 8];
    stream
        .read_exact(&mut len_buf)
        .await
        .map_err(|e| format!("TCP receive length failed: {e}"))?;
    let len = u64::from_le_bytes(len_buf) as usize;
    if len > MAX_RPC_FRAME_SIZE {
        return Err(format!(
            "RPC frame too large: {len} bytes (max {MAX_RPC_FRAME_SIZE})"
        ));
    }
    let mut buf = vec![0u8; len];
    stream
        .read_exact(&mut buf)
        .await
        .map_err(|e| format!("TCP receive payload failed: {e}"))?;
    Ok(buf)
}

// ---------------------------------------------------------------------------
// Core RPC function
// ---------------------------------------------------------------------------

/// Send a single request to the coordinator and return the reply.
///
/// Opens a new TCP connection for each call (coordinator supports this).
/// Uses the default 5-second timeout for the full roundtrip.
async fn coordinator_request(request: &ControlRequest) -> Result<ControlRequestReply, String> {
    coordinator_request_with_timeout(request, REQUEST_TIMEOUT).await
}

/// Send a request with a custom timeout (for long-running operations like graceful stop).
async fn coordinator_request_with_timeout(
    request: &ControlRequest,
    timeout: Duration,
) -> Result<ControlRequestReply, String> {
    let addr = coordinator_addr();
    let payload =
        serde_json::to_vec(request).map_err(|e| format!("Failed to serialize request: {e}"))?;

    let result = tokio::time::timeout(timeout, async {
        let mut stream = TcpStream::connect(&addr)
            .await
            .map_err(|e| format!("Failed to connect to coordinator at {addr}: {e}"))?;
        tcp_send(&mut stream, &payload).await?;
        let reply_bytes = tcp_receive(&mut stream).await?;
        serde_json::from_slice::<ControlRequestReply>(&reply_bytes)
            .map_err(|e| format!("Failed to deserialize coordinator reply: {e}"))
    })
    .await
    .map_err(|_| format!("Coordinator request timed out after {timeout:?}"))??;

    // Check for Error variant
    if let ControlRequestReply::Error(ref msg) = result {
        return Err(format!("Coordinator error: {msg}"));
    }

    Ok(result)
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/// Poll TCP connect to the coordinator until it accepts connections.
///
/// Used after `dora up` to confirm the coordinator is ready, replacing the
/// old sleep(500ms) + `dora check` subprocess approach.
pub async fn wait_for_coordinator(timeout: Duration) -> Result<(), String> {
    let addr = coordinator_addr();
    let start = tokio::time::Instant::now();

    loop {
        if start.elapsed() >= timeout {
            return Err(format!(
                "Coordinator not reachable at {addr} after {timeout:?}"
            ));
        }
        match TcpStream::connect(&addr).await {
            Ok(_) => return Ok(()),
            Err(_) => tokio::time::sleep(Duration::from_millis(50)).await,
        }
    }
}

/// Start a dataflow on the coordinator.
///
/// Parses the YAML content to a JSON value (the coordinator expects a
/// `Descriptor` which round-trips through serde), sends a `Start` request,
/// and returns the assigned dataflow UUID.
pub async fn start_dataflow(
    yaml_content: &str,
    name: &str,
    dora_project_dir: &std::path::Path,
) -> Result<Uuid, String> {
    let dataflow: serde_json::Value = serde_yaml_ng::from_str(yaml_content)
        .map_err(|e| format!("Failed to parse dataflow YAML: {e}"))?;

    let request = ControlRequest::Start {
        build_id: None,
        session_id: Uuid::new_v4(),
        dataflow,
        name: Some(name.to_string()),
        local_working_dir: Some(dora_project_dir.to_string_lossy().to_string()),
        uv: true,
        write_events_to: None,
    };

    match coordinator_request(&request).await? {
        ControlRequestReply::DataflowStartTriggered { uuid } => {
            log::info!("Dataflow '{name}' start triggered (uuid={uuid})");
            Ok(uuid)
        }
        other => Err(format!(
            "Unexpected reply to Start request: {other:?}"
        )),
    }
}

/// Stop a dataflow by name with a grace period.
///
/// `grace` is the time the coordinator gives nodes to shut down cleanly.
/// `request_timeout` is how long we wait for the coordinator's reply (must be
/// >= `grace` since the coordinator blocks until the dataflow stops or the
/// grace period expires).
pub async fn stop_dataflow_by_name(
    name: &str,
    grace: Duration,
    request_timeout: Duration,
) -> Result<(), String> {
    let request = ControlRequest::StopByName {
        name: name.to_string(),
        grace_duration: Some(grace),
        force: false,
    };

    match coordinator_request_with_timeout(&request, request_timeout).await? {
        ControlRequestReply::DataflowStopped { .. } => Ok(()),
        other => Err(format!(
            "Unexpected reply to StopByName request: {other:?}"
        )),
    }
}

/// Destroy the coordinator and all running dataflows.
pub async fn destroy() -> Result<(), String> {
    match coordinator_request(&ControlRequest::Destroy).await? {
        ControlRequestReply::DestroyOk | ControlRequestReply::CoordinatorStopped => Ok(()),
        other => Err(format!(
            "Unexpected reply to Destroy request: {other:?}"
        )),
    }
}

/// List all dataflows known to the coordinator.
pub async fn list_dataflows() -> Result<Vec<DataflowListEntry>, String> {
    match coordinator_request(&ControlRequest::List).await? {
        ControlRequestReply::DataflowList(list) => Ok(list.0),
        other => Err(format!(
            "Unexpected reply to List request: {other:?}"
        )),
    }
}

/// Check if the daemon is connected to the coordinator.
#[allow(dead_code)]
pub async fn is_daemon_connected() -> Result<bool, String> {
    match coordinator_request(&ControlRequest::DaemonConnected).await? {
        ControlRequestReply::DaemonConnected(connected) => Ok(connected),
        other => Err(format!(
            "Unexpected reply to DaemonConnected request: {other:?}"
        )),
    }
}
