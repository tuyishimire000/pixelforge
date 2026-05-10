//! Udev attribute collection and rule generation for stable camera symlinks.
//!
//! Provides:
//! - `get_udev_attributes`: reads serial, vendor/product ID, devpath from udev
//! - `generate_udev_rules`: creates udev rules content for camera role assignments
//! - `install_udev_rules`: installs rules via pkexec helper
//!
//! Depends on the `udev` crate (added in Plan 03).

use super::{CameraInfo, resolve_camera_model};
use std::collections::HashMap;

// ---------------------------------------------------------------------------
// Udev device info
// ---------------------------------------------------------------------------

/// Extracted udev attributes for a V4L2 device.
pub struct UdevDeviceInfo {
    /// USB serial number (may be None or "0" for cheap cameras).
    pub serial: Option<String>,

    /// Full udev devpath (e.g. "/devices/pci0000:00/.../video4linux/video0").
    pub devpath: String,

    /// USB vendor ID (e.g. "046d").
    pub vendor_id: String,

    /// USB product ID (e.g. "0825").
    pub product_id: String,
}

impl UdevDeviceInfo {
    /// Generate a stable device ID, preferring serial number.
    ///
    /// - If a valid serial exists (non-empty, not "0"), returns "serial:{serial}"
    /// - Otherwise falls back to USB port path: "port:{usb_port_path}"
    ///
    /// The USB port path is extracted from the devpath (last bus segment).
    pub fn stable_id(&self) -> String {
        if let Some(ref serial) = self.serial {
            if !serial.is_empty() && serial != "0" {
                return format!("serial:{serial}");
            }
        }

        let usb_port = extract_usb_port_from_devpath(&self.devpath);
        format!("port:{usb_port}")
    }
}

impl Default for UdevDeviceInfo {
    fn default() -> Self {
        UdevDeviceInfo {
            serial: None,
            devpath: String::new(),
            vendor_id: String::new(),
            product_id: String::new(),
        }
    }
}

// ---------------------------------------------------------------------------
// Attribute collection
// ---------------------------------------------------------------------------

/// Read udev attributes for a V4L2 device.
///
/// Opens the sysfs entry at `/sys/class/video4linux/video{N}`, walks up
/// to the USB parent device (`usb_device` devtype), and extracts:
/// - `serial` from USB parent ATTR
/// - `idVendor` from USB parent ATTR
/// - `idProduct` from USB parent ATTR
/// - `devpath` from the device itself
///
/// Returns `UdevDeviceInfo::default()` on any error.
///
/// NOTE: `udev::Device` is `!Send`. All attribute extraction must happen
/// synchronously and produce owned `String` values.
pub fn get_udev_attributes(dev_path: &str) -> UdevDeviceInfo {
    // Extract the video device number from "/dev/videoN"
    let dev_name = dev_path
        .rsplit('/')
        .next()
        .unwrap_or("")
        .to_string();

    let syspath = format!("/sys/class/video4linux/{dev_name}");
    let syspath = std::path::Path::new(&syspath);

    let device = match udev::Device::from_syspath(syspath) {
        Ok(d) => d,
        Err(e) => {
            log::debug!("Failed to open udev device at {}: {e}", syspath.display());
            return UdevDeviceInfo::default();
        }
    };

    // Get devpath from the device itself
    let devpath = device
        .devpath()
        .to_string_lossy()
        .to_string();

    // Walk up to the USB parent device for serial, vendor, product
    let usb_parent = device
        .parent_with_subsystem_devtype("usb", "usb_device")
        .ok()
        .flatten();

    let serial = usb_parent
        .as_ref()
        .and_then(|p| p.attribute_value("serial"))
        .map(|s| s.to_string_lossy().to_string());

    let vendor_id = usb_parent
        .as_ref()
        .and_then(|p| p.attribute_value("idVendor"))
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_default();

    let product_id = usb_parent
        .as_ref()
        .and_then(|p| p.attribute_value("idProduct"))
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_default();

    UdevDeviceInfo {
        serial,
        devpath,
        vendor_id,
        product_id,
    }
}

// ---------------------------------------------------------------------------
// Rule generation
// ---------------------------------------------------------------------------

