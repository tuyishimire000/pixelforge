//! V4L2 camera discovery with grab-test filtering and max resolution/fps detection.
//!
//! Iterates `/dev/video0` through `/dev/video63`, filtering out phantom
//! metadata nodes via the `VIDEO_CAPTURE` capability flag and a grab-test
//! that attempts to capture a single frame with a 3-second timeout.
//!
//! Depends on the `v4l` crate (added in Plan 03).

use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::sync::atomic::AtomicBool;
use std::sync::Arc;

use super::{CameraInfo, resolve_camera_model};
use crate::hardware::udev_rules;
use v4l::video::Capture;

// ---------------------------------------------------------------------------
// Camera cache for fast repeat scans
// ---------------------------------------------------------------------------

use serde::{Deserialize, Serialize};

/// Cached camera entry for fast re-identification without grab-test.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CameraCacheEntry {
    pub serial: Option<String>,
    pub device_path: String,
    pub usb_port: String,
    pub device_id: String,
    pub last_seen: String, // ISO 8601
}

/// Load camera cache from disk.
pub fn load_camera_cache(app_data_dir: &std::path::Path) -> Vec<CameraCacheEntry> {
    let path = app_data_dir.join("camera_cache.json");
    if !path.exists() {
        return Vec::new();
    }
    match std::fs::read_to_string(&path) {
        Ok(contents) => serde_json::from_str(&contents).unwrap_or_default(),
        Err(_) => Vec::new(),
    }
}

/// Save camera cache to disk.
pub fn save_camera_cache(app_data_dir: &std::path::Path, entries: &[CameraCacheEntry]) {
    let dir = app_data_dir.join("");
    let _ = std::fs::create_dir_all(&dir);
    let path = app_data_dir.join("camera_cache.json");
    if let Ok(json) = serde_json::to_string_pretty(entries) {
        let _ = std::fs::write(&path, json);
    }
}

/// Quick-check if a cached camera is still at its device path by verifying
/// the device exists and its serial matches.
fn verify_cached_camera(entry: &CameraCacheEntry) -> bool {
    if !std::path::Path::new(&entry.device_path).exists() {
        return false;
    }
    // Quick serial check via udev
    let udev_info = udev_rules::get_udev_attributes(&entry.device_path);
    let current_id = udev_info.stable_id();
    current_id == entry.device_id
}

/// Discover all real video capture devices on the system.
///
/// `skip_grab_test_paths`: device paths (e.g. "/dev/video0") that should skip
/// the grab-test. Used when a Dora session is active — those cameras are known-good
/// and exclusively held by camera nodes, so grab-test would fail with EBUSY.
///
/// For each `/dev/videoN` (N = 0..63):
/// 1. Open with `v4l::Device::new(idx)` -- skip on error
/// 2. Query capabilities -- skip on error
/// 3. Check `VIDEO_CAPTURE` flag -- skip if not a capture device
/// 4. Run grab-test with 3-second timeout -- skip if fails
/// 5. Collect udev attributes for stable identification
/// 6. Get max resolution and fps from format enumeration
///
/// Returns only cameras that pass all checks.
#[allow(dead_code)]
pub fn discover_cameras() -> Vec<CameraInfo> {
    discover_cameras_with_skip(&std::collections::HashSet::new())
}

/// Discover cameras, optionally skipping grab-test for specified device paths.
///
/// See `discover_cameras()` for the full algorithm. The `skip_grab_test_paths`
/// parameter lets callers exempt known-good devices (e.g. cameras held by an
/// active Dora session) from the exclusive-access grab-test.
pub fn discover_cameras_with_skip(skip_grab_test_paths: &std::collections::HashSet<String>) -> Vec<CameraInfo> {
    discover_cameras_with_skip_and_cache(skip_grab_test_paths, None)
}

