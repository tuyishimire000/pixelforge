#!/usr/bin/env python3
"""
Control Operator - IPC bridge between GUI and Dora dataflow.

Architecture (two-thread, zero busy-wait):

  Socket thread (blocking selectors poll):
    - Accepts Unix socket connections from the Tauri GUI
    - Reads newline-delimited JSON commands
    - Pushes (client_socket, command_dict) into a thread-safe queue
    - Broadcasts status/camera/robot frames to all connected clients

  Main thread (blocking Dora event loop):
    - Uses `for event in node:` — blocks until next Dora event
    - Processes dataflow inputs (teleop_status, recording_status, camera frames, etc.)
    - Drains the command queue and handles GUI commands
    - Triggers periodic broadcasts via the socket thread

This eliminates the ~50 iter/sec busy-wait polling loop that consumed 60%+ CPU.

Camera frame thumbnail generation runs in a throttled manner — only the
latest frame per camera is stored, and thumbnails (480p, quality 50) are
generated only at broadcast time (~10fps), not on every incoming frame.

Inputs:
    teleop_status, recording_status, camera_*, follower_joints, command,
    inference_status, tick

Outputs:
    control, teleop_control, vla_control, gui_status

Unix Socket Protocol: See original docstring for full protocol spec.
"""
import base64
import json
import os
import queue
import selectors
import socket
import struct
import threading
import time
import uuid
from dataclasses import dataclass, asdict, field
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import pyarrow as pa

from dora import Node


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

LEASE_REQUIRED_TYPES = {
    "enable_teleop",
    "emergency_stop",
    "start_recording",
    "stop_recording",
    "discard_recording",
    "set_control_mode",
    "load_model",
    "unload_model",
}

# Preview thumbnail settings
PREVIEW_MAX_HEIGHT = 480
PREVIEW_JPEG_QUALITY = 50


# ---------------------------------------------------------------------------
# Envelope helper
# ---------------------------------------------------------------------------

