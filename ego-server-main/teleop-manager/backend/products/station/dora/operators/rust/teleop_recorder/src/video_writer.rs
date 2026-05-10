//! Streaming Video Writer
//!
//! Pipes JPEG frames to a long-lived ffmpeg process during recording.
//! Finalization simply closes the stdin pipe and waits for ffmpeg to exit (<2s).
//!
//! Architecture:
//!   Recording: Camera JPEG → crossbeam channel → background thread → ffmpeg stdin (real-time)
//!   Finalize:  Close stdin pipe → wait for ffmpeg exit → done (<2s)

use std::io::Write;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Arc;
use std::thread::{self, JoinHandle};

use crossbeam::channel::{bounded, Receiver, Sender, TrySendError};
use parking_lot::Mutex;
use tracing::{debug, info, warn};

use crate::RecorderError;

/// A video frame with timestamp
#[derive(Clone)]
struct Frame {
    /// Raw JPEG data or BGR24 data
    data: Vec<u8>,
    /// Frame width (0 if JPEG)
    width: u32,
    /// Frame height (0 if JPEG)
    height: u32,
    /// Timestamp in nanoseconds
    timestamp_ns: i64,
    /// Whether this is JPEG-encoded
    is_jpeg: bool,
}

/// Streaming video writer that pipes JPEG frames to a long-lived ffmpeg process.
///
/// ffmpeg is spawned at creation time and frames are piped during recording.
/// Finalization closes the stdin pipe and waits for ffmpeg to exit (<2s).
pub struct BufferedVideoWriter {
    camera_name: String,
    fps: u32,

    /// Channel for sending frames to the writer thread
    frame_sender: Sender<Frame>,

    /// Background writer thread handle
    writer_thread: Option<JoinHandle<Result<(), RecorderError>>>,

    /// Shared state with writer thread
    running: Arc<AtomicBool>,
    /// Total frames pushed (successfully queued + dropped)
    frame_count: Arc<AtomicU64>,
    /// Frames actually written to ffmpeg by the writer thread
    written_count: Arc<AtomicU64>,
    /// Frames dropped due to full encoder queue
    drop_count: Arc<AtomicU64>,

    /// ffmpeg subprocess (shared for kill on discard)
    ffmpeg_process: Arc<Mutex<Option<Child>>>,

    /// Output video file path
    output_path: PathBuf,
}

impl BufferedVideoWriter {
    /// Channel capacity — 512 frames (~17s at 30fps, ~25MB per camera).
    /// Provides headroom for CPU spikes and thermal throttling while
    /// frames stream to ffmpeg in real-time.
    const CHANNEL_CAPACITY: usize = 512;

    /// Create a new streaming video writer.
    ///
    /// Spawns a long-lived ffmpeg subprocess that encodes frames in real-time.
    /// The `output_path` must be known at creation time (requires episode_index upfront).
    pub fn new(camera_name: String, fps: u32, output_path: PathBuf) -> Result<Self, RecorderError> {
        // Ensure output directory exists
        if let Some(parent) = output_path.parent() {
            std::fs::create_dir_all(parent)?;
        }

        // Write ffmpeg stderr to a log file next to the output video so it
        // doesn't fill the OS pipe buffer and deadlock the subprocess.
        let stderr_path = output_path.with_extension("ffmpeg.log");
        let stderr_file = std::fs::File::create(&stderr_path).map_err(|e| {
            RecorderError::Encoding(format!("Failed to create ffmpeg log {}: {}", stderr_path.display(), e))
        })?;

        // Spawn long-lived ffmpeg with fragmented MP4 for crash safety.
        // -f mjpeg: accept JPEG frames on stdin
        // -movflags frag_keyframe+empty_moov: file is decodable even if interrupted
        let mut ffmpeg = Command::new("ffmpeg")
            .args([
                "-y",
                "-nostats",
                "-loglevel",
                "warning",
                "-f",
                "mjpeg",
                "-r",
                &fps.to_string(),
                "-i",
                "-",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "30",
                "-g",
                "2",
                "-tune",
                "zerolatency",
                "-pix_fmt",
                "yuv420p",
                "-threads",
                "2",
                "-movflags",
                "frag_keyframe+empty_moov",
            ])
            .arg(&output_path)
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::from(stderr_file))
            .spawn()
            .map_err(|e| RecorderError::Encoding(format!("Failed to start ffmpeg: {}", e)))?;

