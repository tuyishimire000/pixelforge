#!/usr/bin/env python3
"""
Camera operator - captures from USB/RealSense cameras.

This DORA operator captures frames from a camera and publishes them
to the dataflow. Supports both USB cameras (via V4L2) and Intel RealSense.

Architecture:
    A dedicated capture thread continuously reads frames from the camera
    hardware, storing only the latest frame in a thread-safe buffer. The
    main thread uses Dora's event loop (`for event in node:`) and publishes
    the latest frame on each tick event. This gives us:

    - **Hardware-accurate timing**: The capture thread calls cap.read() in
      a tight loop, which blocks on V4L2 until the camera delivers a frame.
      With BUFFERSIZE=1, this naturally runs at the camera's actual FPS.

    - **Dora-controlled publish rate**: Frames are only published on tick
      events (configured at 33ms = ~30fps in the dataflow YAML). If the
      camera runs at 60fps, we publish every other frame. If the camera
      runs at 15fps, we publish the same frame twice (harmless).

    - **No CPU spin**: The main thread blocks on Dora events. The capture
      thread blocks on V4L2 reads. Neither spins.

    - **Graceful degradation**: If the camera disconnects or hangs, the
      capture thread detects it (consecutive read failures) and the main
      thread continues running (publishing nothing) until a STOP event.

Outputs:
    frame: Camera frame data (JPEG encoded)
    status: Camera health status (state, error, reconnect attempt count)
"""
import os
import random
import sys
import threading
import time

import cv2
import numpy as np
import pyarrow as pa

from dora import Node


def _log_error(message: str):
    """Log error to both stdout and stderr so Dora captures it regardless of config."""
    print(message, flush=True)
    print(message, file=sys.stderr, flush=True)


def _get_usb_info(device: str) -> dict:
    """Read USB bus topology for a V4L2 device from sysfs.

    Returns a dict with:
        bus:    USB bus number (cameras on the same bus share bandwidth)
        port:   USB port path (e.g. "1-2.3")
        speed:  Link speed in Mbps (480 = USB 2.0, 5000 = USB 3.x)
        controller: root hub identifier (bus number, identifies the host controller)
    """
    import pathlib

    info: dict = {"bus": None, "port": None, "speed": None, "controller": None}
    dev_name = pathlib.Path(device).name
    sysfs_link = pathlib.Path(f"/sys/class/video4linux/{dev_name}/device")
    if not sysfs_link.exists():
        return info

    try:
        resolved = sysfs_link.resolve()
        # Walk up to find the USB device node (has busnum + speed)
        usb_dev = resolved
        while usb_dev != usb_dev.parent:
            busnum_file = usb_dev / "busnum"
            if busnum_file.exists():
                info["bus"] = int(busnum_file.read_text().strip())
                speed_file = usb_dev / "speed"
                if speed_file.exists():
                    info["speed"] = int(float(speed_file.read_text().strip()))
                info["controller"] = info["bus"]
                break
            usb_dev = usb_dev.parent

        # Extract port path from sysfs (e.g. "1-2.3" from the path components)
        parts = str(resolved).split("/")
        for part in reversed(parts):
            if ":" in part and "-" in part:
                info["port"] = part.split(":")[0]
                break
    except Exception:
        pass

    return info


def _estimate_bandwidth_mbps(width: int, height: int, fps: int, is_mjpg: bool) -> float:
    """Estimate USB bandwidth usage in Mbps for a camera stream."""
    if is_mjpg:
        # MJPG: typical compression ratio ~10:1, varies with scene complexity
        bytes_per_frame = width * height * 2 / 10
    else:
        # YUYV: 2 bytes per pixel, uncompressed
        bytes_per_frame = width * height * 2
    return (bytes_per_frame * fps * 8) / 1_000_000


def _count_active_video_devices_on_bus(bus: int, exclude_device: str) -> int:
    """Count other /dev/videoN devices on the same USB bus."""
    import pathlib

    count = 0
    for idx in range(64):
        dev_path = f"/dev/video{idx}"
        if dev_path == exclude_device or not os.path.exists(dev_path):
            continue
        sysfs = pathlib.Path(f"/sys/class/video4linux/video{idx}/device")
        if not sysfs.exists():
            continue
        try:
            usb_dev = sysfs.resolve()
            while usb_dev != usb_dev.parent:
                busnum_file = usb_dev / "busnum"
                if busnum_file.exists():
                    if int(busnum_file.read_text().strip()) == bus:
                        count += 1
                    break
                usb_dev = usb_dev.parent
        except Exception:
            continue
    return count


def _format_bandwidth_hint(usb_info: dict, width: int, height: int, fps: int, fourcc: str, device: str) -> str:
    """Build an actionable bandwidth warning string."""
    is_mjpg = fourcc == "MJPG"
    bw = _estimate_bandwidth_mbps(width, height, fps, is_mjpg)
    speed = usb_info.get("speed")
    bus = usb_info.get("bus")
    port = usb_info.get("port") or "?"

    lines = []
    if speed and speed <= 480:
        lines.append(f"USB 2.0 detected ({speed} Mbps) on bus {bus}, port {port}")
        lines.append(f"This stream uses ~{bw:.0f} Mbps ({fourcc} {width}x{height}@{fps}fps)")
        if not is_mjpg:
            lines.append("YUYV streams use ~10x more bandwidth than MJPG")
    elif speed:
        lines.append(f"USB {speed} Mbps on bus {bus}, port {port}")

    if bus is not None:
        siblings = _count_active_video_devices_on_bus(bus, device)
        if siblings > 0:
            lines.append(f"{siblings} other video device(s) share USB bus {bus}")
            if speed and speed <= 480:
                lines.append("USB 2.0 cannot handle multiple uncompressed camera streams")

    if lines:
        lines.append("Fix: move cameras to separate USB controllers, or ensure MJPG format")
        lines.append("Diagnose: lsusb -t  (shows which cameras share a root hub)")
    return "\n  ".join(lines)


