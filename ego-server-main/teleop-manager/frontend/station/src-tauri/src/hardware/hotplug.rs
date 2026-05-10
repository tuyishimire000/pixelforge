//! Unified USB hotplug monitor using udev.
//!
//! A single thread monitors both `video4linux` and `net` udev subsystems.
//! This ensures that when a USB hub is unplugged (disconnecting cameras and
//! CAN adapters simultaneously), only a single Tauri event is emitted instead
//! of one per subsystem — preventing redundant `refreshHardwareState()` calls.
//!
//! Events are debounced at two levels:
//! 1. **Per-subsystem** (USB parent path): deduplicates multi-node devices
//!    (e.g., one camera creating two `/dev/videoN` nodes, or a dual-CAN adapter).
//! 2. **Cross-subsystem** (USB root port): coalesces events from different
//!    subsystems sharing the same USB port or hub chain.

use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tauri::Emitter;
use tokio_util::sync::CancellationToken;

/// Spawn the hotplug monitor as a background task.
///
/// Bridges the async Tauri world with a blocking std::thread for the udev
/// monitor (which is !Send). The cancellation token is converted to an
/// AtomicBool flag that the thread polls.
pub async fn run_hotplug_monitor(app_handle: tauri::AppHandle, cancel: CancellationToken) {
    let stop_flag = Arc::new(AtomicBool::new(false));
    let flag_clone = stop_flag.clone();

    // Single unified monitor thread for both camera and CAN hotplug.
    // Cross-subsystem debounce ensures that unplugging a USB hub (which
    // disconnects both cameras and CAN adapters) produces a single event.
    std::thread::spawn(move || {
        run_unified_monitor_blocking(app_handle, flag_clone);
    });

    // Wait for cancellation, then signal the thread to stop
    cancel.cancelled().await;
    stop_flag.store(true, Ordering::Relaxed);
    log::info!("Hotplug monitor cancellation signaled");
}

// ---------------------------------------------------------------------------
// USB path helpers
// ---------------------------------------------------------------------------

/// Extract the USB parent path from a camera device's sysfs path.
///
/// The syspath looks like `/sys/devices/pci.../usb1/1-3/1-3.2/1-3.2:1.0/video4linux/video0`.
/// We extract everything before `/video4linux/` as the USB parent key for debouncing.
/// Multiple /dev/videoN nodes from the same physical camera share the same parent.
fn usb_parent_from_syspath(syspath: &str) -> String {
    if let Some(idx) = syspath.rfind("/video4linux/") {
        syspath[..idx].to_string()
    } else {
        syspath.to_string()
    }
}

/// Extract the USB parent path from a CAN device's sysfs path.
///
/// CAN syspaths look like `/sys/devices/.../usb1/1-3/1-3.2:1.0/net/can0`.
/// We strip the `/net/canN` suffix to get the USB parent key for debouncing.
/// Multiple CAN interfaces from the same USB adapter share the same parent.
fn usb_parent_from_can_syspath(syspath: &str) -> String {
    if let Some(idx) = syspath.rfind("/net/") {
        syspath[..idx].to_string()
    } else {
        syspath.to_string()
    }
}

/// Extract the root USB port from a sysfs path.
///
/// Parses the syspath to find the `usbN` controller segment, then returns
/// the next path segment which is the root port (e.g., `"1-3"` for a device
/// at `/sys/devices/.../usb1/1-3/1-3.2:1.0/...`).
///
/// All devices connected through the same USB port or hub chain share this
/// root port, enabling cross-subsystem debounce when a hub is unplugged.
fn usb_root_port_from_syspath(syspath: &str) -> Option<String> {
    let segments: Vec<&str> = syspath.split('/').collect();
    for (i, seg) in segments.iter().enumerate() {
        // Match "usbN" where N is one or more digits
        if seg.starts_with("usb")
            && seg.len() > 3
            && seg[3..].chars().all(|c| c.is_ascii_digit())
        {
            if i + 1 < segments.len() {
                return Some(segments[i + 1].to_string());
            }
        }
    }
    None
}

// ---------------------------------------------------------------------------
// Unified monitor
// ---------------------------------------------------------------------------

