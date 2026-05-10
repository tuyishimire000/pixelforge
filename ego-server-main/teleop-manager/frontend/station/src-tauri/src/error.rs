//! Error types for IPC communication and Tauri command handling.

use serde::Serialize;

/// Errors that can occur during IPC communication with the Dora dataflow.
#[derive(Debug, thiserror::Error)]
pub enum IpcError {
    /// Socket connection failed.
    #[error("Connection failed: {0}")]
    ConnectionFailed(String),

    /// Failed to write to socket.
    #[error("Send failed: {0}")]
    SendFailed(String),

    /// Failed to read from socket.
    #[error("Receive failed: {0}")]
    RecvFailed(String),

    /// JSON parse error on incoming message.
    #[error("Parse error: {0}")]
    ParseError(String),

    /// Timed out waiting for a response.
    #[error("Response timeout")]
    Timeout,

    /// Attempted operation while not connected.
    #[error("Not connected to Dora dataflow")]
    NotConnected,

    /// Tried to execute a lease-required command without holding a lease.
    #[error("Lease not held")]
    LeaseNotHeld,
}

impl From<IpcError> for String {
    fn from(err: IpcError) -> String {
        err.to_string()
    }
}

/// Serializable error type for Tauri commands.
///
/// Tauri command error types must implement `serde::Serialize`.
/// This wraps `IpcError` (and other sources) into a serializable form.
#[derive(Debug, Serialize)]
pub struct CommandError {
    pub code: String,
    pub message: String,
}

impl From<IpcError> for CommandError {
    fn from(err: IpcError) -> Self {
        let code = match &err {
            IpcError::ConnectionFailed(_) => "CONNECTION_FAILED",
            IpcError::SendFailed(_) => "SEND_FAILED",
            IpcError::RecvFailed(_) => "RECV_FAILED",
            IpcError::ParseError(_) => "PARSE_ERROR",
            IpcError::Timeout => "TIMEOUT",
            IpcError::NotConnected => "NOT_CONNECTED",
            IpcError::LeaseNotHeld => "LEASE_NOT_HELD",
        };
        CommandError {
            code: code.to_string(),
            message: err.to_string(),
        }
    }
}

impl std::fmt::Display for CommandError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "[{}] {}", self.code, self.message)
    }
}

impl From<String> for CommandError {
    fn from(msg: String) -> Self {
        CommandError {
            code: "UNKNOWN".to_string(),
            message: msg,
        }
    }
}
