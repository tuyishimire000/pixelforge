"""Pytest fixtures for IPC integration tests."""
import json
import os
import shutil
import signal
import socket
import struct
import subprocess
import time
from pathlib import Path
from typing import Optional

import pytest


# ---------------------------------------------------------------------------
# IPC test client
# ---------------------------------------------------------------------------

class IpcTestClient:
    """Minimal client for the control_node Unix-socket protocol."""

    def __init__(self, socket_path: str, timeout: float = 5.0):
        self.socket_path = socket_path
        self.timeout = timeout
        self.sock: Optional[socket.socket] = None
        self._buf = b""

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.socket_path)

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        self._buf = b""

    def send(self, message: dict):
        """Send newline-delimited JSON (client → server protocol)."""
        assert self.sock is not None, "Not connected"
        payload = json.dumps(message) + "\n"
        self.sock.sendall(payload.encode("utf-8"))

    def recv(self, timeout: Optional[float] = None) -> dict:
        """Receive one length-prefixed JSON message (server → client protocol)."""
        assert self.sock is not None, "Not connected"
        old_timeout = self.sock.gettimeout()
        if timeout is not None:
            self.sock.settimeout(timeout)
        try:
            # Read 4-byte length header
            while len(self._buf) < 4:
                chunk = self.sock.recv(4096)
                if not chunk:
                    raise ConnectionError("Server closed connection")
                self._buf += chunk

            msg_len = struct.unpack(">I", self._buf[:4])[0]
            self._buf = self._buf[4:]

            # Read message body
            while len(self._buf) < msg_len:
                chunk = self.sock.recv(4096)
                if not chunk:
                    raise ConnectionError("Server closed connection")
                self._buf += chunk

            body = self._buf[:msg_len]
            self._buf = self._buf[msg_len:]
            return json.loads(body.decode("utf-8"))
        finally:
            self.sock.settimeout(old_timeout)

    def recv_until_type(self, msg_type: str, timeout: float = 10.0) -> dict:
        """Skip broadcast messages until one with matching type is found."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            msg = self.recv(timeout=remaining)
            if msg.get("type") == msg_type:
                return msg
        raise TimeoutError(f"Timed out waiting for message type '{msg_type}'")

    def drain(self, duration: float = 0.5):
        """Drain any pending messages for *duration* seconds."""
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            try:
                self.recv(timeout=0.1)
            except (socket.timeout, TimeoutError, ConnectionError):
                break


# ---------------------------------------------------------------------------
# Session-scoped dataflow fixture
# ---------------------------------------------------------------------------

_DATAFLOW_PATH = Path(__file__).resolve().parent.parent / "dataflows" / "test_full_stack.yaml"
_SOCKET_PATH = "/tmp/dora_teleop_control.sock"


@pytest.fixture(scope="session")
def dora_dataflow():
    """Start the test dataflow and yield the socket path.

    Skipped if SKIP_INTEGRATION is set or `dora` CLI is not found.
    """
    if os.environ.get("SKIP_INTEGRATION"):
        pytest.skip("SKIP_INTEGRATION is set")

    if not shutil.which("dora"):
        pytest.skip("dora CLI not found on PATH")

    # Clean up stale socket
    if os.path.exists(_SOCKET_PATH):
        os.unlink(_SOCKET_PATH)

    # Start dataflow in its own process group
    proc = subprocess.Popen(
        ["dora", "start", str(_DATAFLOW_PATH)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        preexec_fn=os.setpgrp,
    )

    # Wait for socket to appear
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if os.path.exists(_SOCKET_PATH):
            # Give the server a moment to start accepting
            time.sleep(0.5)
            break
        time.sleep(0.5)
    else:
        # Cleanup on failure
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            pass
        proc.wait(timeout=10)
        pytest.fail(f"Dataflow did not create socket at {_SOCKET_PATH} within 30s")

    yield _SOCKET_PATH

    # Teardown
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except OSError:
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            pass
        proc.wait(timeout=5)