/// Discover cameras with optional cache acceleration.
///
/// When `app_data_dir` is provided, checks the cache first. Cameras whose
/// device_path still exists and serial matches skip the expensive grab-test.
/// Only new/changed cameras go through grab-test, which runs in parallel
/// grouped by USB parent path to avoid V4L2 contention.
pub fn discover_cameras_with_skip_and_cache(
    skip_grab_test_paths: &std::collections::HashSet<String>,
    app_data_dir: Option<&std::path::Path>,
) -> Vec<CameraInfo> {
    // Load cache if available
    let cache = app_data_dir
        .map(|d| load_camera_cache(d))
        .unwrap_or_default();
    let cache_by_id: HashMap<String, &CameraCacheEntry> = cache
        .iter()
        .map(|e| (e.device_id.clone(), e))
        .collect();

    // Phase 1: Enumerate all candidate /dev/videoN and collect metadata
    struct Candidate {
        idx: u32,
        dev_path: String,
        caps_card: String,
        udev_info: udev_rules::UdevDeviceInfo,
        device_id: String,
        displayable: bool,
        max_width: u32,
        max_height: u32,
        max_fps: u32,
        needs_grab_test: bool,
    }

    let mut candidates: Vec<Candidate> = Vec::new();

    for idx in 0u32..64 {
        let dev_path = format!("/dev/video{}", idx);
        if !std::path::Path::new(&dev_path).exists() {
            continue;
        }

        let dev = match v4l::Device::new(idx as usize) {
            Ok(d) => d,
            Err(e) => {
                log::debug!("Cannot open {dev_path}: {e}");
                continue;
            }
        };

        let caps = match dev.query_caps() {
            Ok(c) => c,
            Err(e) => {
                log::debug!("Cannot query caps for {dev_path}: {e}");
                continue;
            }
        };

        if !caps.capabilities.contains(v4l::capability::Flags::VIDEO_CAPTURE) {
            log::debug!("{dev_path}: not a VIDEO_CAPTURE device, skipping");
            continue;
        }

        let udev_info = udev_rules::get_udev_attributes(&dev_path);
        let device_id = udev_info.stable_id();
        let displayable = has_displayable_format(&dev);
        let (max_width, max_height) = get_max_resolution(&dev);
        let max_fps = get_max_fps(&dev);

        // Determine if grab-test is needed
        let needs_grab_test = if skip_grab_test_paths.contains(&dev_path) {
            log::debug!("{dev_path}: skipping grab-test (active session)");
            false
        } else if cache_by_id.contains_key(&device_id) {
            log::debug!("{dev_path}: cache hit (device_id={device_id}), skipping grab-test");
            false
        } else {
            true
        };

        candidates.push(Candidate {
            idx,
            dev_path,
            caps_card: caps.card.clone(),
            udev_info,
            device_id,
            displayable,
            max_width,
            max_height,
            max_fps,
            needs_grab_test,
        });
    }

    // Phase 2: Run grab-tests in parallel, grouped by USB parent to avoid contention
    // Group candidates needing grab-test by USB parent path
    let mut grab_test_groups: HashMap<String, Vec<usize>> = HashMap::new();
    for (i, c) in candidates.iter().enumerate() {
        if c.needs_grab_test {
            let parent = extract_usb_port_path(&c.udev_info.devpath);
            grab_test_groups.entry(parent).or_default().push(i);
        }
    }

    // Results: index -> passed
    let grab_results: HashMap<usize, bool> = if grab_test_groups.is_empty() {
        HashMap::new()
    } else {
        let results = parking_lot::Mutex::new(HashMap::new());
        // Run groups in parallel (each group runs sequentially to avoid V4L2 contention)
        std::thread::scope(|s| {
            for (_parent, indices) in &grab_test_groups {
                let candidates_ref = &candidates;
                let results_ref = &results;
                s.spawn(move || {
                    for &idx in indices {
                        let passed = grab_test(&candidates_ref[idx].dev_path);
                        results_ref.lock().insert(idx, passed);
                    }
                });
            }
        });
        results.into_inner()
    };

    // Phase 3: Build final camera list with deduplication
    let mut cameras: Vec<CameraInfo> = Vec::new();
    let mut seen_ids: HashMap<String, (usize, bool)> = HashMap::new();

    for (i, c) in candidates.iter().enumerate() {
        // Check grab-test result if it was needed
        if c.needs_grab_test {
            match grab_results.get(&i) {
                Some(true) => {}
                _ => {
                    log::debug!("{}: grab-test failed, skipping", c.dev_path);
                    continue;
                }
            }
        }

        let device_id = &c.device_id;

        // Dedup by device_id, prefer displayable format
        if let Some(&(existing_idx, existing_displayable)) = seen_ids.get(device_id) {
            if existing_displayable || !c.displayable {
                log::debug!("{}: duplicate device_id {device_id}, skipping", c.dev_path);
                continue;
            }
            log::debug!(
                "{}: replacing {} (non-displayable) for device_id {device_id}",
                c.dev_path,
                cameras[existing_idx].device_path
            );
            cameras[existing_idx] = CameraInfo {
                device_path: c.dev_path.clone(),
                device_id: device_id.clone(),
                name: c.caps_card.clone(),
                serial: c.udev_info.serial.clone(),
                usb_port_path: extract_usb_port_path(&c.udev_info.devpath),
                vendor_id: c.udev_info.vendor_id.clone(),
                product_id: c.udev_info.product_id.clone(),
                model: resolve_camera_model(&c.udev_info.vendor_id, &c.udev_info.product_id),
                max_width: c.max_width,
                max_height: c.max_height,
                max_fps: c.max_fps,
                grab_test_passed: true,
                has_displayable_format: true,
                realsense_serial: None,
            };
            seen_ids.insert(device_id.clone(), (existing_idx, true));
            continue;
        }

        seen_ids.insert(device_id.clone(), (cameras.len(), c.displayable));
        cameras.push(CameraInfo {
            device_path: c.dev_path.clone(),
            device_id: device_id.clone(),
            name: c.caps_card.clone(),
            serial: c.udev_info.serial.clone(),
            usb_port_path: extract_usb_port_path(&c.udev_info.devpath),
            vendor_id: c.udev_info.vendor_id.clone(),
            product_id: c.udev_info.product_id.clone(),
            model: resolve_camera_model(&c.udev_info.vendor_id, &c.udev_info.product_id),
            max_width: c.max_width,
            max_height: c.max_height,
            max_fps: c.max_fps,
            grab_test_passed: true,
            has_displayable_format: c.displayable,
            realsense_serial: None,
        });
    }

    // Phase 4: Update cache
    if let Some(data_dir) = app_data_dir {
        let now = chrono::Utc::now().to_rfc3339();
        let new_cache: Vec<CameraCacheEntry> = cameras
            .iter()
            .map(|c| CameraCacheEntry {
                serial: c.serial.clone(),
                device_path: c.device_path.clone(),
                usb_port: c.usb_port_path.clone(),
                device_id: c.device_id.clone(),
                last_seen: now.clone(),
            })
            .collect();
        save_camera_cache(data_dir, &new_cache);
    }

    cameras
}

