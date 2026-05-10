//! Log streaming from Dora node subprocesses.
//!
//! Spawns `dora logs {dataflow} {node} --follow --tail 100` and emits parsed
//! log entries to the frontend via Tauri events. Supports cancellation.

use serde::Serialize;
use std::collections::BTreeMap;
use std::path::Path;
use tauri::{AppHandle, Emitter};
use tokio::io::{AsyncBufReadExt, BufReader};
use tokio_util::sync::CancellationToken;

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/// A parsed log entry from a Dora node.
#[derive(Debug, Clone, Serialize)]
pub struct LogEntry {
    /// Timestamp string (HH:MM:SS or empty for initial tail output).
    pub timestamp: String,
    /// Stream identifier ("stdout" or "stderr").
    pub stream: String,
    /// Node name that produced this log line.
    pub node: String,
    /// The log message content.
    pub message: String,
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/// Maximum time to collect log entries before flushing a batch to the frontend.
const BATCH_FLUSH_MS: u64 = 100;

/// Maximum entries per batch (flush early if reached before timeout).
const BATCH_MAX_SIZE: usize = 50;

/// Stream logs from a specific Dora node.
///
/// Spawns `dora logs {dataflow_name} {node_name} --follow --tail 100`
/// and emits batched log entries as `dora:log_batch` events. Entries are
/// collected for up to 100ms or 50 entries (whichever comes first) before
/// being flushed to the frontend as a single event. This prevents UI
/// overload when nodes produce high-frequency output.
pub async fn stream_node_logs(
    dora_bin: &Path,
    env: &BTreeMap<String, String>,
    dataflow_name: &str,
    node_name: &str,
    cancel: CancellationToken,
    app_handle: AppHandle,
) {
    let child_result = tokio::process::Command::new(dora_bin)
        .args([
            "logs",
            dataflow_name,
            node_name,
            "--follow",
            "--tail",
            "100",
        ])
        .envs(env)
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn();

    let mut child = match child_result {
        Ok(c) => c,
        Err(e) => {
            log::error!("Failed to spawn dora logs for {node_name}: {e}");
            return;
        }
    };

    let stdout = match child.stdout.take() {
        Some(s) => s,
        None => {
            log::error!("No stdout from dora logs subprocess for {node_name}");
            return;
        }
    };

    let reader = BufReader::new(stdout);
    let mut lines = reader.lines();
    let default_node = node_name.to_string();

    let mut batch: Vec<LogEntry> = Vec::with_capacity(BATCH_MAX_SIZE);
    let flush_interval = tokio::time::Duration::from_millis(BATCH_FLUSH_MS);
    let mut flush_timer = tokio::time::interval(flush_interval);
    flush_timer.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Delay);
    // Skip the first immediate tick
    flush_timer.tick().await;

