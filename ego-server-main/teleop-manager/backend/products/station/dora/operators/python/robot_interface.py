"""
Robot Interface - Wrapper for I2RT YAM Pro robot SDK.

This module provides a clean interface to the i2rt robot SDK,
handling initialization, communication, and error recovery.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Tuple, List, Callable
import numpy as np
import time as time_module


class GripperType(Enum):
    """Supported gripper types."""
    YAM_TEACHING_HANDLE = "yam_teaching_handle"
    CRANK_4310 = "crank_4310"
    LINEAR_4310 = "linear_4310"
    LINEAR_3507 = "linear_3507"
    NO_GRIPPER = "no_gripper"

    @classmethod
    def from_string(cls, name: str) -> 'GripperType':
        """Convert string to GripperType."""
        name_map = {
            'yam_teaching_handle': cls.YAM_TEACHING_HANDLE,
            'crank_4310': cls.CRANK_4310,
            'linear_4310': cls.LINEAR_4310,
            'linear_3507': cls.LINEAR_3507,
            'no_gripper': cls.NO_GRIPPER,
            'none': cls.NO_GRIPPER,
        }
        return name_map.get(name.lower(), cls.NO_GRIPPER)


class HealthStatus(Enum):
    """Robot health status."""
    OK = "ok"                        # All systems nominal
    DEGRADED = "degraded"            # Some non-critical failures (e.g., teaching handle)
    ERROR = "error"                  # Critical failures (e.g., motor communication)
    DISCONNECTED = "disconnected"    # Not connected to robot


class RobotError(Exception):
    """Base exception for robot errors."""
    pass


class MotorCommunicationError(RobotError):
    """Error communicating with motor(s)."""
    def __init__(self, message: str, motor_id: Optional[int] = None):
        self.motor_id = motor_id
        super().__init__(message)


class EncoderCommunicationError(RobotError):
    """Error communicating with encoder (teaching handle)."""
    def __init__(self, message: str, encoder_id: Optional[int] = None):
        self.encoder_id = encoder_id
        super().__init__(message)


@dataclass
class MotorHealth:
    """Motor health telemetry from i2rt SDK."""
    temp_mos: List[int]          # MOSFET temp per joint (C)
    temp_rotor: List[int]        # Rotor temp per joint (C)
    error_codes: List[int]       # i2rt MotorErrorCode per joint
    error_messages: List[str]    # Human-readable per joint
    gripper_clogged: bool
    max_temp: int                # Max across all joints
    timestamp: float


@dataclass
class RobotState:
    """Robot arm state."""
    joint_positions: np.ndarray      # Joint positions in radians
    joint_velocities: np.ndarray     # Joint velocities in rad/s
    joint_efforts: np.ndarray        # Joint efforts/torques
    gripper_position: float          # Gripper position (0=open, 1=closed)
    timestamp: float                 # Timestamp of the reading
    temp_mos: List[int] = field(default_factory=list)    # MOSFET temp per joint
    temp_rotor: List[int] = field(default_factory=list)  # Rotor temp per joint


@dataclass
class ButtonState:
    """Teaching handle button state."""
    yellow_button: bool              # Close gripper button
    white_button: bool               # Open gripper button


@dataclass
class ErrorStats:
    """Error statistics for health monitoring."""
    motor_errors: int = 0            # Consecutive motor communication errors
    encoder_errors: int = 0          # Consecutive encoder/teaching handle errors
    total_motor_errors: int = 0      # Total motor errors since connect
    total_encoder_errors: int = 0    # Total encoder errors since connect
    last_motor_error: Optional[str] = None
    last_encoder_error: Optional[str] = None
    last_error_time: Optional[float] = None


class RobotInterface:
    """
    Interface to I2RT YAM Pro robot arm.

    Provides methods for reading robot state and commanding positions.
    Handles the i2rt SDK initialization and communication.

    Health Monitoring:
        The interface tracks consecutive errors for motors and encoders separately.
        Use `health_status` property to check overall health.
        Use `error_stats` property for detailed error information.
        Register callbacks with `on_error` for real-time error notifications.
    """

    # Thresholds for health status transitions
    MOTOR_ERROR_THRESHOLD = 3        # Consecutive motor errors before ERROR status
    ENCODER_ERROR_THRESHOLD = 10     # Consecutive encoder errors before DEGRADED status

    # Temperature thresholds (degrees C)
    TEMP_WARNING = 55    # Yellow in UI
    TEMP_CRITICAL = 70   # Red in UI
    TEMP_SHUTDOWN = 75   # Triggers thermal shutdown (follower only)

    # Corrected gripper limits for CRANK_4310 (measured empirically)
    # Format: (closed_position, open_position) in motor radians
    CRANK_4310_GRIPPER_LIMITS = (0.15, -5.0)

    # Teaching handle trigger range (measured empirically)
    # Raw encoder: (released_value, squeezed_value)
    TRIGGER_RANGE = (0.0, 0.91)

    # Trigger smoothing factor (0.0 = no smoothing, 1.0 = max smoothing)
    # Higher value = smoother but more latency
    TRIGGER_SMOOTHING = 0.7

    def __init__(
        self,
        can_channel: str = "can0",
        gripper_type: GripperType = GripperType.CRANK_4310,
        enable_on_init: bool = True,
        on_error: Optional[Callable[[str, str, Optional[Exception]], None]] = None,
        gripper_limits: Optional[Tuple[float, float]] = None,
    ):
        """
        Initialize robot interface.

        Args:
            can_channel: CAN interface name (e.g., "can0", "can1")
            gripper_type: Type of gripper attached
            enable_on_init: Whether to enable motors on initialization
            on_error: Callback for error notifications (component, message, exception)
            gripper_limits: Optional custom gripper limits (closed, open) in radians.
                           If None, uses measured defaults for the gripper type.
        """
        self.can_channel = can_channel
        self.gripper_type = gripper_type
        self.gripper_limits = gripper_limits
        self._robot = None
        self._connected = False
        self._num_joints = 7  # 6 arm joints + 1 gripper

        # Error tracking
        self._error_stats = ErrorStats()
        self._on_error = on_error

        # Trigger smoothing state (exponential moving average)
        self._smoothed_trigger: Optional[float] = None

        if enable_on_init:
            self.connect()

    def connect(self) -> bool:
        """
        Connect to the robot.

        Returns:
            True if connection successful
        """
        try:
            from i2rt.robots.motor_chain_robot import GripperType as I2RTGripperType

            # Map our gripper type to i2rt's
            i2rt_gripper = I2RTGripperType.from_string_name(self.gripper_type.value)

            # Determine gripper limits
            if self.gripper_limits is not None:
                gripper_limits = self.gripper_limits
            elif self.gripper_type == GripperType.CRANK_4310:
                gripper_limits = self.CRANK_4310_GRIPPER_LIMITS
            else:
                gripper_limits = i2rt_gripper.get_gripper_limits()

            # Use custom robot initialization with correct gripper limits
            self._robot = self._create_yam_robot(
                channel=self.can_channel,
                gripper_type=i2rt_gripper,
                gripper_limits=gripper_limits,
            )
            self._connected = True
            return True

        except Exception as e:
            self._connected = False
            raise RuntimeError(f"Failed to connect to robot on {self.can_channel}: {e}")

    def _create_yam_robot(self, channel: str, gripper_type, gripper_limits):
        """
        Create YAM robot with custom gripper limits.

        This replicates i2rt.robots.get_robot.get_yam_robot but allows
        overriding the gripper limits which are otherwise hardcoded.
        """
        import logging
        from functools import partial

        from i2rt.motor_drivers.dm_driver import (
            DMChainCanInterface,
            EncoderChain,
            PassiveEncoderReader,
            ReceiveMode,
        )
        from i2rt.robots.motor_chain_robot import MotorChainRobot
        from i2rt.robots.utils import GripperType as I2RTGripperType

        def get_encoder_chain(can_interface):
            passive_encoder_reader = PassiveEncoderReader(can_interface)
            return EncoderChain([0x50E], passive_encoder_reader)

        with_gripper = gripper_type not in [I2RTGripperType.YAM_TEACHING_HANDLE, I2RTGripperType.NO_GRIPPER]
        with_teaching_handle = gripper_type == I2RTGripperType.YAM_TEACHING_HANDLE

        model_path = gripper_type.get_xml_path()
        motor_list = [
            [0x01, "DM4340"],
            [0x02, "DM4340"],
            [0x03, "DM4340"],
            [0x04, "DM4310"],
            [0x05, "DM4310"],
            [0x06, "DM4310"],
        ]
        motor_offsets = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        joint_limits = np.array([[-2.617, 3.13], [0, 3.65], [0.0, 3.13], [-1.57, 1.57], [-1.57, 1.57], [-2.09, 2.09]])
        joint_limits[:, 0] += -0.15
        joint_limits[:, 1] += 0.15

        motor_directions = [1, 1, 1, 1, 1, 1]
        kp = np.array([80, 80, 80, 40, 10, 10])
        kd = np.array([5, 5, 5, 1.5, 1.5, 1.5])

        if with_gripper:
            motor_type = gripper_type.get_motor_type()
            gripper_kp, gripper_kd = gripper_type.get_motor_kp_kd()
            motor_list.append([0x07, motor_type])
            motor_offsets.append(0.0)
            motor_directions.append(1)
            kp = np.concatenate([kp, np.array([gripper_kp])])
            kd = np.concatenate([kd, np.array([gripper_kd])])

        motor_chain = DMChainCanInterface(
            motor_list,
            motor_offsets,
            motor_directions,
            channel,
            motor_chain_name="yam_real",
            receive_mode=ReceiveMode.p16,
            start_thread=False,
        )
        motor_states = motor_chain.read_states()
        logging.info(f"motor_states: {motor_states}")
        motor_chain.close()

        current_pos = [m.pos for m in motor_states]
        logging.info(f"current_pos: {current_pos}")

        gripper_idx = 6 if with_gripper else -1

        for idx, motor_state in enumerate(motor_states):
            motor_position = motor_state.pos

            # Skip standard adjustment for gripper - it has a wider range than ±π
            if idx == gripper_idx:
                continue

            # Standard offset adjustment for arm joints (bring into ±π range)
            if motor_position < -np.pi:
                extra_offset = -2 * np.pi
            elif motor_position > np.pi:
                extra_offset = +2 * np.pi
            else:
                extra_offset = 0.0
            motor_offsets[idx] += extra_offset

        # Custom offset adjustment for gripper motor
        # Gripper range is (0.15, -5.0), so positions around -5 rad are valid
        # Calculate offset that brings position closest to center of valid range
        # Note: SDK SUBTRACTS offset from raw position, so we negate our calculated offset
        if with_gripper and gripper_limits is not None:
            gripper_pos = motor_states[gripper_idx].pos
            closed_pos, open_pos = gripper_limits  # (0.15, -5.0)

            # Find the center of the valid range
            center = (closed_pos + open_pos) / 2  # -2.425 rad

            # Calculate how many 2π rotations needed to get closest to center
            # k is the number of rotations to ADD to get to center
            k = round((center - gripper_pos) / (2 * np.pi))
            # SDK subtracts offset, so negate: adjusted = raw - offset = raw - (-k*2π) = raw + k*2π
            offset = -k * 2 * np.pi
            adjusted_pos = gripper_pos - offset  # This is what SDK will calculate

            if offset != 0.0:
                motor_offsets[gripper_idx] = offset
                logging.info(f"Gripper at {gripper_pos:.2f} rad, offset={offset:.2f} rad -> {adjusted_pos:.2f} rad")

        time_module.sleep(0.5)
        logging.info(f"adjusted motor_offsets: {motor_offsets}")

        motor_chain = DMChainCanInterface(
            motor_list,
            motor_offsets,
            motor_directions,
            channel,
            motor_chain_name="yam_real",
            receive_mode=ReceiveMode.p16,
            get_same_bus_device_driver=get_encoder_chain if with_teaching_handle else None,
            use_buffered_reader=False,
        )
        motor_states = motor_chain.read_states()
        logging.info(f"YAM initial motor_states: {motor_states}")

        # Teaching handle: zero_gravity_mode=True (passive, user moves it)
        # Gripper arms: zero_gravity_mode=False (active position control)
        use_zero_gravity = with_teaching_handle or (not with_gripper)

        # Per-joint gravity compensation: heavier on proximal joints (1-3),
        # lighter on wrist joints (4-6). Pad/truncate to match motor count.
        base_factors = [1.3, 1.3, 1.3, 1.05, 1.05, 1.05]
        n_motors = len(motor_chain)
        if n_motors > len(base_factors):
            grav_factors = base_factors + [1.0] * (n_motors - len(base_factors))
        else:
            grav_factors = base_factors[:n_motors]

        get_robot = partial(
            MotorChainRobot,
            motor_chain=motor_chain,
            xml_path=model_path,
            use_gravity_comp=True,
            gravity_comp_factor=grav_factors,
            joint_limits=joint_limits,
            kp=kp,
            kd=kd,
            zero_gravity_mode=use_zero_gravity,
        )

        if with_gripper:
            return get_robot(
                gripper_index=6,
                gripper_limits=gripper_limits,  # Use our custom limits!
                enable_gripper_calibration=False,
                gripper_type=gripper_type,
                limit_gripper_force=50.0,
            )
        else:
            return get_robot()

    def disconnect(self) -> None:
        """Disconnect from the robot."""
        if self._robot is not None:
            try:
                if hasattr(self._robot, 'close'):
                    self._robot.close()
                elif hasattr(self._robot, 'motor_chain'):
                    if hasattr(self._robot.motor_chain, 'close'):
                        self._robot.motor_chain.close()
                    if hasattr(self._robot.motor_chain, 'shutdown'):
                        self._robot.motor_chain.shutdown()
            except Exception:
                pass
            finally:
                self._robot = None
                self._connected = False

    @property
    def is_connected(self) -> bool:
        """Check if robot is connected."""
        return self._connected and self._robot is not None

    @property
    def num_joints(self) -> int:
        """Number of joints (including gripper)."""
        return self._num_joints

    @property
    def error_stats(self) -> ErrorStats:
        """Get current error statistics."""
        return self._error_stats

    @property
    def health_status(self) -> HealthStatus:
        """
        Get current health status based on error tracking.

        Returns:
            HealthStatus.OK: All systems working
            HealthStatus.DEGRADED: Encoder errors (teaching handle not responding)
            HealthStatus.ERROR: Motor communication errors
            HealthStatus.DISCONNECTED: Not connected
        """
        if not self.is_connected:
            return HealthStatus.DISCONNECTED

        if self._error_stats.motor_errors >= self.MOTOR_ERROR_THRESHOLD:
            return HealthStatus.ERROR

        if self._error_stats.encoder_errors >= self.ENCODER_ERROR_THRESHOLD:
            return HealthStatus.DEGRADED

        return HealthStatus.OK

    def _report_error(self, component: str, message: str, exception: Optional[Exception] = None) -> None:
        """Report an error via callback if registered."""
        if self._on_error:
            try:
                self._on_error(component, message, exception)
            except Exception:
                pass  # Don't let callback errors break the interface

    def _record_motor_error(self, error: Exception) -> None:
        """Record a motor communication error."""
        self._error_stats.motor_errors += 1
        self._error_stats.total_motor_errors += 1
        self._error_stats.last_motor_error = str(error)
        self._error_stats.last_error_time = time_module.time()

        if self._error_stats.motor_errors == self.MOTOR_ERROR_THRESHOLD:
            self._report_error(
                "motor",
                f"Motor communication failing ({self._error_stats.motor_errors} consecutive errors): {error}",
                error,
            )

    def _record_motor_success(self) -> None:
        """Record successful motor communication."""
        self._error_stats.motor_errors = 0

    def _record_encoder_error(self, error: Exception) -> None:
        """Record an encoder/teaching handle communication error."""
        self._error_stats.encoder_errors += 1
        self._error_stats.total_encoder_errors += 1
        self._error_stats.last_encoder_error = str(error)
        self._error_stats.last_error_time = time_module.time()

        if self._error_stats.encoder_errors == self.ENCODER_ERROR_THRESHOLD:
            self._report_error(
                "encoder",
                f"Teaching handle not responding ({self._error_stats.encoder_errors} consecutive errors): {error}",
                error,
            )

    def _record_encoder_success(self) -> None:
        """Record successful encoder communication."""
        self._error_stats.encoder_errors = 0

    def reset_error_stats(self) -> None:
        """Reset error statistics (e.g., after reconnection)."""
        self._error_stats = ErrorStats()

    def get_motor_temperatures(self) -> Tuple[List[int], List[int]]:
        """Read MOSFET and rotor temperatures from the motor chain.

        Returns:
            (temp_mos, temp_rotor) lists per joint in degrees C.
            Returns zeroed lists on failure.
        """
        if not self.is_connected:
            n = self._num_joints
            return [0] * n, [0] * n
        try:
            js = self._robot._joint_state
            with self._robot._state_lock:
                temp_mos = list(js.temp_mos) if hasattr(js, 'temp_mos') else [0] * self._num_joints
                temp_rotor = list(js.temp_rotor) if hasattr(js, 'temp_rotor') else [0] * self._num_joints
            return [int(t) for t in temp_mos], [int(t) for t in temp_rotor]
        except Exception:
            n = self._num_joints
            return [0] * n, [0] * n

    def get_motor_error_codes(self) -> List[Tuple[int, str]]:
        """Read error codes from the motor chain.

        Returns:
            List of (error_code, error_message) tuples per motor.
        """
        if not self.is_connected:
            return [(0, "disconnected")] * self._num_joints
        try:
            motor_chain = self._robot.motor_chain
            with motor_chain.state_lock:
                states = motor_chain.state
            result = []
            for ms in states:
                code = int(ms.error_code) if hasattr(ms, 'error_code') else 0
                try:
                    from i2rt.motor_drivers.dm_driver import MotorErrorCode
                    msg = MotorErrorCode.get_error_message(code)
                except Exception:
                    msg = f"code={code}"
                result.append((code, msg))
            return result
        except Exception:
            return [(0, "unknown")] * self._num_joints

    def get_gripper_clog_state(self) -> bool:
        """Check if the gripper force limiter reports a clog.

        Returns:
            True if gripper is clogged, False otherwise.
        """
        if not self.is_connected:
            return False
        try:
            limiter = getattr(self._robot, '_gripper_force_limiter', None)
            if limiter is not None and hasattr(limiter, '_is_clogged'):
                return bool(limiter._is_clogged)
            return False
        except Exception:
            return False

    def get_motor_health(self) -> MotorHealth:
        """Get composite motor health telemetry.

        Single call site for nodes — aggregates temperatures, error codes,
        and gripper clog state.
        """
        temp_mos, temp_rotor = self.get_motor_temperatures()
        error_info = self.get_motor_error_codes()
        gripper_clogged = self.get_gripper_clog_state()

        error_codes = [e[0] for e in error_info]
        error_messages = [e[1] for e in error_info]

        all_temps = temp_mos + temp_rotor
        max_temp = max(all_temps) if all_temps else 0

        return MotorHealth(
            temp_mos=temp_mos,
            temp_rotor=temp_rotor,
            error_codes=error_codes,
            error_messages=error_messages,
            gripper_clogged=gripper_clogged,
            max_temp=max_temp,
            timestamp=time_module.time(),
        )

    def check_thermal_safety(self) -> Tuple[bool, Optional[str]]:
        """Check if motor temperatures are within safe limits.

        Returns:
            (is_safe, message) — is_safe is False when max temp >= TEMP_SHUTDOWN.
        """
        temp_mos, temp_rotor = self.get_motor_temperatures()
        all_temps = temp_mos + temp_rotor
        max_temp = max(all_temps) if all_temps else 0

        if max_temp >= self.TEMP_SHUTDOWN:
            return False, f"Motor temperature {max_temp}C exceeds shutdown threshold {self.TEMP_SHUTDOWN}C"
        return True, None

    def get_state(self) -> RobotState:
        """
        Get current robot state.

        Returns:
            RobotState with current positions, velocities, efforts

        Raises:
            MotorCommunicationError: If motor communication fails
        """
        if not self.is_connected:
            raise MotorCommunicationError("Robot not connected")

        try:
            positions = self._robot.get_joint_pos()
            self._record_motor_success()
        except Exception as e:
            self._record_motor_error(e)
            raise MotorCommunicationError(
                f"Failed to read joint positions on {self.can_channel}: {e}"
            ) from e

        # Try to get velocities and efforts (may not be available)
        try:
            velocities = self._robot.get_joint_vel()
        except Exception:
            velocities = np.zeros_like(positions)

        try:
            efforts = self._robot.get_joint_eff()
        except Exception:
            efforts = np.zeros_like(positions)

        # Gripper is last joint
        gripper_pos = positions[-1] if len(positions) > 6 else 0.0

        # Read temperatures (non-critical, fallback to empty)
        try:
            temp_mos, temp_rotor = self.get_motor_temperatures()
        except Exception:
            temp_mos, temp_rotor = [], []

        return RobotState(
            joint_positions=np.array(positions),
            joint_velocities=np.array(velocities),
            joint_efforts=np.array(efforts),
            gripper_position=float(gripper_pos),
            timestamp=time_module.time(),
            temp_mos=temp_mos,
            temp_rotor=temp_rotor,
        )

    def get_joint_positions(self) -> np.ndarray:
        """
        Get current joint positions.

        Raises:
            MotorCommunicationError: If motor communication fails
        """
        if not self.is_connected:
            raise MotorCommunicationError("Robot not connected")

        try:
            positions = np.array(self._robot.get_joint_pos())
            self._record_motor_success()
            return positions
        except Exception as e:
            self._record_motor_error(e)
            raise MotorCommunicationError(
                f"Failed to read joint positions on {self.can_channel}: {e}"
            ) from e

    def command_joint_positions(self, positions: np.ndarray) -> None:
        """
        Command joint positions.

        Args:
            positions: Array of joint positions in radians

        Raises:
            MotorCommunicationError: If motor communication fails
        """
        if not self.is_connected:
            raise MotorCommunicationError("Robot not connected")

        try:
            self._robot.command_joint_pos(positions)
            self._record_motor_success()
        except Exception as e:
            self._record_motor_error(e)
            raise MotorCommunicationError(
                f"Failed to command joint positions on {self.can_channel}: {e}"
            ) from e

    def release_position_hold(self) -> None:
        """
        Release active position control, returning to gravity-comp-only mode.

        Zeros PD commands so only gravity compensation torques are applied.
        Used after homing a teaching arm so the operator can freely move it.
        """
        if not self.is_connected:
            return
        try:
            from i2rt.robots.motor_chain_robot import JointCommands
            with self._robot._command_lock:
                self._robot._commands = JointCommands.init_all_zero(len(self._robot.motor_chain))
        except Exception as e:
            print(f"[RobotInterface] Warning: could not release position hold: {e}")

    def get_trigger_position(self) -> Optional[float]:
        """
        Get trigger position from teaching handle encoder.

        Returns:
            Trigger position (0-1) or None if no teaching handle configured

        Raises:
            EncoderCommunicationError: If teaching handle communication fails
        """
        if not self.is_connected:
            return None

        # No teaching handle configured
        if self.gripper_type == GripperType.NO_GRIPPER:
            return None

        try:
            states = self._robot.motor_chain.same_bus_device_states
            if states and len(states) > 0:
                # SDK gripper convention: 0.0 = closed, 1.0 = open
                # We want: squeeze trigger → close gripper (0.0), release → open (1.0)
                # Raw encoder goes UP when squeezed, but doesn't reach 1.0
                # Scale raw value to full 0.0-1.0 range, then invert
                raw = states[0].position
                self._record_encoder_success()

                # Scale raw to 0.0-1.0 based on measured trigger range
                released, squeezed = self.TRIGGER_RANGE
                scaled = (raw - released) / (squeezed - released)
                scaled = np.clip(scaled, 0.0, 1.0)

                # Invert: squeeze → 1.0 → 0.0 (closed), release → 0.0 → 1.0 (open)
                value = 1.0 - scaled

                # Apply exponential moving average smoothing to reduce jitter
                if self._smoothed_trigger is None:
                    self._smoothed_trigger = value
                else:
                    alpha = self.TRIGGER_SMOOTHING
                    self._smoothed_trigger = alpha * self._smoothed_trigger + (1 - alpha) * value

                return self._smoothed_trigger
            else:
                # States is None or empty - encoder not responding
                error = EncoderCommunicationError(
                    f"Teaching handle not responding on {self.can_channel} (no data)"
                )
                self._record_encoder_error(error)
                raise error
        except EncoderCommunicationError:
            raise  # Re-raise our own exceptions
        except Exception as e:
            self._record_encoder_error(e)
            raise EncoderCommunicationError(
                f"Teaching handle communication failed on {self.can_channel}: {e}",
                encoder_id=0x50E,
            ) from e

    def get_button_states(self) -> Optional[ButtonState]:
        """
        Get button states from teaching handle.

        Returns:
            ButtonState or None if no teaching handle configured

        Raises:
            EncoderCommunicationError: If teaching handle communication fails
        """
        if not self.is_connected:
            return None

        # No teaching handle configured
        if self.gripper_type == GripperType.NO_GRIPPER:
            return None

        try:
            states = self._robot.motor_chain.same_bus_device_states
            if states and len(states) > 0:
                io_inputs = states[0].io_inputs
                if io_inputs and len(io_inputs) >= 2:
                    self._record_encoder_success()
                    return ButtonState(
                        yellow_button=bool(io_inputs[1]),  # Btn1 in docs is io_inputs[1]
                        white_button=bool(io_inputs[0]),   # Btn2 in docs is io_inputs[0]
                    )
            # States is None, empty, or no io_inputs
            error = EncoderCommunicationError(
                f"Teaching handle buttons not available on {self.can_channel}"
            )
            self._record_encoder_error(error)
            raise error
        except EncoderCommunicationError:
            raise
        except Exception as e:
            self._record_encoder_error(e)
            raise EncoderCommunicationError(
                f"Teaching handle communication failed on {self.can_channel}: {e}",
                encoder_id=0x50E,
            ) from e

    def get_trigger_position_safe(self) -> Optional[float]:
        """
        Get trigger position, returning None on error instead of raising.

        Use this for non-critical reads where you want to continue on failure.
        Errors are still tracked in error_stats.
        """
        try:
            return self.get_trigger_position()
        except EncoderCommunicationError:
            return None

    def get_button_states_safe(self) -> Optional[ButtonState]:
        """
        Get button states, returning None on error instead of raising.

        Use this for non-critical reads where you want to continue on failure.
        Errors are still tracked in error_stats.
        """
        try:
            return self.get_button_states()
        except EncoderCommunicationError:
            return None

    def move_to_position(
        self,
        target: np.ndarray,
        duration: float = 3.0,
        rate: float = 60.0,
    ) -> bool:
        """
        Smoothly move to a target position.
        
        Args:
            target: Target joint positions
            duration: Time to reach target (seconds)
            rate: Control rate (Hz)
            
        Returns:
            True if position reached successfully
        """
        if not self.is_connected:
            return False
        
        import time
        
        start = self.get_joint_positions()
        steps = int(duration * rate)
        dt = 1.0 / rate
        
        for i in range(steps + 1):
            t = i / steps
            # Smooth easing (ease in-out)
            t_smooth = t * t * (3 - 2 * t)
            
            pos = start + t_smooth * (target - start)
            self.command_joint_positions(pos)
            time.sleep(dt)
        
        return True

    def __del__(self):
        """Cleanup on destruction."""
        self.disconnect()