def make_envelope(msg_type: str, request_id: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    """Build a protocol-compliant message envelope."""
    return {"v": 1, "id": request_id, "type": msg_type, "ts": int(time.time() * 1000), **kwargs}


# ---------------------------------------------------------------------------
# LeaseManager (unchanged)
# ---------------------------------------------------------------------------

class LeaseManager:
    """Single-holder control lease with TTL. Thread-safe via external locking."""

    def __init__(self, ttl_secs: int = 0):
        self.ttl_secs = ttl_secs
        self._holder_sock: Optional[socket.socket] = None
        self._holder_name: Optional[str] = None
        self._lease_id: Optional[str] = None
        self._last_touch: float = 0.0

    def try_acquire(self, client_socket: socket.socket, client_name: Optional[str] = None) -> dict:
        self.check_timeout()
        if self._holder_sock is not None:
            return make_envelope(
                "lease_denied",
                current_holder=self._holder_name,
                reason="Lease already held by another client",
            )
        self._holder_sock = client_socket
        self._holder_name = client_name
        self._lease_id = f"lease-{uuid.uuid4().hex[:8]}"
        self._last_touch = time.time()
        return make_envelope("lease_granted", lease_id=self._lease_id, ttl_secs=self.ttl_secs)

    def release(self, client_socket: socket.socket) -> bool:
        if self._holder_sock is client_socket:
            self._clear()
            return True
        return False

    def is_holder(self, client_socket: socket.socket) -> bool:
        self.check_timeout()
        return self._holder_sock is client_socket

    def on_client_disconnect(self, client_socket: socket.socket) -> bool:
        if self._holder_sock is client_socket:
            self._clear()
            return True
        return False

    def check_timeout(self) -> bool:
        if self.ttl_secs <= 0:
            return False
        if self._holder_sock is not None and (time.time() - self._last_touch) > self.ttl_secs:
            self._clear()
            return True
        return False

    def touch(self) -> None:
        if self._holder_sock is not None:
            self._last_touch = time.time()

    @property
    def holder_name(self) -> Optional[str]:
        return self._holder_name

    @property
    def lease_id(self) -> Optional[str]:
        return self._lease_id

    def _clear(self) -> None:
        self._holder_sock = None
        self._holder_name = None
        self._lease_id = None
        self._last_touch = 0.0


# ---------------------------------------------------------------------------
# Dataclass state objects
# ---------------------------------------------------------------------------

@dataclass
class RecordingStatus:
    state: str = "idle"
    is_recording: bool = False
    episode_index: int = 0
    dataset_path: str = ""
    frame_count: int = 0
    duration_secs: float = 0.0
    memory_mb: float = 0.0
    state_count: int = 0
    action_count: int = 0
    encoding_progress: Optional[float] = None
    recorder_mock: bool = False
    error: Optional[str] = None


@dataclass
class RobotState:
    timestamp_ns: int = 0
    position: List[float] = field(default_factory=list)
    velocity: List[float] = field(default_factory=list)
    effort: List[float] = field(default_factory=list)


@dataclass
class RobotAction:
    timestamp_ns: int = 0
    position: List[float] = field(default_factory=list)


@dataclass
class TeleopStatus:
    enabled: bool = False
    leader_connected: bool = False
    follower_connected: bool = False
    tracking_error: float = 0.0
    bimanual: bool = False
    arms: List[Dict] = field(default_factory=list)


@dataclass
class CombinedStatus:
    recording: RecordingStatus
    teleop: TeleopStatus
    available_cameras: List[str] = field(default_factory=list)
    timestamp_ns: int = 0
    control_mode: str = "teleop"
    model_loaded: bool = False
    inference: Dict = field(default_factory=dict)
    camera_health: Dict[str, Dict] = field(default_factory=dict)
    motor_health: Dict[str, Dict] = field(default_factory=dict)
    thermal_shutdown: bool = False


@dataclass
class CameraFrame:
    camera: str
    image: str  # base64 data URI
    width: int
    height: int
    fps: int = 30


# ---------------------------------------------------------------------------
# SocketServer — runs in a dedicated thread with selectors
# ---------------------------------------------------------------------------

class SocketServer:
    """Unix socket server using selectors for efficient blocking I/O.

    Runs in a dedicated thread. Commands from clients are pushed into a
    thread-safe queue for the main thread to process. Broadcasts are
    triggered by the main thread calling send_to_all() / send_to_client().
    """

    def __init__(self, socket_path: str, cmd_queue: queue.Queue, lease_manager: LeaseManager):
        self.socket_path = socket_path
        self.cmd_queue = cmd_queue
        self.lease_manager = lease_manager
        self._sel = selectors.DefaultSelector()
        self._server_sock: Optional[socket.socket] = None
        self._clients: List[socket.socket] = []
        self._lock = threading.Lock()
        self._running = False

    def start(self):
        """Create and bind the server socket, register with selector."""
        if os.path.exists(self.socket_path):
            os.unlink(self.socket_path)

        self._server_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_sock.bind(self.socket_path)
        self._server_sock.listen(5)
        self._server_sock.setblocking(False)
        os.chmod(self.socket_path, 0o666)

        self._sel.register(self._server_sock, selectors.EVENT_READ, data="server")
        self._running = True
        print(f"[control_node] Server listening on {self.socket_path}")

    def stop(self):
        """Shut down the server and all clients."""
        self._running = False
        with self._lock:
            for client in self._clients:
                try:
                    self._sel.unregister(client)
                except Exception:
                    pass
                try:
                    client.close()
                except Exception:
                    pass
            self._clients.clear()
        if self._server_sock:
            try:
                self._sel.unregister(self._server_sock)
            except Exception:
                pass
            self._server_sock.close()
        self._sel.close()
        if os.path.exists(self.socket_path):
            os.unlink(self.socket_path)

    def run_loop(self):
        """Blocking event loop — call from dedicated thread.

        Uses selectors to block until a client sends data or a new
        connection arrives. Timeout of 200ms allows periodic lease
        timeout checks without busy-waiting.
        """
        while self._running:
            try:
                events = self._sel.select(timeout=0.2)
            except (OSError, ValueError):
                # Selector closed
                break

            for key, mask in events:
                if key.data == "server":
                    self._accept_client()
                else:
                    self._read_client(key.fileobj)

            # Periodic lease timeout check
            if self.lease_manager.check_timeout():
                self.send_to_all(make_envelope("lease_released", reason="lease expired"))

    def _accept_client(self):
        try:
            client, _ = self._server_sock.accept()
            client.setblocking(False)
            try:
                client.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 2 * 1024 * 1024)
            except OSError:
                pass
            self._sel.register(client, selectors.EVENT_READ, data="client")
            with self._lock:
                self._clients.append(client)
            print("[control_node] Client connected")
        except Exception as e:
            print(f"[control_node] Accept error: {e}")

    def _read_client(self, sock: socket.socket):
        try:
            data = sock.recv(8192)
            if not data:
                self._remove_client(sock)
                return
            text = data.decode('utf-8')
            for line in text.strip().split('\n'):
                if line:
                    try:
                        cmd = json.loads(line)
                        self.cmd_queue.put((sock, cmd))
                    except json.JSONDecodeError as e:
                        print(f"[control_node] Invalid JSON: {e}")
        except ConnectionResetError:
            self._remove_client(sock)
        except Exception as e:
            print(f"[control_node] Read error: {e}")
            self._remove_client(sock)

    def _remove_client(self, sock: socket.socket):
        released = self.lease_manager.on_client_disconnect(sock)
        try:
            self._sel.unregister(sock)
        except Exception:
            pass
        with self._lock:
            if sock in self._clients:
                self._clients.remove(sock)
        try:
            sock.close()
        except Exception:
            pass
        print("[control_node] Client disconnected")
        if released:
            self.send_to_all(make_envelope("lease_released", reason="client disconnected"))

    def send_to_client(self, client: socket.socket, message: Dict[str, Any]):
        """Send a length-prefixed JSON message to one client."""
        try:
            json_bytes = json.dumps(message).encode('utf-8')
            frame = struct.pack('>I', len(json_bytes)) + json_bytes
            client.sendall(frame)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self._remove_client(client)
        except OSError as e:
            if e.errno in (32, 104, 107, 108):
                self._remove_client(client)
            elif e.errno == 11:
                pass  # EAGAIN: buffer full, skip
            else:
                print(f"[control_node] Send error (errno={e.errno}): {e}")

    def send_to_all(self, message: Dict[str, Any]):
        """Send a length-prefixed JSON message to all clients."""
        try:
            json_bytes = json.dumps(message).encode('utf-8')
        except Exception:
            return
        frame = struct.pack('>I', len(json_bytes)) + json_bytes

        with self._lock:
            clients = self._clients.copy()

        for client in clients:
            try:
                client.sendall(frame)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self._remove_client(client)
            except OSError as e:
                if e.errno in (32, 104, 107, 108):
                    self._remove_client(client)
                elif e.errno == 11:
                    pass  # EAGAIN: buffer full, skip this broadcast
                # Other errors: silently skip