/// Unified blocking udev monitor for both camera and CAN hotplug events.
///
/// Listens on both `video4linux` and `net` udev subsystems in a single thread.
/// On each event, emits the appropriate Tauri event:
/// - `hardware:camera-connected` / `hardware:camera-disconnected`
/// - `hardware:can-connected` / `hardware:can-disconnected`
///
/// Events are debounced at two levels:
/// 1. Per-subsystem (USB parent path, 500ms) — deduplicates multi-node devices
///    within a single subsystem (e.g., two `/dev/videoN` from one camera).
/// 2. Cross-subsystem (USB root port, 500ms) — coalesces events from different
///    subsystems sharing the same USB port/hub (e.g., a hub unplug that removes
///    both cameras and CAN adapters).
///
/// Since `refreshHardwareState()` rescans all hardware regardless of the
/// trigger source, the first event for a root port is sufficient — subsequent
/// events from the same hub within the debounce window are safely suppressed.
fn run_unified_monitor_blocking(app_handle: tauri::AppHandle, stop_flag: Arc<AtomicBool>) {
    let socket = {
        let builder = match udev::MonitorBuilder::new() {
            Ok(b) => b,
            Err(e) => {
                log::warn!("Failed to create udev monitor (hotplug disabled): {e}");
                return;
            }
        };
        let builder = match builder.match_subsystem("video4linux") {
            Ok(b) => b,
            Err(e) => {
                log::warn!("Failed to filter video4linux subsystem: {e}");
                return;
            }
        };
        let builder = match builder.match_subsystem("net") {
            Ok(b) => b,
            Err(e) => {
                log::warn!("Failed to filter net subsystem: {e}");
                return;
            }
        };
        match builder.listen() {
            Ok(s) => s,
            Err(e) => {
                log::warn!("Failed to start udev monitor: {e}");
                return;
            }
        }
    };

    log::info!("Unified USB hotplug monitor started (camera + CAN)");

    let fd = socket.as_raw_fd();

    // Per-subsystem debounce: deduplicates multi-node devices within a subsystem
    let mut subsystem_last_emit: HashMap<String, Instant> = HashMap::new();
    // Cross-subsystem debounce: coalesces events from the same USB root port
    let mut hub_last_emit: HashMap<String, Instant> = HashMap::new();

    let debounce_window = Duration::from_millis(500);

    loop {
        if stop_flag.load(Ordering::Relaxed) {
            log::info!("Unified hotplug monitor stopped (cancelled)");
            break;
        }

        let mut poll_fd = [libc::pollfd {
            fd,
            events: libc::POLLIN,
            revents: 0,
        }];

        let ready = unsafe { libc::poll(poll_fd.as_mut_ptr(), 1, 500) };
        if ready <= 0 {
            continue;
        }

        for event in socket.iter() {
            let syspath = event.syspath().to_string_lossy().to_string();
            let sysname = event.sysname().to_string_lossy().to_string();
            let now = Instant::now();

            // Classify event by subsystem from syspath content
            let is_camera = syspath.contains("/video4linux/");
            let is_can = sysname.starts_with("can") && syspath.contains("/net/");

            if !is_camera && !is_can {
                continue;
            }

            // Per-subsystem debounce (multi-node dedup within a device)
            let subsystem_key = if is_camera {
                usb_parent_from_syspath(&syspath)
            } else {
                usb_parent_from_can_syspath(&syspath)
            };

            if let Some(last) = subsystem_last_emit.get(&subsystem_key) {
                if now.duration_since(*last) < debounce_window {
                    log::debug!(
                        "Subsystem-debounced {} event for {sysname} (key: {subsystem_key})",
                        if is_camera { "camera" } else { "CAN" }
                    );
                    continue;
                }
            }

            // Cross-subsystem debounce by USB root port (hub-level dedup)
            if let Some(ref root_port) = usb_root_port_from_syspath(&syspath) {
                if let Some(last) = hub_last_emit.get(root_port) {
                    if now.duration_since(*last) < debounce_window {
                        log::debug!(
                            "Hub-debounced {} event for {sysname} (root port: {root_port})",
                            if is_camera { "camera" } else { "CAN" }
                        );
                        continue;
                    }
                }
                hub_last_emit.insert(root_port.clone(), now);
            }

            subsystem_last_emit.insert(subsystem_key, now);

            // Emit the appropriate Tauri event
            if is_camera {
                let devnode = match event.devnode() {
                    Some(d) => d.to_string_lossy().to_string(),
                    None => continue,
                };
                match event.event_type() {
                    udev::EventType::Add => {
                        log::info!("Camera connected: {devnode}");
                        let payload = serde_json::json!({ "device": devnode });
                        if let Err(e) = app_handle.emit("hardware:camera-connected", &payload) {
                            log::warn!("Failed to emit camera-connected event: {e}");
                        }
                    }
                    udev::EventType::Remove => {
                        log::info!("Camera disconnected: {devnode}");
                        let payload = serde_json::json!({ "device": devnode });
                        if let Err(e) = app_handle.emit("hardware:camera-disconnected", &payload) {
                            log::warn!("Failed to emit camera-disconnected event: {e}");
                        }
                    }
                    _ => {}
                }
            } else {
                // CAN event
                match event.event_type() {
                    udev::EventType::Add => {
                        log::info!("CAN interface connected: {sysname}");
                        let payload = serde_json::json!({ "interface": sysname });
                        if let Err(e) = app_handle.emit("hardware:can-connected", &payload) {
                            log::warn!("Failed to emit can-connected event: {e}");
                        }
                    }
                    udev::EventType::Remove => {
                        log::info!("CAN interface disconnected: {sysname}");
                        let payload = serde_json::json!({ "interface": sysname });
                        if let Err(e) = app_handle.emit("hardware:can-disconnected", &payload) {
                            log::warn!("Failed to emit can-disconnected event: {e}");
                        }
                    }
                    _ => {}
                }
            }
        }

        // Prune stale debounce entries to prevent unbounded growth
        let prune_threshold = Duration::from_secs(5);
        let now = Instant::now();
        subsystem_last_emit.retain(|_, last| now.duration_since(*last) < prune_threshold);
        hub_last_emit.retain(|_, last| now.duration_since(*last) < prune_threshold);
    }
}

