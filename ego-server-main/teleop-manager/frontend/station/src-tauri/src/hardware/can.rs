//! CAN bus interface discovery and management.
//!
//! Uses `ip` command for enumeration (no root required) and `pkexec` with
//! the `teleop-hw-helper` script for privileged operations (bring-up).
//!
//! NOTE: We intentionally do NOT use the socketcan crate for enumeration.
//! The `ip` command works without CAP_NET_ADMIN on all kernels, while
//! socketcan's netlink enumeration requires it on some. For bring-up, we
//! go through pkexec anyway, so a native crate adds no value.

use super::{CanDiagnostics, CanInterfaceInfo, MotorProbeResult};
use std::ffi::CString;

/// Enumerate all SocketCAN interfaces on the system.
///
/// Shells out to `ip -j link show type can` and parses the JSON output.
/// Returns an empty `Vec` if the command fails (e.g. no CAN support).
pub fn enumerate_can_interfaces() -> Vec<CanInterfaceInfo> {
    let output = match std::process::Command::new("ip")
        .args(["-j", "link", "show", "type", "can"])
        .output()
    {
        Ok(o) => o,
        Err(e) => {
            log::warn!("Failed to run `ip` command for CAN enumeration: {e}");
            return Vec::new();
        }
    };

    if !output.status.success() {
        log::warn!(
            "CAN enumeration failed (exit {}): {}",
            output.status,
            String::from_utf8_lossy(&output.stderr)
        );
        return Vec::new();
    }

    let stdout = String::from_utf8_lossy(&output.stdout);
    let interfaces: Vec<serde_json::Value> = match serde_json::from_str(&stdout) {
        Ok(v) => v,
        Err(e) => {
            log::warn!("Failed to parse CAN interface JSON: {e}");
            return Vec::new();
        }
    };

    let total_count = interfaces.len();

    interfaces
        .into_iter()
        .filter_map(|iface| {
            let name = iface.get("ifname")?.as_str()?.to_string();
            let operstate = iface
                .get("operstate")
                .and_then(|v| v.as_str())
                .unwrap_or("UNKNOWN");

            let state = match operstate.to_uppercase().as_str() {
                "UP" => "up".to_string(),
                "DOWN" => "down".to_string(),
                _ => "unknown".to_string(),
            };

            // Fetch bitrate from detailed link info
            let bitrate = get_can_bitrate(&name);

            let arm_role = infer_arm_role(&name, total_count);
            let device_role = infer_device_role(&name, total_count);

            let usb_port_path = get_usb_port_path(&name);

            Some(CanInterfaceInfo {
                name,
                state,
                bitrate,
                arm_role,
                device_role,
                usb_port_path,
                diagnostics: None,
            })
        })
        .collect()
}

/// Extract the USB port path for a CAN network interface via sysfs.
///
/// Reads `/sys/class/net/{name}` symlink, resolves it, and extracts the
/// USB port segment (e.g. "1-3.2") from the sysfs path. This is stable
/// across reboots even when CAN interface names shuffle.
fn get_usb_port_path(name: &str) -> Option<String> {
    // /sys/class/net/canN is a symlink to something like:
    // /sys/devices/pci0000:00/.../usb1/1-3/1-3.2/1-3.2:1.0/net/canN
    let sysfs_path = format!("/sys/class/net/{}", name);
    let resolved = match std::fs::canonicalize(&sysfs_path) {
        Ok(p) => p,
        Err(_) => return None,
    };
    let resolved_str = resolved.to_string_lossy();

    // Walk segments in reverse to find the USB interface segment (contains ':' and '-')
    for segment in resolved_str.rsplit('/') {
        if segment.contains(':') && segment.contains('-') {
            // Strip ":config.interface" suffix to get physical port
            return Some(segment.split(':').next().unwrap_or(segment).to_string());
        }
    }
    None
}

/// Get the bitrate of a CAN interface from detailed link info.
///
/// Shells out to `ip -d -j link show {name}` and extracts
/// `linkinfo.info_data.bittiming.bitrate`.
fn get_can_bitrate(name: &str) -> Option<u32> {
    let output = std::process::Command::new("ip")
        .args(["-d", "-j", "link", "show", name])
        .output()
        .ok()?;

    if !output.status.success() {
        return None;
    }

    let stdout = String::from_utf8_lossy(&output.stdout);
    let links: Vec<serde_json::Value> = serde_json::from_str(&stdout).ok()?;
    let link = links.first()?;

    link.get("linkinfo")?
        .get("info_data")?
        .get("bittiming")?
        .get("bitrate")?
        .as_u64()
        .map(|b| b as u32)
}

/// Infer arm role from interface name using leader/follower pair convention.
///
/// Each arm requires a pair of CAN interfaces (follower + leader):
/// - 2 CAN interfaces → single arm: both get "single"
/// - 4+ CAN interfaces → bimanual: can0,can1 = "left"; can2,can3 = "right"
/// - 1 or 3 CAN interfaces → incomplete pair, no roles assigned
fn infer_arm_role(name: &str, total_can_count: usize) -> Option<String> {
    match total_can_count {
        2 => Some("single".to_string()),
        n if n >= 4 => match name {
            "can0" | "can1" => Some("left".to_string()),
            "can2" | "can3" => Some("right".to_string()),
            _ => None,
        },
        _ => None, // 0, 1, 3 → incomplete
    }
}

/// Public wrapper for `infer_device_role` for use in commands.
pub fn infer_device_role_pub(name: &str, total_can_count: usize) -> Option<String> {
    infer_device_role(name, total_can_count)
}

/// Infer device role (leader/follower) from interface name.
///
/// Convention follows the dataflow YAMLs:
/// - Even CAN index (can0, can2) → "follower" (robot arm, active)
/// - Odd CAN index (can1, can3) → "leader" (teaching handle, passive)
/// - 1 or 3 CAN interfaces → incomplete pair, no roles assigned
fn infer_device_role(name: &str, total_can_count: usize) -> Option<String> {
    // Only assign roles when we have complete pairs
    if total_can_count != 2 && total_can_count < 4 {
        return None;
    }

    // Extract numeric suffix from "canN"
    let index: usize = name.strip_prefix("can")?.parse().ok()?;
    if index % 2 == 0 {
        Some("follower".to_string())
    } else {
        Some("leader".to_string())
    }
}

// ---------------------------------------------------------------------------
// CAN bus detail & motor probe
// ---------------------------------------------------------------------------

/// Detailed CAN controller state from `ip -d -j link show`.
pub struct CanBusDetail {
    /// CAN controller state: "ERROR-ACTIVE", "ERROR-PASSIVE", "BUS-OFF", "STOPPED".
    pub state: String,
    /// TX error counter from the CAN controller.
    pub tx_errors: u32,
    /// RX error counter from the CAN controller.
    pub rx_errors: u32,
    /// Auto-restart timeout in ms (0 = disabled).
    pub restart_ms: u32,
}

/// Get detailed CAN controller state for an interface.
///
/// Shells out to `ip -d -j link show {name}` and extracts the CAN-specific
/// `linkinfo.info_data` fields (controller state, error counters, restart-ms).
pub fn get_can_bus_detail(name: &str) -> Option<CanBusDetail> {
    let output = std::process::Command::new("ip")
        .args(["-d", "-j", "link", "show", name])
        .output()
        .ok()?;

    if !output.status.success() {
        return None;
    }

    let stdout = String::from_utf8_lossy(&output.stdout);
    let links: Vec<serde_json::Value> = serde_json::from_str(&stdout).ok()?;
    let info_data = links.first()?.get("linkinfo")?.get("info_data")?;

    let berr = info_data.get("berr_counter");

    Some(CanBusDetail {
        state: info_data
            .get("state")
            .and_then(|v| v.as_str())
            .unwrap_or("UNKNOWN")
            .to_string(),
        tx_errors: berr
            .and_then(|b| b.get("tx"))
            .and_then(|v| v.as_u64())
            .unwrap_or(0) as u32,
        rx_errors: berr
            .and_then(|b| b.get("rx"))
            .and_then(|v| v.as_u64())
            .unwrap_or(0) as u32,
        restart_ms: info_data
            .get("restart_ms")
            .and_then(|v| v.as_u64())
            .unwrap_or(0) as u32,
    })
}

