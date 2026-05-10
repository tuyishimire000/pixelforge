"""LeRobot v2.1 S3 key construction — single source of truth.

All S3 keys for episodes follow a chunked layout:
  data/chunk-{chunk:03d}/episode_{index:06d}.parquet
  videos/chunk-{chunk:03d}/observation.images.{camera}/episode_{index:06d}.mp4

Chunk = episode_index // 1000 (LeRobot convention for datasets > 1000 episodes).
"""
from __future__ import annotations

CHUNK_SIZE = 1000


def episode_chunk(episode_index: int) -> int:
    """Return the chunk number for an episode index."""
    return episode_index // CHUNK_SIZE


def chunk_dir(episode_index: int) -> str:
    """Return the chunk directory name, e.g. 'chunk-000'."""
    return f"chunk-{episode_chunk(episode_index):03d}"


def episode_filename(episode_index: int) -> str:
    """Return the episode filename stem, e.g. 'episode_000042'."""
    return f"episode_{episode_index:06d}"


# ── Parquet keys ──────────────────────────────────────────────


def parquet_path(episode_index: int) -> str:
    """Relative parquet path (no prefix). E.g. 'data/chunk-000/episode_000042.parquet'."""
    return f"data/{chunk_dir(episode_index)}/{episode_filename(episode_index)}.parquet"


def parquet_key(s3_prefix: str, episode_index: int) -> str:
    """Absolute S3 key for an episode parquet file."""
    return f"{s3_prefix}/{parquet_path(episode_index)}"


# ── Video keys ────────────────────────────────────────────────


def video_path(episode_index: int, camera: str) -> str:
    """Relative video path (no prefix)."""
    return (
        f"videos/{chunk_dir(episode_index)}/"
        f"observation.images.{camera}/{episode_filename(episode_index)}.mp4"
    )


def video_key(s3_prefix: str, episode_index: int, camera: str) -> str:
    """Absolute S3 key for an episode camera video."""
    return f"{s3_prefix}/{video_path(episode_index, camera)}"


def video_dir_prefix(s3_prefix: str, episode_index: int) -> str:
    """S3 prefix for listing all camera videos of an episode's chunk.

    E.g. '{prefix}/videos/chunk-000/observation.images.'
    Used to discover which cameras exist by listing objects under this prefix.
    """
    return f"{s3_prefix}/videos/{chunk_dir(episode_index)}/observation.images."


def episode_video_suffix(episode_index: int) -> str:
    """Filename suffix to match when filtering S3 list results. E.g. 'episode_000042.mp4'."""
    return f"{episode_filename(episode_index)}.mp4"