/// Extension trait to get the raw fd from the udev monitor socket.
use std::os::unix::io::AsRawFd;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_usb_root_port_from_camera_syspath() {
        let syspath =
            "/sys/devices/pci0000:00/0000:00:14.0/usb1/1-3/1-3.2/1-3.2:1.0/video4linux/video0";
        assert_eq!(usb_root_port_from_syspath(syspath), Some("1-3".into()));
    }

    #[test]
    fn test_usb_root_port_from_can_syspath() {
        let syspath =
            "/sys/devices/pci0000:00/0000:00:14.0/usb1/1-3/1-3.1/1-3.1:1.0/net/can0";
        assert_eq!(usb_root_port_from_syspath(syspath), Some("1-3".into()));
    }

    #[test]
    fn test_usb_root_port_shared_across_subsystems() {
        // Camera and CAN on the same hub share the same root port
        let camera_path =
            "/sys/devices/pci0000:00/usb1/1-3/1-3.2/1-3.2:1.0/video4linux/video0";
        let can_path =
            "/sys/devices/pci0000:00/usb1/1-3/1-3.1/1-3.1:1.0/net/can0";
        assert_eq!(
            usb_root_port_from_syspath(camera_path),
            usb_root_port_from_syspath(can_path)
        );
    }

    #[test]
    fn test_usb_root_port_direct_device() {
        // Device directly on a root port (no hub)
        let syspath =
            "/sys/devices/pci0000:00/usb1/1-2/1-2:1.0/video4linux/video0";
        assert_eq!(usb_root_port_from_syspath(syspath), Some("1-2".into()));
    }

    #[test]
    fn test_usb_root_port_no_usb() {
        // Non-USB device returns None
        let syspath = "/sys/devices/virtual/net/lo";
        assert_eq!(usb_root_port_from_syspath(syspath), None);
    }

    #[test]
    fn test_usb_parent_from_can_syspath() {
        let syspath =
            "/sys/devices/pci0000:00/usb1/1-3/1-3.2/1-3.2:1.0/net/can0";
        assert_eq!(
            usb_parent_from_can_syspath(syspath),
            "/sys/devices/pci0000:00/usb1/1-3/1-3.2/1-3.2:1.0"
        );
    }
}
