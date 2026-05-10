//! Teleop Recorder Library
//!
//! High-performance recording library for teleoperation datasets in LeRobot v2.1 format.
//! Designed to be called from Python via PyO3 bindings.

mod dataset;
mod encoder;
mod parquet_writer;
mod video_writer;

use std::collections::HashMap;
use std::path::PathBuf;
use std::time::Instant;

use pyo3::prelude::*;
use thiserror::Error;

pub use dataset::DatasetManager;
pub use encoder::check_dependencies;
pub use parquet_writer::{EpisodeStats, ParquetWriter};
pub use video_writer::BufferedVideoWriter;

/// Errors that can occur during recording
#[derive(Error, Debug)]
pub enum RecorderError {
    #[error("IO error: {0}")]
    Io(#[from] std::io::Error),

    #[error("Encoding error: {0}")]
    Encoding(String),

    #[error("Parquet error: {0}")]
    Parquet(String),

    #[error("Invalid state: {0}")]
    InvalidState(String),

    #[error("Configuration error: {0}")]
    Config(String),

    #[error("Missing dependency: {0}")]
    MissingDependency(String),
}

impl From<RecorderError> for PyErr {
    fn from(err: RecorderError) -> PyErr {
        pyo3::exceptions::PyRuntimeError::new_err(err.to_string())
    }
}

/// Per-camera frame statistics
#[pyclass]
#[derive(Clone, Debug)]
pub struct CameraStats {
    #[pyo3(get)]
    pub name: String,
    /// Total frames pushed to the encoder channel
    #[pyo3(get)]
    pub frames_pushed: u64,
    /// Frames actually written to ffmpeg
    #[pyo3(get)]
    pub frames_written: u64,
    /// Frames dropped due to full encoder queue
    #[pyo3(get)]
    pub frames_dropped: u64,
    /// Current encoder queue depth (frames buffered, not yet encoded)
    #[pyo3(get)]
    pub queue_depth: u32,
}

#[pymethods]
impl CameraStats {
    fn __repr__(&self) -> String {
        format!(
            "CameraStats(name='{}', pushed={}, written={}, dropped={}, queue={})",
            self.name, self.frames_pushed, self.frames_written, self.frames_dropped, self.queue_depth
        )
    }
}

/// Status of an ongoing recording
#[pyclass]
#[derive(Clone, Debug)]
pub struct RecordingStatus {
    #[pyo3(get)]
    pub frame_count: u64,
    #[pyo3(get)]
    pub duration_secs: f64,
    #[pyo3(get)]
    pub memory_mb: f64,
    #[pyo3(get)]
    pub encoding_progress: Option<f64>,
    #[pyo3(get)]
    pub state_count: u64,
    #[pyo3(get)]
    pub action_count: u64,
    #[pyo3(get)]
    pub dropped_frames: u64,
    #[pyo3(get)]
    pub camera_stats: Vec<CameraStats>,
}

#[pymethods]
impl RecordingStatus {
    fn __repr__(&self) -> String {
        format!(
            "RecordingStatus(frames={}, duration={:.2}s, memory={:.1}MB, states={}, actions={}, dropped={})",
            self.frame_count, self.duration_secs, self.memory_mb, self.state_count, self.action_count, self.dropped_frames
        )
    }
}

/// Metadata for a completed episode
#[pyclass]
#[derive(Clone, Debug)]
pub struct EpisodeMetadata {
    #[pyo3(get)]
    pub episode_index: u32,
    #[pyo3(get)]
    pub frame_count: u64,
    #[pyo3(get)]
    pub duration_secs: f64,
    #[pyo3(get)]
    pub task: String,
    #[pyo3(get)]
    pub timestamp: String,
    #[pyo3(get)]
    pub fps: u32,
    #[pyo3(get)]
    pub dropped_frames: u64,
}

#[pymethods]
impl EpisodeMetadata {
    fn __repr__(&self) -> String {
        format!(
            "EpisodeMetadata(episode={}, frames={}, duration={:.2}s, fps={}, dropped={})",
            self.episode_index, self.frame_count, self.duration_secs, self.fps, self.dropped_frames
        )
    }
}

/// Handle for background finalization.
///
/// Created by `RecordingSession.prepare_finalize()` on the main thread,
/// then `run()` can be called from any thread. This avoids the `unsendable`
/// restriction on RecordingSession while keeping finalization off the event loop.
///
/// Uses `Mutex<Option<...>>` to satisfy PyO3's `Sync` requirement — the inner
/// `SessionState` is `Send` but not `Sync` (due to `ArrowWriter` internals).
#[pyclass]
pub struct FinalizeTask {
    inner: parking_lot::Mutex<Option<FinalizeTaskInner>>,
}

struct FinalizeTaskInner {
    session: SessionState,
    fps: u32,
    task_description: String,
}

#[pymethods]
impl FinalizeTask {
    /// Run finalization (safe to call from any thread).
    fn run(&self, py: Python<'_>, episode_index: u32) -> PyResult<EpisodeMetadata> {
        let inner = self.inner.lock().take().ok_or_else(|| {
            RecorderError::InvalidState("FinalizeTask already consumed".to_string())
        })?;

        let fps = inner.fps;
        let task_description = inner.task_description;
        let mut session = inner.session;

        py.allow_threads(move || -> Result<EpisodeMetadata, RecorderError> {
            finalize_session(&mut session, episode_index, fps, &task_description)
        })
        .map_err(|e| e.into())
    }
}

/// A latched camera frame waiting for primary camera sync.
/// Frames from all cameras are buffered here and only flushed to video
/// writers when the primary camera triggers, ensuring all videos have
/// the same frame count as the parquet file.
enum LatchedFrame {
    Jpeg { data: Vec<u8>, timestamp_ns: i64 },
    Raw { data: Vec<u8>, width: u32, height: u32, timestamp_ns: i64 },
}

/// Internal state for a recording session
struct SessionState {
    video_writers: HashMap<String, BufferedVideoWriter>,
    parquet_writer: ParquetWriter,
    dataset_manager: DatasetManager,
    start_time: Instant,
    frame_count: u64,
    state_update_count: u64,
    action_update_count: u64,
    is_finalizing: bool,
    finalize_progress: f64,
    /// Latest state from the 62.5 Hz producer, latched for camera-triggered writes
    latest_state: Option<Vec<f64>>,
    /// Latest action from the 62.5 Hz producer, latched for camera-triggered writes
    latest_action: Option<Vec<f64>>,
    /// Latest frame per camera, flushed to video writers on primary camera tick
    latest_frames: HashMap<String, LatchedFrame>,
    /// Wall-clock time of the first primary camera frame
    first_frame_time: Option<Instant>,
    /// Wall-clock time of the most recent primary camera frame
    last_frame_time: Option<Instant>,
    /// Number of dropped frames detected via gap analysis
    dropped_frames: u64,
}

/// A recording session that captures video and robot state data
#[pyclass(unsendable)]
pub struct RecordingSession {
    state: Option<SessionState>,
    dataset_path: PathBuf,
    camera_names: Vec<String>,
    fps: u32,
    state_dim: usize,
    action_dim: usize,
    bimanual: bool,
    task_description: String,
    camera_resolutions: Option<HashMap<String, (u32, u32)>>,
}

#[pymethods]
impl RecordingSession {
    /// Create a new recording session
    ///
    /// # Arguments
    /// * `dataset_path` - Path to the dataset directory
    /// * `camera_names` - List of camera names (e.g., ["wrist", "env1", "env2"])
    /// * `fps` - Video frames per second (typically 30)
    /// * `state_dim` - Dimension of state vector (7 for single-arm, 14 for bimanual)
    /// * `action_dim` - Dimension of action vector (7 for single-arm, 14 for bimanual)
    /// * `task_description` - Description of the task being recorded
    /// * `bimanual` - Whether this is a bimanual recording (14-DOF)
    /// * `camera_resolutions` - Optional map of camera_name -> [height, width]
    #[new]
    #[pyo3(signature = (dataset_path, camera_names, fps=30, state_dim=7, action_dim=7, task_description="", bimanual=false, camera_resolutions=None))]
    fn new(
        dataset_path: &str,
        camera_names: Vec<String>,
        fps: u32,
        state_dim: usize,
        action_dim: usize,
        task_description: &str,
        bimanual: bool,
        camera_resolutions: Option<HashMap<String, Vec<u32>>>,
    ) -> PyResult<Self> {
        let path = PathBuf::from(dataset_path);

        // Ensure dataset directory exists
        std::fs::create_dir_all(&path)?;

        // Convert Vec<u32> -> (u32, u32) tuple for internal use
        let resolutions = camera_resolutions.map(|map| {
            map.into_iter()
                .filter_map(|(name, dims)| {
                    if dims.len() >= 2 {
                        Some((name, (dims[0], dims[1])))
                    } else {
                        None
                    }
                })
                .collect::<HashMap<String, (u32, u32)>>()
        });

        Ok(Self {
            state: None,
            dataset_path: path,
            camera_names,
            fps,
            state_dim,
            action_dim,
            bimanual,
            task_description: task_description.to_string(),
            camera_resolutions: resolutions,
        })
    }