/// Result of probing a CAN interface for motor responses.
#[derive(Debug)]
pub enum CanProbeResult {
    /// A motor responded on the bus (or ACKed at CAN level).
    MotorDetected,
    /// No motor response — CAN error frame (no ACK) or bus-off.
    NoDevice,
    /// Probe could not be performed (socket error, permissions, etc.).
    ProbeError(String),
}

/// Probe a CAN interface for motor responses using raw SocketCAN.
///
/// Opens a raw CAN socket, sends a minimal probe frame to motor ID 0x01,
/// and waits for a response. The probe data is all zeros (kp=0, kd=0,
/// torque_ff=0 in DM MIT mode), which is a safe no-op even if a motor
/// processes it.
///
/// Detection logic:
/// - **Error frame received** (CAN_ERR_FLAG set): no device ACKed on the bus → `NoDevice`
/// - **Normal frame received**: a motor sent an application response → `MotorDetected`
/// - **Timeout** (no error frames): frame was ACKed at CAN level → `MotorDetected`
/// - **Write fails with ENETDOWN**: CAN controller is bus-off → `NoDevice`
///
/// If no device is on the bus, the CAN controller will fail to get an ACK
/// and may go bus-off. Set `restart-ms` on the interface (done by
/// `teleop-hw-helper can-up`) to enable automatic recovery.
pub fn probe_can_bus(interface: &str, timeout_ms: u64) -> CanProbeResult {
    // CAN socket constants (from linux/can.h, linux/can/raw.h)
    const SOL_CAN_RAW: libc::c_int = 101; // SOL_CAN_BASE(100) + CAN_RAW(1)
    const CAN_RAW_LOOPBACK: libc::c_int = 3;
    const CAN_RAW_ERR_FILTER: libc::c_int = 2;
    const CAN_ERR_FLAG: u32 = 0x2000_0000;
    const CAN_ERR_MASK: u32 = 0x1FFF_FFFF;

    /// CAN frame (from linux/can.h: struct can_frame).
    #[repr(C)]
    struct CanFrame {
        can_id: u32,
        can_dlc: u8,
        _pad: u8,
        _res0: u8,
        _res1: u8,
        data: [u8; 8],
    }

    /// SocketCAN address (from linux/can.h: struct sockaddr_can).
    #[repr(C)]
    struct SockaddrCan {
        can_family: u16,
        can_ifindex: i32,
        _can_addr: [u8; 8],
    }

    /// RAII guard to close the socket on drop.
    struct SocketGuard(libc::c_int);
    impl Drop for SocketGuard {
        fn drop(&mut self) {
            unsafe {
                libc::close(self.0);
            }
        }
    }

    unsafe {
        // 1. Create raw CAN socket
        let sock = libc::socket(libc::PF_CAN, libc::SOCK_RAW, libc::CAN_RAW);
        if sock < 0 {
            return CanProbeResult::ProbeError(format!(
                "socket(): {}",
                std::io::Error::last_os_error()
            ));
        }
        let _guard = SocketGuard(sock);

        // 2. Resolve interface index
        let c_name = match CString::new(interface) {
            Ok(n) => n,
            Err(_) => return CanProbeResult::ProbeError("invalid interface name".into()),
        };
        let ifindex = libc::if_nametoindex(c_name.as_ptr());
        if ifindex == 0 {
            return CanProbeResult::ProbeError(format!("{interface} not found"));
        }

        // 3. Bind socket to the CAN interface
        let mut addr: SockaddrCan = std::mem::zeroed();
        addr.can_family = libc::AF_CAN as u16;
        addr.can_ifindex = ifindex as i32;
        if libc::bind(
            sock,
            &addr as *const _ as *const libc::sockaddr,
            std::mem::size_of::<SockaddrCan>() as libc::socklen_t,
        ) < 0
        {
            return CanProbeResult::ProbeError(format!(
                "bind(): {}",
                std::io::Error::last_os_error()
            ));
        }

        // 4. Disable loopback — don't receive our own transmitted frames
        let loopback: libc::c_int = 0;
        libc::setsockopt(
            sock,
            SOL_CAN_RAW,
            CAN_RAW_LOOPBACK,
            &loopback as *const _ as *const libc::c_void,
            std::mem::size_of_val(&loopback) as libc::socklen_t,
        );

        // 5. Enable CAN error frame reception (detects no-ACK = no device)
        let err_mask: u32 = CAN_ERR_MASK;
        libc::setsockopt(
            sock,
            SOL_CAN_RAW,
            CAN_RAW_ERR_FILTER,
            &err_mask as *const _ as *const libc::c_void,
            std::mem::size_of_val(&err_mask) as libc::socklen_t,
        );

        // 6. Set read timeout
        let tv = libc::timeval {
            tv_sec: (timeout_ms / 1000) as libc::time_t,
            tv_usec: ((timeout_ms % 1000) * 1000) as libc::suseconds_t,
        };
        libc::setsockopt(
            sock,
            libc::SOL_SOCKET,
            libc::SO_RCVTIMEO,
            &tv as *const _ as *const libc::c_void,
            std::mem::size_of_val(&tv) as libc::socklen_t,
        );

        // 7. Send probe frame: motor ID 0x01, 8 zero bytes
        //    In DM MIT mode: position=0, velocity=0, kp=0, kd=0, torque_ff=0 → no force
        let mut frame: CanFrame = std::mem::zeroed();
        frame.can_id = 0x01;
        frame.can_dlc = 8;

        let write_ret = libc::write(
            sock,
            &frame as *const _ as *const libc::c_void,
            std::mem::size_of::<CanFrame>(),
        );
        if write_ret < 0 {
            let err = std::io::Error::last_os_error();
            // ENETDOWN = CAN controller is bus-off → no device
            if err.raw_os_error() == Some(libc::ENETDOWN) {
                return CanProbeResult::NoDevice;
            }
            return CanProbeResult::ProbeError(format!("write(): {err}"));
        }

        // 8. Read response
        let mut rx_frame: CanFrame = std::mem::zeroed();
        let read_ret = libc::read(
            sock,
            &mut rx_frame as *mut _ as *mut libc::c_void,
            std::mem::size_of::<CanFrame>(),
        );

        if read_ret > 0 {
            if rx_frame.can_id & CAN_ERR_FLAG != 0 {
                // Error frame: CAN bus error (no ACK = no device on bus)
                CanProbeResult::NoDevice
            } else {
                // Normal frame: a motor responded
                CanProbeResult::MotorDetected
            }
        } else if read_ret < 0 {
            let err = std::io::Error::last_os_error();
            if err.raw_os_error() == Some(libc::EAGAIN) {
                // Timeout: no error frames received → frame was ACKed → device present
                CanProbeResult::MotorDetected
            } else {
                CanProbeResult::ProbeError(format!("read(): {err}"))
            }
        } else {
            // read_ret == 0: unexpected EOF
            CanProbeResult::ProbeError("unexpected EOF on CAN socket".into())
        }
    }
}