    loop {
        tokio::select! {
            _ = cancel.cancelled() => {
                // Flush remaining entries before exiting
                if !batch.is_empty() {
                    let _ = app_handle.emit("dora:log_batch", &batch);
                }
                log::debug!("Log stream for {node_name} cancelled");
                let _ = child.kill().await;
                return;
            }
            _ = flush_timer.tick() => {
                // Timer fired: flush whatever we have
                if !batch.is_empty() {
                    let _ = app_handle.emit("dora:log_batch", &batch);
                    batch.clear();
                }
            }
            line_result = lines.next_line() => {
                match line_result {
                    Ok(Some(line)) => {
                        let entry = parse_log_line(&line, &default_node);
                        batch.push(entry);

                        // Flush early if batch is full
                        if batch.len() >= BATCH_MAX_SIZE {
                            let _ = app_handle.emit("dora:log_batch", &batch);
                            batch.clear();
                        }
                    }
                    Ok(None) => {
                        // EOF: flush and exit
                        if !batch.is_empty() {
                            let _ = app_handle.emit("dora:log_batch", &batch);
                        }
                        log::debug!("Log stream for {node_name} ended (EOF)");
                        return;
                    }
                    Err(e) => {
                        if !batch.is_empty() {
                            let _ = app_handle.emit("dora:log_batch", &batch);
                        }
                        log::warn!("Error reading log line for {node_name}: {e}");
                        return;
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Log line parsing
// ---------------------------------------------------------------------------

/// Parse a single log line from dora logs output.
///
/// The `--follow` output format is: `HH:MM:SS stdout  node_name:  message`
/// The initial `--tail` output may just be the message without timestamp prefix.
pub fn parse_log_line(line: &str, default_node: &str) -> LogEntry {
    // Try to parse the structured format: "HH:MM:SS stream  node:  message"
    // Timestamp pattern: exactly 8 chars like "12:34:56"
    if line.len() >= 8 && is_timestamp(&line[..8]) {
        let rest = &line[8..].trim_start();

        // Split on first whitespace to get stream
        if let Some(space_idx) = rest.find(char::is_whitespace) {
            let stream = &rest[..space_idx];
            let after_stream = rest[space_idx..].trim_start();

            // Look for "node_name:" pattern
            if let Some(colon_idx) = after_stream.find(':') {
                let node = after_stream[..colon_idx].trim();
                let message = after_stream[colon_idx + 1..].trim_start();

                return LogEntry {
                    timestamp: line[..8].to_string(),
                    stream: stream.to_string(),
                    node: node.to_string(),
                    message: message.to_string(),
                };
            }

            // No colon -- treat rest as message
            return LogEntry {
                timestamp: line[..8].to_string(),
                stream: stream.to_string(),
                node: default_node.to_string(),
                message: after_stream.to_string(),
            };
        }
    }

    // Fallback: treat entire line as message with no timestamp
    LogEntry {
        timestamp: String::new(),
        stream: "stdout".to_string(),
        node: default_node.to_string(),
        message: line.to_string(),
    }
}

/// Check if a string looks like a timestamp (HH:MM:SS).
fn is_timestamp(s: &str) -> bool {
    let bytes = s.as_bytes();
    bytes.len() == 8
        && bytes[0].is_ascii_digit()
        && bytes[1].is_ascii_digit()
        && bytes[2] == b':'
        && bytes[3].is_ascii_digit()
        && bytes[4].is_ascii_digit()
        && bytes[5] == b':'
        && bytes[6].is_ascii_digit()
        && bytes[7].is_ascii_digit()
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_parse_follow_format() {
        let line = "12:34:56 stdout  camera_left_wrist:  Frame captured at 30fps";
        let entry = parse_log_line(line, "default");

        assert_eq!(entry.timestamp, "12:34:56");
        assert_eq!(entry.stream, "stdout");
        assert_eq!(entry.node, "camera_left_wrist");
        assert_eq!(entry.message, "Frame captured at 30fps");
    }

    #[test]
    fn test_parse_tail_format() {
        let line = "Starting camera node with device /dev/video0";
        let entry = parse_log_line(line, "camera_left_wrist");

        assert_eq!(entry.timestamp, "");
        assert_eq!(entry.stream, "stdout");
        assert_eq!(entry.node, "camera_left_wrist");
        assert_eq!(entry.message, "Starting camera node with device /dev/video0");
    }

    #[test]
    fn test_parse_stderr_format() {
        let line = "09:15:22 stderr  recorder:  Warning: buffer overflow";
        let entry = parse_log_line(line, "default");

        assert_eq!(entry.timestamp, "09:15:22");
        assert_eq!(entry.stream, "stderr");
        assert_eq!(entry.node, "recorder");
        assert_eq!(entry.message, "Warning: buffer overflow");
    }

    #[test]
    fn test_is_timestamp() {
        assert!(is_timestamp("12:34:56"));
        assert!(is_timestamp("00:00:00"));
        assert!(is_timestamp("23:59:59"));
        assert!(!is_timestamp("1234567"));
        assert!(!is_timestamp("12-34-56"));
        assert!(!is_timestamp("ab:cd:ef"));
    }
}