/// Check if a V4L2 device supports at least one displayable pixel format
/// (MJPEG or YUYV). Depth (Z16), greyscale (GREY, Y8I, Y12I), and other
/// non-RGB formats cannot be rendered by the preview pipeline.
fn has_displayable_format(dev: &v4l::Device) -> bool {
    let formats = match dev.enum_formats() {
        Ok(f) => f,
        Err(_) => return false,
    };

    let displayable_fourccs = [
        v4l::FourCC::new(b"MJPG"),
        v4l::FourCC::new(b"YUYV"),
    ];

    formats.iter().any(|f| displayable_fourccs.contains(&f.fourcc))
}

/// Attempt to capture a single frame to verify the device is a real camera.
///
/// Opens the device, creates an mmap stream with 1 buffer, and tries to
/// read one frame. Uses a 3-second timeout via a spawned thread and a
/// cancel flag so the thread releases the V4L2 device on timeout instead
/// of leaking the file descriptor.
///
/// Returns `false` on any error, including timeout and EBUSY (camera
/// already in use by another process).
fn grab_test(dev_path: &str) -> bool {
    // Retry up to 3 times with exponential backoff (100ms, 300ms, 900ms)
    // to handle EBUSY from recently-released V4L2 devices.
    for attempt in 0..3 {
        if attempt > 0 {
            let backoff_ms = 100 * 3u64.pow(attempt as u32 - 1);
            log::debug!("{dev_path}: grab-test retry {attempt}/3 after {backoff_ms}ms");
            std::thread::sleep(std::time::Duration::from_millis(backoff_ms));
        }
        if grab_test_once(dev_path) {
            return true;
        }
    }
    false
}