/// Bring up a CAN interface with the specified bitrate.
///
/// Uses `pkexec` to invoke the `teleop-hw-helper` script which runs
/// `ip link set {name} up type can bitrate {bitrate}` with root privileges.
///
/// # Errors
///
/// Returns a descriptive error string on failure, including specific
/// handling for common pkexec exit codes:
/// - 126: authentication cancelled by user
/// - 127: helper script not found
pub fn bring_up_can(interface_name: &str, bitrate: u32) -> Result<(), String> {
    let output = std::process::Command::new("pkexec")
        .args([
            "/usr/local/bin/teleop-hw-helper",
            "can-up",
            interface_name,
            &bitrate.to_string(),
        ])
        .output()
        .map_err(|e| format!("Failed to execute pkexec: {e}"))?;

    if output.status.success() {
        return Ok(());
    }

    let code = output.status.code().unwrap_or(-1);
    let stderr = String::from_utf8_lossy(&output.stderr);

    match code {
        126 => Err("Authentication cancelled by user".to_string()),
        127 => Err(
            "Hardware helper not found. Run setup.sh to install /usr/local/bin/teleop-hw-helper"
                .to_string(),
        ),
        _ => Err(format!(
            "Failed to bring up {interface_name} (exit {code}): {stderr}"
        )),
    }
}

/// Bring up multiple CAN interfaces sequentially.
///
/// Calls pkexec per interface. The polkit agent typically caches the
/// authentication for a short window, so subsequent calls may not re-prompt.
/// Returns a list of (name, Result) pairs.
pub fn bring_up_can_batch(
    interfaces: &[(String, u32)],
) -> Vec<(String, Result<(), String>)> {
    interfaces
        .iter()
        .enumerate()
        .map(|(i, (name, bitrate))| {
            // Stagger bring-ups so the netlink event flood doesn't crash
            // NetworkManager. Each `ip link set down` + `up` emits two
            // events; NM needs time to process them before the next pair.
            if i > 0 {
                std::thread::sleep(std::time::Duration::from_millis(500));
            }
            let result = bring_up_can(name, *bitrate);
            (name.clone(), result)
        })
        .collect()
}

// ---------------------------------------------------------------------------
// Async variants (tokio::process::Command — non-blocking)
// ---------------------------------------------------------------------------

/// Async version of `get_can_bitrate` using `tokio::process::Command`.
async fn get_can_bitrate_async(name: &str) -> Option<u32> {
    let output = tokio::process::Command::new("ip")
        .args(["-d", "-j", "link", "show", name])
        .output()
        .await
        .ok()?;

    if !output.status.success() {
        return None;
    }

    let stdout = String::from_utf8_lossy(&output.stdout);
    let links: Vec<serde_json::Value> = serde_json::from_str(&stdout).ok()?;
    let link = links.first()?;

    link.get("linkinfo")?
        .get("info_data")?
        .get("bittiming")?
        .get("bitrate")?
        .as_u64()
        .map(|b| b as u32)
}

/// Async version of `enumerate_can_interfaces`.
///
/// Uses `tokio::process::Command` for the initial enumeration and
/// parallelizes per-interface bitrate queries with `futures::future::join_all`.
pub async fn enumerate_can_interfaces_async() -> Vec<CanInterfaceInfo> {
    let output = match tokio::process::Command::new("ip")
        .args(["-j", "link", "show", "type", "can"])
        .output()
        .await
    {
        Ok(o) => o,
        Err(e) => {
            log::warn!("Failed to run `ip` command for CAN enumeration: {e}");
            return Vec::new();
        }
    };

    if !output.status.success() {
        log::warn!(
            "CAN enumeration failed (exit {}): {}",
            output.status,
            String::from_utf8_lossy(&output.stderr)
        );
        return Vec::new();
    }

    let stdout = String::from_utf8_lossy(&output.stdout);
    let interfaces: Vec<serde_json::Value> = match serde_json::from_str(&stdout) {
        Ok(v) => v,
        Err(e) => {
            log::warn!("Failed to parse CAN interface JSON: {e}");
            return Vec::new();
        }
    };

    let total_count = interfaces.len();

    // Collect names + metadata synchronously, then query bitrates in parallel
    let partial: Vec<_> = interfaces
        .into_iter()
        .filter_map(|iface| {
            let name = iface.get("ifname")?.as_str()?.to_string();

            // SocketCAN interfaces often report operstate "UNKNOWN" even when
            // configured and up.  The flags array is the reliable source: it
            // contains "UP" when the interface is administratively up.
            let flags_has_up = iface
                .get("flags")
                .and_then(|v| v.as_array())
                .map(|flags| flags.iter().any(|f| f.as_str() == Some("UP")))
                .unwrap_or(false);

            let operstate = iface
                .get("operstate")
                .and_then(|v| v.as_str())
                .unwrap_or("UNKNOWN");

            let state = if flags_has_up || operstate.eq_ignore_ascii_case("UP") {
                "up".to_string()
            } else {
                "down".to_string()
            };

            Some((name, state))
        })
        .collect();

    // Query bitrates concurrently
    let futures: Vec<_> = partial
        .iter()
        .map(|(name, _)| get_can_bitrate_async(name))
        .collect();
    let bitrates = futures::future::join_all(futures).await;

    partial
        .into_iter()
        .zip(bitrates)
        .map(|((name, state), bitrate)| {
            let arm_role = infer_arm_role(&name, total_count);
            let device_role = infer_device_role(&name, total_count);
            let usb_port_path = get_usb_port_path(&name);
            CanInterfaceInfo {
                name,
                state,
                bitrate,
                arm_role,
                device_role,
                usb_port_path,
                diagnostics: None,
            }
        })
        .collect()
}

/// Async version of `bring_up_can`.
///
/// Uses `tokio::process::Command` with `kill_on_drop(true)` and wraps in
/// `tokio::time::timeout(60s)` so hung pkexec dialogs get killed cleanly.
pub async fn bring_up_can_async(interface_name: &str, bitrate: u32) -> Result<(), String> {
    let mut child = tokio::process::Command::new("pkexec")
        .args([
            "/usr/local/bin/teleop-hw-helper",
            "can-up",
            interface_name,
            &bitrate.to_string(),
        ])
        .kill_on_drop(true)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .map_err(|e| format!("Failed to execute pkexec: {e}"))?;

    let status = tokio::time::timeout(
        std::time::Duration::from_secs(60),
        child.wait(),
    )
    .await
    .map_err(|_| format!("pkexec timed out after 60s for {interface_name} (killed)"))?
    .map_err(|e| format!("Failed to wait on pkexec: {e}"))?;

    if status.success() {
        return Ok(());
    }

    let code = status.code().unwrap_or(-1);

    match code {
        126 => Err("Authentication cancelled by user".to_string()),
        127 => Err(
            "Hardware helper not found. Run setup.sh to install /usr/local/bin/teleop-hw-helper"
                .to_string(),
        ),
        _ => Err(format!(
            "Failed to bring up {interface_name} (exit {code})"
        )),
    }
}

/// Reset a USB device by port path (simulates unplug/replug).
///
/// Uses `pkexec` to invoke `teleop-hw-helper usb-reset {usb_port_path}`.
/// The helper deauthorizes and reauthorizes the USB device via sysfs,
/// which causes the kernel to re-enumerate it — equivalent to physically
/// unplugging and replugging the cable.
///
/// This is useful when USB-CAN adapters become unresponsive after
/// prolonged connection (common with gs_usb firmware).
pub async fn reset_usb_device(usb_port_path: &str) -> Result<(), String> {
    log::info!("Resetting USB device at port {usb_port_path}");

    let mut child = tokio::process::Command::new("pkexec")
        .args([
            "/usr/local/bin/teleop-hw-helper",
            "usb-reset",
            usb_port_path,
        ])
        .kill_on_drop(true)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .map_err(|e| format!("Failed to execute pkexec: {e}"))?;

    let status = tokio::time::timeout(
        std::time::Duration::from_secs(30),
        child.wait(),
    )
    .await
    .map_err(|_| format!("USB reset timed out after 30s for {usb_port_path}"))?
    .map_err(|e| format!("Failed to wait on pkexec: {e}"))?;

    if status.success() {
        log::info!("USB device at {usb_port_path} reset successfully");
        return Ok(());
    }

    let code = status.code().unwrap_or(-1);
    match code {
        126 => Err("Authentication cancelled by user".to_string()),
        127 => Err(
            "Hardware helper not found. Run setup.sh to install /usr/local/bin/teleop-hw-helper"
                .to_string(),
        ),
        _ => Err(format!(
            "Failed to reset USB device at {usb_port_path} (exit {code})"
        )),
    }
}

