"""Unit tests for S3 key construction helpers."""
from core.infrastructure.s3_keys import (
    CHUNK_SIZE,
    chunk_dir,
    episode_chunk,
    episode_filename,
    episode_video_suffix,
    parquet_key,
    parquet_path,
    video_dir_prefix,
    video_key,
    video_path,
)


class TestEpisodeChunk:
    def test_first_chunk(self):
        assert episode_chunk(0) == 0
        assert episode_chunk(999) == 0

    def test_second_chunk(self):
        assert episode_chunk(1000) == 1
        assert episode_chunk(1999) == 1

    def test_large_index(self):
        assert episode_chunk(5432) == 5


class TestChunkDir:
    def test_formatting(self):
        assert chunk_dir(0) == "chunk-000"
        assert chunk_dir(999) == "chunk-000"
        assert chunk_dir(1000) == "chunk-001"
        assert chunk_dir(5432) == "chunk-005"


class TestParquetPath:
    def test_relative(self):
        assert parquet_path(0) == "data/chunk-000/episode_000000.parquet"
        assert parquet_path(42) == "data/chunk-000/episode_000042.parquet"

    def test_chunked(self):
        assert parquet_path(1500) == "data/chunk-001/episode_001500.parquet"

    def test_absolute_key(self):
        assert parquet_key("datasets/my-task", 42) == \
            "datasets/my-task/data/chunk-000/episode_000042.parquet"


class TestVideoPath:
    def test_relative(self):
        assert video_path(0, "cam_high") == \
            "videos/chunk-000/observation.images.cam_high/episode_000000.mp4"

    def test_chunked(self):
        assert video_path(1500, "cam_low") == \
            "videos/chunk-001/observation.images.cam_low/episode_001500.mp4"

    def test_absolute_key(self):
        assert video_key("datasets/x", 0, "top") == \
            "datasets/x/videos/chunk-000/observation.images.top/episode_000000.mp4"


class TestVideoDiscoveryHelpers:
    def test_dir_prefix(self):
        assert video_dir_prefix("datasets/x", 0) == \
            "datasets/x/videos/chunk-000/observation.images."
        assert video_dir_prefix("datasets/x", 1500) == \
            "datasets/x/videos/chunk-001/observation.images."

    def test_episode_suffix(self):
        assert episode_video_suffix(42) == "episode_000042.mp4"
