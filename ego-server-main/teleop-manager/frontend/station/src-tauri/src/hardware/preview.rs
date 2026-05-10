//! Camera preview thread management for the hardware setup page.
//!
//! Provides ~10fps live preview thumbnails by capturing V4L2 frames in
//! dedicated `std::thread`s (NOT tokio -- V4L2 is blocking I/O) and
//! emitting base64 JPEG images via Tauri events.

use crate::hardware::CameraSettings;
use crate::ipc_protocol::CameraFrameItem;
use crate::state::AppState;
use parking_lot::Mutex;
use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Duration;
use tauri::Emitter;
use v4l::video::Capture;

/// Maximum preview resolution. 320x240 is plenty for the small UI
/// thumbnail and keeps base64 JPEG frames under ~10KB, dramatically
/// reducing IPC overhead vs the old 640x480 (which produced ~60-80KB).
const PREVIEW_MAX_WIDTH: u32 = 320;
const PREVIEW_MAX_HEIGHT: u32 = 240;

/// Timeout (ms) for poll() on the V4L2 fd before each frame capture.
/// 2s is generous — healthy cameras deliver frames in <100ms at 30fps.
const POLL_TIMEOUT_MS: i32 = 2000;

/// After this many consecutive poll timeouts, emit an error and exit
/// the preview thread. At 2s per timeout this means ~6s max hang.
const MAX_CONSECUTIVE_TIMEOUTS: u32 = 3;

/// Max time (ms) to wait for a preview thread to join during stop.
/// If the thread is stuck in V4L2, we detach it (the stop flag is set;
/// it'll exit whenever the kernel returns).
const JOIN_TIMEOUT: Duration = Duration::from_secs(5);