/// Reset all USB-CAN adapters and re-enumerate.
///
/// Given a set of USB port paths (from saved arm identifications or current
/// CAN interfaces), resets each USB device, waits for re-enumeration, then
/// brings up the new CAN interfaces at the specified bitrate.
///
/// Returns the newly enumerated CAN interfaces after reset.
pub async fn reset_and_reenumerate(
    usb_port_paths: &[String],
    bitrate: u32,
) -> Result<Vec<CanInterfaceInfo>, String> {
    if usb_port_paths.is_empty() {
        return Err("No USB port paths provided for reset".to_string());
    }

    // Deduplicate port paths (leader + follower on same hub share a parent)
    let unique_ports: Vec<&String> = {
        let mut seen = std::collections::HashSet::new();
        usb_port_paths
            .iter()
            .filter(|p| seen.insert(p.as_str()))
            .collect()
    };

    log::info!(
        "Resetting {} USB device(s): {:?}",
        unique_ports.len(),
        unique_ports
    );

    // Reset each USB device (sequential — each takes ~3s for deauth/reauth)
    for port in &unique_ports {
        if let Err(e) = reset_usb_device(port).await {
            log::warn!("Failed to reset USB device at {port}: {e}");
            // Continue with remaining devices
        }
    }

    // Wait for udev to finish re-enumerating the devices
    tokio::time::sleep(std::time::Duration::from_secs(2)).await;

    // Re-enumerate CAN interfaces
    let interfaces = enumerate_can_interfaces_async().await;
    log::info!(
        "After USB reset: found {} CAN interface(s)",
        interfaces.len()
    );

    // Bring up any DOWN interfaces
    let down: Vec<(String, u32)> = interfaces
        .iter()
        .filter(|i| i.state == "down")
        .map(|i| (i.name.clone(), bitrate))
        .collect();

    if !down.is_empty() {
        log::info!("Bringing up {} CAN interface(s)", down.len());
        let results = bring_up_can_batch_async(&down).await;
        for (name, result) in &results {
            if let Err(e) = result {
                log::warn!("Failed to bring up {name} after USB reset: {e}");
            }
        }

        // Re-enumerate one more time to get accurate state
        return Ok(enumerate_can_interfaces_async().await);
    }

    Ok(interfaces)
}

/// Async version of `bring_up_can_batch`.
///
/// Uses `tokio::time::sleep` (non-blocking) for the 500ms stagger between
/// interfaces.
pub async fn bring_up_can_batch_async(
    interfaces: &[(String, u32)],
) -> Vec<(String, Result<(), String>)> {
    let mut results = Vec::with_capacity(interfaces.len());
    for (i, (name, bitrate)) in interfaces.iter().enumerate() {
        if i > 0 {
            tokio::time::sleep(std::time::Duration::from_millis(500)).await;
        }
        let result = bring_up_can_async(name, *bitrate).await;
        results.push((name.clone(), result));
    }
    results
}

// ---------------------------------------------------------------------------
// Motor diagnostics: full probe and quick role detection
// ---------------------------------------------------------------------------

/// CAN frame layout (from linux/can.h: struct can_frame).
#[repr(C)]
struct CanFrame {
    can_id: u32,
    can_dlc: u8,
    _pad: u8,
    _res0: u8,
    _res1: u8,
    data: [u8; 8],
}

/// SocketCAN address (from linux/can.h: struct sockaddr_can).
#[repr(C)]
struct SockaddrCan {
    can_family: u16,
    can_ifindex: i32,
    _can_addr: [u8; 8],
}

/// RAII guard to close a CAN socket on drop.
struct SocketGuard(libc::c_int);
impl Drop for SocketGuard {
    fn drop(&mut self) {
        unsafe {
            libc::close(self.0);
        }
    }
}

/// Open a raw CAN socket bound to the given interface, with loopback disabled
/// and error frame reception enabled.
///
/// Returns `(socket_fd, guard)` or an error string. The `SocketGuard` closes
/// the fd when dropped.
fn open_can_socket(interface: &str, timeout_ms: u64) -> Result<(libc::c_int, SocketGuard), String> {
    const SOL_CAN_RAW: libc::c_int = 101;
    const CAN_RAW_LOOPBACK: libc::c_int = 3;
    const CAN_RAW_ERR_FILTER: libc::c_int = 2;
    const CAN_ERR_MASK: u32 = 0x1FFF_FFFF;

    unsafe {
        let sock = libc::socket(libc::PF_CAN, libc::SOCK_RAW, libc::CAN_RAW);
        if sock < 0 {
            return Err(format!("socket(): {}", std::io::Error::last_os_error()));
        }
        let guard = SocketGuard(sock);

        let c_name = CString::new(interface)
            .map_err(|_| "invalid interface name".to_string())?;
        let ifindex = libc::if_nametoindex(c_name.as_ptr());
        if ifindex == 0 {
            return Err(format!("{interface} not found"));
        }

        let mut addr: SockaddrCan = std::mem::zeroed();
        addr.can_family = libc::AF_CAN as u16;
        addr.can_ifindex = ifindex as i32;
        if libc::bind(
            sock,
            &addr as *const _ as *const libc::sockaddr,
            std::mem::size_of::<SockaddrCan>() as libc::socklen_t,
        ) < 0
        {
            return Err(format!("bind(): {}", std::io::Error::last_os_error()));
        }

        // Disable loopback
        let loopback: libc::c_int = 0;
        libc::setsockopt(
            sock,
            SOL_CAN_RAW,
            CAN_RAW_LOOPBACK,
            &loopback as *const _ as *const libc::c_void,
            std::mem::size_of_val(&loopback) as libc::socklen_t,
        );

        // Enable error frame reception
        let err_mask: u32 = CAN_ERR_MASK;
        libc::setsockopt(
            sock,
            SOL_CAN_RAW,
            CAN_RAW_ERR_FILTER,
            &err_mask as *const _ as *const libc::c_void,
            std::mem::size_of_val(&err_mask) as libc::socklen_t,
        );

        // Set read timeout
        let tv = libc::timeval {
            tv_sec: (timeout_ms / 1000) as libc::time_t,
            tv_usec: ((timeout_ms % 1000) * 1000) as libc::suseconds_t,
        };
        libc::setsockopt(
            sock,
            libc::SOL_SOCKET,
            libc::SO_RCVTIMEO,
            &tv as *const _ as *const libc::c_void,
            std::mem::size_of_val(&tv) as libc::socklen_t,
        );

        Ok((sock, guard))
    }
}