fn grab_test_once(dev_path: &str) -> bool {
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::mpsc;
    use std::time::Duration;

    let path = dev_path.to_string();
    let (tx, rx) = mpsc::channel();
    let cancel = Arc::new(AtomicBool::new(false));
    let cancel_clone = cancel.clone();

    let handle = std::thread::spawn(move || {
        let result = grab_test_inner(&path, &cancel_clone);
        let _ = tx.send(result);
    });

    match rx.recv_timeout(Duration::from_secs(3)) {
        Ok(result) => {
            // Thread completed — join to ensure device fd is released
            let _ = handle.join();
            result
        }
        Err(_) => {
            log::debug!("{dev_path}: grab-test timed out after 3 seconds");
            // Signal thread to bail out so it drops the V4L2 device
            cancel.store(true, Ordering::Relaxed);
            // Give it 500ms to actually release the fd, then move on.
            // We detach the thread (drop the JoinHandle) — it will exit on
            // its own once the cancel flag is seen or the V4L2 call returns.
            std::thread::spawn(move || {
                let _ = handle.join();
            });
            false
        }
    }
}

/// Inner grab-test logic, runs in a separate thread.
///
/// Checks the cancel flag before each blocking operation so that a timed-out
/// grab-test releases the V4L2 device as soon as the current blocking call
/// returns, rather than holding it open indefinitely.
fn grab_test_inner(dev_path: &str, cancel: &AtomicBool) -> bool {
    use std::sync::atomic::Ordering;
    use v4l::io::traits::CaptureStream;

    let mut dev = match v4l::Device::with_path(dev_path) {
        Ok(d) => d,
        Err(_) => return false,
    };

    if cancel.load(Ordering::Relaxed) {
        return false; // Cancelled before stream creation — device dropped here
    }

    let mut stream =
        match v4l::io::mmap::Stream::with_buffers(&mut dev, v4l::buffer::Type::VideoCapture, 1) {
            Ok(s) => s,
            Err(_) => return false,
        };

    if cancel.load(Ordering::Relaxed) {
        return false; // Cancelled before frame capture — stream+device dropped here
    }

    stream.next().is_ok()
    // stream and dev dropped here — V4L2 fd released
}

/// Get the maximum resolution supported by the device.
///
/// Queries all formats and their frame sizes, returning the pair with
/// the largest pixel area (width * height). Falls back to (640, 480)
/// if the query fails.
fn get_max_resolution(dev: &v4l::Device) -> (u32, u32) {
    let formats = match dev.enum_formats() {
        Ok(f) => f,
        Err(_) => return (640, 480),
    };

    let mut max_area: u64 = 0;
    let mut best = (640u32, 480u32);

    for fmt in &formats {
        if let Ok(sizes) = dev.enum_framesizes(fmt.fourcc) {
            for size in &sizes {
                match &size.size {
                    v4l::framesize::FrameSizeEnum::Discrete(d) => {
                        let area = d.width as u64 * d.height as u64;
                        if area > max_area {
                            max_area = area;
                            best = (d.width, d.height);
                        }
                    }
                    v4l::framesize::FrameSizeEnum::Stepwise(s) => {
                        let area = s.max_width as u64 * s.max_height as u64;
                        if area > max_area {
                            max_area = area;
                            best = (s.max_width, s.max_height);
                        }
                    }
                }
            }
        }
    }

    best
}

/// Get the maximum FPS supported by the device at any resolution.
///
/// Queries frame intervals for the first available format/size combination
/// and computes the maximum fps. Falls back to 30 if the query fails.
fn get_max_fps(dev: &v4l::Device) -> u32 {
    let formats = match dev.enum_formats() {
        Ok(f) => f,
        Err(_) => return 30,
    };

    let mut max_fps: u32 = 30;

    for fmt in &formats {
        let sizes = match dev.enum_framesizes(fmt.fourcc) {
            Ok(s) => s,
            Err(_) => continue,
        };

        for size in &sizes {
            let (w, h) = match &size.size {
                v4l::framesize::FrameSizeEnum::Discrete(d) => (d.width, d.height),
                v4l::framesize::FrameSizeEnum::Stepwise(s) => (s.max_width, s.max_height),
            };

            if let Ok(intervals) = dev.enum_frameintervals(fmt.fourcc, w, h) {
                for interval in &intervals {
                    let fps = match &interval.interval {
                        v4l::frameinterval::FrameIntervalEnum::Discrete(d) => {
                            if d.numerator > 0 {
                                d.denominator / d.numerator
                            } else {
                                0
                            }
                        }
                        v4l::frameinterval::FrameIntervalEnum::Stepwise(s) => {
                            if s.min.numerator > 0 {
                                s.min.denominator / s.min.numerator
                            } else {
                                0
                            }
                        }
                    };
                    if fps > max_fps {
                        max_fps = fps;
                    }
                }
            }
        }
    }

    max_fps
}