        let stdin = ffmpeg.stdin.take().ok_or_else(|| {
            RecorderError::Encoding("Failed to open ffmpeg stdin".to_string())
        })?;

        let ffmpeg_process = Arc::new(Mutex::new(Some(ffmpeg)));
        let (sender, receiver) = bounded(Self::CHANNEL_CAPACITY);
        let running = Arc::new(AtomicBool::new(true));
        let frame_count = Arc::new(AtomicU64::new(0));
        let written_count = Arc::new(AtomicU64::new(0));
        let drop_count = Arc::new(AtomicU64::new(0));

        let thread_running = Arc::clone(&running);
        let thread_camera = camera_name.clone();
        let thread_written_count = Arc::clone(&written_count);

        // Spawn background writer thread that pipes frames to ffmpeg
        let writer_thread = thread::spawn(move || {
            Self::writer_loop(receiver, thread_running, stdin, thread_camera, thread_written_count)
        });

        info!(
            "Started streaming encoder for '{}' -> {}",
            camera_name,
            output_path.display()
        );

        Ok(Self {
            camera_name,
            fps,
            frame_sender: sender,
            writer_thread: Some(writer_thread),
            running,
            frame_count,
            written_count,
            drop_count,
            ffmpeg_process,
            output_path,
        })
    }

    /// Push a JPEG-encoded frame (zero-copy path)
    pub fn push_frame(&mut self, jpeg_data: &[u8], timestamp_ns: i64) -> Result<(), RecorderError> {
        self.send_frame(Frame {
            data: jpeg_data.to_vec(),
            width: 0,
            height: 0,
            timestamp_ns,
            is_jpeg: true,
        })
    }

    /// Push a raw BGR24 frame (converted to JPEG before piping to ffmpeg)
    pub fn push_frame_raw(
        &mut self,
        bgr_data: &[u8],
        width: u32,
        height: u32,
        timestamp_ns: i64,
    ) -> Result<(), RecorderError> {
        self.send_frame(Frame {
            data: bgr_data.to_vec(),
            width,
            height,
            timestamp_ns,
            is_jpeg: false,
        })
    }

    fn send_frame(&mut self, frame: Frame) -> Result<(), RecorderError> {
        match self.frame_sender.try_send(frame) {
            Ok(()) => {
                self.frame_count.fetch_add(1, Ordering::Relaxed);
                Ok(())
            }
            Err(TrySendError::Full(_)) => {
                self.drop_count.fetch_add(1, Ordering::Relaxed);
                warn!("Frame queue full for {}, dropping frame", self.camera_name);
                Ok(()) // Don't fail, just drop
            }
            Err(TrySendError::Disconnected(_)) => Err(RecorderError::InvalidState(
                "Writer thread disconnected".to_string(),
            )),
        }
    }

    /// Get current frame count
    pub fn frame_count(&self) -> u64 {
        self.frame_count.load(Ordering::Relaxed)
    }

    /// Get estimated memory usage in bytes (channel buffer only)
    pub fn memory_usage(&self) -> usize {
        // Estimate: queued frames * average JPEG size (~50KB)
        self.frame_sender.len() * 50_000
    }

    /// Get number of frames actually written to ffmpeg (may differ from frame_count due to drops)
    pub fn written_count(&self) -> u64 {
        self.written_count.load(Ordering::Relaxed)
    }

    /// Get number of frames dropped due to full encoder queue
    pub fn dropped_count(&self) -> u64 {
        self.drop_count.load(Ordering::Relaxed)
    }

    /// Get current queue depth (frames buffered in channel, not yet consumed by writer thread)
    pub fn queue_depth(&self) -> usize {
        self.frame_sender.len()
    }

    /// Finalize the recording — close ffmpeg stdin and wait for exit.
    ///
    /// This is fast (<2s) because encoding happened during recording.
    pub fn finalize(mut self) -> Result<(), RecorderError> {
        let t_total = std::time::Instant::now();

        // Signal writer thread to stop
        self.running.store(false, Ordering::SeqCst);

        // Join writer thread — this drains remaining frames and closes stdin (EOF)
        let t0 = std::time::Instant::now();
        if let Some(handle) = self.writer_thread.take() {
            handle
                .join()
                .map_err(|_| RecorderError::Encoding("Writer thread panicked".to_string()))??;
        }
        let drain_ms = t0.elapsed().as_millis();

        // Wait for ffmpeg to finish encoding its remaining buffer.
        // Use a polling loop with timeout to avoid blocking forever if ffmpeg hangs.
        let t0 = std::time::Instant::now();
        let ffmpeg_timeout = std::time::Duration::from_secs(30);
        let mut guard = self.ffmpeg_process.lock();
        if let Some(mut child) = guard.take() {
            let mut timed_out = false;
            let exit_status = loop {
                match child.try_wait() {
                    Ok(Some(status)) => break Some(status),
                    Ok(None) => {
                        if t0.elapsed() > ffmpeg_timeout {
                            warn!("FFmpeg timeout for '{}', killing process", self.camera_name);
                            let _ = child.kill();
                            let _ = child.wait();
                            timed_out = true;
                            break None;
                        }
                        std::thread::sleep(std::time::Duration::from_millis(50));
                    }
                    Err(e) => {
                        return Err(RecorderError::Encoding(format!(
                            "FFmpeg process error: {}", e
                        )));
                    }
                }
            };

            if timed_out {
                warn!("FFmpeg was killed after timeout for '{}'", self.camera_name);
            } else if let Some(status) = exit_status {
                if !status.success() {
                    let stderr_path = self.output_path.with_extension("ffmpeg.log");
                    let stderr = std::fs::read_to_string(&stderr_path).unwrap_or_default();
                    warn!(
                        "FFmpeg exited with {} for '{}': {}",
                        status, self.camera_name, stderr
                    );
                }
            }

            // Clean up the log file on success
            let stderr_path = self.output_path.with_extension("ffmpeg.log");
            let _ = std::fs::remove_file(&stderr_path);
        }
        let ffmpeg_wait_ms = t0.elapsed().as_millis();

        // Remux fragmented MP4 → regular MP4 so WebKitGTK <video> can play it.
        // This is a container-level copy (no re-encoding), typically <100ms.
        let t0 = std::time::Instant::now();
        let tmp_path = self.output_path.with_extension("remux.mp4");
        let remux_status = Command::new("ffmpeg")
            .args(["-y", "-i"])
            .arg(&self.output_path)
            .args(["-c", "copy", "-movflags", "+faststart"])
            .arg(&tmp_path)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();

        match remux_status {
            Ok(s) if s.success() => {
                let _ = std::fs::rename(&tmp_path, &self.output_path);
            }
            _ => {
                // Non-fatal: original fMP4 is still valid for playback in most players
                let _ = std::fs::remove_file(&tmp_path);
                warn!(
                    "Remux to regular MP4 failed for '{}', keeping fragmented version",
                    self.camera_name
                );
            }
        }
        let remux_ms = t0.elapsed().as_millis();

        eprintln!(
            "[teleop_recorder] camera '{}': drain={}ms, ffmpeg_wait={}ms, remux={}ms, total={}ms",
            self.camera_name, drain_ms, ffmpeg_wait_ms, remux_ms, t_total.elapsed().as_millis()
        );

        info!(
            "Finalized '{}': {} frames -> {}",
            self.camera_name,
            self.frame_count.load(Ordering::Relaxed),
            self.output_path.display()
        );

        Ok(())
    }

    /// Discard the recording — kill ffmpeg and delete output file
    pub fn discard(mut self) {
        self.running.store(false, Ordering::SeqCst);

        // Kill ffmpeg process immediately
        if let Some(mut child) = self.ffmpeg_process.lock().take() {
            let _ = child.kill();
            let _ = child.wait();
        }

        // Join writer thread (will exit on broken pipe or running=false)
        if let Some(handle) = self.writer_thread.take() {
            let _ = handle.join();
        }

        // Delete partially-written output file and stderr log
        let _ = std::fs::remove_file(&self.output_path);
        let _ = std::fs::remove_file(self.output_path.with_extension("ffmpeg.log"));
    }

    /// Maximum time the drain loop will spend flushing queued frames to ffmpeg.
    /// If ffmpeg can't consume data fast enough, we drop remaining frames rather
    /// than blocking forever. 10 seconds is generous — at 30fps ultrafast x264,
    /// draining 512 frames should take <5s even on slow hardware.
    const DRAIN_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(10);

    /// Background writer loop — pipes frames directly to ffmpeg stdin
    fn writer_loop(
        receiver: Receiver<Frame>,
        running: Arc<AtomicBool>,
        mut stdin: std::process::ChildStdin,
        camera_name: String,
        written_count: Arc<AtomicU64>,
    ) -> Result<(), RecorderError> {
        while running.load(Ordering::SeqCst) {
            match receiver.recv_timeout(std::time::Duration::from_millis(100)) {
                Ok(frame) => {
                    if let Err(e) = Self::write_frame(&mut stdin, &frame) {
                        warn!("Broken pipe for {}: {}", camera_name, e);
                        return Err(e);
                    }
                    written_count.fetch_add(1, Ordering::Relaxed);
                }
                Err(crossbeam::channel::RecvTimeoutError::Timeout) => continue,
                Err(crossbeam::channel::RecvTimeoutError::Disconnected) => break,
            }
        }

        // Drain remaining frames from channel with a timeout.
        // Without this timeout, write_all can block forever if ffmpeg's stdin
        // pipe is full and ffmpeg is stalled (disk full, CPU starved, encoding
        // error). The timeout ensures finalization always completes.
        let drain_deadline = std::time::Instant::now() + Self::DRAIN_TIMEOUT;
        let mut drained = 0u64;
        let remaining = receiver.len();
        while let Ok(frame) = receiver.try_recv() {
            if std::time::Instant::now() > drain_deadline {
                let skipped = receiver.len();
                warn!(
                    "Drain timeout for '{}': wrote {}/{} frames, dropping {} remaining",
                    camera_name, drained, remaining, skipped
                );
                break;
            }
            if Self::write_frame(&mut stdin, &frame).is_err() {
                warn!(
                    "Broken pipe during drain for '{}' after {}/{} frames",
                    camera_name, drained, remaining
                );
                break;
            }
            written_count.fetch_add(1, Ordering::Relaxed);
            drained += 1;
        }

        // Drop stdin closes the pipe → EOF signal to ffmpeg
        drop(stdin);
        debug!("Writer loop exited for '{}' (drained {} frames)", camera_name, drained);

        Ok(())
    }

    /// Write a single frame to ffmpeg stdin
    fn write_frame(
        stdin: &mut std::process::ChildStdin,
        frame: &Frame,
    ) -> Result<(), RecorderError> {
        if frame.is_jpeg {
            stdin.write_all(&frame.data).map_err(|e| {
                RecorderError::Encoding(format!("Write to ffmpeg failed: {}", e))
            })
        } else {
            // Convert BGR to JPEG for the mjpeg demuxer
            let jpeg = Self::bgr_to_jpeg(&frame.data, frame.width, frame.height)?;
            stdin.write_all(&jpeg).map_err(|e| {
                RecorderError::Encoding(format!("Write to ffmpeg failed: {}", e))
            })
        }
    }

    /// Convert raw BGR24 to JPEG (fallback for non-JPEG frames)
    fn bgr_to_jpeg(bgr_data: &[u8], width: u32, height: u32) -> Result<Vec<u8>, RecorderError> {
        use image::codecs::jpeg::JpegEncoder;
        use image::ImageEncoder;

        let expected = (width * height * 3) as usize;
        if bgr_data.len() != expected {
            return Err(RecorderError::Encoding(format!(
                "BGR size mismatch: expected {}, got {}",
                expected,
                bgr_data.len()
            )));
        }

        // BGR → RGB
        let mut rgb = vec![0u8; expected];
        for i in (0..expected).step_by(3) {
            rgb[i] = bgr_data[i + 2]; // R
            rgb[i + 1] = bgr_data[i + 1]; // G
            rgb[i + 2] = bgr_data[i]; // B
        }

        let mut buf = Vec::with_capacity(expected / 10);
        let encoder = JpegEncoder::new_with_quality(&mut buf, 85);
        encoder
            .write_image(&rgb, width, height, image::ExtendedColorType::Rgb8)
            .map_err(|e| RecorderError::Encoding(format!("JPEG encode: {}", e)))?;

        Ok(buf)
    }
}