/// Send a CAN frame and check whether the addressed device responds.
/// `response_id` is the CAN ID expected in the response frame (DM motors
/// respond on `motor_id + 16` in p16 receive mode, not the command ID).
/// Stale frames from other devices are skipped. EAGAIN (timeout) means the
/// target device did not respond, so returns `false`.
/// Returns `Err` only on ENETDOWN (bus-off) so the caller can short-circuit.
fn send_and_check(sock: libc::c_int, can_id: u32, data: &[u8], response_id: u32) -> Result<bool, String> {
    const CAN_ERR_FLAG: u32 = 0x2000_0000;

    unsafe {
        let mut frame: CanFrame = std::mem::zeroed();
        frame.can_id = can_id;
        frame.can_dlc = data.len().min(8) as u8;
        frame.data[..data.len().min(8)].copy_from_slice(&data[..data.len().min(8)]);

        let write_ret = libc::write(
            sock,
            &frame as *const _ as *const libc::c_void,
            std::mem::size_of::<CanFrame>(),
        );
        if write_ret < 0 {
            let err = std::io::Error::last_os_error();
            if err.raw_os_error() == Some(libc::ENETDOWN) {
                return Err("ENETDOWN".to_string());
            }
            return Ok(false);
        }

        // Read loop: skip stale frames from other devices until we get
        // a response from the expected CAN ID or timeout.
        loop {
            let mut rx_frame: CanFrame = std::mem::zeroed();
            let read_ret = libc::read(
                sock,
                &mut rx_frame as *mut _ as *mut libc::c_void,
                std::mem::size_of::<CanFrame>(),
            );

            if read_ret > 0 {
                if rx_frame.can_id & CAN_ERR_FLAG != 0 {
                    return Ok(false); // Error frame = bus error
                }
                if rx_frame.can_id == response_id {
                    return Ok(true); // Response from expected device
                }
                // Stale frame from a different device — read again
                continue;
            } else if read_ret < 0 {
                // EAGAIN = timeout, target device did not respond
                return Ok(false);
            } else {
                return Ok(false);
            }
        }
    }
}

/// DM motor enable command: `[0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFC]`.
const DM_ENABLE: [u8; 8] = [0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFC];
/// DM motor disable command: `[0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFD]`.
const DM_DISABLE: [u8; 8] = [0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFD];

/// DM motor response ID offset. In p16 receive mode (used by the YAM robot),
/// motors respond on `motor_id + 16`. Matches the i2rt SDK `ReceiveMode.p16`.
const DM_RESPONSE_OFFSET: u32 = 16;

/// Infer the motor type from the motor ID.
///
/// - Motors 1-3: DM4340 (large shoulder/elbow joints)
/// - Motors 4-6, 7: DM4310 (small wrist joints / gripper)
fn motor_type_for_id(id: u8) -> &'static str {
    if id <= 3 { "DM4340" } else { "DM4310" }
}

/// Probe a single motor: enable, wait for response, disable.
///
/// Always sends the disable command after probe (even on error/timeout)
/// to leave the motor in a safe state.
fn probe_motor(sock: libc::c_int, motor_id: u8) -> Result<bool, String> {
    let response_id = motor_id as u32 + DM_RESPONSE_OFFSET;

    // Enable
    let responded = send_and_check(sock, motor_id as u32, &DM_ENABLE, response_id)?;

    // Always disable, even if enable didn't get a response.
    // Ignore disable errors — the important thing is we tried.
    let _ = send_and_check(sock, motor_id as u32, &DM_DISABLE, response_id);

    // Small delay to let the bus settle between probes
    std::thread::sleep(std::time::Duration::from_millis(50));

    Ok(responded)
}

/// Probe the encoder at CAN ID 0x50E with command `[0xFF, 0x03]`.
///
/// Returns `(responded, firmware_version)`. The firmware version is
/// parsed from the response data bytes if available.
/// EAGAIN (timeout) means the encoder did not respond → `(false, None)`.
///
/// Note: the encoder's response CAN ID depends on the configured receive
/// mode (e.g. 0x50F with `plus_one`), so we accept any non-error frame
/// rather than filtering by a specific response ID. Stale motor frames
/// are not a concern because motor probes consume their own responses
/// before this function is called.
fn probe_encoder(sock: libc::c_int) -> Result<(bool, Option<String>), String> {
    const ENCODER_ID: u32 = 0x50E;
    const CAN_ERR_FLAG: u32 = 0x2000_0000;

    unsafe {
        let mut frame: CanFrame = std::mem::zeroed();
        frame.can_id = ENCODER_ID;
        frame.can_dlc = 2;
        frame.data[0] = 0xFF;
        frame.data[1] = 0x03;

        let write_ret = libc::write(
            sock,
            &frame as *const _ as *const libc::c_void,
            std::mem::size_of::<CanFrame>(),
        );
        if write_ret < 0 {
            let err = std::io::Error::last_os_error();
            if err.raw_os_error() == Some(libc::ENETDOWN) {
                return Err("ENETDOWN".to_string());
            }
            return Ok((false, None));
        }

        let mut rx_frame: CanFrame = std::mem::zeroed();
        let read_ret = libc::read(
            sock,
            &mut rx_frame as *mut _ as *mut libc::c_void,
            std::mem::size_of::<CanFrame>(),
        );

        if read_ret > 0 {
            if rx_frame.can_id & CAN_ERR_FLAG != 0 {
                return Ok((false, None)); // Error frame = bus error
            }
            // Parse firmware version from response bytes (if meaningful data)
            let fw = if rx_frame.can_dlc >= 4 {
                Some(format!(
                    "{}.{}.{}.{}",
                    rx_frame.data[0], rx_frame.data[1],
                    rx_frame.data[2], rx_frame.data[3]
                ))
            } else {
                None
            };
            Ok((true, fw))
        } else if read_ret < 0 {
            // EAGAIN = timeout, encoder did not respond
            Ok((false, None))
        } else {
            Ok((false, None))
        }
    }
}

/// Generate diagnostic hints based on probe results and bus state.
fn generate_hints(
    motor_count: usize,
    has_encoder: bool,
    has_gripper: bool,
    bus_state: &str,
    tx_errors: u32,
    rx_errors: u32,
) -> Vec<String> {
    let mut hints = Vec::new();

    if motor_count == 0 && !has_encoder && !has_gripper {
        if bus_state == "BUS-OFF" || tx_errors > 50 || rx_errors > 50 {
            hints.push("CAN bus error. Try swapping the CAN cable.".to_string());
        } else {
            hints.push(
                "No device detected. Check CAN cable connection and ensure both ends are seated."
                    .to_string(),
            );
        }
        return hints;
    }

    if bus_state == "BUS-OFF" {
        hints.push("CAN controller is in BUS-OFF state. Try swapping the CAN cable or power cycling.".to_string());
    }

    if motor_count > 0 && motor_count < 6 {
        hints.push(format!(
            "Partial motor detection ({}/6). Check 24V power supply to the arm.",
            motor_count
        ));
    }

    if motor_count == 6 && !has_encoder && !has_gripper {
        hints.push(
            "All motors responding but no encoder or gripper. Unexpected configuration."
                .to_string(),
        );
    }

    if tx_errors > 20 || rx_errors > 20 {
        hints.push(format!(
            "Elevated error counters (TX: {tx_errors}, RX: {rx_errors}). Check cable quality."
        ));
    }

    hints
}