/// Extract the physical USB port path from a full udev devpath.
///
/// The devpath looks like `/devices/pci0000:00/.../1-3.2:1.0/video4linux/video0`.
/// The segment `1-3.2:1.0` is the USB interface (`bus-port:config.interface`).
/// We strip the interface suffix to get the physical port `1-3.2`, which is
/// shared by all `/dev/videoN` nodes belonging to the same camera.
fn extract_usb_port_path(devpath: &str) -> String {
    for segment in devpath.rsplit('/') {
        // USB interface segments contain a colon and a dash (e.g. "1-3.2:1.0")
        if segment.contains(':') && segment.contains('-') {
            // Strip the ":config.interface" suffix to get the physical port
            return segment.split(':').next().unwrap_or(segment).to_string();
        }
    }
    // Fallback: return the full devpath
    devpath.to_string()
}

/// Discover cameras belonging to a single physical device (identified by USB port).
///
/// Instead of scanning all 64 `/dev/videoN` nodes, this only processes nodes
/// whose USB port path matches the `trigger_path`'s port. Typically a physical
/// camera exposes 1-2 video nodes (capture + metadata).
///
/// Used by hotplug connect events to avoid stopping all camera previews.
pub fn discover_single_camera(
    trigger_path: &str,
    skip_grab_test_paths: &HashSet<String>,
    app_data_dir: Option<&std::path::Path>,
) -> Vec<CameraInfo> {
    // Get USB port path for the trigger device
    let trigger_udev = udev_rules::get_udev_attributes(trigger_path);
    let trigger_port = extract_usb_port_path(&trigger_udev.devpath);
    log::info!(
        "discover_single_camera: trigger={trigger_path}, usb_port={trigger_port}"
    );

    // Load cache if available
    let cache = app_data_dir
        .map(|d| load_camera_cache(d))
        .unwrap_or_default();
    let cache_by_id: HashMap<String, &CameraCacheEntry> = cache
        .iter()
        .map(|e| (e.device_id.clone(), e))
        .collect();

    // Phase 1: Find candidate /dev/videoN nodes matching this USB port
    struct Candidate {
        dev_path: String,
        caps_card: String,
        udev_info: udev_rules::UdevDeviceInfo,
        device_id: String,
        displayable: bool,
        max_width: u32,
        max_height: u32,
        max_fps: u32,
        needs_grab_test: bool,
    }

    let mut candidates: Vec<Candidate> = Vec::new();

    for idx in 0u32..64 {
        let dev_path = format!("/dev/video{}", idx);
        if !std::path::Path::new(&dev_path).exists() {
            continue;
        }

        let udev_info = udev_rules::get_udev_attributes(&dev_path);
        let port = extract_usb_port_path(&udev_info.devpath);
        if port != trigger_port {
            continue;
        }

        let dev = match v4l::Device::new(idx as usize) {
            Ok(d) => d,
            Err(e) => {
                log::debug!("Cannot open {dev_path}: {e}");
                continue;
            }
        };

        let caps = match dev.query_caps() {
            Ok(c) => c,
            Err(e) => {
                log::debug!("Cannot query caps for {dev_path}: {e}");
                continue;
            }
        };

        if !caps
            .capabilities
            .contains(v4l::capability::Flags::VIDEO_CAPTURE)
        {
            log::debug!("{dev_path}: not a VIDEO_CAPTURE device, skipping");
            continue;
        }

        let device_id = udev_info.stable_id();
        let displayable = has_displayable_format(&dev);
        let (max_width, max_height) = get_max_resolution(&dev);
        let max_fps = get_max_fps(&dev);

        let needs_grab_test = if skip_grab_test_paths.contains(&dev_path) {
            log::debug!("{dev_path}: skipping grab-test (active session)");
            false
        } else if cache_by_id.contains_key(&device_id) {
            log::debug!("{dev_path}: cache hit (device_id={device_id}), skipping grab-test");
            false
        } else {
            true
        };

        candidates.push(Candidate {
            dev_path,
            caps_card: caps.card.clone(),
            udev_info,
            device_id,
            displayable,
            max_width,
            max_height,
            max_fps,
            needs_grab_test,
        });
    }

    if candidates.is_empty() {
        log::info!("discover_single_camera: no matching nodes for port {trigger_port}");
        return Vec::new();
    }

    // Phase 2: Run grab-tests sequentially (all nodes share same USB parent)
    let mut cameras: Vec<CameraInfo> = Vec::new();
    let mut seen_ids: HashMap<String, (usize, bool)> = HashMap::new();

    for c in &candidates {
        if c.needs_grab_test && !grab_test(&c.dev_path) {
            log::debug!("{}: grab-test failed, skipping", c.dev_path);
            continue;
        }

        let device_id = &c.device_id;

        // Dedup by device_id, prefer displayable format
        if let Some(&(existing_idx, existing_displayable)) = seen_ids.get(device_id) {
            if existing_displayable || !c.displayable {
                log::debug!("{}: duplicate device_id {device_id}, skipping", c.dev_path);
                continue;
            }
            log::debug!(
                "{}: replacing {} (non-displayable) for device_id {device_id}",
                c.dev_path,
                cameras[existing_idx].device_path
            );
            cameras[existing_idx] = CameraInfo {
                device_path: c.dev_path.clone(),
                device_id: device_id.clone(),
                name: c.caps_card.clone(),
                serial: c.udev_info.serial.clone(),
                usb_port_path: extract_usb_port_path(&c.udev_info.devpath),
                vendor_id: c.udev_info.vendor_id.clone(),
                product_id: c.udev_info.product_id.clone(),
                model: resolve_camera_model(&c.udev_info.vendor_id, &c.udev_info.product_id),
                max_width: c.max_width,
                max_height: c.max_height,
                max_fps: c.max_fps,
                grab_test_passed: true,
                has_displayable_format: true,
                realsense_serial: None,
            };
            seen_ids.insert(device_id.clone(), (existing_idx, true));
            continue;
        }

        seen_ids.insert(device_id.clone(), (cameras.len(), c.displayable));
        cameras.push(CameraInfo {
            device_path: c.dev_path.clone(),
            device_id: device_id.clone(),
            name: c.caps_card.clone(),
            serial: c.udev_info.serial.clone(),
            usb_port_path: extract_usb_port_path(&c.udev_info.devpath),
            vendor_id: c.udev_info.vendor_id.clone(),
            product_id: c.udev_info.product_id.clone(),
            model: resolve_camera_model(&c.udev_info.vendor_id, &c.udev_info.product_id),
            max_width: c.max_width,
            max_height: c.max_height,
            max_fps: c.max_fps,
            grab_test_passed: true,
            has_displayable_format: c.displayable,
            realsense_serial: None,
        });
    }

    // Phase 3: Update cache — merge new cameras into existing cache
    if let Some(data_dir) = app_data_dir {
        let now = chrono::Utc::now().to_rfc3339();
        let mut updated_cache = cache.clone();

        for cam in &cameras {
            let entry = CameraCacheEntry {
                serial: cam.serial.clone(),
                device_path: cam.device_path.clone(),
                usb_port: cam.usb_port_path.clone(),
                device_id: cam.device_id.clone(),
                last_seen: now.clone(),
            };
            // Update existing entry or append
            if let Some(existing) = updated_cache
                .iter_mut()
                .find(|e| e.device_id == cam.device_id)
            {
                *existing = entry;
            } else {
                updated_cache.push(entry);
            }
        }

        save_camera_cache(data_dir, &updated_cache);
    }

    log::info!(
        "discover_single_camera: found {} camera(s) at port {trigger_port}",
        cameras.len()
    );
    cameras
}