/// Generate udev rules file content for assigned cameras.
///
/// For each (role, device_id) in `assignments`:
/// - Find the matching camera in `cameras`
/// - If camera has a valid serial: use `ATTRS{serial}=="..."` matching
/// - Otherwise: use `KERNELS=="..."` with USB port path matching
/// - All rules include `ATTR{index}=="0"` to match only the primary video node
/// - Symlink target uses the role name directly (e.g. `SYMLINK+="cam_left_wrist"`)
///   producing `/dev/cam_left_wrist`. Does NOT prefix with `camera_` since role
///   names already contain the `cam_` prefix.
pub fn generate_udev_rules(
    cameras: &[CameraInfo],
    assignments: &HashMap<String, String>,
) -> String {
    let mut rules = String::from(
        "# Auto-generated by Teleop Station -- stable camera device names\n\
         # Do not edit manually; regenerate from the Hardware Setup page\n\n",
    );

    // Sort assignments by role name for deterministic output
    let mut sorted: Vec<_> = assignments.iter().collect();
    sorted.sort_by_key(|(role, _)| role.as_str());

    for (role, device_id) in sorted {
        let cam = match cameras.iter().find(|c| c.device_id == *device_id) {
            Some(c) => c,
            None => {
                rules.push_str(&format!(
                    "# WARNING: No camera found for role \"{}\" (device_id: {})\n",
                    role, device_id
                ));
                continue;
            }
        };

        // Determine matching strategy: serial preferred, USB port path fallback.
        // Each rule also disables USB autosuspend on the parent USB device to
        // prevent Linux from putting idle cameras to sleep mid-session.
        let autosuspend_cmd =
            "/bin/sh -c 'echo on > /sys$devpath/device/../power/control'";

        if let Some(serial) = cam.serial.as_ref().filter(|s| !s.is_empty() && *s != "0") {
            rules.push_str(&format!(
                "SUBSYSTEM==\"video4linux\", ATTR{{index}}==\"0\", \
                 ATTRS{{serial}}==\"{serial}\", SYMLINK+=\"{role}\", \
                 RUN+=\"{autosuspend_cmd}\"\n"
            ));
        } else {
            // Fall back to USB port path (KERNELS matching)
            rules.push_str(&format!(
                "SUBSYSTEM==\"video4linux\", ATTR{{index}}==\"0\", \
                 KERNELS==\"{}\", SYMLINK+=\"{role}\", \
                 RUN+=\"{autosuspend_cmd}\"\n",
                cam.usb_port_path
            ));
        }
    }

    rules
}

// ---------------------------------------------------------------------------
// Rule installation
// ---------------------------------------------------------------------------