/// Full diagnostic probe of a CAN interface.
///
/// Probes motors 1-6, gripper motor (ID 0x07), encoder (ID 0x50E),
/// and reads CAN controller state and error counters.
///
/// Each motor is enabled, checked for response, then disabled. The
/// disable is sent even on timeout/error (scope guard pattern).
///
/// # Safety
/// Uses raw libc CAN sockets. Motor disable is always sent after enable.
pub fn diagnose_can_bus(interface: &str) -> CanDiagnostics {
    let timeout_ms = 300;

    // Get bus state from ip command
    let detail = get_can_bus_detail(interface);
    let (bus_state, tx_errors, rx_errors) = match &detail {
        Some(d) => (d.state.clone(), d.tx_errors, d.rx_errors),
        None => ("UNKNOWN".to_string(), 0, 0),
    };

    // Try to open socket — if this fails, return early with error hint
    let (sock, _guard) = match open_can_socket(interface, timeout_ms) {
        Ok(pair) => pair,
        Err(e) => {
            return CanDiagnostics {
                interface: interface.to_string(),
                motors: Vec::new(),
                has_gripper_motor: false,
                has_encoder: false,
                encoder_firmware: None,
                inferred_role: None,
                bus_state,
                tx_errors,
                rx_errors,
                diagnostic_hints: vec![format!("Failed to open CAN socket: {e}")],
            };
        }
    };

    // Probe motors 1-6
    let mut motors = Vec::with_capacity(6);
    let mut bus_dead = false;
    for id in 1..=6u8 {
        if bus_dead {
            motors.push(MotorProbeResult {
                motor_id: id,
                responded: false,
                motor_type: motor_type_for_id(id).to_string(),
            });
            continue;
        }
        match probe_motor(sock, id) {
            Ok(responded) => {
                motors.push(MotorProbeResult {
                    motor_id: id,
                    responded,
                    motor_type: motor_type_for_id(id).to_string(),
                });
            }
            Err(_) => {
                // ENETDOWN — bus is dead, skip remaining motors
                bus_dead = true;
                motors.push(MotorProbeResult {
                    motor_id: id,
                    responded: false,
                    motor_type: motor_type_for_id(id).to_string(),
                });
            }
        }
    }

    // Probe gripper motor (ID 0x07)
    let has_gripper_motor = if bus_dead {
        false
    } else {
        match probe_motor(sock, 0x07) {
            Ok(r) => r,
            Err(_) => {
                bus_dead = true;
                false
            }
        }
    };

    // Probe encoder (ID 0x50E)
    let (has_encoder, encoder_firmware) = if bus_dead {
        (false, None)
    } else {
        match probe_encoder(sock) {
            Ok(pair) => pair,
            Err(_) => (false, None),
        }
    };

    let motor_count = motors.iter().filter(|m| m.responded).count();

    // Infer role: encoder → leader, gripper → follower
    let inferred_role = if has_encoder && !has_gripper_motor {
        Some("leader".to_string())
    } else if has_gripper_motor && !has_encoder {
        Some("follower".to_string())
    } else {
        None
    };

    let diagnostic_hints = generate_hints(
        motor_count,
        has_encoder,
        has_gripper_motor,
        &bus_state,
        tx_errors,
        rx_errors,
    );

    CanDiagnostics {
        interface: interface.to_string(),
        motors,
        has_gripper_motor,
        has_encoder,
        encoder_firmware,
        inferred_role,
        bus_state,
        tx_errors,
        rx_errors,
        diagnostic_hints,
    }
}

/// Lightweight role probe: only checks encoder (0x50E) and gripper (0x07).
///
/// Returns `Some("leader")` if encoder present + no gripper,
/// `Some("follower")` if gripper present + no encoder, `None` if ambiguous.
///
/// Runs in ~600ms (2 probes × 300ms timeout) vs ~2.4s for full diagnose.
pub fn quick_role_probe(interface: &str) -> Option<String> {
    let timeout_ms = 300;

    let (sock, _guard) = match open_can_socket(interface, timeout_ms) {
        Ok(pair) => pair,
        Err(e) => {
            log::debug!("quick_role_probe: failed to open socket for {interface}: {e}");
            return None;
        }
    };

    // Probe encoder (0x50E)
    let has_encoder = match probe_encoder(sock) {
        Ok((responded, _)) => responded,
        Err(_) => return None, // Bus dead
    };

    // Probe gripper (0x07)
    let has_gripper = match probe_motor(sock, 0x07) {
        Ok(r) => r,
        Err(_) => return None, // Bus dead
    };

    if has_encoder && !has_gripper {
        Some("leader".to_string())
    } else if has_gripper && !has_encoder {
        Some("follower".to_string())
    } else {
        None
    }
}

// ---------------------------------------------------------------------------
// Trigger squeeze detection (passive encoder at 0x50E)
// ---------------------------------------------------------------------------

/// Read trigger position from the passive encoder at CAN ID 0x50E.
///
/// The encoder is a `PassiveEncoderReader` (i2rt SDK) that does NOT use
/// DM motor enable/disable. Instead, send the read command `[0xFF, 0x02]`
/// and parse the response on CAN ID 0x50F (`ReceiveMode::plus_one`).
///
/// Response format (6 bytes, big-endian):
///   Byte 0:   device_id  (uint8)
///   Byte 1-2: position   (int16, radians = value * 2π/4096)
///   Byte 3-4: velocity   (int16, radians/s = value * 2π/4096)
///   Byte 5:   digital_inputs (uint8, button states)
///
/// Returns trigger value: 0.0 = fully squeezed, 1.0 = fully released.
/// Returns `None` on timeout or bus error.
fn read_encoder_trigger(sock: libc::c_int) -> Option<f64> {
    const ENCODER_ID: u32 = 0x50E;
    const CAN_ERR_FLAG: u32 = 0x2000_0000;

    // Trigger range in normalized encoder position (from i2rt read_encoder).
    // normalized = abs(pos_rad) / 0.7, so range is 0.0 (rest) to ~0.91 (fully squeezed).
    const TRIGGER_MIN: f64 = 0.0;
    const TRIGGER_MAX: f64 = 0.91;

    unsafe {
        // Send encoder read command [0xFF, 0x02]
        let mut frame: CanFrame = std::mem::zeroed();
        frame.can_id = ENCODER_ID;
        frame.can_dlc = 2;
        frame.data[0] = 0xFF;
        frame.data[1] = 0x02;

        let write_ret = libc::write(
            sock,
            &frame as *const _ as *const libc::c_void,
            std::mem::size_of::<CanFrame>(),
        );
        if write_ret < 0 {
            return None;
        }

        // Read response — accept any non-error frame with DLC >= 6.
        // Expected on 0x50F (plus_one mode) but we accept any ID since
        // only the encoder should be responding to our command.
        loop {
            let mut rx_frame: CanFrame = std::mem::zeroed();
            let read_ret = libc::read(
                sock,
                &mut rx_frame as *mut _ as *mut libc::c_void,
                std::mem::size_of::<CanFrame>(),
            );

            if read_ret > 0 {
                if rx_frame.can_id & CAN_ERR_FLAG != 0 {
                    return None;
                }
                if rx_frame.can_dlc >= 6 {
                    // Parse position as signed 16-bit big-endian (bytes 1-2)
                    let pos_int = i16::from_be_bytes([rx_frame.data[1], rx_frame.data[2]]);
                    let pos_rad = (pos_int as f64) * 2.0 * std::f64::consts::PI / 4096.0;

                    // Normalize: clip to [-0.7, 0.7], then abs/0.7 → [0, 1]
                    // (matches i2rt PassiveEncoderReader.read_encoder)
                    let normalized = pos_rad.clamp(-0.7, 0.7).abs() / 0.7;

                    // Scale to trigger range and invert.
                    // normalized ~0.0 = released, ~0.91 = squeezed
                    // value 1.0 = released, 0.0 = squeezed
                    let scaled = ((normalized - TRIGGER_MIN) / (TRIGGER_MAX - TRIGGER_MIN))
                        .clamp(0.0, 1.0);
                    let value = 1.0 - scaled;

                    return Some(value);
                }
                continue; // Short frame, keep reading
            } else {
                return None; // Timeout
            }
        }
    }
}