    /// Start a new episode recording
    ///
    /// # Arguments
    /// * `episode_index` - Index of this episode (needed to compute video output paths upfront)
    #[pyo3(signature = (episode_index=0))]
    fn start_episode(&mut self, episode_index: u32) -> PyResult<()> {
        // Validate ffmpeg is available before recording, so errors surface
        // immediately rather than at finalize after data has been collected.
        encoder::check_dependencies()?;

        if self.state.is_some() {
            return Err(RecorderError::InvalidState(
                "Recording already in progress".to_string(),
            )
            .into());
        }

        // Create video writers for each camera with output paths computed upfront.
        // This enables streaming encoding: ffmpeg is spawned now and frames are
        // piped during recording, making finalization <2s.
        let mut video_writers = HashMap::new();
        for name in &self.camera_names {
            let video_path = self
                .dataset_path
                .join("videos")
                .join("chunk-000")
                .join(format!("observation.images.{}", name))
                .join(format!("episode_{:06}.mp4", episode_index));

            let writer = BufferedVideoWriter::new(name.clone(), self.fps, video_path)?;
            video_writers.insert(name.clone(), writer);
        }

        // Create dataset manager first to compute global offset and task index
        let dataset_manager = DatasetManager::new(
            &self.dataset_path,
            &self.camera_names,
            self.fps,
            self.state_dim,
            self.action_dim,
            &self.task_description,
            self.bimanual,
            self.camera_resolutions.clone(),
        )?;

        let global_index_offset = dataset_manager.get_total_frames();
        let task_index = dataset_manager.get_or_create_task_index()?;

        // Create incremental parquet writer with full context upfront
        let parquet_path = self
            .dataset_path
            .join("data")
            .join("chunk-000")
            .join(format!("episode_{:06}.parquet", episode_index));

        let parquet_writer = ParquetWriter::new(
            parquet_path,
            self.state_dim,
            self.action_dim,
            self.fps,
            &self.camera_names,
            episode_index,
            global_index_offset,
            task_index,
        )?;

        self.state = Some(SessionState {
            video_writers,
            parquet_writer,
            dataset_manager,
            start_time: Instant::now(),
            frame_count: 0,
            state_update_count: 0,
            action_update_count: 0,
            is_finalizing: false,
            finalize_progress: 0.0,
            latest_state: None,
            latest_action: None,
            latest_frames: HashMap::new(),
            first_frame_time: None,
            last_frame_time: None,
            dropped_frames: 0,
        });

        Ok(())
    }