# ---------------------------------------------------------------------------
# Thumbnail helper
# ---------------------------------------------------------------------------

def make_thumbnail(jpeg_bytes: bytes) -> Tuple[str, int, int]:
    """Downscale JPEG to 480p thumbnail, return (base64_data_uri, width, height).

    If downscaling fails, falls back to base64-encoding the original bytes.
    """
    try:
        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is not None:
            src_h, src_w = img.shape[:2]
            if src_h > PREVIEW_MAX_HEIGHT:
                scale = PREVIEW_MAX_HEIGHT / src_h
                new_w = int(src_w * scale)
                img = cv2.resize(img, (new_w, PREVIEW_MAX_HEIGHT), interpolation=cv2.INTER_AREA)
                w, h = new_w, PREVIEW_MAX_HEIGHT
            else:
                w, h = src_w, src_h
            _, enc = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, PREVIEW_JPEG_QUALITY])
            if enc is not None:
                b64 = base64.b64encode(enc.tobytes()).decode('utf-8')
                return f"data:image/jpeg;base64,{b64}", w, h
    except Exception:
        pass

    # Fallback: use original bytes
    b64 = base64.b64encode(jpeg_bytes).decode('utf-8')
    return f"data:image/jpeg;base64,{b64}", 0, 0


# ---------------------------------------------------------------------------
# Main: two-thread architecture
# ---------------------------------------------------------------------------

