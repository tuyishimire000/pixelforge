//! Dora CLI subprocess wrappers for daemon bootstrap and orphan cleanup.
//!
//! Only `dora up` (launching the coordinator/daemon) remains as a subprocess.
//! All other coordinator operations use direct TCP RPC via the `rpc` module.
//!
//! Key design decisions:
//! - `dora up` uses `Stdio::null()` so daemon children don't hold pipes open.
//! - After `dora up`, readiness is confirmed by polling TCP connect to the
//!   coordinator port (replaces sleep + `dora check` subprocess).
//! - Orphan cleanup uses a single combined regex for pgrep/pkill (~500ms total
//!   instead of 11 × 600ms sequential).

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;
use tokio::io::AsyncReadExt;
use tokio::process::Command;

use super::rpc;

// ---------------------------------------------------------------------------
// Binary resolution
// ---------------------------------------------------------------------------

/// Resolve the dora binary path.
///
/// Search order:
/// 1. `which dora` via PATH lookup (fast sync call)
/// 2. `~/.cargo/bin/dora` (common Rust install location)
///
/// Returns the absolute path to the dora binary, or an error if not found.
pub fn resolve_dora_binary() -> Result<PathBuf, String> {
    // 1. Try `which dora` (sync — this is a fast PATH lookup, not a long operation)
    if let Ok(output) = std::process::Command::new("which").arg("dora").output() {
        if output.status.success() {
            let path = String::from_utf8_lossy(&output.stdout).trim().to_string();
            if !path.is_empty() {
                return Ok(PathBuf::from(path));
            }
        }
    }

    // 2. Fallback: ~/.cargo/bin/dora
    if let Ok(home) = std::env::var("HOME") {
        let cargo_bin = PathBuf::from(&home).join(".cargo/bin/dora");
        if cargo_bin.exists() {
            return Ok(cargo_bin);
        }
    }

    Err("dora binary not found. Checked: PATH, ~/.cargo/bin/dora. \
         Install dora-cli with: cargo install dora-cli"
        .to_string())
}

/// Resolve the uv binary path.
///
/// Search order:
/// 1. `which uv` via PATH lookup
/// 2. `~/.local/bin/uv` (standalone installer location)
/// 3. `~/.cargo/bin/uv` (cargo install location)
///
/// Returns the absolute path to the uv binary, or an error if not found.
pub fn resolve_uv_binary() -> Result<PathBuf, String> {
    if let Ok(output) = std::process::Command::new("which").arg("uv").output() {
        if output.status.success() {
            let path = String::from_utf8_lossy(&output.stdout).trim().to_string();
            if !path.is_empty() {
                return Ok(PathBuf::from(path));
            }
        }
    }

    if let Ok(home) = std::env::var("HOME") {
        let local_bin = PathBuf::from(&home).join(".local/bin/uv");
        if local_bin.exists() {
            return Ok(local_bin);
        }
        let cargo_bin = PathBuf::from(&home).join(".cargo/bin/uv");
        if cargo_bin.exists() {
            return Ok(cargo_bin);
        }
    }

    Err("uv binary not found. Checked: PATH, ~/.local/bin/uv, ~/.cargo/bin/uv. \
         Install uv with: curl -LsSf https://astral.sh/uv/install.sh | sh"
        .to_string())
}

// ---------------------------------------------------------------------------
// Environment construction
// ---------------------------------------------------------------------------