    /// Push a JPEG-encoded frame for a camera
    ///
    /// Frames are latched per camera and only flushed to video writers when
    /// the primary camera (first in camera_names) triggers. This ensures all
    /// camera videos have exactly the same frame count as the parquet file.
    ///
    /// # Arguments
    /// * `camera_name` - Name of the camera (must match one from constructor)
    /// * `jpeg_data` - JPEG-encoded frame data
    /// * `timestamp_ns` - Timestamp in nanoseconds
    fn push_frame(
        &mut self,
        camera_name: &str,
        jpeg_data: &[u8],
        timestamp_ns: i64,
    ) -> PyResult<()> {
        let is_primary = self
            .camera_names
            .first()
            .map_or(false, |first| first == camera_name);
        let fps = self.fps;

        let session = self.state.as_mut().ok_or_else(|| {
            RecorderError::InvalidState("No recording in progress".to_string())
        })?;

        // Don't accept frames until both state and action have been received
        // at least once, so the video and parquet stay in sync.
        if session.latest_state.is_none() || session.latest_action.is_none() {
            return Ok(());
        }

        // Latch this camera's frame (overwriting any previous unsynced frame)
        session.latest_frames.insert(
            camera_name.to_string(),
            LatchedFrame::Jpeg {
                data: jpeg_data.to_vec(),
                timestamp_ns,
            },
        );

        // Primary camera triggers synchronized flush of ALL cameras + parquet
        if is_primary {
            flush_latched_frames(session)?;
            on_primary_frame(fps, session)?;
        }

        Ok(())
    }

