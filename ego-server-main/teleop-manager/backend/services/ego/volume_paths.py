"""Deterministic shared volume cache paths for RunPod CPU/GPU jobs.

Standardized paths on /runpod-volume derived from stable IDs only.
Both CPU and GPU endpoints mount the same network volume.
"""

VOLUME_ROOT = "/runpod-volume/ego"


def volume_raw_path(episode_id: str) -> str:
    """Path for cached raw .egorec per episode. Proxy and intervals reuse this."""
    return f"{VOLUME_ROOT}/{episode_id}/raw.egorec"


def volume_segment_path(episode_id: str, segment_id: str) -> str:
    """Path for extracted segment clip. GPU HaMeR reads from here when present."""
    return f"{VOLUME_ROOT}/{episode_id}/segments/{segment_id}/segment.egorec"