/// Start a camera preview thread for the given device path.
///
/// Runs in a dedicated `std::thread` (V4L2 is blocking). Captures frames
/// from the camera, encodes them as JPEG, and emits base64-encoded images
/// via Tauri events at ~10fps.
///
/// On EBUSY or other open errors, emits a single error event and returns
/// without crashing.
///
/// The thread checks `stop_flag` each iteration and exits when set to true.
pub fn start_preview(
    device_path: String,
    app_handle: tauri::AppHandle,
    stop_flag: Arc<AtomicBool>,
    settings: Option<CameraSettings>,
    app_state: Arc<AppState>,
    stagger_delay_ms: u64,
) {
    use v4l::io::traits::CaptureStream;

    // Stagger camera opens to avoid USB bandwidth contention when
    // multiple previews start simultaneously (e.g. hardware setup page).
    if stagger_delay_ms > 0 {
        log::info!("Preview: staggering {device_path} by {stagger_delay_ms}ms");
        std::thread::sleep(Duration::from_millis(stagger_delay_ms));
    }

    // Open the device
    let mut dev = match v4l::Device::with_path(&device_path) {
        Ok(d) => d,
        Err(e) => {
            log::warn!("Preview: cannot open {device_path}: {e}");
            let event_name = format!("hardware:camera-preview-error:{}", device_path);
            let payload = serde_json::json!({ "error": format!("Camera in use or unavailable: {e}") });
            let _ = app_handle.emit(&event_name, &payload);
            return;
        }
    };

    // Apply camera settings (resolution, exposure, white balance) if provided.
    // Preview caps resolution at PREVIEW_MAX_WIDTH×PREVIEW_MAX_HEIGHT for performance
    // but applies exposure/WB faithfully so the operator can validate image quality.
    if let Some(ref s) = settings {
        // Set resolution — use min of configured and preview max
        let width = s.width.min(PREVIEW_MAX_WIDTH);
        let height = s.height.min(PREVIEW_MAX_HEIGHT);

        // Try MJPEG first (less CPU), fall back to YUYV
        let mjpeg_fmt = v4l::Format::new(width, height, v4l::FourCC::new(b"MJPG"));
        if dev.set_format(&mjpeg_fmt).is_err() {
            let yuyv_fmt = v4l::Format::new(width, height, v4l::FourCC::new(b"YUYV"));
            if let Err(e) = dev.set_format(&yuyv_fmt) {
                log::debug!("Preview: failed to set format for {device_path}: {e}");
                // Continue with whatever default the driver picks
            }
        }

        // Apply V4L2 exposure controls
        apply_v4l2_controls(&dev, s);
    }

    // Try to get current format for decoding
    let format = dev.format().ok();
    let fourcc = format.as_ref().map(|f| f.fourcc);

    // Grab the raw fd BEFORE creating the stream (which borrows &mut dev).
    // We need it for poll() to add a timeout around the blocking V4L2 read.
    let fd = dev.handle().fd();

    // Create mmap stream with 4 buffers (the v4l crate default).
    // Must be ≥2: the external poll() gates stream.next(), but buffer
    // re-queuing happens *inside* next(). With 1 buffer the driver has
    // nothing to fill after the first DQBUF, so poll() always times out.
    let mut stream = match v4l::io::mmap::Stream::with_buffers(
        &mut dev,
        v4l::buffer::Type::VideoCapture,
        4,
    ) {
        Ok(s) => s,
        Err(e) => {
            log::warn!("Preview: cannot create stream for {device_path}: {e}");
            let event_name = format!("hardware:camera-preview-error:{}", device_path);
            let payload = serde_json::json!({ "error": format!("Failed to start capture: {e}") });
            let _ = app_handle.emit(&event_name, &payload);
            return;
        }
    };

    // Read actual format after negotiation for width/height in the cache item
    let actual_width = format.as_ref().map(|f| f.width).unwrap_or(640);
    let actual_height = format.as_ref().map(|f| f.height).unwrap_or(480);

    log::info!("Preview started for {device_path}");

    let mut consecutive_timeouts: u32 = 0;
    // Warmup: discard first frames. Uninitialized V4L2 DMA buffers produce
    // solid-color frames (green in YUYV) before the sensor delivers real data.
    let warmup_count: u32 = 5;
    let mut frames_captured: u32 = 0;
    // Gate: for YUYV, suppress solid frames until first real frame arrives.
    let is_yuyv = fourcc.as_ref().map_or(false, |cc| *cc == v4l::FourCC::new(b"YUYV"));
    let mut solid_gate_passed = !is_yuyv; // only gate YUYV; MJPG frames are fine

    loop {
        // Check stop flag
        if stop_flag.load(Ordering::Relaxed) {
            log::info!("Preview stopped for {device_path}");
            break;
        }

        // Poll the V4L2 fd with timeout — prevents blocking forever when
        // USB bandwidth contention stalls a camera (e.g. two RealSense on
        // the same bus). Without this, stream.next() blocks indefinitely.
        let mut pfd = [libc::pollfd {
            fd,
            events: libc::POLLIN,
            revents: 0,
        }];
        let ready = unsafe { libc::poll(pfd.as_mut_ptr(), 1, POLL_TIMEOUT_MS) };

        // Re-check stop flag after waking from poll
        if stop_flag.load(Ordering::Relaxed) {
            log::info!("Preview stopped for {device_path}");
            break;
        }

        if ready == 0 {
            // Timeout — camera didn't produce a frame in time
            consecutive_timeouts += 1;
            log::warn!(
                "Preview: poll timeout for {device_path} ({consecutive_timeouts}/{MAX_CONSECUTIVE_TIMEOUTS})"
            );
            if consecutive_timeouts >= MAX_CONSECUTIVE_TIMEOUTS {
                log::error!(
                    "Preview: {device_path} stalled after {MAX_CONSECUTIVE_TIMEOUTS} consecutive timeouts, stopping"
                );
                let event_name = format!("hardware:camera-preview-error:{}", device_path);
                let payload = serde_json::json!({
                    "error": "Camera stalled — no frames received. Try a different USB port."
                });
                let _ = app_handle.emit(&event_name, &payload);
                break;
            }
            continue;
        }

        if ready < 0 {
            // poll() error (EINTR is possible but rare here)
            let errno = std::io::Error::last_os_error();
            log::warn!("Preview: poll error for {device_path}: {errno}");
            break;
        }

        // Reset timeout counter on successful poll
        consecutive_timeouts = 0;

        // Grab a frame — poll said POLLIN so this should return promptly
        let (buf, _meta) = match stream.next() {
            Ok(frame) => frame,
            Err(e) => {
                log::warn!("Preview: frame capture error for {device_path}: {e}");
                break;
            }
        };

        frames_captured += 1;

        // Phase 1: Discard warmup frames (flush stale DMA buffers)
        if frames_captured <= warmup_count {
            std::thread::sleep(Duration::from_millis(67));
            continue;
        }

        // Phase 2: For YUYV, suppress solid-color frames until first real frame
        if !solid_gate_passed {
            if is_solid_yuyv_frame(buf) {
                std::thread::sleep(Duration::from_millis(67));
                continue;
            }
            solid_gate_passed = true;
            log::info!(
                "Preview: {device_path} first real frame after {} captures",
                frames_captured
            );
        }

        // Encode frame to JPEG
        let jpeg_bytes = match encode_frame_to_jpeg(buf, &fourcc, &format) {
            Some(bytes) => bytes,
            None => {
                // If encoding fails, skip this frame
                std::thread::sleep(Duration::from_millis(67));
                continue;
            }
        };

        // Convert to base64, write into shared cache, emit lightweight notification
        let b64 = base64::Engine::encode(
            &base64::engine::general_purpose::STANDARD,
            &jpeg_bytes,
        );
        let data_uri = format!("data:image/jpeg;base64,{b64}");

        let item = CameraFrameItem {
            camera: device_path.clone(),
            image: data_uri,
            width: actual_width,
            height: actual_height,
            fps: 10,
        };
        // Write to shared cache — the frontend pulls the latest frame per
        // camera via getPreviewFrames() on the next rAF after the notification.
        // This gives natural vsync-aligned coalescing and backpressure.
        app_state.preview_frames.write().insert(device_path.clone(), item);

        // Lightweight notification (no payload) — tells the frontend "new
        // frame(s) available". The coordinator batches via rAF and pulls once.
        if let Err(e) = app_handle.emit("hardware:preview_update", &()) {
            log::warn!("Preview: failed to emit update for {device_path}: {e}");
            break;
        }

        // ~10fps — smooth enough for setup verification, keeps IPC overhead low.
        std::thread::sleep(Duration::from_millis(100));
    }

    // Clear this camera's cache entry on thread exit — prevents stale frames
    // from persisting when the thread exits due to timeout, error, or stop.
    app_state.preview_frames.write().remove(&device_path);
}

