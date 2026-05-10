"""Arrow schemas for DORA dataflow."""
import pyarrow as pa

# Joint state schema (replaces sensor_msgs/JointState)
JOINT_STATE_SCHEMA = pa.schema([
    ("timestamp_ns", pa.int64()),
    ("position", pa.list_(pa.float64(), 7)),    # 7 joints
    ("velocity", pa.list_(pa.float64(), 7)),
    ("effort", pa.list_(pa.float64(), 7)),
])

# Gripper state schema
GRIPPER_STATE_SCHEMA = pa.schema([
    ("timestamp_ns", pa.int64()),
    ("trigger_position", pa.float64()),   # 0.0 = released, 1.0 = pressed
    ("gripper_command", pa.float64()),    # Mapped position
])

# Button state schema
BUTTON_STATE_SCHEMA = pa.schema([
    ("timestamp_ns", pa.int64()),
    ("yellow_button", pa.bool_()),
    ("white_button", pa.bool_()),
])

# Camera frame schema (metadata only - pixels via shared memory)
CAMERA_FRAME_SCHEMA = pa.schema([
    ("timestamp_ns", pa.int64()),
    ("width", pa.int32()),
    ("height", pa.int32()),
    ("encoding", pa.string()),  # "bgr8", "rgb8", "jpeg"
    ("data", pa.large_binary()),  # JPEG or raw pixels
])

# Safety status schema
SAFETY_STATUS_SCHEMA = pa.schema([
    ("timestamp_ns", pa.int64()),
    ("is_safe", pa.bool_()),
    ("tracking_error", pa.float64()),
    ("watchdog_ok", pa.bool_()),
    ("error_message", pa.string()),
])

# Recording status schema
RECORDING_STATUS_SCHEMA = pa.schema([
    ("is_recording", pa.bool_()),
    ("episode_index", pa.int64()),
    ("frame_count", pa.int64()),
    ("duration_secs", pa.float64()),
    ("dataset_name", pa.string()),
])

# Command schema (for teleop controller output)
COMMAND_SCHEMA = pa.schema([
    ("timestamp_ns", pa.int64()),
    ("position", pa.list_(pa.float64(), 7)),
])

# Camera configuration schema (for dynamic camera setup)
CAMERA_CONFIG_SCHEMA = pa.schema([
    ("name", pa.string()),      # "wrist", "env1", etc.
    ("device", pa.string()),    # "/dev/video0" or "realsense:sdk"
    ("width", pa.int32()),
    ("height", pa.int32()),
    ("fps", pa.int32()),
])

# Control command schema (for recorder_node and teleop control)
CONTROL_COMMAND_SCHEMA = pa.schema([
    ("type", pa.string()),              # "start", "stop", "discard", "enable", "emergency_stop"
    ("dataset_path", pa.string()),      # For start command
    ("task_description", pa.string()),  # For start command
    ("episode_index", pa.int64()),      # For start command
    ("camera_names", pa.list_(pa.string())),  # For start command
    ("enable", pa.bool_()),             # For enable command
])

# GUI status schema (combined status for frontend)
GUI_STATUS_SCHEMA = pa.schema([
    ("timestamp_ns", pa.int64()),
    # Recording status
    ("recording_state", pa.string()),
    ("is_recording", pa.bool_()),
    ("episode_index", pa.int64()),
    ("dataset_path", pa.string()),
    ("frame_count", pa.int64()),
    ("duration_secs", pa.float64()),
    ("memory_mb", pa.float64()),
    ("state_count", pa.int64()),
    ("action_count", pa.int64()),
    ("encoding_progress", pa.float64()),  # nullable
    # Teleop status
    ("teleop_enabled", pa.bool_()),
    ("leader_connected", pa.bool_()),
    ("follower_connected", pa.bool_()),
    ("tracking_error", pa.float64()),
])

# Bimanual joint state schema (14-DOF)
BIMANUAL_JOINT_STATE_SCHEMA = pa.schema([
    ("timestamp_ns", pa.int64()),
    ("position", pa.list_(pa.float64(), 14)),    # 14 joints (7 left + 7 right)
    ("velocity", pa.list_(pa.float64(), 14)),
    ("effort", pa.list_(pa.float64(), 14)),
])

# Bimanual command schema (14-DOF)
BIMANUAL_COMMAND_SCHEMA = pa.schema([
    ("timestamp_ns", pa.int64()),
    ("position", pa.list_(pa.float64(), 14)),
])