// ---------------------------------------------------------------------------
// Device path re-resolution
// ---------------------------------------------------------------------------

/// Re-resolve the current `/dev/videoN` path for a camera identified by
/// its stable `device_id` (e.g. `serial:12345` or `port:1-3.2`).
///
/// After USB re-enumeration (driver reset, suspend/resume, cable swap) the
/// `/dev/videoN` index may change even though the physical camera is the
/// same. This lightweight scan checks `/dev/video0..63` without any
/// grab-test or stream creation — just udev attribute lookup + stable_id
/// comparison + VIDEO_CAPTURE capability + displayable format check.
///
/// Many USB cameras create two `/dev/videoN` nodes (capture + metadata)
/// sharing the same stable_id. We must prefer the capture-capable node
/// with a displayable format (MJPG/YUYV), mirroring the dedup logic in
/// `discover_cameras`.
///
/// Returns `None` if no matching device is currently attached.
pub fn resolve_device_path(device_id: &str) -> Option<String> {
    let mut best: Option<(String, bool)> = None; // (path, has_displayable_format)

    for idx in 0u32..64 {
        let dev_path = format!("/dev/video{}", idx);
        if !Path::new(&dev_path).exists() {
            continue;
        }
        let udev_info = udev_rules::get_udev_attributes(&dev_path);
        if udev_info.stable_id() != device_id {
            continue;
        }

        // Must be a VIDEO_CAPTURE device
        let dev = match v4l::Device::new(idx as usize) {
            Ok(d) => d,
            Err(_) => continue,
        };
        let caps = match dev.query_caps() {
            Ok(c) => c,
            Err(_) => continue,
        };
        if !caps.capabilities.contains(v4l::capability::Flags::VIDEO_CAPTURE) {
            continue;
        }

        let displayable = has_displayable_format(&dev);

        match &best {
            Some((_, true)) => {
                // Already have a displayable match — keep it
            }
            _ => {
                // First match, or upgrade from non-displayable to displayable
                log::debug!("resolve_device_path: {device_id} candidate {dev_path} (displayable={displayable})");
                best = Some((dev_path, displayable));
            }
        }

        // If we have a displayable match, no need to keep scanning
        if displayable {
            break;
        }
    }

    match best {
        Some((path, _)) => {
            log::debug!("resolve_device_path: {device_id} -> {path}");
            Some(path)
        }
        None => {
            log::warn!("resolve_device_path: no device found for {device_id}");
            None
        }
    }
}