def main():
    node = Node()

    socket_path = os.environ.get("CONTROL_SOCKET_PATH", "/tmp/dora_teleop_control.sock")
    forward_robot_data = os.environ.get("FORWARD_ROBOT_DATA", "false").lower() == "true"
    lease_ttl = int(os.environ.get("LEASE_TTL_SECS", "0"))

    print(f"[control_node] Starting: socket={socket_path}, forward_robot_data={forward_robot_data}")

    # Shared command queue: socket thread → main thread
    cmd_queue: queue.Queue = queue.Queue()

    # Initialize
    lease_manager = LeaseManager(ttl_secs=lease_ttl)
    server = SocketServer(socket_path, cmd_queue, lease_manager)
    server.start()

    # Start socket thread
    socket_thread = threading.Thread(target=server.run_loop, daemon=True, name="socket-server")
    socket_thread.start()

    # --- State ---
    recording_status = RecordingStatus()
    teleop_status = TeleopStatus()
    control_mode: str = "teleop"
    model_loaded: bool = False
    inference_status: dict = {}
    motor_health: Dict[str, Dict] = {}
    thermal_shutdown: bool = False

    # Camera health status from camera nodes (reconnection state)
    camera_health: Dict[str, Dict] = {}

    # Raw JPEG bytes per camera (thumbnail generated only at broadcast time)
    raw_camera_frames: Dict[str, Tuple[bytes, int, int]] = {}  # camera_name -> (jpeg_bytes, w, h)
    # Cached thumbnails (regenerated at broadcast time)
    cached_thumbnails: Dict[str, CameraFrame] = {}
    thumbnail_dirty: bool = False  # True if raw_camera_frames changed since last thumbnail gen

    last_status_broadcast = 0.0
    last_camera_broadcast = 0.0
    last_robot_frame_broadcast = 0.0
    status_broadcast_interval = 0.5    # 2Hz
    camera_broadcast_interval = 0.1    # 10fps
    robot_frame_interval = 0.016       # 60Hz

    latest_robot_state: Optional[RobotState] = None
    latest_robot_action: Optional[RobotAction] = None
    robot_forwarding_enabled = forward_robot_data

    try:
        # Blocking Dora event loop — no polling, no spinning.
        for event in node:
            event_type = event["type"]

            if event_type == "STOP":
                print("[control_node] Received STOP signal")
                break

            # --- Process any pending GUI commands from the socket thread ---
            while True:
                try:
                    client_sock, cmd = cmd_queue.get_nowait()
                except queue.Empty:
                    break

                cmd_type = cmd.get("type", "")
                request_id = cmd.get("id")

                # Touch lease TTL
                if lease_manager.is_holder(client_sock):
                    lease_manager.touch()

                # Lease gate
                if cmd_type in LEASE_REQUIRED_TYPES:
                    if not lease_manager.is_holder(client_sock):
                        server.send_to_client(client_sock, make_envelope(
                            "error", request_id=request_id,
                            code="LEASE_NOT_HELD",
                            message="Command requires control lease",
                        ))
                        continue

                # --- Command handlers ---
                if cmd_type == "acquire_lease":
                    result = lease_manager.try_acquire(client_sock, cmd.get("client_name"))
                    result["id"] = request_id
                    server.send_to_client(client_sock, result)
                    if result["type"] == "lease_granted":
                        server.send_to_all(make_envelope(
                            "lease_changed",
                            lease_id=lease_manager.lease_id,
                            holder=lease_manager.holder_name,
                        ))

                elif cmd_type == "release_lease":
                    released = lease_manager.release(client_sock)
                    if released:
                        server.send_to_client(client_sock, make_envelope(
                            "ack", request_id=request_id, command="release_lease", success=True, error=None,
                        ))
                        server.send_to_all(make_envelope("lease_released", reason="voluntary release"))
                    else:
                        server.send_to_client(client_sock, make_envelope(
                            "error", request_id=request_id,
                            code="LEASE_NOT_HELD", message="You do not hold the lease",
                        ))

                elif cmd_type == "start_recording":
                    control_cmd = {
                        "type": "start",
                        "dataset_path": cmd.get("dataset_path", ""),
                        "task_description": cmd.get("task", ""),
                        "episode_index": cmd.get("episode_index", 0),
                        "camera_names": cmd.get("cameras", []),
                    }
                    node.send_output("control", pa.array([control_cmd]), {})
                    server.send_to_client(client_sock, make_envelope(
                        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
                    ))

                elif cmd_type == "stop_recording":
                    node.send_output("control", pa.array([{"type": "stop"}]), {})
                    server.send_to_client(client_sock, make_envelope(
                        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
                    ))

                elif cmd_type == "discard_recording":
                    node.send_output("control", pa.array([{"type": "discard"}]), {})
                    server.send_to_client(client_sock, make_envelope(
                        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
                    ))

                elif cmd_type == "enable_teleop":
                    enable = cmd.get("enable", True)
                    node.send_output("teleop_control", pa.array([{"type": "enable", "enable": enable}]), {})
                    server.send_to_client(client_sock, make_envelope(
                        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
                    ))

                elif cmd_type == "emergency_stop":
                    node.send_output("teleop_control", pa.array([{"type": "emergency_stop"}]), {})
                    server.send_to_client(client_sock, make_envelope(
                        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
                    ))
                    if control_mode != "teleop":
                        control_mode = "teleop"
                        server.send_to_all(make_envelope("control_mode_changed", mode="teleop", reason="estop"))
                        print("[control_node] E-stop: control mode reset to teleop")

                elif cmd_type == "set_control_mode":
                    mode = cmd.get("mode", "teleop")
                    if mode not in ("teleop", "policy"):
                        server.send_to_client(client_sock, make_envelope(
                            "error", request_id=request_id,
                            code="INVALID_PARAMS",
                            message=f"Invalid control mode: {mode}",
                        ))
                    else:
                        node.send_output("teleop_control", pa.array([{"type": "set_control_mode", "mode": mode}]), {})
                        control_mode = mode
                        server.send_to_client(client_sock, make_envelope(
                            "ack", request_id=request_id, command=cmd_type, success=True, error=None,
                        ))
                        server.send_to_all(make_envelope("control_mode_changed", mode=mode, reason="user"))
                        print(f"[control_node] Control mode set to: {mode}")

                elif cmd_type == "load_model":
                    vla_cmd = {
                        "type": "load_model",
                        "policy_path": cmd.get("policy_path", ""),
                        "device": cmd.get("device", ""),
                        "model_config": cmd.get("model_config", {}),
                        "task_instruction": cmd.get("task_instruction", ""),
                    }
                    node.send_output("vla_control", pa.array([vla_cmd]), {})
                    server.send_to_client(client_sock, make_envelope(
                        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
                    ))
                    print(f"[control_node] load_model: path={vla_cmd['policy_path']}")

                elif cmd_type == "unload_model":
                    node.send_output("vla_control", pa.array([{"type": "unload_model"}]), {})
                    server.send_to_client(client_sock, make_envelope(
                        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
                    ))

                elif cmd_type == "reset_policy":
                    node.send_output("vla_control", pa.array([{"type": "reset_policy"}]), {})
                    server.send_to_client(client_sock, make_envelope(
                        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
                    ))

                elif cmd_type == "get_status":
                    status = CombinedStatus(
                        recording=recording_status,
                        teleop=teleop_status,
                        available_cameras=list(raw_camera_frames.keys()),
                        timestamp_ns=int(time.time() * 1e9),
                        control_mode=control_mode,
                        model_loaded=model_loaded,
                        inference=inference_status,
                        camera_health=camera_health,
                        motor_health=motor_health,
                        thermal_shutdown=thermal_shutdown,
                    )
                    server.send_to_client(client_sock, make_envelope("status", request_id=request_id, **asdict(status)))

                elif cmd_type == "enable_robot_forwarding":
                    robot_forwarding_enabled = cmd.get("enable", True)
                    print(f"[control_node] Robot forwarding: {robot_forwarding_enabled}")
                    server.send_to_client(client_sock, make_envelope(
                        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
                    ))

                elif cmd_type == "set_task_context":
                    # Forward to Dora for other nodes
                    node.send_output("control", pa.array([cmd]), {})
                    server.send_to_client(client_sock, make_envelope(
                        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
                    ))

                else:
                    server.send_to_client(client_sock, make_envelope(
                        "error", request_id=request_id,
                        code="UNKNOWN_TYPE", message=f"Unknown command type: {cmd_type}",
                    ))

            # --- Process Dora input event ---
            if event_type != "INPUT":
                continue

            input_id = event["id"]
            value = event.get("value")

            if input_id == "recording_status" and value is not None:
                try:
                    record = value[0].as_py()
                    if isinstance(record, dict):
                        recording_status = RecordingStatus(
                            state=record.get("state", "idle"),
                            is_recording=record.get("is_recording", False),
                            episode_index=record.get("episode_index", 0),
                            dataset_path=record.get("dataset_path", ""),
                            frame_count=record.get("frame_count", 0),
                            duration_secs=record.get("duration_secs", 0.0),
                            memory_mb=record.get("memory_mb", 0.0),
                            state_count=record.get("state_count", 0),
                            action_count=record.get("action_count", 0),
                            encoding_progress=record.get("encoding_progress"),
                            recorder_mock=record.get("recorder_mock", False),
                            error=record.get("error"),
                        )
                except Exception as e:
                    print(f"[control_node] Error parsing recording_status: {e}")

            elif input_id == "teleop_status" and value is not None:
                try:
                    record = value[0].as_py()
                    if isinstance(record, dict):
                        teleop_status = TeleopStatus(
                            enabled=record.get("enabled", False),
                            leader_connected=record.get("leader_connected", False),
                            follower_connected=record.get("follower_connected", False),
                            tracking_error=record.get("tracking_error", 0.0),
                            bimanual=record.get("bimanual", False),
                            arms=record.get("arms", []),
                        )
                        new_control_mode = record.get("control_mode", control_mode)
                        if new_control_mode != control_mode:
                            control_mode = new_control_mode
                        # Extract motor health and thermal shutdown from teleop status
                        new_motor_health = record.get("motor_health")
                        if new_motor_health and isinstance(new_motor_health, dict):
                            motor_health = new_motor_health
                        new_thermal = record.get("thermal_shutdown", False)
                        if new_thermal:
                            thermal_shutdown = True
                except Exception as e:
                    print(f"[control_node] Error parsing teleop_status: {e}")

            elif input_id == "follower_joints" and value is not None:
                try:
                    record = value[0].as_py()
                    if isinstance(record, dict):
                        latest_robot_state = RobotState(
                            timestamp_ns=int(time.time() * 1e9),
                            position=record.get("position", []),
                            velocity=record.get("velocity", []),
                            effort=record.get("effort", []),
                        )
                except Exception:
                    pass

            elif input_id == "command" and value is not None:
                try:
                    record = value[0].as_py()
                    if isinstance(record, dict):
                        latest_robot_action = RobotAction(
                            timestamp_ns=int(time.time() * 1e9),
                            position=record.get("position", []),
                        )
                except Exception:
                    pass

            elif input_id.startswith("camera_") and value is not None:
                # Store raw JPEG bytes — thumbnail generated only at broadcast time
                try:
                    record = value[0].as_py()
                    if isinstance(record, dict):
                        camera_name = input_id.replace("camera_", "")
                        jpeg_bytes = record.get("data")
                        if jpeg_bytes:
                            raw_camera_frames[camera_name] = (
                                jpeg_bytes,
                                record.get("width", 640),
                                record.get("height", 480),
                            )
                            thumbnail_dirty = True
                except Exception:
                    pass

            elif input_id.endswith("_status") and input_id.startswith("camera_") and value is not None:
                # Camera health status (e.g. "camera_left_wrist_status")
                try:
                    record = value[0].as_py()
                    if isinstance(record, dict):
                        cam_name = record.get("camera", "")
                        if cam_name:
                            camera_health[cam_name] = record
                except Exception:
                    pass

            elif input_id == "inference_status" and value is not None:
                try:
                    record = value[0].as_py()
                    if isinstance(record, dict):
                        inference_status = record
                        new_model_loaded = record.get("model_loaded", model_loaded)
                        if new_model_loaded != model_loaded:
                            model_loaded = new_model_loaded
                            print(f"[control_node] VLA model {'loaded' if model_loaded else 'unloaded'}")
                except Exception:
                    pass

            # --- Periodic broadcasts (driven by Dora events, not a timer) ---
            now = time.time()

            # Status broadcast (2Hz)
            if now - last_status_broadcast >= status_broadcast_interval:
                status = CombinedStatus(
                    recording=recording_status,
                    teleop=teleop_status,
                    available_cameras=list(raw_camera_frames.keys()),
                    timestamp_ns=int(now * 1e9),
                    control_mode=control_mode,
                    model_loaded=model_loaded,
                    inference=inference_status,
                    camera_health=camera_health,
                    motor_health=motor_health,
                    thermal_shutdown=thermal_shutdown,
                )
                server.send_to_all(make_envelope("status", **asdict(status)))
                node.send_output("gui_status", pa.array([asdict(status)]), {})
                last_status_broadcast = now

            # Camera frame broadcast (10fps) — thumbnail generation happens here
            if now - last_camera_broadcast >= camera_broadcast_interval and raw_camera_frames:
                if thumbnail_dirty:
                    # Regenerate thumbnails from raw JPEG bytes
                    for cam_name, (jpeg_bytes, w, h) in raw_camera_frames.items():
                        data_uri, tw, th = make_thumbnail(jpeg_bytes)
                        cached_thumbnails[cam_name] = CameraFrame(
                            camera=cam_name,
                            image=data_uri,
                            width=tw if tw > 0 else w,
                            height=th if th > 0 else h,
                        )
                    thumbnail_dirty = False

                if cached_thumbnails:
                    frames_list = [asdict(f) for f in cached_thumbnails.values()]
                    server.send_to_all(make_envelope("camera_frames", frames=frames_list))
                last_camera_broadcast = now

            # Robot frame forwarding (60Hz)
            if robot_forwarding_enabled and now - last_robot_frame_broadcast >= robot_frame_interval:
                if latest_robot_state is not None or latest_robot_action is not None:
                    server.send_to_all(make_envelope(
                        "robot_frame",
                        state=asdict(latest_robot_state) if latest_robot_state else None,
                        action=asdict(latest_robot_action) if latest_robot_action else None,
                    ))
                    last_robot_frame_broadcast = now

    except KeyboardInterrupt:
        print("[control_node] Interrupted")
    finally:
        server.stop()
        print("[control_node] Stopped")


if __name__ == "__main__":
    main()