/// Check if a YUYV buffer appears to be a solid/uninitialized frame.
///
/// Uninitialized V4L2 DMA buffers have all-zero Y values, which decode to
/// solid green. We sample ~100 Y values (at even byte positions in the packed
/// YUYV format) and check variance — real camera scenes have variance >> 25.
fn is_solid_yuyv_frame(buf: &[u8]) -> bool {
    if buf.len() < 100 {
        return true;
    }
    // Sample Y values at even byte positions (Y0, skip U, Y1, skip V, ...)
    // Step through ~100 evenly-spaced 4-byte YUYV macro-pixels.
    let step = (buf.len() / 400).max(1) * 4; // align to 4-byte macro-pixel
    let mut sum: u64 = 0;
    let mut sum_sq: u64 = 0;
    let mut count: u64 = 0;

    let mut i = 0;
    while i < buf.len() {
        let y = buf[i] as u64;
        sum += y;
        sum_sq += y * y;
        count += 1;
        i += step;
    }

    if count == 0 {
        return true;
    }
    let mean = sum / count;
    let variance = (sum_sq / count).saturating_sub(mean * mean);
    variance < 25 // std dev < 5
}

/// Encode a raw V4L2 frame buffer to JPEG bytes.
/// Apply V4L2 controls (exposure, white balance) from camera settings.
///
/// Best-effort: failures are logged but don't prevent preview from starting.
/// Control IDs follow the V4L2 standard (linux/videodev2.h).
fn apply_v4l2_controls(dev: &v4l::Device, settings: &CameraSettings) {
    use v4l::control::{Control, Value};

    // Exposure: CID 0x009a0901 = V4L2_CID_EXPOSURE_AUTO
    // 1 = Manual, 3 = Auto (aperture priority)
    let exposure_auto_val = if settings.auto_exposure { 3i32 } else { 1 };
    let ctrl = Control {
        id: 0x009a_0901,
        value: Value::Integer(exposure_auto_val as i64),
    };
    if let Err(e) = dev.set_control(ctrl) {
        log::debug!("Preview: failed to set exposure auto: {e}");
    }

    // Manual exposure value: CID 0x009a0902 = V4L2_CID_EXPOSURE_ABSOLUTE
    if !settings.auto_exposure {
        if let Some(exp) = settings.exposure {
            let ctrl = Control {
                id: 0x009a_0902,
                value: Value::Integer(exp as i64),
            };
            if let Err(e) = dev.set_control(ctrl) {
                log::debug!("Preview: failed to set exposure value: {e}");
            }
        }
    }

    // White balance: CID 0x0098090c = V4L2_CID_AUTO_WHITE_BALANCE
    let wb_auto_val = if settings.auto_white_balance { 1i32 } else { 0 };
    let ctrl = Control {
        id: 0x0098_090c,
        value: Value::Integer(wb_auto_val as i64),
    };
    if let Err(e) = dev.set_control(ctrl) {
        log::debug!("Preview: failed to set WB auto: {e}");
    }

    // Manual WB temperature: CID 0x0098091a = V4L2_CID_WHITE_BALANCE_TEMPERATURE
    if !settings.auto_white_balance {
        if let Some(wb) = settings.white_balance {
            let ctrl = Control {
                id: 0x0098_091a,
                value: Value::Integer(wb as i64),
            };
            if let Err(e) = dev.set_control(ctrl) {
                log::debug!("Preview: failed to set WB temperature: {e}");
            }
        }
    }
}