// ---------------------------------------------------------------------------
// RealSense serial resolution
// ---------------------------------------------------------------------------

/// Resolve RealSense SDK serial numbers for Intel cameras.
///
/// The USB descriptor serial (from udev) differs from the serial that
/// pyrealsense2 uses to identify devices. This function queries the
/// RealSense SDK via a Python one-liner, matches devices by USB port
/// path, and populates `realsense_serial` on matching cameras.
///
/// Best-effort: if pyrealsense2 is not installed or the query fails,
/// cameras keep `realsense_serial = None` and the dataflow will fall
/// back to the udev serial (which won't match — the existing bug).
pub fn resolve_realsense_serials(cameras: &mut [CameraInfo], dora_dir: &Path) {
    // Quick check: any Intel cameras?
    if !cameras.iter().any(|c| c.vendor_id == "8086") {
        return;
    }

    let script = concat!(
        "import json,pyrealsense2 as rs;ctx=rs.context();",
        "print(json.dumps([{",
        "'serial':d.get_info(rs.camera_info.serial_number),",
        "'port':d.get_info(rs.camera_info.physical_port)",
        " if d.supports(rs.camera_info.physical_port) else ''",
        "} for d in ctx.query_devices()]))",
    );

    // Spawn with timeout — pyrealsense2 enumeration can hang if a camera
    // is in a bad USB state, and we must not freeze the Tauri app.
    let mut child = match std::process::Command::new("uv")
        .args(["run", "python", "-c", script])
        .current_dir(dora_dir)
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
    {
        Ok(c) => c,
        Err(e) => {
            log::warn!("Failed to spawn RealSense serial query: {e}");
            return;
        }
    };

    let timeout = std::time::Duration::from_secs(10);
    let start = std::time::Instant::now();
    let exit_status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break Some(status),
            Ok(None) => {
                if start.elapsed() >= timeout {
                    let _ = child.kill();
                    let _ = child.wait();
                    log::warn!("RealSense serial query timed out after {timeout:?}, skipping");
                    return;
                }
                std::thread::sleep(std::time::Duration::from_millis(100));
            }
            Err(e) => {
                log::warn!("RealSense serial query wait failed: {e}");
                let _ = child.kill();
                return;
            }
        }
    };

    let exit_status = exit_status.unwrap();
    if !exit_status.success() {
        let stderr = child.stderr.take()
            .and_then(|mut s| {
                let mut buf = String::new();
                std::io::Read::read_to_string(&mut s, &mut buf).ok().map(|_| buf)
            })
            .unwrap_or_default();
        log::warn!("RealSense serial query failed (exit {exit_status}): {}", stderr.trim());
        return;
    }

    let stdout = child.stdout.take()
        .and_then(|mut s| {
            let mut buf = String::new();
            std::io::Read::read_to_string(&mut s, &mut buf).ok().map(|_| buf)
        })
        .unwrap_or_default();

    #[derive(serde::Deserialize)]
    struct RsDevice {
        serial: String,
        port: String,
    }

    let rs_devices: Vec<RsDevice> = match serde_json::from_str(stdout.trim()) {
        Ok(d) => d,
        Err(e) => {
            log::warn!("Failed to parse RealSense serial query output: {e}");
            return;
        }
    };

    if rs_devices.is_empty() {
        return;
    }

    // Match cameras by USB port path.
    // pyrealsense2's physical_port may or may not include the ":config.interface"
    // suffix (e.g. "/sys/.../1-3.2:1.0" or "/sys/.../1-3.2"), so we check
    // if the camera's usb_port_path appears as a path segment in either form.
    for cam in cameras.iter_mut() {
        if cam.vendor_id != "8086" {
            continue;
        }
        for dev in &rs_devices {
            if port_contains_usb_path(&dev.port, &cam.usb_port_path) {
                log::info!(
                    "Resolved RealSense serial for {}: usb={} -> rs={}",
                    cam.device_path,
                    cam.serial.as_deref().unwrap_or("?"),
                    &dev.serial,
                );
                cam.realsense_serial = Some(dev.serial.clone());
                break;
            }
        }
    }
}