def _is_solid_frame(frame: np.ndarray) -> bool:
    """Detect uninitialized V4L2 frames (solid color, typically green or black).

    When V4L2 DMA buffers haven't been filled with real sensor data, they
    produce solid-color frames: green (YUYV zeros → BGR green) or black.
    Detected by checking pixel variance on a center crop to keep it fast.
    """
    if frame is None or frame.size == 0:
        return True
    h, w = frame.shape[:2]
    # Sample center 25% — avoids edge artifacts, keeps computation fast
    patch = frame[h // 4 : 3 * h // 4, w // 4 : 3 * w // 4]
    return float(patch.std()) < 5.0


def _has_color_format(device: str) -> bool:
    """Check if a V4L2 device supports a displayable color format (YUYV/MJPG).

    Mirrors the Rust has_displayable_format() check. Uses v4l2-ctl to avoid
    OpenCV backend issues.
    """
    import subprocess
    try:
        r = subprocess.run(
            ["v4l2-ctl", "-d", device, "--list-formats"],
            capture_output=True, text=True, timeout=3,
        )
        return "YUYV" in r.stdout or "MJPG" in r.stdout
    except Exception:
        return False


def _find_color_sibling(device: str, camera_name: str) -> str | None:
    """Find a sibling V4L2 node with a color format on the same USB device.

    When USB re-enumeration shuffles /dev/videoN indices, the assigned device
    path may point to a depth (Z16) or IR node. This finds the color (YUYV/MJPG)
    node on the same physical USB device by matching the USB parent in sysfs.
    """
    import pathlib

    dev_name = pathlib.Path(device).name  # e.g. "video6"
    sysfs_link = pathlib.Path(f"/sys/class/video4linux/{dev_name}/device")
    if not sysfs_link.exists():
        return None

    # Find the USB parent path (e.g. "1-2.2") for the assigned device
    resolved = sysfs_link.resolve()
    parts = str(resolved).split("/")
    usb_parent = None
    for part in reversed(parts):
        if ":" in part and "-" in part:
            usb_parent = part.split(":")[0]
            break
    if not usb_parent:
        return None

    # Find siblings on the same USB parent (sysfs only — no subprocess calls)
    siblings = []
    for idx in range(64):
        candidate = f"/dev/video{idx}"
        if not os.path.exists(candidate) or candidate == device:
            continue
        sib_link = pathlib.Path(f"/sys/class/video4linux/video{idx}/device")
        if not sib_link.exists():
            continue
        sib_resolved = str(sib_link.resolve())
        sib_parent = None
        for part in reversed(sib_resolved.split("/")):
            if ":" in part and "-" in part:
                sib_parent = part.split(":")[0]
                break
        if sib_parent == usb_parent:
            siblings.append(candidate)

    # Only check formats on siblings (typically 2-5 nodes, not 20+)
    for candidate in siblings:
        if _has_color_format(candidate):
            print(
                f"[camera_node:{camera_name}] Device {device} is depth/IR, "
                f"using color sibling {candidate} (same USB parent {usb_parent})",
                flush=True,
            )
            return candidate

    return None


def _preferred_pixel_format(device: str) -> str | None:
    """Return the best V4L2 pixel format: MJPG preferred (less USB bandwidth), YUYV fallback."""
    import subprocess
    try:
        r = subprocess.run(
            ["v4l2-ctl", "-d", device, "--list-formats"],
            capture_output=True, text=True, timeout=3,
        )
        if "MJPG" in r.stdout:
            return "MJPG"
        if "YUYV" in r.stdout:
            return "YUYV"
    except Exception:
        pass
    return None


def _preconfigure_v4l2(device: str, width: int, height: int, fps: int, camera_name: str = "") -> str | None:
    """Pre-configure V4L2 format via v4l2-ctl before any backend opens the device.

    This is the most reliable way to set MJPG: v4l2-ctl uses VIDIOC_S_FMT
    directly, and both OpenCV's V4L2 and FFMPEG backends will pick up the
    configured format on open. Returns the pixel format that was set.
    """
    import subprocess
    pixfmt = _preferred_pixel_format(device)
    if not pixfmt or not width or not height:
        return None
    try:
        args = ["v4l2-ctl", "-d", device, "--set-fmt-video",
                f"width={width},height={height},pixelformat={pixfmt}"]
        if fps:
            args += ["--set-parm", str(fps)]
        subprocess.run(args, capture_output=True, timeout=5)
        if camera_name:
            print(f"[camera_node:{camera_name}] Pre-configured {device}: {width}x{height} {pixfmt}", flush=True)
        return pixfmt
    except Exception:
        return None


def _open_camera(device: str, width: int = 0, height: int = 0, fps: int = 0, camera_name: str = "") -> cv2.VideoCapture:
    """Open a V4L2 camera, trying native V4L2 then FFMPEG fallback.

    Pre-configures MJPG format via v4l2-ctl before opening — this is the
    most reliable way to ensure compressed transport. MJPG uses ~10x less
    USB bandwidth than raw YUYV, critical when 3+ cameras share a bus.
    cap.set(FOURCC) alone can fail silently, leaving cameras in YUYV.
    """
    # Pre-configure format via v4l2-ctl BEFORE opening with any backend.
    # Both V4L2 and FFMPEG backends read the device's current format on open.
    _preconfigure_v4l2(device, width, height, fps, camera_name)

    # Try native V4L2 first (best performance, supports BUFFERSIZE=1)
    cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
    if cap.isOpened():
        return cap
    cap.release()

    # FFMPEG fallback (more compatible but no BUFFERSIZE control)
    return cv2.VideoCapture(device, cv2.CAP_FFMPEG)


def _resolve_device_path(device_id: str, camera_name: str) -> str | None:
    """Re-resolve the current /dev/videoN path for a stable device_id.

    After USB re-enumeration (reset, suspend/resume, cable swap) the /dev/videoN
    index may change even though the physical camera is the same. This scans
    /dev/video0..63 using sysfs attributes to find the current path.

    The device_id format matches the Rust stable_id():
        - "serial:{serial}" for cameras with a valid USB serial
        - "port:{usb_port}" for cameras identified by USB port path

    Many USB cameras create two /dev/videoN nodes (capture + metadata) sharing
    the same stable_id. We prefer the node that OpenCV can actually open and
    capture MJPG frames from, mirroring the Rust-side displayable format check.

    Uses raw sysfs reads (no pyudev dependency) — same approach as _try_usb_reset.
    Returns the current device path, or None if no match is found.
    """
    import pathlib

    best_path = None

    for idx in range(64):
        dev_path = f"/dev/video{idx}"
        if not os.path.exists(dev_path):
            continue

        try:
            sysfs = pathlib.Path(f"/sys/class/video4linux/video{idx}/device")
            if not sysfs.exists():
                continue

            resolved = sysfs.resolve()
            matched = False

            # Walk up sysfs to find the USB device (has "serial" attribute)
            usb_dev = resolved
            while usb_dev != usb_dev.parent:
                serial_file = usb_dev / "serial"
                if serial_file.exists():
                    serial = serial_file.read_text().strip()
                    if serial and serial != "0" and device_id == f"serial:{serial}":
                        matched = True
                    break
                usb_dev = usb_dev.parent

            if not matched:
                # Check port-based IDs from the sysfs path
                parts = str(resolved).split("/")
                for part in reversed(parts):
                    if ":" in part and "-" in part:
                        usb_port = part.split(":")[0]
                        if device_id == f"port:{usb_port}":
                            matched = True
                        break

            if not matched:
                continue

            # Prefer color-capable nodes (YUYV/MJPG) over depth/metadata.
            # Mirrors the Rust has_displayable_format() check.
            if _has_color_format(dev_path):
                return dev_path

            # Matched device_id but not a color node — keep as fallback
            if best_path is None:
                best_path = dev_path
        except Exception:
            continue

    return best_path


def _try_usb_reset(device: str, camera_name: str) -> bool:
    """Attempt to reset the USB device backing a V4L2 camera.

    When a USB camera gets into a bad state (driver wedged, device node
    disappeared), issuing a USBDEVFS_RESET ioctl on the parent USB device
    can recover it without a physical re-plug.

    Returns True if the reset succeeded and the device path exists afterwards.
    """
    import fcntl
    import pathlib

    dev_name = pathlib.Path(device).name  # e.g. "video10"
    sysfs_device = pathlib.Path(f"/sys/class/video4linux/{dev_name}/device")

    if not sysfs_device.exists():
        _log_error(
            f"[camera_node:{camera_name}] USB reset: {device} not found in sysfs "
            f"— camera appears physically disconnected. Check the USB cable."
        )
        return False

    # Walk up sysfs to find the USB device node (has busnum + devnum)
    usb_dev = sysfs_device.resolve()
    while usb_dev != usb_dev.parent:
        if (usb_dev / "busnum").exists() and (usb_dev / "devnum").exists():
            break
        usb_dev = usb_dev.parent
    else:
        _log_error(f"[camera_node:{camera_name}] USB reset: could not locate USB device in sysfs")
        return False

    busnum = int((usb_dev / "busnum").read_text().strip())
    devnum = int((usb_dev / "devnum").read_text().strip())
    usb_path = f"/dev/bus/usb/{busnum:03d}/{devnum:03d}"

    print(f"[camera_node:{camera_name}] USB reset: resetting {usb_path} ...", flush=True)

    USBDEVFS_RESET = 21780  # _IO('U', 20) = 0x5514
    try:
        fd = os.open(usb_path, os.O_WRONLY)
        try:
            fcntl.ioctl(fd, USBDEVFS_RESET, 0)
        finally:
            os.close(fd)
    except PermissionError:
        _log_error(
            f"[camera_node:{camera_name}] USB reset: permission denied for {usb_path}. "
            f"Add a udev rule or run with appropriate permissions."
        )
        return False
    except OSError as e:
        _log_error(f"[camera_node:{camera_name}] USB reset: ioctl failed — {e}")
        return False

    # Wait for device to re-enumerate after reset
    print(f"[camera_node:{camera_name}] USB reset: success, waiting for {device} to re-appear...", flush=True)
    for _ in range(20):  # Up to 4 seconds
        time.sleep(0.2)
        if os.path.exists(device):
            print(f"[camera_node:{camera_name}] USB reset: {device} is back", flush=True)
            return True

    _log_error(f"[camera_node:{camera_name}] USB reset: {device} did not re-appear after reset")
    return False


# ---------------------------------------------------------------------------
# Capture thread: reads from camera hardware into a shared buffer
# ---------------------------------------------------------------------------

class CaptureThread:
    """Dedicated thread for blocking V4L2/RealSense reads.

    Stores only the latest frame in a lock-protected buffer. The main
    Dora event loop calls `get_latest_frame()` on each tick to retrieve
    the most recent frame without blocking.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._latest_frame: np.ndarray | None = None
        self._latest_timestamp_ns: int = 0
        self._frame_count: int = 0
        self._running = False
        self._thread: threading.Thread | None = None
        self._error: str | None = None

    def start_usb(self, device: str, width: int, height: int, fps: int, camera_name: str):
        """Start capturing from a USB camera via V4L2."""
        self._running = True
        self._thread = threading.Thread(
            target=self._usb_loop,
            args=(device, width, height, fps, camera_name),
            daemon=True,
            name=f"capture-{camera_name}",
        )
        self._thread.start()

    def start_realsense(self, width: int, height: int, fps: int, camera_name: str, serial: str | None = None):
        """Start capturing from an Intel RealSense camera.

        Args:
            serial: RealSense serial number to open a specific device. Without
                    this, pipeline.start() grabs the first available camera,
                    causing EBUSY when multiple nodes start concurrently.
        """
        self._running = True
        self._thread = threading.Thread(
            target=self._realsense_loop,
            args=(width, height, fps, camera_name, serial),
            daemon=True,
            name=f"capture-{camera_name}",
        )
        self._thread.start()

    def stop(self):
        """Signal the capture thread to stop and wait for it."""
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None

    def get_latest_frame(self) -> tuple[np.ndarray | None, int]:
        """Get the most recent frame and its timestamp. Non-blocking."""
        with self._lock:
            return self._latest_frame, self._latest_timestamp_ns

    @property
    def frame_count(self) -> int:
        """Total frames captured (for stats logging)."""
        return self._frame_count

    @property
    def error(self) -> str | None:
        """Error message if the capture thread encountered a fatal error."""
        return self._error

    @property
    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _set_frame(self, frame: np.ndarray):
        """Thread-safe update of the latest frame buffer."""
        with self._lock:
            self._latest_frame = frame
            self._latest_timestamp_ns = int(time.time() * 1e9)
            self._frame_count += 1

    # -- USB (V4L2) capture loop --

    def _usb_loop(self, device: str, width: int, height: int, fps: int, camera_name: str):
        """Blocking capture loop for USB cameras.

        Uses CAP_PROP_BUFFERSIZE=1 so cap.read() blocks until the camera
        hardware delivers the next frame. This naturally rate-limits the
        thread to the camera's actual FPS without any sleep().
        """
        cap = None
        try:
            cap = _open_camera(device, width, height, fps, camera_name)
            if not cap.isOpened():
                cap.release()
                print(f"[camera_node:{camera_name}] Failed to open {device}, attempting USB reset...", flush=True)
                if _try_usb_reset(device, camera_name):
                    cap = _open_camera(device, width, height, fps, camera_name)
                if not cap.isOpened():
                    self._error = f"Failed to open camera {device}"
                    _log_error(f"[camera_node:{camera_name}] ERROR: {self._error}")
                    return

            # Configure camera (V4L2 backend respects these; FFMPEG uses
            # the format pre-configured by v4l2-ctl in _open_camera)
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            cap.set(cv2.CAP_PROP_FPS, fps)

            # Buffer size of 1 makes cap.read() block for each real hardware
            # frame (V4L2 backend only). With the FFMPEG fallback backend this
            # property is ignored, but FFMPEG's own buffering is small enough
            # that cap.read() still blocks on the device without spinning.
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            backend_name = cap.getBackendName()
            fourcc_int = int(cap.get(cv2.CAP_PROP_FOURCC))
            fourcc_str = "".join([chr((fourcc_int >> 8 * i) & 0xFF) for i in range(4)])
            if fourcc_str != "MJPG":
                print(
                    f"[camera_node:{camera_name}] WARNING: Camera is using {fourcc_str} (not MJPG). "
                    f"Raw {fourcc_str} uses ~10x more USB bandwidth than MJPG. "
                    f"If other cameras fail to start, they may be bandwidth-starved.",
                    flush=True,
                )
            print(f"[camera_node:{camera_name}] Opened with backend: {backend_name}, format: {fourcc_str}", flush=True)

            # Warmup: wait for valid (non-solid) frames. Uninitialized V4L2
            # DMA buffers produce solid-color frames (green in YUYV, black in
            # MJPG) that must be skipped. Also allows auto-exposure to settle.
            warmup_target = max(fps, 10)
            warmup_deadline = time.monotonic() + 5.0
            good_frames = 0
            total_read = 0
            solid_skipped = 0
            print(f"[camera_node:{camera_name}] Warming up (target={warmup_target} valid frames, max 5s)...")

            while good_frames < warmup_target and time.monotonic() < warmup_deadline:
                if not self._running:
                    return
                ret, frame = cap.read()
                total_read += 1
                if not ret or frame is None:
                    continue
                if _is_solid_frame(frame):
                    solid_skipped += 1
                    continue
                good_frames += 1

            if solid_skipped > 0:
                print(
                    f"[camera_node:{camera_name}] Warmup: skipped {solid_skipped} "
                    f"solid frames, got {good_frames}/{warmup_target} valid frames"
                )
            if good_frames == 0 and solid_skipped > 0:
                bw_hint = _format_bandwidth_hint(
                    _get_usb_info(device), width, height, fps, fourcc_str, device
                )
                _log_error(
                    f"[camera_node:{camera_name}] WARNING: Camera only produced solid-color "
                    f"frames during warmup — likely USB bandwidth starvation.\n  {bw_hint}"
                )

            actual_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            actual_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            actual_fps = cap.get(cv2.CAP_PROP_FPS)
            print(f"[camera_node:{camera_name}] Camera ready: {actual_w}x{actual_h}@{actual_fps}fps (format={fourcc_str}, buffer=1)")

            consecutive_failures = 0
            max_consecutive_failures = int(fps * 3)  # ~3 seconds of failures
            # Gate: suppress solid-color frames until first real frame.
            # Covers the case where warmup timed out before enough valid frames.
            solid_gate_passed = good_frames > 0

            while self._running:
                ret, frame = cap.read()
                if not ret or frame is None:
                    consecutive_failures += 1
                    if consecutive_failures >= max_consecutive_failures:
                        self._error = f"Camera {device} stopped producing frames ({consecutive_failures} consecutive failures)"
                        _log_error(f"[camera_node:{camera_name}] ERROR: {self._error}")
                        return
                    # Brief sleep to avoid spinning on persistent read errors
                    time.sleep(0.01)
                    continue

                consecutive_failures = 0

                # Suppress solid-color frames until first real frame arrives
                if not solid_gate_passed:
                    if _is_solid_frame(frame):
                        continue
                    solid_gate_passed = True

                self._set_frame(frame)

        except Exception as e:
            self._error = f"Capture thread crashed: {e}"
            _log_error(f"[camera_node:{camera_name}] ERROR: {self._error}")
        finally:
            if cap is not None:
                cap.release()
            print(f"[camera_node:{camera_name}] Capture thread stopped (frames={self._frame_count})")

    # -- RealSense capture loop --

    def _realsense_loop(self, width: int, height: int, fps: int, camera_name: str, serial: str | None = None):
        """Blocking capture loop for Intel RealSense cameras.

        wait_for_frames() blocks until the next frameset is available,
        providing natural rate limiting.
        """
        pipeline = None
        try:
            import pyrealsense2 as rs

            # --- Pre-flight: enumerate devices and verify serial ---
            ctx = rs.context()
            devices = ctx.query_devices()
            found_serials = []
            for dev in devices:
                dev_name = dev.get_info(rs.camera_info.name)
                dev_serial = dev.get_info(rs.camera_info.serial_number)
                dev_usb = dev.get_info(rs.camera_info.usb_type_descriptor) if dev.supports(rs.camera_info.usb_type_descriptor) else "?"
                found_serials.append(dev_serial)
                print(f"[camera_node:{camera_name}] Found RealSense: {dev_name} serial={dev_serial} usb={dev_usb}")

            if not found_serials:
                self._error = (
                    "No RealSense cameras detected. "
                    "Check USB connections and run: rs-enumerate-devices --compact"
                )
                _log_error(f"[camera_node:{camera_name}] ERROR: {self._error}")
                return

            if serial and serial not in found_serials:
                self._error = (
                    f"RealSense serial {serial} not found. "
                    f"Available: {', '.join(found_serials)}. "
                    "The camera may need to be re-plugged or assigned to a different USB port. "
                    "Run: rs-enumerate-devices --compact"
                )
                _log_error(f"[camera_node:{camera_name}] ERROR: {self._error}")
                return

            # --- Start pipeline with timeout ---
            pipeline = rs.pipeline()
            config = rs.config()
            if serial:
                config.enable_device(serial)
                print(f"[camera_node:{camera_name}] RealSense pinned to serial {serial}")
            config.enable_stream(rs.stream.color, width, height, rs.format.bgr8, fps)

            # Try pipeline.start() with one EBUSY retry. The first attempt
            # can fail when V4L2 handles from a previous session or preview
            # haven't fully released yet. A short wait + retry resolves it.
            max_attempts = 2
            for attempt in range(1, max_attempts + 1):
                start_error = [None]
                start_done = threading.Event()

                def _do_start():
                    try:
                        pipeline.start(config)
                    except Exception as e:
                        start_error[0] = e
                    finally:
                        start_done.set()

                start_thread = threading.Thread(target=_do_start, daemon=True)
                start_thread.start()

                if not start_done.wait(timeout=10.0):
                    target = f"serial {serial}" if serial else "first available device"
                    self._error = (
                        f"RealSense pipeline.start() timed out after 10s for {target}. "
                        "This usually means the camera is in a bad USB state. Try:\n"
                        f"  1. Unplug and re-plug the camera ({target})\n"
                        "  2. Use a different USB port (preferably on a separate USB controller)\n"
                        "  3. Check USB bandwidth: multiple RealSense cameras need separate USB 3.0 controllers\n"
                        "  4. Run: rs-enumerate-devices --compact"
                    )
                    _log_error(f"[camera_node:{camera_name}] ERROR: {self._error}")
                    return

                if start_error[0] is None:
                    break  # Success

                err = start_error[0]
                err_str = str(err)
                is_busy = "Device or resource busy" in err_str or "EBUSY" in err_str

                if is_busy and attempt < max_attempts:
                    print(
                        f"[camera_node:{camera_name}] EBUSY on attempt {attempt}, "
                        f"retrying in 3s (V4L2 handles may still be releasing)..."
                    )
                    time.sleep(3.0)
                    # Re-create pipeline for clean retry
                    pipeline = rs.pipeline()
                    continue

                if is_busy:
                    hint = (
                        f"RealSense device busy (serial={serial or 'auto'}) after {max_attempts} attempts. "
                        "Another process may be using this camera. "
                        "Check: fuser /dev/video* or lsof /dev/video*"
                    )
                else:
                    hint = f"RealSense pipeline.start() failed: {err}"
                self._error = hint
                _log_error(f"[camera_node:{camera_name}] ERROR: {self._error}")
                return

            # --- Warmup: time-based with tolerant first-frame timeout ---
            # First frame after pipeline.start() can take 3-5s (firmware init,
            # auto-exposure settle). Use a generous timeout for the first frame,
            # then tighten. Match LeRobot pattern: ~1s of good frames.
            print(f"[camera_node:{camera_name}] Warming up RealSense...")
            warmup_start = time.monotonic()
            warmup_deadline = warmup_start + 8.0  # Max 8s total
            warmup_count = 0
            target_warmup = max(fps, 5)
            first_frame_timeout_ms = 5000
            steady_timeout_ms = 2000

            while time.monotonic() < warmup_deadline and self._running:
                timeout_ms = first_frame_timeout_ms if warmup_count == 0 else steady_timeout_ms
                try:
                    frames = pipeline.wait_for_frames(timeout_ms=timeout_ms)
                    if frames.get_color_frame():
                        warmup_count += 1
                        if warmup_count >= target_warmup:
                            break
                except RuntimeError:
                    # Tolerate timeouts during warmup — keep trying until deadline
                    continue

            if warmup_count == 0:
                self._error = (
                    f"RealSense produced no frames during warmup (waited "
                    f"{time.monotonic() - warmup_start:.1f}s at {width}x{height}@{fps}fps). "
                    "The camera may be on a USB 2.0 port or sharing bandwidth. Try:\n"
                    "  1. Move camera to a dedicated USB 3.0 port\n"
                    "  2. Lower resolution in camera settings\n"
                    "  3. Turn off 'Use RealSense SDK' in task settings (uses V4L2 instead)"
                )
                _log_error(f"[camera_node:{camera_name}] ERROR: {self._error}")
                return

            elapsed = time.monotonic() - warmup_start
            print(f"[camera_node:{camera_name}] RealSense ready ({warmup_count} warmup frames in {elapsed:.1f}s)")

            consecutive_failures = 0
            max_consecutive_failures = int(fps * 3)

            while self._running:
                try:
                    frames = pipeline.wait_for_frames(timeout_ms=int(1000 / max(fps, 1) * 3))
                    color_frame = frames.get_color_frame()
                    if color_frame:
                        frame = np.asanyarray(color_frame.get_data())
                        consecutive_failures = 0
                        self._set_frame(frame)
                    else:
                        consecutive_failures += 1
                except RuntimeError:
                    consecutive_failures += 1

                if consecutive_failures >= max_consecutive_failures:
                    self._error = f"RealSense stopped producing frames ({consecutive_failures} consecutive failures)"
                    _log_error(f"[camera_node:{camera_name}] ERROR: {self._error}")
                    return

        except ImportError:
            self._error = "pyrealsense2 not installed"
            _log_error(f"[camera_node:{camera_name}] ERROR: {self._error}")
        except Exception as e:
            self._error = f"RealSense capture thread crashed: {e}"
            _log_error(f"[camera_node:{camera_name}] ERROR: {self._error}")
        finally:
            if pipeline is not None:
                try:
                    pipeline.stop()
                except Exception:
                    pass
            print(f"[camera_node:{camera_name}] RealSense capture thread stopped (frames={self._frame_count})")


# ---------------------------------------------------------------------------
# Reconnection manager: exponential backoff retry for camera recovery
# ---------------------------------------------------------------------------

class ReconnectionManager:
    """Manages camera reconnection with exponential backoff.

    States:
        STREAMING    — camera is healthy, capture thread is alive
        RECONNECTING — capture thread died, actively trying to reconnect
        DORMANT      — gave up after MAX_ATTEMPTS, waiting for session STOP
    """

    MAX_ATTEMPTS = 5
    INITIAL_BACKOFF = 3.0   # seconds
    MAX_BACKOFF = 60.0

    def __init__(
        self,
        camera_name: str,
        device: str,
        width: int,
        height: int,
        fps: int,
        use_realsense: bool,
        realsense_serial: str | None,
        device_id: str | None = None,
    ):
        self.camera_name = camera_name
        self.device = device
        self.device_id = device_id
        self.width = width
        self.height = height
        self.fps = fps
        self.use_realsense = use_realsense
        self.realsense_serial = realsense_serial

        self.state = "streaming"
        self._attempt = 0
        self._next_retry_at = 0.0
        self._last_error: str | None = None
        self._bandwidth_hint: str | None = None
        self._recording_active = False
        self._total_frames_published = 0

    def on_capture_died(self, error: str):
        """Transition to RECONNECTING when the capture thread dies."""
        if self.state == "dormant":
            return
        self.state = "reconnecting"
        self._last_error = error
        backoff = min(
            self.INITIAL_BACKOFF * (2 ** self._attempt),
            self.MAX_BACKOFF,
        )
        jitter = backoff * 0.25 * random.random()
        self._next_retry_at = time.monotonic() + backoff + jitter
        print(
            f"[camera_node:{self.camera_name}] Capture died: {error}. "
            f"Will retry in {backoff + jitter:.1f}s (attempt {self._attempt + 1}/{self.MAX_ATTEMPTS})",
            flush=True,
        )

    def should_attempt_reconnect(self) -> bool:
        """Check if we should try to reconnect now."""
        if self.state != "reconnecting":
            return False
        if self._recording_active:
            return False
        return time.monotonic() >= self._next_retry_at

    def attempt_reconnect(self) -> CaptureThread | None:
        """Try to create a new CaptureThread and get a frame from it."""
        print(
            f"[camera_node:{self.camera_name}] Reconnection attempt "
            f"{self._attempt + 1}/{self.MAX_ATTEMPTS}...",
            flush=True,
        )

        if self.use_realsense:
            return self._try_realsense_reconnect()
        else:
            return self._try_usb_reconnect()

    def _try_usb_reconnect(self) -> CaptureThread | None:
        """Try USB camera reconnection: re-resolve path, reset, open.

        After USB re-enumeration the device may appear at a different
        /dev/videoN. If we have a stable device_id, re-resolve the path
        via sysfs before attempting to open.
        """
        device = self.device

        # Re-resolve device path if we have a stable ID
        if self.device_id:
            resolved = _resolve_device_path(self.device_id, self.camera_name)
            if resolved:
                if resolved != self.device:
                    print(
                        f"[camera_node:{self.camera_name}] Device path changed: "
                        f"{self.device} -> {resolved}",
                        flush=True,
                    )
                    self.device = resolved
                device = resolved
            else:
                print(
                    f"[camera_node:{self.camera_name}] Device {self.device_id} not found "
                    f"in sysfs, trying original path {self.device}",
                    flush=True,
                )

        if not os.path.exists(device):
            print(
                f"[camera_node:{self.camera_name}] Device {device} not present, "
                f"skipping reconnect",
                flush=True,
            )
            return None

        # Attempt USB reset before re-opening
        _try_usb_reset(device, self.camera_name)

        capture = CaptureThread()
        capture.start_usb(device, self.width, self.height, self.fps, self.camera_name)
        return self._wait_for_first_frame(capture)

    def _try_realsense_reconnect(self) -> CaptureThread | None:
        """Try RealSense reconnection: hardware-reset, re-enumerate, and open.

        Calls hardware_reset() on all connected devices before re-opening.
        This clears stale firmware/USB state that accumulates during long
        sessions and is the single most effective recovery action for D435
        cameras that stop responding.
        """
        try:
            import pyrealsense2 as rs
            ctx = rs.context()
            devices = ctx.query_devices()
            if len(devices) == 0:
                print(
                    f"[camera_node:{self.camera_name}] No RealSense devices found",
                    flush=True,
                )
                return None

            # Hardware-reset only the target device to avoid disrupting
            # healthy cameras in multi-device setups.
            for dev in devices:
                try:
                    serial = dev.get_info(rs.camera_info.serial_number)
                    if self.realsense_serial and serial != self.realsense_serial:
                        continue  # Skip healthy devices
                    print(
                        f"[camera_node:{self.camera_name}] Hardware-resetting device {serial}",
                        flush=True,
                    )
                    dev.hardware_reset()
                except Exception as e:
                    print(
                        f"[camera_node:{self.camera_name}] hardware_reset failed: {e}",
                        flush=True,
                    )

            # Wait for devices to re-enumerate after hardware reset
            time.sleep(3.0)

            # Re-enumerate after reset
            ctx = rs.context()
            devices = ctx.query_devices()
            if len(devices) == 0:
                print(
                    f"[camera_node:{self.camera_name}] No devices after hardware reset",
                    flush=True,
                )
                return None

            if self.realsense_serial:
                serials = [
                    d.get_info(rs.camera_info.serial_number) for d in devices
                ]
                if self.realsense_serial not in serials:
                    print(
                        f"[camera_node:{self.camera_name}] RealSense serial "
                        f"{self.realsense_serial} not found (available: {serials})",
                        flush=True,
                    )
                    return None
        except ImportError:
            return None
        except Exception as e:
            print(f"[camera_node:{self.camera_name}] RealSense enumerate failed: {e}", flush=True)
            return None

        capture = CaptureThread()
        capture.start_realsense(
            self.width, self.height, self.fps, self.camera_name,
            serial=self.realsense_serial,
        )
        return self._wait_for_first_frame(capture)

    def _wait_for_first_frame(self, capture: CaptureThread) -> CaptureThread | None:
        """Wait up to 10s for the first frame from a new capture thread."""
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if capture.error is not None:
                print(
                    f"[camera_node:{self.camera_name}] Reconnect capture failed: {capture.error}",
                    flush=True,
                )
                capture.stop()
                return None
            if capture.frame_count > 0:
                return capture
            if not capture.is_alive:
                print(
                    f"[camera_node:{self.camera_name}] Reconnect capture thread died during init",
                    flush=True,
                )
                capture.stop()
                return None
            time.sleep(0.1)
        print(
            f"[camera_node:{self.camera_name}] Reconnect timed out waiting for first frame",
            flush=True,
        )
        capture.stop()
        return None

    def on_reconnect_success(self):
        """Reset attempt counter on successful reconnection."""
        print(
            f"[camera_node:{self.camera_name}] Reconnected successfully after "
            f"{self._attempt + 1} attempt(s)",
            flush=True,
        )
        self._attempt = 0
        self.state = "streaming"
        self._last_error = None

    def on_reconnect_failure(self):
        """Increment attempt counter, go dormant if max reached."""
        self._attempt += 1
        if self._attempt >= self.MAX_ATTEMPTS:
            self.state = "dormant"
            _log_error(
                f"[camera_node:{self.camera_name}] Exhausted {self.MAX_ATTEMPTS} reconnection "
                f"attempts — entering dormant state. Camera will not recover without session restart."
            )
        else:
            backoff = min(
                self.INITIAL_BACKOFF * (2 ** self._attempt),
                self.MAX_BACKOFF,
            )
            jitter = backoff * 0.25 * random.random()
            self._next_retry_at = time.monotonic() + backoff + jitter
            print(
                f"[camera_node:{self.camera_name}] Reconnect failed, "
                f"next attempt in {backoff + jitter:.1f}s",
                flush=True,
            )

    def set_recording_active(self, active: bool):
        """Suppress reconnection attempts during active recording."""
        self._recording_active = active

    def get_status(self) -> dict:
        """Build status dict for the status output."""
        return {
            "camera": self.camera_name,
            "state": self.state,
            "error": self._last_error,
            "hint": self._bandwidth_hint,
            "reconnect_attempt": self._attempt,
            "frames_published": self._total_frames_published,
        }


# ---------------------------------------------------------------------------
# Main: Dora event-driven loop
# ---------------------------------------------------------------------------

def main():
    """Main entry point for camera node operator.

    The main thread runs the Dora event loop. On each tick event, it grabs
    the latest frame from the capture thread, JPEG-encodes it, and publishes
    it to the dataflow.
    """
    node = Node()

    # Parse config from environment
    camera_name = os.environ.get("CAMERA_NAME", "camera")
    device = os.environ.get("CAMERA_DEVICE", "/dev/video0")
    device_id = os.environ.get("CAMERA_DEVICE_ID", "") or None
    width = int(os.environ.get("CAMERA_WIDTH", "640"))
    height = int(os.environ.get("CAMERA_HEIGHT", "480"))
    fps = int(os.environ.get("CAMERA_FPS", "30"))
    use_realsense = os.environ.get("CAMERA_USE_REALSENSE", "false").lower() == "true"
    realsense_serial = os.environ.get("CAMERA_REALSENSE_SERIAL", "") or None
    jpeg_quality = int(os.environ.get("CAMERA_JPEG_QUALITY", "85"))
    start_delay = float(os.environ.get("CAMERA_START_DELAY", "0"))

    print(f"[camera_node:{camera_name}] Starting: device={device}, device_id={device_id}, {width}x{height}@{fps}fps, realsense={use_realsense}, serial={realsense_serial}")

    # Log USB topology for bandwidth diagnostics
    usb_info = _get_usb_info(device) if not use_realsense else {}
    if usb_info.get("bus") is not None:
        speed = usb_info["speed"] or "?"
        port = usb_info.get("port") or "?"
        siblings = _count_active_video_devices_on_bus(usb_info["bus"], device)
        print(
            f"[camera_node:{camera_name}] USB: bus={usb_info['bus']}, port={port}, "
            f"speed={speed} Mbps, {siblings} other video device(s) on same bus",
            flush=True,
        )
        if usb_info.get("speed") and usb_info["speed"] <= 480 and siblings > 0:
            _log_error(
                f"[camera_node:{camera_name}] WARNING: Multiple cameras on USB 2.0 bus {usb_info['bus']} "
                f"({speed} Mbps). USB 2.0 has ~40 Mbps real throughput — multiple "
                f"cameras will compete for bandwidth. Move cameras to separate USB controllers."
            )

    # Staggered startup: sleep before opening the camera to avoid concurrent
    # USB enumeration storms when multiple RealSense cameras start at once.
    if start_delay > 0:
        print(f"[camera_node:{camera_name}] Waiting {start_delay:.1f}s (staggered startup)...")
        time.sleep(start_delay)

    # Ensure we have the color stream, not depth/IR.
    # USB re-enumeration can shuffle /dev/videoN indices so the YAML path
    # may now point to a depth (Z16) node instead of the color (YUYV) node.
    if not use_realsense:
        if device_id:
            resolved = _resolve_device_path(device_id, camera_name)
            if resolved and resolved != device:
                print(
                    f"[camera_node:{camera_name}] Resolved device path: "
                    f"{device} -> {resolved}",
                    flush=True,
                )
                device = resolved
        # Even without device_id, verify the device has a color format.
        # If not, scan sibling V4L2 nodes on the same USB parent.
        if os.path.exists(device) and not _has_color_format(device):
            sibling = _find_color_sibling(device, camera_name)
            if sibling:
                device = sibling

    # Start the capture thread
    capture = CaptureThread()

    if use_realsense:
        capture.start_realsense(width, height, fps, camera_name, serial=realsense_serial)
    else:
        capture.start_usb(device, width, height, fps, camera_name)

    # Wait for capture thread to initialize.
    # RealSense budget: 10s pipeline.start() + 3s EBUSY retry delay + 10s
    # second attempt + warmup frames ≈ 25s worst case.
    init_timeout = 30.0 if use_realsense else 10.0
    init_deadline = time.monotonic() + init_timeout
    init_failed = False
    while time.monotonic() < init_deadline:
        if capture.error is not None:
            _log_error(f"[camera_node:{camera_name}] Capture failed during init: {capture.error}")
            init_failed = True
            break
        if capture.frame_count > 0:
            break
        if not capture.is_alive:
            _log_error(f"[camera_node:{camera_name}] Capture thread died during init")
            init_failed = True
            break
        time.sleep(0.1)

    if not init_failed and capture.frame_count == 0:
        if use_realsense:
            _log_error(
                f"[camera_node:{camera_name}] ERROR: No frames received from RealSense after {init_timeout:.0f}s.\n"
                f"  Troubleshooting steps:\n"
                f"  1. Unplug and re-plug the camera\n"
                f"  2. Ensure each RealSense camera is on a separate USB 3.0 controller\n"
                f"     (two cameras on the same hub will exceed bandwidth)\n"
                f"  3. Check: rs-enumerate-devices --compact\n"
                f"  4. Check: lsusb -t  (look for shared USB root hubs)\n"
                f"  5. Try lowering resolution/fps in camera settings"
            )
        else:
            bw_hint = _format_bandwidth_hint(usb_info, width, height, fps, "?", device)
            _log_error(
                f"[camera_node:{camera_name}] ERROR: No frames received from {device} after {init_timeout:.0f}s.\n"
                f"  This usually means USB bandwidth starvation or a device permission issue.\n"
                + (f"  {bw_hint}\n" if bw_hint else "")
                + f"  Check: ls -la {device} && v4l2-ctl --device={device} --all"
            )
        init_failed = True

    # Reconnection manager — handles retry logic if capture dies mid-session
    reconnect_mgr = ReconnectionManager(
        camera_name=camera_name,
        device=device,
        width=width,
        height=height,
        fps=fps,
        use_realsense=use_realsense,
        realsense_serial=realsense_serial,
        device_id=device_id,
    )

    # On init failure, enter reconnecting state instead of going fully dormant.
    # The node stays alive in the Dora event loop and will attempt reconnection.
    if init_failed:
        capture.stop()
        capture = None
        reconnect_mgr.state = "reconnecting"
        reconnect_mgr._last_error = "Camera failed to initialize"
        reconnect_mgr._next_retry_at = time.monotonic() + reconnect_mgr.INITIAL_BACKOFF
        # Attach bandwidth hint for the frontend if USB contention is likely
        if not use_realsense and usb_info.get("bus") is not None:
            hint = _format_bandwidth_hint(usb_info, width, height, fps, "?", device)
            if hint:
                reconnect_mgr._bandwidth_hint = hint
        _log_error(f"[camera_node:{camera_name}] Camera init failed — will attempt reconnection")

    # JPEG encode params (pre-allocated)
    encode_params = [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality]

    # Stats tracking
    publish_count = 0
    last_published_ts = 0
    stats_start = time.monotonic()
    stats_interval_frames = fps * 5  # Log every ~5 seconds

    # Status output throttling (1Hz)
    last_status_publish = 0.0

    try:
        # Dora event loop — blocks until next event (tick, input, or STOP).
        # This is the correct pattern: no polling, no spinning, no sleep().
        for event in node:
            event_type = event["type"]

            if event_type == "STOP":
                print(f"[camera_node:{camera_name}] Received STOP signal")
                break

            if event_type != "INPUT":
                continue

            input_id = event["id"]

            # Handle recording_status input — suppress reconnection during recording
            if input_id == "recording_status":
                value = event.get("value")
                if value is not None:
                    try:
                        record = value[0].as_py()
                        if isinstance(record, dict):
                            reconnect_mgr.set_recording_active(record.get("is_recording", False))
                    except Exception:
                        pass
                continue

            if input_id != "tick":
                continue

            # --- Capture thread death detection + reconnection ---
            if capture is not None and capture.error is not None and not capture.is_alive:
                reconnect_mgr.on_capture_died(capture.error)
                capture.stop()
                capture = None

            if capture is None and reconnect_mgr.should_attempt_reconnect():
                new_capture = reconnect_mgr.attempt_reconnect()
                if new_capture is not None:
                    capture = new_capture
                    reconnect_mgr.on_reconnect_success()
                    last_published_ts = 0
                else:
                    reconnect_mgr.on_reconnect_failure()

            # --- Publish status at 1Hz ---
            now = time.monotonic()
            if now - last_status_publish >= 1.0:
                reconnect_mgr._total_frames_published = publish_count
                try:
                    node.send_output(
                        "status",
                        pa.array([reconnect_mgr.get_status()]),
                        {"camera": camera_name},
                    )
                except Exception:
                    pass
                last_status_publish = now

            # --- Frame publishing ---
            if capture is None:
                # No capture thread — skip frame publishing (node stays alive)
                continue

            # Tick event — grab latest frame and publish
            frame, timestamp_ns = capture.get_latest_frame()

            if frame is None:
                continue

            # Skip if this is the same frame we already published
            # (happens when tick rate > camera FPS)
            if timestamp_ns == last_published_ts:
                continue

            # JPEG encode
            success, jpeg_data = cv2.imencode('.jpg', frame, encode_params)
            if not success:
                continue

            # Publish
            frame_data = {
                "timestamp_ns": timestamp_ns,
                "width": frame.shape[1],
                "height": frame.shape[0],
                "encoding": "jpeg",
                "data": jpeg_data.tobytes(),
            }
            node.send_output(
                "frame",
                pa.array([frame_data]),
                {"timestamp": timestamp_ns, "camera": camera_name},
            )

            last_published_ts = timestamp_ns
            publish_count += 1

            # Log stats periodically
            if stats_interval_frames > 0 and publish_count % stats_interval_frames == 0:
                elapsed = time.monotonic() - stats_start
                publish_hz = publish_count / elapsed if elapsed > 0 else 0
                capture_hz = capture.frame_count / elapsed if elapsed > 0 else 0
                print(
                    f"[camera_node:{camera_name}] published={publish_count} ({publish_hz:.1f} fps), "
                    f"captured={capture.frame_count} ({capture_hz:.1f} fps)"
                )

    except KeyboardInterrupt:
        print(f"[camera_node:{camera_name}] Interrupted")
    finally:
        if capture is not None:
            capture.stop()
        print(f"[camera_node:{camera_name}] Stopped (published={publish_count})")


if __name__ == "__main__":
    main()