/// Build the environment map for dora subprocesses.
///
/// This is critical for correct operation when the Tauri app is launched from
/// a .desktop file or GUI session with minimal environment. The map includes:
/// - `PATH`: uv bin + cargo bin + system PATH
/// - `PYTHONPATH`: project root (so `import api` and operator modules work)
/// - Propagated env vars: `RECORDER_DATASET_ROOT`, `MINIO_*`, `DORA_COORDINATOR_PORT`
pub fn build_dora_env(project_root: &Path) -> BTreeMap<String, String> {
    let mut env = BTreeMap::new();

    let home = std::env::var("HOME").unwrap_or_else(|_| "/root".to_string());

    // PATH: uv bin + cargo bin + system PATH
    // uv handles venv activation at runtime (via `uv: true` in the Start RPC),
    // so we don't need the .venv/bin on PATH. We just need uv and dora to be findable.
    let local_bin = PathBuf::from(&home).join(".local/bin");
    let cargo_bin = PathBuf::from(&home).join(".cargo/bin");
    let system_path = std::env::var("PATH").unwrap_or_default();
    env.insert(
        "PATH".to_string(),
        format!(
            "{}:{}:{}",
            local_bin.display(),
            cargo_bin.display(),
            system_path,
        ),
    );

    // PYTHONPATH: project root so Python operators can import modules
    env.insert(
        "PYTHONPATH".to_string(),
        project_root.to_string_lossy().to_string(),
    );

    // HOME: needed by many tools
    env.insert("HOME".to_string(), home);

    // UV_NO_SYNC: skip uv's venv sync check when spawning Python operators.
    // We run `uv sync` once before starting the dataflow (in session.rs), so
    // individual `uv run` invocations don't need to re-check. Without this,
    // all nodes contend on .venv/.lock simultaneously, causing camera nodes
    // to hang waiting for the lock ("Waiting to acquire exclusive lock").
    env.insert("UV_NO_SYNC".to_string(), "1".to_string());

    // Propagate recording and MinIO env vars from .env (loaded by dotenvy at startup)
    let propagate_keys = [
        "RECORDER_DATASET_ROOT",
        "MINIO_ENDPOINT",
        "MINIO_ACCESS_KEY",
        "MINIO_SECRET_KEY",
        "MINIO_BUCKET",
        "DORA_COORDINATOR_PORT",
    ];
    for key in &propagate_keys {
        if let Ok(val) = std::env::var(key) {
            env.insert(key.to_string(), val);
        }
    }

    env
}

// ---------------------------------------------------------------------------
// Stale process cleanup
// ---------------------------------------------------------------------------

/// Run `dora destroy` to clean up stale processes from previous sessions.
///
/// This is safe to call when nothing is running — errors are ignored.
/// Uses a 3-second timeout since this is best-effort startup cleanup.
pub async fn cleanup_stale(
    dora_bin: &Path,
    env: &BTreeMap<String, String>,
) -> Result<(), String> {
    let result = tokio::time::timeout(
        Duration::from_secs(3),
        Command::new(dora_bin)
            .arg("destroy")
            .envs(env)
            .output(),
    )
    .await;

    // Ignore all errors — cleanup is best-effort
    match result {
        Ok(Ok(output)) => {
            if !output.status.success() {
                log::debug!(
                    "dora destroy returned non-zero (expected if nothing was running): {}",
                    String::from_utf8_lossy(&output.stderr)
                );
            }
        }
        Ok(Err(e)) => {
            log::debug!("dora destroy spawn error (non-fatal): {e}");
        }
        Err(_) => {
            log::debug!("dora destroy timed out after 3s (non-fatal)");
        }
    }

    Ok(())
}

// ---------------------------------------------------------------------------
// Daemon management
// ---------------------------------------------------------------------------

/// Run `dora up` to start the coordinator and daemon.
///
/// Uses `Stdio::null()` for stdout/stderr because `dora up` spawns long-running
/// child processes (coordinator, daemon) that inherit piped handles. Using
/// `.output()` would block until those children exit — i.e. forever.
///
/// After spawning, polls TCP connect to the coordinator port every 50ms to
/// confirm readiness (replaces the old sleep + `dora check` subprocess).
pub async fn start_daemon(
    dora_bin: &Path,
    env: &BTreeMap<String, String>,
) -> Result<(), String> {
    // Spawn dora up with null stdin/stdout and piped stderr.
    // stdin/stdout are null because dora spawns long-running children
    // (coordinator, daemon) that inherit pipe handles. We pipe stderr to
    // capture error output, but use `child.wait()` instead of
    // `wait_with_output()` to avoid blocking on pipe EOF — the long-running
    // children keep the stderr pipe open indefinitely.
    let mut child = Command::new(dora_bin)
        .arg("up")
        .envs(env)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Failed to spawn dora up: {e}"))?;

    let child_id = child.id();

    // Take stderr handle before waiting — we'll read it separately.
    let stderr_handle = child.stderr.take();

    // Wait up to 15s for the dora up process to exit.
    // Uses `wait()` (not `wait_with_output()`) because wait_with_output
    // blocks until all pipe holders close, which never happens when
    // long-running children (coordinator, daemon) inherit the stderr pipe.
    let status = tokio::time::timeout(Duration::from_secs(15), child.wait())
        .await
        .map_err(|_| {
            // Kill the hung process before returning
            if let Some(pid) = child_id {
                let _ = nix_kill(pid);
            }
            "dora up timed out after 15s".to_string()
        })?
        .map_err(|e| format!("Failed to wait on dora up: {e}"))?;

    if !status.success() {
        // Read whatever stderr is available without waiting for pipe EOF.
        let stderr_text = if let Some(mut stderr) = stderr_handle {
            let mut buf = Vec::new();
            let _ = tokio::time::timeout(
                Duration::from_millis(200),
                stderr.read_to_end(&mut buf),
            )
            .await;
            String::from_utf8_lossy(&buf).to_string()
        } else {
            String::new()
        };
        log::warn!(
            "dora up returned non-zero exit code: {}. stderr: {}",
            status,
            stderr_text
        );
    }

    // Poll TCP connect to coordinator port until it accepts connections
    rpc::wait_for_coordinator(Duration::from_secs(3)).await?;
    log::info!("Coordinator TCP port is accepting connections");

    Ok(())
}