/// Encode a raw V4L2 frame buffer to JPEG bytes.
///
/// Handles MJPEG (passthrough) and YUYV (convert to RGB then encode).
/// Returns None if the format is unsupported or encoding fails.
fn encode_frame_to_jpeg(
    buf: &[u8],
    fourcc: &Option<v4l::FourCC>,
    format: &Option<v4l::Format>,
) -> Option<Vec<u8>> {
    use image::codecs::jpeg::JpegEncoder;
    use image::ImageEncoder;

    match fourcc {
        Some(cc) if cc == &v4l::FourCC::new(b"MJPG") => {
            // MJPEG: the buffer is already JPEG data
            Some(buf.to_vec())
        }
        Some(cc) if cc == &v4l::FourCC::new(b"YUYV") => {
            let fmt = format.as_ref()?;
            let width = fmt.width;
            let height = fmt.height;

            // Convert YUYV to RGB
            let rgb = yuyv_to_rgb(buf, width, height)?;

            // Encode RGB to JPEG
            let mut jpeg_buf = Vec::new();
            let encoder = JpegEncoder::new_with_quality(&mut jpeg_buf, 35);
            encoder
                .write_image(&rgb, width, height, image::ExtendedColorType::Rgb8)
                .ok()?;
            Some(jpeg_buf)
        }
        _ => {
            // Unsupported format: try treating as MJPEG (many cameras default to it)
            if buf.len() >= 2 && buf[0] == 0xFF && buf[1] == 0xD8 {
                Some(buf.to_vec())
            } else {
                None
            }
        }
    }
}