    /// Push a raw BGR frame for a camera (will be encoded to JPEG)
    ///
    /// Like push_frame, frames are latched and synchronized to the primary camera.
    ///
    /// # Arguments
    /// * `camera_name` - Name of the camera
    /// * `bgr_data` - Raw BGR24 frame data (height * width * 3 bytes)
    /// * `width` - Frame width
    /// * `height` - Frame height
    /// * `timestamp_ns` - Timestamp in nanoseconds
    fn push_frame_raw(
        &mut self,
        camera_name: &str,
        bgr_data: &[u8],
        width: u32,
        height: u32,
        timestamp_ns: i64,
    ) -> PyResult<()> {
        let is_primary = self
            .camera_names
            .first()
            .map_or(false, |first| first == camera_name);
        let fps = self.fps;

        let session = self.state.as_mut().ok_or_else(|| {
            RecorderError::InvalidState("No recording in progress".to_string())
        })?;

        if session.latest_state.is_none() || session.latest_action.is_none() {
            return Ok(());
        }

        // Latch this camera's raw frame
        session.latest_frames.insert(
            camera_name.to_string(),
            LatchedFrame::Raw {
                data: bgr_data.to_vec(),
                width,
                height,
                timestamp_ns,
            },
        );

        // Primary camera triggers synchronized flush + parquet write
        if is_primary {
            flush_latched_frames(session)?;
            on_primary_frame(fps, session)?;
        }

        Ok(())
    }

    /// Push robot state (joint positions and velocities)
    ///
    /// State is latched (not written to parquet immediately). The latest
    /// value is captured when the primary camera triggers a parquet write.
    ///
    /// # Arguments
    /// * `position` - Joint positions (7 or 14 DOF)
    /// * `velocity` - Joint velocities (kept for API compat, not stored)
    /// * `timestamp_ns` - Timestamp in nanoseconds (kept for API compat, not stored)
    fn push_state(
        &mut self,
        position: Vec<f64>,
        velocity: Vec<f64>,
        timestamp_ns: i64,
    ) -> PyResult<()> {
        let _ = (velocity, timestamp_ns); // API compat — not needed for incremental writer

        let session = self.state.as_mut().ok_or_else(|| {
            RecorderError::InvalidState("No recording in progress".to_string())
        })?;

        session.latest_state = Some(position);
        session.state_update_count += 1;

        Ok(())
    }

    /// Push action command
    ///
    /// Action is latched (not written to parquet immediately). The latest
    /// value is captured when the primary camera triggers a parquet write.
    ///
    /// # Arguments
    /// * `position` - Commanded joint positions (7 or 14 DOF)
    /// * `timestamp_ns` - Timestamp in nanoseconds (kept for API compat, not stored)
    fn push_action(&mut self, position: Vec<f64>, timestamp_ns: i64) -> PyResult<()> {
        let _ = timestamp_ns; // API compat — not needed for incremental writer

        let session = self.state.as_mut().ok_or_else(|| {
            RecorderError::InvalidState("No recording in progress".to_string())
        })?;

        session.latest_action = Some(position);
        session.action_update_count += 1;

        Ok(())
    }

    /// Get current recording status
    fn get_status(&mut self) -> PyResult<RecordingStatus> {
        match self.state.as_ref() {
            Some(session) => {
                let elapsed = session.start_time.elapsed().as_secs_f64();
                let memory_mb = self.estimate_memory_usage(session);

                let camera_stats = session.video_writers.iter().map(|(name, writer)| {
                    CameraStats {
                        name: name.clone(),
                        frames_pushed: writer.frame_count(),
                        frames_written: writer.written_count(),
                        frames_dropped: writer.dropped_count(),
                        queue_depth: writer.queue_depth() as u32,
                    }
                }).collect();

                Ok(RecordingStatus {
                    frame_count: session.frame_count,
                    duration_secs: elapsed,
                    memory_mb,
                    encoding_progress: if session.is_finalizing {
                        Some(session.finalize_progress)
                    } else {
                        None
                    },
                    state_count: session.state_update_count,
                    action_count: session.action_update_count,
                    dropped_frames: session.dropped_frames,
                    camera_stats,
                })
            }
            None => Ok(RecordingStatus {
                frame_count: 0,
                duration_secs: 0.0,
                memory_mb: 0.0,
                encoding_progress: None,
                state_count: 0,
                action_count: 0,
                dropped_frames: 0,
                camera_stats: vec![],
            }),
        }
    }