// ---------------------------------------------------------------------------
// Orphan process cleanup
// ---------------------------------------------------------------------------

/// Patterns matching orphaned dora and operator processes.
const ORPHAN_PATTERNS: &[&str] = &[
    "dora coordinator",
    "dora-coordinator",
    "dora daemon",
    "dora-daemon",
    "camera_node.py",
    "leader_node.py",
    "follower_node.py",
    "control_node.py",
    "recorder_node.py",
    "teleop_controller.py",
    "lerobot_inference_node.py",
];

/// Kill orphaned dora-daemon, dora-coordinator, and Python operator processes.
///
/// Uses pgrep to find matching PIDs, then kills by PID for safety (avoids
/// matching unrelated processes). Excludes our own PID.
///
/// 1. Fast check with pgrep -f (~10ms) — skip entirely if nothing matches.
/// 2. Collect PIDs (excluding self).
/// 3. Single SIGTERM via kill.
/// 4. 2s grace period (enough for nodes to begin return-home on SIGTERM).
/// 5. Single SIGKILL for survivors.
/// 6. Remove stale Unix socket.
pub async fn kill_orphan_processes() {
    let combined = ORPHAN_PATTERNS.join("|");
    let my_pid = std::process::id().to_string();

    // Collect matching PIDs (excluding ourselves)
    let pids = match Command::new("pgrep")
        .args(["-f", &combined])
        .output()
        .await
    {
        Ok(output) if output.status.success() => {
            String::from_utf8_lossy(&output.stdout)
                .lines()
                .map(|l| l.trim().to_string())
                .filter(|pid| !pid.is_empty() && *pid != my_pid)
                .collect::<Vec<_>>()
        }
        _ => {
            cleanup_socket();
            return;
        }
    };

    if pids.is_empty() {
        cleanup_socket();
        return;
    }

    log::info!("Killing {} orphan processes: {:?}", pids.len(), pids);

    // SIGTERM by PID
    let _ = Command::new("kill")
        .args(&pids)
        .output()
        .await;

    tokio::time::sleep(Duration::from_secs(2)).await;

    // SIGKILL for survivors
    let mut kill_args = vec!["-9".to_string()];
    kill_args.extend(pids);
    let _ = Command::new("kill")
        .args(&kill_args)
        .output()
        .await;

    cleanup_socket();

    // Wait 500ms for the kernel to reap killed processes
    tokio::time::sleep(Duration::from_millis(500)).await;

    // Verify processes actually died — log any survivors for diagnostics
    if let Ok(output) = Command::new("pgrep")
        .args(["-f", &combined])
        .output()
        .await
    {
        if output.status.success() {
            let survivors: Vec<String> = String::from_utf8_lossy(&output.stdout)
                .lines()
                .map(|l| l.trim().to_string())
                .filter(|pid| !pid.is_empty() && *pid != my_pid)
                .collect();
            if !survivors.is_empty() {
                log::error!(
                    "Failed to kill {} orphan processes (PIDs: {:?}) — they survived SIGKILL",
                    survivors.len(),
                    survivors,
                );
            }
        }
    }
}

/// Kill a process by PID (best-effort, used when we don't have the child handle).
fn nix_kill(pid: u32) -> std::io::Result<()> {
    unsafe {
        if libc::kill(pid as i32, libc::SIGKILL) == 0 {
            Ok(())
        } else {
            Err(std::io::Error::last_os_error())
        }
    }
}

/// Remove the stale control socket file if it exists.
fn cleanup_socket() {
    let socket_path = Path::new("/tmp/dora_teleop_control.sock");
    if socket_path.exists() {
        if let Err(e) = std::fs::remove_file(socket_path) {
            log::warn!("Failed to remove stale socket {}: {e}", socket_path.display());
        }
    }
}