/// Convert a YUYV (YUV 4:2:2) buffer to RGB.
///
/// Each pair of YUYV bytes produces 2 RGB pixels.
fn yuyv_to_rgb(yuyv: &[u8], width: u32, height: u32) -> Option<Vec<u8>> {
    let expected_len = (width as usize) * (height as usize) * 2;
    if yuyv.len() < expected_len {
        return None;
    }

    let pixel_count = (width as usize) * (height as usize);
    let mut rgb = vec![0u8; pixel_count * 3];

    for i in (0..expected_len).step_by(4) {
        let y0 = yuyv[i] as f32;
        let u = yuyv[i + 1] as f32 - 128.0;
        let y1 = yuyv[i + 2] as f32;
        let v = yuyv[i + 3] as f32 - 128.0;

        let pixel_idx = i / 2;

        // First pixel
        let r = (y0 + 1.402 * v).clamp(0.0, 255.0) as u8;
        let g = (y0 - 0.344136 * u - 0.714136 * v).clamp(0.0, 255.0) as u8;
        let b = (y0 + 1.772 * u).clamp(0.0, 255.0) as u8;
        let idx = pixel_idx * 3;
        if idx + 2 < rgb.len() {
            rgb[idx] = r;
            rgb[idx + 1] = g;
            rgb[idx + 2] = b;
        }

        // Second pixel
        let r = (y1 + 1.402 * v).clamp(0.0, 255.0) as u8;
        let g = (y1 - 0.344136 * u - 0.714136 * v).clamp(0.0, 255.0) as u8;
        let b = (y1 + 1.772 * u).clamp(0.0, 255.0) as u8;
        let idx = (pixel_idx + 1) * 3;
        if idx + 2 < rgb.len() {
            rgb[idx] = r;
            rgb[idx + 1] = g;
            rgb[idx + 2] = b;
        }
    }

    Some(rgb)
}

/// Try to join a thread with a timeout. Returns true if the thread
/// exited within the timeout, false if it was detached.
///
/// Uses a helper thread + channel so the caller isn't blocked forever
/// when V4L2 is stuck in a kernel read.
fn join_with_timeout(handle: std::thread::JoinHandle<()>, timeout: Duration) -> bool {
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let _ = handle.join();
        let _ = tx.send(());
    });
    rx.recv_timeout(timeout).is_ok()
}

/// Stop a running preview thread for the given device path.
///
/// Sets the stop flag, removes the entry, and joins the thread (with
/// timeout) to guarantee the V4L2 device is fully released before
/// returning. If the thread doesn't exit in time, it's detached —
/// the stop flag is set so it'll exit whenever the kernel returns.
///
/// Also clears the camera's frame cache entry.
pub fn stop_preview(
    device_path: &str,
    preview_threads: &Mutex<HashMap<String, (Arc<AtomicBool>, std::thread::JoinHandle<()>)>>,
    preview_frames: &parking_lot::RwLock<HashMap<String, CameraFrameItem>>,
) {
    let entry = {
        let mut map = preview_threads.lock();
        map.remove(device_path)
    };
    if let Some((flag, handle)) = entry {
        flag.store(true, Ordering::Relaxed);
        log::info!("Preview stop requested for {device_path}, joining thread...");
        if join_with_timeout(handle, JOIN_TIMEOUT) {
            log::info!("Preview thread joined for {device_path}");
        } else {
            log::warn!(
                "Preview thread for {device_path} did not exit within {}s, detaching",
                JOIN_TIMEOUT.as_secs()
            );
        }
    }
    // Clear cache entry — the thread also clears on exit, but if it was
    // detached (stuck in V4L2) the cache may still hold a stale frame.
    preview_frames.write().remove(device_path);
}

/// Stop all running preview threads.
///
/// Sets all stop flags, joins all threads (with timeout), and clears
/// the frame cache. Called when navigating away from the hardware setup
/// page, and before hardware scans that need exclusive V4L2 access.
pub fn stop_all_previews(
    preview_threads: &Mutex<HashMap<String, (Arc<AtomicBool>, std::thread::JoinHandle<()>)>>,
    preview_frames: &parking_lot::RwLock<HashMap<String, CameraFrameItem>>,
) {
    let entries: Vec<_> = {
        let mut map = preview_threads.lock();
        map.drain().collect()
    };
    // Signal ALL threads first so they begin exiting in parallel,
    // then join. With serial flag→join per thread, total latency is
    // N × loop_sleep (100ms). With parallel signalling it's 1 × 100ms.
    for (path, (ref flag, _)) in &entries {
        flag.store(true, Ordering::Relaxed);
        log::info!("Preview stop requested for {path}");
    }
    for (path, (_flag, handle)) in entries {
        if !join_with_timeout(handle, JOIN_TIMEOUT) {
            log::warn!(
                "Preview thread for {path} did not exit within {}s, detaching",
                JOIN_TIMEOUT.as_secs()
            );
        }
    }
    // Clear all cache entries
    preview_frames.write().clear();
}
