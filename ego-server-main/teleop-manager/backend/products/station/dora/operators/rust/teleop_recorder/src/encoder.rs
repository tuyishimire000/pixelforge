//! Dependency checker for external tools.

use std::process::{Command, Stdio};

use crate::RecorderError;

/// Validate that required external tools (ffmpeg) are available on PATH.
///
/// Call this early (e.g. at session creation) so missing dependencies surface
/// immediately rather than at finalize time after recording data.
pub fn check_dependencies() -> Result<(), RecorderError> {
    Command::new("ffmpeg")
        .arg("-version")
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map_err(|_| {
            RecorderError::MissingDependency(
                "ffmpeg not found on PATH. Install with: sudo apt-get install ffmpeg".into(),
            )
        })?;
    Ok(())
}