/// Check if a pyrealsense2 physical_port path contains a USB port path as a segment.
///
/// Handles both formats:
/// - With interface suffix: ".../1-3.2:1.0/..." → matches "1-3.2"
/// - Without suffix: ".../1-3.2" → matches "1-3.2"
fn port_contains_usb_path(physical_port: &str, usb_port_path: &str) -> bool {
    physical_port.split('/').any(|segment| {
        segment == usb_port_path
            || segment.starts_with(usb_port_path)
                && segment[usb_port_path.len()..].starts_with(':')
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_extract_usb_port_path() {
        let devpath = "/devices/pci0000:00/0000:00:14.0/usb1/1-3/1-3.2/1-3.2:1.0/video4linux/video0";
        assert_eq!(extract_usb_port_path(devpath), "1-3.2");
    }

    #[test]
    fn test_extract_usb_port_path_strips_interface() {
        // Two video nodes from the same camera should resolve to the same port
        let devpath0 = "/devices/pci0000:00/usb1/1-2/1-2:1.0/video4linux/video0";
        let devpath1 = "/devices/pci0000:00/usb1/1-2/1-2:1.2/video4linux/video1";
        assert_eq!(extract_usb_port_path(devpath0), "1-2");
        assert_eq!(extract_usb_port_path(devpath1), "1-2");
    }

    #[test]
    fn test_extract_usb_port_path_fallback() {
        let devpath = "/some/unknown/path";
        assert_eq!(extract_usb_port_path(devpath), "/some/unknown/path");
    }

    #[test]
    fn test_port_contains_usb_path_with_interface() {
        // pyrealsense2 physical_port with :config.interface suffix
        let physical = "/sys/devices/pci0000:00/0000:00:14.0/usb1/1-3/1-3.2/1-3.2:1.0";
        assert!(port_contains_usb_path(physical, "1-3.2"));
        assert!(!port_contains_usb_path(physical, "1-3.3"));
        // "1-3" matches the parent hub segment — correct, since a camera at
        // port 1-3 would have usb_port_path "1-3" and should match that segment
        assert!(port_contains_usb_path(physical, "1-3"));
    }

    #[test]
    fn test_port_contains_usb_path_without_interface() {
        // pyrealsense2 physical_port without :config.interface suffix
        let physical = "/sys/devices/pci0000:00/0000:00:14.0/usb1/1-3/1-3.2";
        assert!(port_contains_usb_path(physical, "1-3.2"));
        assert!(!port_contains_usb_path(physical, "1-3.3"));
    }

    #[test]
    fn test_port_contains_usb_path_no_false_prefix_match() {
        // "1-3" should not match "1-3.2" (partial prefix without colon)
        let physical = "/sys/devices/pci0000:00/usb1/1-3/1-3.2/1-3.2:1.0";
        assert!(!port_contains_usb_path(physical, "1-3.2:"));
        assert!(port_contains_usb_path(physical, "1-3.2"));
    }
}
