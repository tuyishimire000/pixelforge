"""Integration tests for the IPC protocol over the live dataflow.

These tests require the `dora_dataflow` session fixture (see conftest.py).
Set SKIP_INTEGRATION=1 to skip, or ensure `dora` CLI is on PATH.
"""
import time


from tests.conftest import IpcTestClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_client(socket_path: str, timeout: float = 5.0) -> IpcTestClient:
    client = IpcTestClient(socket_path, timeout=timeout)
    client.connect()
    # Drain initial broadcasts (status, camera_frames, etc.)
    client.drain(duration=1.0)
    return client


def _acquire_msg(request_id: str = "req-test-acquire", client_name: str = "test-client"):
    return {
        "type": "acquire_lease",
        "id": request_id,
        "client_name": client_name,
    }


def _release_msg(request_id: str = "req-test-release"):
    return {"type": "release_lease", "id": request_id}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestLeaseAcquireAndRelease:
    def test_lease_acquire_and_release(self, dora_dataflow):
        """Acquire lease → lease_granted, release → ack."""
        client = _make_client(dora_dataflow)
        try:
            # Acquire
            client.send(_acquire_msg())
            resp = client.recv_until_type("lease_granted", timeout=5)
            assert resp["v"] == 1
            assert "lease_id" in resp
            assert resp["ttl_secs"] > 0

            # Release
            client.send(_release_msg())
            resp = client.recv_until_type("ack", timeout=5)
            assert resp["command"] == "release_lease"
            assert resp["success"] is True
        finally:
            client.close()


class TestLeaseDenySecondClient:
    def test_lease_deny_second_client(self, dora_dataflow):
        """Client A acquires, Client B gets lease_denied."""
        client_a = _make_client(dora_dataflow)
        client_b = _make_client(dora_dataflow)
        try:
            # A acquires
            client_a.send(_acquire_msg(client_name="client-a"))
            resp_a = client_a.recv_until_type("lease_granted", timeout=5)
            assert "lease_id" in resp_a

            # B tries to acquire
            client_b.send(_acquire_msg(request_id="req-b-acquire", client_name="client-b"))
            resp_b = client_b.recv_until_type("lease_denied", timeout=5)
            assert resp_b["type"] == "lease_denied"
            assert resp_b.get("current_holder") == "client-a"

            # Cleanup: release from A
            client_a.send(_release_msg())
            client_a.recv_until_type("ack", timeout=5)
        finally:
            client_a.close()
            client_b.close()


class TestMutatingCommandWithoutLease:
    def test_mutating_command_without_lease(self, dora_dataflow):
        """enable_teleop without lease → error with LEASE_NOT_HELD."""
        client = _make_client(dora_dataflow)
        try:
            client.send({
                "type": "enable_teleop",
                "id": "req-no-lease",
                "enable": True,
            })
            resp = client.recv_until_type("error", timeout=5)
            assert resp["code"] == "LEASE_NOT_HELD"
            assert resp["id"] == "req-no-lease"
        finally:
            client.close()


class TestStatusBroadcast:
    def test_status_broadcast_received(self, dora_dataflow):
        """Connect and receive a periodic status broadcast."""
        client = IpcTestClient(dora_dataflow, timeout=10)
        client.connect()
        try:
            msg = client.recv_until_type("status", timeout=10)
            assert msg["v"] == 1
            assert "recording" in msg
            assert "teleop" in msg
        finally:
            client.close()


class TestCameraFramesBroadcast:
    def test_camera_frames_broadcast(self, dora_dataflow):
        """Receive camera_frames with JPEG base64 images."""
        client = IpcTestClient(dora_dataflow, timeout=15)
        client.connect()
        try:
            msg = client.recv_until_type("camera_frames", timeout=15)
            assert msg["v"] == 1
            assert "frames" in msg
            assert len(msg["frames"]) > 0
            for frame in msg["frames"]:
                assert frame["image"].startswith("data:image/jpeg;base64,")
                assert frame["width"] > 0
                assert frame["height"] > 0
        finally:
            client.close()


class TestRecordingLifecycle:
    def test_recording_lifecycle(self, dora_dataflow):
        """Acquire lease → start recording → stop recording → coherent acks."""
        client = _make_client(dora_dataflow)
        try:
            # Acquire lease first
            client.send(_acquire_msg())
            resp = client.recv_until_type("lease_granted", timeout=5)
            assert "lease_id" in resp

            # Start recording
            client.send({
                "type": "start_recording",
                "id": "req-rec-start",
                "dataset_path": "/tmp/teleop_test_datasets/test_ep",
                "task": "integration test task",
                "cameras": ["wrist", "env1"],
                "episode_index": 0,
            })
            resp = client.recv_until_type("ack", timeout=5)
            assert resp["command"] == "start_recording"
            assert resp["success"] is True

            # Brief wait for recording to run
            time.sleep(0.5)

            # Stop recording
            client.send({"type": "stop_recording", "id": "req-rec-stop"})
            resp = client.recv_until_type("ack", timeout=5)
            assert resp["command"] == "stop_recording"
            assert resp["success"] is True

            # Cleanup
            client.send(_release_msg())
            client.recv_until_type("ack", timeout=5)
        finally:
            client.close()


class TestLeaseAutoRevokeOnDisconnect:
    def test_lease_auto_revoke_on_disconnect(self, dora_dataflow):
        """Client A acquires + disconnects → Client B can acquire."""
        client_a = _make_client(dora_dataflow)
        try:
            # A acquires
            client_a.send(_acquire_msg(client_name="client-a-disconnect"))
            resp = client_a.recv_until_type("lease_granted", timeout=5)
            assert "lease_id" in resp
        finally:
            # A disconnects (triggering auto-release)
            client_a.close()

        # Small delay for server to detect disconnect
        time.sleep(0.5)

        # B should now be able to acquire
        client_b = _make_client(dora_dataflow)
        try:
            client_b.send(_acquire_msg(client_name="client-b-after"))
            resp = client_b.recv_until_type("lease_granted", timeout=5)
            assert "lease_id" in resp

            # Cleanup
            client_b.send(_release_msg())
            client_b.recv_until_type("ack", timeout=5)
        finally:
            client_b.close()