    /// Extract state for background finalization.
    ///
    /// Must be called on the thread that created this session (unsendable).
    /// Returns a `FinalizeTask` that can be passed to any thread.
    fn prepare_finalize(&mut self) -> PyResult<FinalizeTask> {
        let mut session = self.state.take().ok_or_else(|| {
            RecorderError::InvalidState("No recording in progress".to_string())
        })?;

        session.is_finalizing = true;

        Ok(FinalizeTask {
            inner: parking_lot::Mutex::new(Some(FinalizeTaskInner {
                session,
                fps: self.fps,
                task_description: self.task_description.clone(),
            })),
        })
    }

    /// Discard the current recording without saving
    fn discard(&mut self) -> PyResult<()> {
        if let Some(mut session) = self.state.take() {
            // Clean up video writers (they handle their own temp files)
            for (_, writer) in session.video_writers.drain() {
                writer.discard();
            }
            // Clean up partial parquet file
            session.parquet_writer.discard();
        }

        Ok(())
    }

    /// Check if a recording is in progress
    fn is_recording(&mut self) -> bool {
        self.state.is_some()
    }
}

/// Pure-Rust finalization logic — no PyO3 types, safe to call from any thread.
fn finalize_session(
    session: &mut SessionState,
    episode_index: u32,
    fps: u32,
    task_description: &str,
) -> Result<EpisodeMetadata, RecorderError> {
    let finalize_start = Instant::now();

    let dropped_frames = session.dropped_frames;

    // Finalize parquet BEFORE video — parquet flush is fast (<100ms) and must
    // complete even if ffmpeg hangs. The upload queue checks parquet file size
    // to validate the recording, so it must be on disk before we risk blocking
    // on ffmpeg subprocess cleanup.
    let t0 = Instant::now();
    let stats = session.parquet_writer.finalize()?;
    let parquet_ms = t0.elapsed().as_millis();
    eprintln!(
        "[teleop_recorder] finalize: parquet flush = {}ms ({} rows)",
        parquet_ms, stats.rows_written
    );

    // Log per-camera frame counts before finalization
    for (name, writer) in &session.video_writers {
        eprintln!(
            "[teleop_recorder] finalize: camera '{}' — {} pushed, {} written, {} dropped, {} queued",
            name,
            writer.frame_count(),
            writer.written_count(),
            writer.dropped_count(),
            writer.queue_depth(),
        );
    }

    // Finalize all cameras in parallel — this is now fast (<2s total) because
    // encoding happened during recording via streaming ffmpeg processes.
    // Each finalize() just closes the ffmpeg stdin pipe and waits for exit.
    let camera_writers: Vec<(String, BufferedVideoWriter)> =
        session.video_writers.drain().collect();

    let t0 = Instant::now();
    let errors: Vec<String> = std::thread::scope(|s| {
        let handles: Vec<_> = camera_writers
            .into_iter()
            .map(|(name, writer)| {
                s.spawn(move || {
                    let cam_start = Instant::now();
                    let result = writer
                        .finalize()
                        .map_err(|e| format!("Camera '{}': {}", name, e));
                    eprintln!(
                        "[teleop_recorder] finalize: camera '{}' = {}ms",
                        name,
                        cam_start.elapsed().as_millis()
                    );
                    result
                })
            })
            .collect();

        handles
            .into_iter()
            .filter_map(|h| h.join().ok().and_then(|r| r.err()))
            .collect()
    });
    let video_ms = t0.elapsed().as_millis();
    eprintln!("[teleop_recorder] finalize: all video = {}ms", video_ms);

    if !errors.is_empty() {
        return Err(RecorderError::Encoding(format!(
            "Encoding failed for cameras: {}",
            errors.join("; ")
        )));
    }
    let frame_count = stats.rows_written;

    // Derive duration from frame count rather than wall-clock time.
    let duration_secs = frame_count as f64 / fps as f64;

    // Update dataset metadata with pre-computed statistics (no data copying)
    let t0 = Instant::now();
    session.dataset_manager.add_episode(
        episode_index,
        frame_count,
        duration_secs,
        &stats.state_stats,
        &stats.action_stats,
    )?;
    let meta_ms = t0.elapsed().as_millis();
    eprintln!(
        "[teleop_recorder] finalize: metadata = {}ms | TOTAL = {}ms",
        meta_ms,
        finalize_start.elapsed().as_millis()
    );

    let timestamp = chrono::Utc::now().to_rfc3339();

    Ok(EpisodeMetadata {
        episode_index,
        frame_count,
        duration_secs,
        task: task_description.to_string(),
        timestamp,
        fps,
        dropped_frames,
    })
}

/// Flush all latched camera frames to their respective video writers.
/// Called when the primary camera triggers, ensuring all cameras write
/// exactly one frame per primary camera tick. Frames are NOT drained —
/// they stay latched so that if a secondary camera misses the next tick,
/// its most recent frame is repeated, keeping all video files at the
/// same frame count as the parquet file.
fn flush_latched_frames(session: &mut SessionState) -> Result<(), RecorderError> {
    // Collect names first to avoid borrow conflict between latest_frames and video_writers
    let names: Vec<String> = session.latest_frames.keys().cloned().collect();

    for name in &names {
        // Split borrows: get frame data by ref, then writer by mut ref
        let (data_clone, ts, raw_dims) = match session.latest_frames.get(name) {
            Some(LatchedFrame::Jpeg { data, timestamp_ns }) => {
                (data.clone(), *timestamp_ns, None)
            }
            Some(LatchedFrame::Raw { data, width, height, timestamp_ns }) => {
                (data.clone(), *timestamp_ns, Some((*width, *height)))
            }
            None => continue,
        };

        if let Some(writer) = session.video_writers.get_mut(name) {
            if let Some((w, h)) = raw_dims {
                writer.push_frame_raw(&data_clone, w, h, ts)?;
            } else {
                writer.push_frame(&data_clone, ts)?;
            }
        }
    }

    Ok(())
}

/// Called when the primary camera delivers a frame. Writes the latched
/// state + action to parquet (one row per video frame) and tracks timing
/// for drop detection and accurate duration.
fn on_primary_frame(fps: u32, session: &mut SessionState) -> Result<(), RecorderError> {
    let now = Instant::now();

    // Drop detection: if the gap since the last frame is > 1.5 frame periods,
    // estimate how many frames were missed.
    if let Some(prev) = session.last_frame_time {
        let gap = now.duration_since(prev).as_secs_f64();
        let frame_period = 1.0 / fps as f64;
        if gap > 1.5 * frame_period {
            let missed = (gap * fps as f64).round() as u64 - 1;
            session.dropped_frames += missed;
        }
    }

    // Track first/last frame times for data-driven duration
    if session.first_frame_time.is_none() {
        session.first_frame_time = Some(now);
    }
    session.last_frame_time = Some(now);

    // Write latched state + action to parquet. If state/action haven't
    // arrived yet (very start of recording), skip the parquet write —
    // the video frame is still recorded.
    if let (Some(state), Some(action)) = (&session.latest_state, &session.latest_action) {
        session.parquet_writer.push_state(state.clone())?;
        session.parquet_writer.push_action(action.clone())?;
        session.frame_count += 1;
    }

    Ok(())
}

impl RecordingSession {
    fn estimate_memory_usage(&self, session: &SessionState) -> f64 {
        let mut total_bytes: u64 = 0;

        // Estimate video buffer memory
        for writer in session.video_writers.values() {
            total_bytes += writer.memory_usage() as u64;
        }

        // Estimate parquet buffer memory (single writer for both state+action)
        total_bytes += session.parquet_writer.memory_usage() as u64;

        total_bytes as f64 / (1024.0 * 1024.0)
    }
}

/// Python module initialization
#[pymodule]
fn teleop_recorder(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<RecordingSession>()?;
    m.add_class::<RecordingStatus>()?;
    m.add_class::<CameraStats>()?;
    m.add_class::<EpisodeMetadata>()?;
    m.add_class::<FinalizeTask>()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_session_creation() {
        let session = RecordingSession::new(
            "/tmp/test_dataset",
            vec!["wrist".to_string(), "env1".to_string()],
            30,
            7,
            7,
            "test task",
            false,
            None,
        );
        assert!(session.is_ok());
    }
}
