"""
Arm reconnection manager — exponential backoff retry for CAN arm recovery.

Mirrors the ReconnectionManager pattern from camera_node.py, adapted for
CAN-based robot arms (follower and leader nodes).

States:
    CONNECTED    — robot is healthy, is_connected = True
    RECONNECTING — connection lost, actively retrying with exponential backoff
    DORMANT      — gave up after MAX_ATTEMPTS or recording was active at disconnect
"""
import random
import time


class ArmReconnectionManager:
    """Manages arm reconnection with exponential backoff."""

    MAX_ATTEMPTS = 5
    INITIAL_BACKOFF = 3.0   # seconds
    MAX_BACKOFF = 30.0      # Lower than camera — CAN recovery is faster

    def __init__(self, node_name: str, can_channel: str, gripper_type_str: str):
        self.node_name = node_name
        self.can_channel = can_channel
        self.gripper_type_str = gripper_type_str

        self.state = "connected"
        self._attempt = 0
        self._next_retry_at = 0.0
        self._last_error: str | None = None
        self._recording_active = False
        self._dormant_logged = False

    def on_disconnect(self, error: str):
        """Transition from CONNECTED on disconnect detection."""
        if self.state == "dormant":
            return

        self._last_error = error

        if self._recording_active:
            self.state = "dormant"
            print(
                f"[{self.node_name}] Arm disconnected during active recording — "
                f"entering dormant state (requires manual restart). Error: {error}",
                flush=True,
            )
            return

        self.state = "reconnecting"
        backoff = min(
            self.INITIAL_BACKOFF * (2 ** self._attempt),
            self.MAX_BACKOFF,
        )
        jitter = backoff * 0.25 * random.random()
        self._next_retry_at = time.monotonic() + backoff + jitter
        print(
            f"[{self.node_name}] Arm disconnected: {error}. "
            f"Will retry in {backoff + jitter:.1f}s "
            f"(attempt {self._attempt + 1}/{self.MAX_ATTEMPTS})",
            flush=True,
        )

    def should_attempt_reconnect(self) -> bool:
        """Check if we should try to reconnect now."""
        if self.state != "reconnecting":
            if self.state == "dormant" and not self._dormant_logged:
                print(
                    f"[{self.node_name}] Dormant — no reconnection attempts will be made",
                    flush=True,
                )
                self._dormant_logged = True
            return False
        return time.monotonic() >= self._next_retry_at

    def attempt_reconnect(self, old_robot=None):
        """Try to create a new RobotInterface and verify it works.

        Args:
            old_robot: Previous RobotInterface to disconnect before reconnecting.
                       Ensures stale CAN sockets are released.

        Returns a new RobotInterface on success, None on failure.
        """
        print(
            f"[{self.node_name}] Reconnection attempt "
            f"{self._attempt + 1}/{self.MAX_ATTEMPTS}...",
            flush=True,
        )

        # Clean up the old robot's CAN socket before opening a new one
        if old_robot is not None:
            try:
                old_robot.disconnect()
            except Exception:
                pass

        try:
            from robot_interface import RobotInterface, GripperType
            gripper_type = GripperType.from_string(self.gripper_type_str)

            robot = RobotInterface(
                can_channel=self.can_channel,
                gripper_type=gripper_type,
                enable_on_init=True,
            )

            # Verify connection by reading state
            if not robot.is_connected:
                print(
                    f"[{self.node_name}] Reconnect: RobotInterface created but not connected",
                    flush=True,
                )
                return None

            robot.get_state()
            return robot

        except Exception as e:
            print(
                f"[{self.node_name}] Reconnect failed: {e}",
                flush=True,
            )
            return None

    def on_reconnect_success(self):
        """Reset attempt counter on successful reconnection."""
        print(
            f"[{self.node_name}] Reconnected successfully after "
            f"{self._attempt + 1} attempt(s)",
            flush=True,
        )
        self._attempt = 0
        self.state = "connected"
        self._last_error = None

    def on_reconnect_failure(self):
        """Increment attempt counter, go dormant if max reached."""
        self._attempt += 1
        if self._attempt >= self.MAX_ATTEMPTS:
            self.state = "dormant"
            print(
                f"[{self.node_name}] Exhausted {self.MAX_ATTEMPTS} reconnection "
                f"attempts — entering dormant state. Arm will not recover "
                f"without session restart.",
                flush=True,
            )
        else:
            backoff = min(
                self.INITIAL_BACKOFF * (2 ** self._attempt),
                self.MAX_BACKOFF,
            )
            jitter = backoff * 0.25 * random.random()
            self._next_retry_at = time.monotonic() + backoff + jitter
            print(
                f"[{self.node_name}] Reconnect failed, "
                f"next attempt in {backoff + jitter:.1f}s",
                flush=True,
            )

    def set_recording_active(self, active: bool):
        """Track recording state for dormant-on-disconnect behavior."""
        self._recording_active = active