/// Install udev rules via the pkexec hardware helper.
///
/// Writes rules content to a temporary file, then invokes
/// `pkexec /usr/local/bin/teleop-hw-helper udev-install {tmp_path}`
/// which copies to `/etc/udev/rules.d/` and reloads udev.
///
/// Cleans up the temporary file regardless of outcome.
pub fn install_udev_rules(rules_content: &str) -> Result<(), String> {
    let tmp_path = std::env::temp_dir().join("99-teleop-cameras.rules");

    std::fs::write(&tmp_path, rules_content)
        .map_err(|e| format!("Failed to write temp rules file: {e}"))?;

    let result = std::process::Command::new("pkexec")
        .args([
            "/usr/local/bin/teleop-hw-helper",
            "udev-install",
            &tmp_path.to_string_lossy(),
        ])
        .output();

    // Always clean up temp file
    let _ = std::fs::remove_file(&tmp_path);

    let output = result.map_err(|e| format!("Failed to execute pkexec: {e}"))?;

    if !output.status.success() {
        let code = output.status.code().unwrap_or(-1);
        let stderr = String::from_utf8_lossy(&output.stderr);

        return match code {
            126 => Err("Authentication cancelled by user".to_string()),
            127 => Err(
                "Hardware helper not found. Run setup.sh to install /usr/local/bin/teleop-hw-helper"
                    .to_string(),
            ),
            _ => Err(format!("udev rule installation failed (exit {code}): {stderr}")),
        };
    }

    Ok(())
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/// Extract physical USB port path from a full udev devpath.
///
/// Finds the last segment matching the USB interface pattern (e.g. "1-3.2:1.0")
/// and strips the `:config.interface` suffix to get the physical port ("1-3.2").
/// This ensures all `/dev/videoN` nodes from the same physical camera resolve
/// to the same port identifier.
fn extract_usb_port_from_devpath(devpath: &str) -> String {
    for segment in devpath.rsplit('/') {
        if segment.contains(':') && segment.contains('-') {
            return segment.split(':').next().unwrap_or(segment).to_string();
        }
    }
    devpath.to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_stable_id_with_serial() {
        let info = UdevDeviceInfo {
            serial: Some("ABC123".to_string()),
            devpath: "/devices/pci0000:00/usb1/1-2/1-2:1.0/video4linux/video0".to_string(),
            vendor_id: "046d".to_string(),
            product_id: "0825".to_string(),
        };
        assert_eq!(info.stable_id(), "serial:ABC123");
    }

    #[test]
    fn test_stable_id_with_zero_serial() {
        let info = UdevDeviceInfo {
            serial: Some("0".to_string()),
            devpath: "/devices/pci0000:00/usb1/1-2/1-2:1.0/video4linux/video0".to_string(),
            vendor_id: "046d".to_string(),
            product_id: "0825".to_string(),
        };
        assert_eq!(info.stable_id(), "port:1-2");
    }

    #[test]
    fn test_stable_id_no_serial() {
        let info = UdevDeviceInfo {
            serial: None,
            devpath: "/devices/pci0000:00/usb1/1-3/1-3.2/1-3.2:1.0/video4linux/video0".to_string(),
            vendor_id: "1234".to_string(),
            product_id: "5678".to_string(),
        };
        assert_eq!(info.stable_id(), "port:1-3.2");
    }

    #[test]
    fn test_stable_id_empty_serial() {
        let info = UdevDeviceInfo {
            serial: Some(String::new()),
            devpath: "/devices/pci0000:00/usb1/1-4/1-4:1.0/video4linux/video2".to_string(),
            vendor_id: "abcd".to_string(),
            product_id: "ef01".to_string(),
        };
        assert_eq!(info.stable_id(), "port:1-4");
    }

    #[test]
    fn test_generate_udev_rules_serial() {
        let cameras = vec![CameraInfo {
            device_path: "/dev/video0".to_string(),
            device_id: "serial:ABC123".to_string(),
            name: "Logitech C920".to_string(),
            serial: Some("ABC123".to_string()),
            usb_port_path: "1-2:1.0".to_string(),
            vendor_id: "046d".to_string(),
            product_id: "0825".to_string(),
            model: resolve_camera_model("046d", "0825"),
            max_width: 1920,
            max_height: 1080,
            max_fps: 30,
            grab_test_passed: true,
            has_displayable_format: true,
            realsense_serial: None,
        }];

        let mut assignments = HashMap::new();
        assignments.insert("cam_left_wrist".to_string(), "serial:ABC123".to_string());

        let rules = generate_udev_rules(&cameras, &assignments);

        assert!(rules.contains("ATTRS{serial}==\"ABC123\""));
        assert!(rules.contains("SYMLINK+=\"cam_left_wrist\""));
        assert!(rules.contains("ATTR{index}==\"0\""));
        assert!(!rules.contains("camera_cam_left_wrist")); // No double prefix
        assert!(rules.contains("RUN+=")); // Autosuspend prevention
        assert!(rules.contains("power/control")); // Disables USB autosuspend
    }

    #[test]
    fn test_generate_udev_rules_port_fallback() {
        let cameras = vec![CameraInfo {
            device_path: "/dev/video2".to_string(),
            device_id: "port:1-3.2".to_string(),
            name: "Generic Camera".to_string(),
            serial: None,
            usb_port_path: "1-3.2".to_string(),
            vendor_id: "1234".to_string(),
            product_id: "5678".to_string(),
            model: resolve_camera_model("1234", "5678"),
            max_width: 640,
            max_height: 480,
            max_fps: 30,
            grab_test_passed: true,
            has_displayable_format: true,
            realsense_serial: None,
        }];

        let mut assignments = HashMap::new();
        assignments.insert("cam_right_wrist".to_string(), "port:1-3.2".to_string());

        let rules = generate_udev_rules(&cameras, &assignments);

        assert!(rules.contains("KERNELS==\"1-3.2\""));
        assert!(rules.contains("SYMLINK+=\"cam_right_wrist\""));
        assert!(rules.contains("ATTR{index}==\"0\""));
        assert!(rules.contains("RUN+=")); // Autosuspend prevention
    }

    #[test]
    fn test_generate_udev_rules_missing_camera() {
        let cameras = vec![];
        let mut assignments = HashMap::new();
        assignments.insert("cam_top".to_string(), "serial:MISSING".to_string());

        let rules = generate_udev_rules(&cameras, &assignments);

        assert!(rules.contains("WARNING"));
        assert!(rules.contains("cam_top"));
    }

    #[test]
    fn test_extract_usb_port_from_devpath() {
        assert_eq!(
            extract_usb_port_from_devpath(
                "/devices/pci0000:00/0000:00:14.0/usb1/1-3/1-3.2/1-3.2:1.0/video4linux/video0"
            ),
            "1-3.2"
        );
    }
}