impl Drop for BufferedVideoWriter {
    fn drop(&mut self) {
        self.running.store(false, Ordering::SeqCst);

        // Kill ffmpeg if still running
        if let Some(mut child) = self.ffmpeg_process.lock().take() {
            let _ = child.kill();
            let _ = child.wait();
        }

        // Join writer thread
        if let Some(handle) = self.writer_thread.take() {
            let _ = handle.join();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_writer_creation() {
        let temp = tempfile::tempdir().unwrap();
        let output = temp.path().join("test.mp4");
        let writer = BufferedVideoWriter::new("test".to_string(), 30, output);
        // May fail if ffmpeg not installed — skip gracefully
        if writer.is_err() {
            eprintln!("Skipping test: ffmpeg not available");
            return;
        }
        let writer = writer.unwrap();
        assert_eq!(writer.frame_count(), 0);
        writer.discard();
    }

    #[test]
    fn test_push_frame() {
        let temp = tempfile::tempdir().unwrap();
        let output = temp.path().join("test.mp4");
        let writer = BufferedVideoWriter::new("test".to_string(), 30, output);
        if writer.is_err() {
            eprintln!("Skipping test: ffmpeg not available");
            return;
        }
        let mut writer = writer.unwrap();

        // Push a fake JPEG frame (SOI marker)
        let fake_jpeg = vec![0xFF, 0xD8, 0xFF, 0xE0];
        let result = writer.push_frame(&fake_jpeg, 0);
        assert!(result.is_ok());
        assert_eq!(writer.frame_count(), 1);
        writer.discard();
    }

    /// Generate a valid minimal JPEG image (solid color)
    fn make_test_jpeg(width: u32, height: u32) -> Vec<u8> {
        use image::codecs::jpeg::JpegEncoder;
        use image::ImageEncoder;
        // Solid gray RGB image
        let rgb = vec![128u8; (width * height * 3) as usize];
        let mut buf = Vec::new();
        let encoder = JpegEncoder::new_with_quality(&mut buf, 80);
        encoder
            .write_image(&rgb, width, height, image::ExtendedColorType::Rgb8)
            .unwrap();
        buf
    }

    #[test]
    fn test_finalize_basic() {
        let temp = tempfile::tempdir().unwrap();
        let output = temp.path().join("finalize_basic.mp4");
        let writer = BufferedVideoWriter::new("test".to_string(), 30, output.clone());
        if writer.is_err() {
            eprintln!("Skipping test: ffmpeg not available");
            return;
        }
        let mut writer = writer.unwrap();

        let jpeg = make_test_jpeg(320, 240);
        for i in 0..30 {
            writer.push_frame(&jpeg, i * 33_000_000).unwrap();
        }
        assert_eq!(writer.frame_count(), 30);

        // Give writer thread time to pipe frames to ffmpeg
        std::thread::sleep(std::time::Duration::from_millis(500));

        let result = writer.finalize();
        assert!(result.is_ok(), "finalize failed: {:?}", result.err());
        assert!(output.exists(), "output file should exist");
        assert!(
            std::fs::metadata(&output).unwrap().len() > 0,
            "output file should be non-empty"
        );
    }

    #[test]
    fn test_finalize_with_buffered_frames() {
        // Simulate a burst of frames that fills the channel buffer,
        // forcing the drain loop to write many frames during finalize.
        let temp = tempfile::tempdir().unwrap();
        let output = temp.path().join("finalize_buffered.mp4");
        let writer = BufferedVideoWriter::new("test".to_string(), 30, output.clone());
        if writer.is_err() {
            eprintln!("Skipping test: ffmpeg not available");
            return;
        }
        let mut writer = writer.unwrap();

        let jpeg = make_test_jpeg(640, 480);
        // Push 150 frames (~5s at 30fps) as fast as possible
        for i in 0..150 {
            writer.push_frame(&jpeg, i * 33_000_000).unwrap();
        }

        // Do NOT sleep — finalize should drain the channel itself
        let start = std::time::Instant::now();
        let result = writer.finalize();
        let elapsed = start.elapsed();

        assert!(result.is_ok(), "finalize failed: {:?}", result.err());
        assert!(output.exists(), "output file should exist");
        assert!(
            std::fs::metadata(&output).unwrap().len() > 0,
            "output file should be non-empty"
        );
        eprintln!(
            "Finalize with buffered frames took {:.2}s",
            elapsed.as_secs_f64()
        );
        // Should complete in under 30 seconds even on slow hardware
        assert!(
            elapsed.as_secs() < 30,
            "finalize took too long: {:.2}s",
            elapsed.as_secs_f64()
        );
    }

    #[test]
    fn test_finalize_zero_frames() {
        // Edge case: finalize with no frames pushed
        let temp = tempfile::tempdir().unwrap();
        let output = temp.path().join("finalize_empty.mp4");
        let writer = BufferedVideoWriter::new("test".to_string(), 30, output.clone());
        if writer.is_err() {
            eprintln!("Skipping test: ffmpeg not available");
            return;
        }
        let writer = writer.unwrap();

        // Finalize immediately with zero frames — ffmpeg got no input
        let result = writer.finalize();
        // ffmpeg may exit with error (no input) — that's expected
        eprintln!("Zero-frame finalize result: {:?}", result);
    }

    #[test]
    fn test_finalize_parallel_cameras() {
        // Simulate bimanual setup: 3 cameras finalizing in parallel
        let temp = tempfile::tempdir().unwrap();
        let jpeg = make_test_jpeg(640, 480);

        let mut writers = Vec::new();
        for i in 0..3 {
            let output = temp.path().join(format!("camera_{}.mp4", i));
            let writer = BufferedVideoWriter::new(format!("cam{}", i), 30, output);
            if writer.is_err() {
                eprintln!("Skipping test: ffmpeg not available");
                return;
            }
            writers.push(writer.unwrap());
        }

        // Push 90 frames (~3s) to each camera
        for writer in &mut writers {
            for i in 0..90 {
                writer.push_frame(&jpeg, i * 33_000_000).unwrap();
            }
        }

        // Finalize all in parallel (same as production code)
        let start = std::time::Instant::now();
        let errors: Vec<String> = std::thread::scope(|s| {
            let handles: Vec<_> = writers
                .into_iter()
                .enumerate()
                .map(|(i, writer)| {
                    s.spawn(move || {
                        writer
                            .finalize()
                            .map_err(|e| format!("Camera {}: {}", i, e))
                    })
                })
                .collect();

            handles
                .into_iter()
                .filter_map(|h| h.join().ok().and_then(|r| r.err()))
                .collect()
        });
        let elapsed = start.elapsed();

        assert!(
            errors.is_empty(),
            "parallel finalize errors: {:?}",
            errors
        );
        eprintln!(
            "Parallel 3-camera finalize took {:.2}s",
            elapsed.as_secs_f64()
        );
        assert!(
            elapsed.as_secs() < 30,
            "parallel finalize took too long: {:.2}s",
            elapsed.as_secs_f64()
        );
    }
}