/// Listen for a trigger squeeze on the encoder at CAN ID 0x50E.
///
/// Polls the passive encoder with read command `[0xFF, 0x02]` at ~50Hz.
/// The trigger position is normalized to 0.0-1.0 where:
/// - 0.0 = fully squeezed
/// - 1.0 = fully released
///
/// State machine:
/// 1. Wait for `position > 0.6` (released/neutral)
/// 2. Detect `position < 0.4` (squeezed)
///
/// Returns `Ok(true)` when squeeze detected, `Ok(false)` on timeout.
pub fn listen_for_trigger_squeeze(interface: &str, timeout_secs: f64) -> Result<bool, String> {
    const RELEASE_THRESHOLD: f64 = 0.6;
    const SQUEEZE_THRESHOLD: f64 = 0.4;

    let (sock, _guard) = open_can_socket(interface, 300)?;

    // Verify encoder is present (no DM_ENABLE needed — passive device)
    if read_encoder_trigger(sock).is_none() {
        // Retry once
        std::thread::sleep(std::time::Duration::from_millis(50));
        if read_encoder_trigger(sock).is_none() {
            return Err(format!(
                "Encoder at 0x50E did not respond on {interface}. Is a leader arm connected?"
            ));
        }
    }

    log::info!("Encoder detected on {interface}, listening for trigger squeeze (timeout={timeout_secs}s)");

    let deadline = std::time::Instant::now()
        + std::time::Duration::from_secs_f64(timeout_secs);

    let mut saw_release = false;

    loop {
        if std::time::Instant::now() >= deadline {
            return Ok(false);
        }

        if let Some(value) = read_encoder_trigger(sock) {
            if !saw_release {
                if value > RELEASE_THRESHOLD {
                    saw_release = true;
                    log::debug!("Trigger released on {interface} (value={value:.3})");
                }
            } else if value < SQUEEZE_THRESHOLD {
                log::info!("Trigger squeeze detected on {interface} (value={value:.3})");
                return Ok(true);
            }
        }

        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}

// ---------------------------------------------------------------------------
// Multi-interface trigger squeeze detection (bimanual leader identification)
// ---------------------------------------------------------------------------

/// Listen for a trigger squeeze on multiple leader CAN interfaces simultaneously.
///
/// Opens a socket per interface, verifies the passive encoder (0x50E) is
/// present on each, then round-robin polls all of them at ~50Hz using the
/// read command `[0xFF, 0x02]`. The first interface to register a
/// release→squeeze transition wins.
///
/// No DM_ENABLE/DM_DISABLE is needed — the encoder is a passive device.
///
/// Returns `Ok(Some(interface_name))` when a squeeze is detected on one of
/// the interfaces, or `Ok(None)` on timeout.
pub fn listen_for_trigger_squeeze_multi(
    interfaces: &[String],
    timeout_secs: f64,
) -> Result<Option<String>, String> {
    const RELEASE_THRESHOLD: f64 = 0.6;
    const SQUEEZE_THRESHOLD: f64 = 0.4;

    if interfaces.is_empty() {
        return Err("No interfaces provided".to_string());
    }

    // Open sockets and verify encoder presence on each interface.
    let mut sockets: Vec<(String, libc::c_int, SocketGuard)> = Vec::new();
    for iface in interfaces {
        let (sock, guard) = open_can_socket(iface, 300)?;

        // Verify encoder responds to read command (up to 3 attempts)
        let mut alive = false;
        for attempt in 0..3 {
            if let Some(_) = read_encoder_trigger(sock) {
                log::info!("Encoder detected on {iface} (attempt {attempt})");
                alive = true;
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }

        if !alive {
            log::warn!("Encoder at 0x50E did not respond on {iface} after 3 attempts, skipping");
            continue;
        }
        sockets.push((iface.clone(), sock, guard));
    }

    if sockets.is_empty() {
        return Err("No encoders responded on any interface. Check that leader arms are powered and connected.".to_string());
    }

    log::info!(
        "Encoders detected on {} interfaces, listening for trigger squeeze (timeout={timeout_secs}s)",
        sockets.len()
    );

    let deadline = std::time::Instant::now()
        + std::time::Duration::from_secs_f64(timeout_secs);

    let mut saw_release: Vec<bool> = vec![false; sockets.len()];

    loop {
        if std::time::Instant::now() >= deadline {
            return Ok(None);
        }

        for (idx, (iface_name, sock, _)) in sockets.iter().enumerate() {
            if let Some(value) = read_encoder_trigger(*sock) {
                if !saw_release[idx] {
                    if value > RELEASE_THRESHOLD {
                        saw_release[idx] = true;
                        log::debug!("Trigger released on {iface_name} (value={value:.3})");
                    }
                } else if value < SQUEEZE_THRESHOLD {
                    log::info!(
                        "Trigger squeeze detected on {iface_name} (value={value:.3})"
                    );
                    return Ok(Some(iface_name.clone()));
                }
            }
        }

        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}

// ---------------------------------------------------------------------------
// Multi-interface gripper squeeze detection (bimanual follower identification)
// ---------------------------------------------------------------------------

/// Listen for a gripper squeeze on multiple follower CAN interfaces simultaneously.
///
/// Opens a socket per interface, enables the gripper motor (ID 0x07) in MIT
/// mode with zero torque (free-spinning), takes an initial position reading,
/// then polls for relative position change exceeding a threshold.
///
/// Returns `Ok(Some(interface_name))` when a squeeze is detected, or
/// `Ok(None)` on timeout.
pub fn listen_for_gripper_squeeze_multi(
    interfaces: &[String],
    timeout_secs: f64,
) -> Result<Option<String>, String> {
    const GRIPPER_ID: u32 = 0x07;
    const GRIPPER_RESPONSE_ID: u32 = GRIPPER_ID + DM_RESPONSE_OFFSET; // 0x17

    // Relative position change threshold (radians). A deliberate squeeze moves
    // the gripper significantly more than noise/vibration.
    const POSITION_CHANGE_THRESHOLD: f64 = 0.3;

    if interfaces.is_empty() {
        return Err("No interfaces provided".to_string());
    }

    // Open sockets and enable gripper on each interface with retries.
    let mut sockets: Vec<(String, libc::c_int, SocketGuard)> = Vec::new();
    for iface in interfaces {
        let (sock, guard) = open_can_socket(iface, 300)?;

        // Try DM_ENABLE with up to 3 attempts
        let mut enabled = false;
        for attempt in 0..3 {
            if attempt > 0 {
                let _ = send_and_check(sock, GRIPPER_ID, &DM_DISABLE, GRIPPER_RESPONSE_ID);
                std::thread::sleep(std::time::Duration::from_millis(100));
            }
            match send_and_check(sock, GRIPPER_ID, &DM_ENABLE, GRIPPER_RESPONSE_ID) {
                Ok(true) => {
                    enabled = true;
                    break;
                }
                Ok(false) => {
                    log::debug!("Gripper DM_ENABLE attempt {attempt} failed on {iface}");
                }
                Err(e) => {
                    log::warn!("CAN bus error on {iface} during gripper enable: {e}");
                    break;
                }
            }
        }

        if !enabled {
            log::warn!("Gripper motor at 0x07 did not respond on {iface} after 3 attempts, skipping");
            continue;
        }
        sockets.push((iface.clone(), sock, guard));
    }

    if sockets.is_empty() {
        return Err("No gripper motors responded on any interface. Check that follower arms are powered and connected.".to_string());
    }

    log::info!(
        "Gripper motors enabled on {} interfaces, listening for squeeze (timeout={timeout_secs}s)",
        sockets.len()
    );

    let deadline = std::time::Instant::now()
        + std::time::Duration::from_secs_f64(timeout_secs);

    // MIT command with kp=0, kd=0, torque=0 → motor is free-spinning.
    //
    // All-zeros [0x00; 8] is WRONG — it encodes torque = TORQUE_MIN (-10 Nm),
    // not zero. The MIT frame packs uint values mapped from [min, max]:
    //   pos=0 → uint 0x7FFF (midpoint of [-12.5, 12.5])
    //   vel=0 → uint 0x7FF  (midpoint of [-30, 30])
    //   kp=0  → uint 0x000  (minimum of [0, 500])
    //   kd=0  → uint 0x000  (minimum of [0, 5])
    //   tor=0 → uint 0x7FF  (midpoint of [-10, 10])
    let zero_torque_cmd: [u8; 8] = [0x7F, 0xFF, 0x7F, 0xF0, 0x00, 0x00, 0x07, 0xFF];

    // Collect initial positions from each interface
    let mut initial_positions: Vec<Option<f64>> = vec![None; sockets.len()];

    // Take a few readings to establish initial position
    for _ in 0..5 {
        for (idx, (_, sock, _)) in sockets.iter().enumerate() {
            if let Some(pos) = read_gripper_position(*sock, GRIPPER_ID, GRIPPER_RESPONSE_ID, &zero_torque_cmd) {
                initial_positions[idx] = Some(pos);
            }
        }
        std::thread::sleep(std::time::Duration::from_millis(20));
    }

    log::debug!("Initial gripper positions: {:?}", initial_positions);

    loop {
        if std::time::Instant::now() >= deadline {
            for (_, sock, _) in &sockets {
                let _ = send_and_check(*sock, GRIPPER_ID, &DM_DISABLE, GRIPPER_RESPONSE_ID);
            }
            return Ok(None);
        }

        for (idx, (iface_name, sock, _)) in sockets.iter().enumerate() {
            if let Some(pos) = read_gripper_position(*sock, GRIPPER_ID, GRIPPER_RESPONSE_ID, &zero_torque_cmd) {
                // Update initial position if we didn't get one yet
                if initial_positions[idx].is_none() {
                    initial_positions[idx] = Some(pos);
                    continue;
                }

                if let Some(initial) = initial_positions[idx] {
                    let delta = (pos - initial).abs();
                    if delta > POSITION_CHANGE_THRESHOLD {
                        log::info!(
                            "Gripper squeeze detected on {iface_name} (delta={delta:.3}, initial={initial:.3}, current={pos:.3})"
                        );
                        // Disable all grippers before returning
                        for (_, s, _) in &sockets {
                            let _ = send_and_check(
                                *s, GRIPPER_ID, &DM_DISABLE, GRIPPER_RESPONSE_ID,
                            );
                        }
                        return Ok(Some(iface_name.clone()));
                    }
                }
            }
        }

        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}

/// Read the current gripper position from a CAN socket.
///
/// Sends a zero-torque MIT command and reads the response. Returns the
/// position in radians, or None if no response was received.
fn read_gripper_position(
    sock: libc::c_int,
    gripper_id: u32,
    response_id: u32,
    zero_cmd: &[u8; 8],
) -> Option<f64> {
    const CAN_ERR_FLAG: u32 = 0x2000_0000;

    unsafe {
        let mut frame: CanFrame = std::mem::zeroed();
        frame.can_id = gripper_id;
        frame.can_dlc = 8;
        frame.data = *zero_cmd;

        let write_ret = libc::write(
            sock,
            &frame as *const _ as *const libc::c_void,
            std::mem::size_of::<CanFrame>(),
        );
        if write_ret < 0 {
            return None;
        }

        loop {
            let mut rx_frame: CanFrame = std::mem::zeroed();
            let read_ret = libc::read(
                sock,
                &mut rx_frame as *mut _ as *mut libc::c_void,
                std::mem::size_of::<CanFrame>(),
            );

            if read_ret > 0 {
                if rx_frame.can_id & CAN_ERR_FLAG != 0 {
                    return None;
                }
                if rx_frame.can_id == response_id && rx_frame.can_dlc >= 7 {
                    let raw_pos =
                        ((rx_frame.data[1] as u16) << 8) | (rx_frame.data[2] as u16);
                    let pos_rad = -std::f64::consts::PI
                        + (raw_pos as f64 / 65535.0) * 2.0 * std::f64::consts::PI;
                    return Some(pos_rad);
                }
                continue; // Frame from another device
            } else {
                return None;
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Diagnostic hint generation tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod hint_tests {
    use super::generate_hints;

    #[test]
    fn test_no_devices() {
        let hints = generate_hints(0, false, false, "ERROR-ACTIVE", 0, 0);
        assert_eq!(hints.len(), 1);
        assert!(hints[0].contains("No device detected"));
    }

    #[test]
    fn test_no_devices_bus_off() {
        let hints = generate_hints(0, false, false, "BUS-OFF", 128, 0);
        assert_eq!(hints.len(), 1);
        assert!(hints[0].contains("CAN bus error"));
    }

    #[test]
    fn test_partial_motors() {
        let hints = generate_hints(3, false, false, "ERROR-ACTIVE", 0, 0);
        assert!(hints.iter().any(|h| h.contains("Partial motor detection (3/6)")));
    }

    #[test]
    fn test_leader_no_hints() {
        // Leader with all motors + encoder = clean, no warnings
        let hints = generate_hints(6, true, false, "ERROR-ACTIVE", 0, 0);
        assert!(hints.is_empty());
    }

    #[test]
    fn test_follower_no_hints() {
        // Follower with all motors + gripper = clean, no warnings
        let hints = generate_hints(6, false, true, "ERROR-ACTIVE", 0, 0);
        assert!(hints.is_empty());
    }

    #[test]
    fn test_unexpected_config() {
        let hints = generate_hints(6, false, false, "ERROR-ACTIVE", 0, 0);
        assert!(hints.iter().any(|h| h.contains("Unexpected configuration")));
    }

    #[test]
    fn test_high_error_counters() {
        let hints = generate_hints(6, true, false, "ERROR-ACTIVE", 50, 30);
        assert!(hints.iter().any(|h| h.contains("Elevated error counters")));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // -- infer_arm_role tests --

    #[test]
    fn test_infer_arm_role_zero_can() {
        assert_eq!(infer_arm_role("can0", 0), None);
    }

    #[test]
    fn test_infer_arm_role_one_can_incomplete() {
        assert_eq!(infer_arm_role("can0", 1), None);
    }

    #[test]
    fn test_infer_arm_role_two_can_single_arm() {
        assert_eq!(infer_arm_role("can0", 2), Some("single".to_string()));
        assert_eq!(infer_arm_role("can1", 2), Some("single".to_string()));
    }

    #[test]
    fn test_infer_arm_role_three_can_incomplete() {
        assert_eq!(infer_arm_role("can0", 3), None);
        assert_eq!(infer_arm_role("can1", 3), None);
        assert_eq!(infer_arm_role("can2", 3), None);
    }

    #[test]
    fn test_infer_arm_role_four_can_bimanual() {
        assert_eq!(infer_arm_role("can0", 4), Some("left".to_string()));
        assert_eq!(infer_arm_role("can1", 4), Some("left".to_string()));
        assert_eq!(infer_arm_role("can2", 4), Some("right".to_string()));
        assert_eq!(infer_arm_role("can3", 4), Some("right".to_string()));
    }

    #[test]
    fn test_infer_arm_role_extra_can() {
        assert_eq!(infer_arm_role("can4", 5), None);
    }

    // -- infer_device_role tests --

    #[test]
    fn test_infer_device_role_zero_can() {
        assert_eq!(infer_device_role("can0", 0), None);
    }

    #[test]
    fn test_infer_device_role_one_can_incomplete() {
        assert_eq!(infer_device_role("can0", 1), None);
    }

    #[test]
    fn test_infer_device_role_two_can() {
        assert_eq!(infer_device_role("can0", 2), Some("follower".to_string()));
        assert_eq!(infer_device_role("can1", 2), Some("leader".to_string()));
    }

    #[test]
    fn test_infer_device_role_three_can_incomplete() {
        assert_eq!(infer_device_role("can0", 3), None);
        assert_eq!(infer_device_role("can1", 3), None);
    }

    #[test]
    fn test_infer_device_role_four_can() {
        assert_eq!(infer_device_role("can0", 4), Some("follower".to_string()));
        assert_eq!(infer_device_role("can1", 4), Some("leader".to_string()));
        assert_eq!(infer_device_role("can2", 4), Some("follower".to_string()));
        assert_eq!(infer_device_role("can3", 4), Some("leader".to_string()));
    }

    #[test]
    fn test_infer_device_role_extra_can() {
        assert_eq!(infer_device_role("can4", 5), Some("follower".to_string()));
        assert_eq!(infer_device_role("can5", 5), Some("leader".to_string()));
    }
}
