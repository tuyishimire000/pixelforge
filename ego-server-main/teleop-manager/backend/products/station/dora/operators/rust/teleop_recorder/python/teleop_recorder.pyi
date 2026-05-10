"""Type stubs for the teleop_recorder Rust library."""

from typing import List, Optional

class RecordingStatus:
    """Status of an ongoing recording."""

    frame_count: int
    """Total number of video frames captured."""

    duration_secs: float
    """Recording duration in seconds."""

    memory_mb: float
    """Estimated memory usage in megabytes."""

    encoding_progress: Optional[float]
    """Encoding progress (0.0-1.0) during finalize, None otherwise."""

    state_count: int
    """Number of state samples recorded."""

    action_count: int
    """Number of action samples recorded."""


class EpisodeMetadata:
    """Metadata for a completed episode."""

    episode_index: int
    """Index of this episode in the dataset."""

    frame_count: int
    """Total number of frames in the episode."""

    duration_secs: float
    """Duration of the episode in seconds."""

    task: str
    """Task description for this episode."""

    timestamp: str
    """ISO 8601 timestamp when episode was saved."""


class RecordingSession:
    """A recording session that captures video and robot state data."""

    def __init__(
        self,
        dataset_path: str,
        camera_names: List[str],
        fps: int = 30,
        state_dim: int = 7,
        action_dim: int = 7,
        task_description: str = "",
        bimanual: bool = False,
    ) -> None:
        """
        Create a new recording session.

        Args:
            dataset_path: Path to the dataset directory
            camera_names: List of camera names (e.g., ["wrist", "env1", "env2"])
            fps: Video frames per second (typically 30)
            state_dim: Dimension of state vector (7 for single-arm, 14 for bimanual)
            action_dim: Dimension of action vector (7 for single-arm, 14 for bimanual)
            task_description: Description of the task being recorded
            bimanual: Whether this is a bimanual recording (14-DOF)
        """
        ...

    def start_episode(self) -> None:
        """
        Start a new episode recording.

        Raises:
            RuntimeError: If a recording is already in progress
        """
        ...

    def push_frame(
        self, camera_name: str, jpeg_data: bytes, timestamp_ns: int
    ) -> None:
        """
        Push a JPEG-encoded frame for a camera.

        Args:
            camera_name: Name of the camera (must match one from constructor)
            jpeg_data: JPEG-encoded frame data
            timestamp_ns: Timestamp in nanoseconds

        Raises:
            RuntimeError: If no recording in progress
        """
        ...

    def push_frame_raw(
        self,
        camera_name: str,
        bgr_data: bytes,
        width: int,
        height: int,
        timestamp_ns: int,
    ) -> None:
        """
        Push a raw BGR frame for a camera (will be encoded to JPEG).

        Args:
            camera_name: Name of the camera
            bgr_data: Raw BGR24 frame data (height * width * 3 bytes)
            width: Frame width
            height: Frame height
            timestamp_ns: Timestamp in nanoseconds

        Raises:
            RuntimeError: If no recording in progress
        """
        ...

    def push_state(
        self, position: List[float], velocity: List[float], timestamp_ns: int
    ) -> None:
        """
        Push robot state (joint positions and velocities).

        Args:
            position: Joint positions (7 or 14 DOF)
            velocity: Joint velocities (7 or 14 DOF)
            timestamp_ns: Timestamp in nanoseconds

        Raises:
            RuntimeError: If no recording in progress
        """
        ...

    def push_action(self, position: List[float], timestamp_ns: int) -> None:
        """
        Push action command.

        Args:
            position: Commanded joint positions (7 or 14 DOF)
            timestamp_ns: Timestamp in nanoseconds

        Raises:
            RuntimeError: If no recording in progress
        """
        ...

    def get_status(self) -> RecordingStatus:
        """
        Get current recording status (non-blocking).

        Returns:
            Current recording status
        """
        ...

    def finalize(self, episode_index: int) -> EpisodeMetadata:
        """
        Finalize the episode - encode videos, write parquet, update metadata.

        Args:
            episode_index: Index of this episode in the dataset

        Returns:
            Metadata for the completed episode

        Raises:
            RuntimeError: If no recording in progress
        """
        ...

    def discard(self) -> None:
        """Discard the current recording without saving."""
        ...

    def is_recording(self) -> bool:
        """Check if a recording is in progress."""
        ...
