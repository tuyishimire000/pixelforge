"""Tests for dataset aggregation service — unit tests using mocked S3."""
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from core.workflows.dataset_aggregation import (
    EpisodeMapping,
    _cache_episode_stats,
    _download_info_json,
    _extract_camera_names,
    _process_parquet,
    _rewrite_video_struct_paths_vectorized,
    _server_side_copy_videos,
    _parallel_upload_directory,
    _slugify,
    _write_episodes_jsonl,
    _write_episodes_stats_jsonl,
    _write_info_json,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_test_table(num_rows: int = 10, episode_index: int = 0) -> pa.Table:
    """Create a minimal LeRobot-style parquet table."""
    return pa.table({
        "index": pa.array(range(num_rows), type=pa.int64()),
        "episode_index": pa.array([episode_index] * num_rows, type=pa.int64()),
        "task_index": pa.array([0] * num_rows, type=pa.int64()),
        "observation.images.cam_left": pa.StructArray.from_arrays(
            [
                pa.array(
                    [f"videos/chunk-000/observation.images.cam_left/episode_{episode_index:06d}.mp4"]
                    * num_rows,
                    type=pa.string(),
                ),
                pa.array([i * 0.1 for i in range(num_rows)], type=pa.float64()),
            ],
            names=["path", "timestamp"],
        ),
        "action": pa.array([[0.1, 0.2]] * num_rows, type=pa.list_(pa.float32())),
    })


def _table_to_bytes(table: pa.Table) -> bytes:
    buf = io.BytesIO()
    pq.write_table(table, buf)
    return buf.getvalue()


def _make_mapping(
    src_prefix: str = "collections/test-coll",
    src_idx: int = 0,
    new_idx: int = 0,
    frame_count: int = 10,
    cumulative_offset: int = 0,
) -> EpisodeMapping:
    return EpisodeMapping(
        episode_id=f"ep-{src_prefix}-{src_idx}",
        source_collection_id="coll-1",
        source_s3_prefix=src_prefix,
        source_episode_index=src_idx,
        new_episode_index=new_idx,
        frame_count=frame_count,
        duration_secs=5.0,
        cumulative_frame_offset=cumulative_offset,
    )


def _mock_s3_get(bucket, key_to_data):
    """Create a mock S3 client that returns data for specific keys."""
    s3 = MagicMock()

    def get_object(Bucket, Key):
        if Key in key_to_data:
            body = MagicMock()
            body.read.return_value = key_to_data[Key]
            return {"Body": body}
        raise s3.exceptions.NoSuchKey({}, "NoSuchKey")

    s3.get_object = MagicMock(side_effect=get_object)
    # Mock exceptions
    s3.exceptions = MagicMock()
    s3.exceptions.NoSuchKey = type("NoSuchKey", (Exception,), {})
    return s3


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestRewriteVideoStructPaths:
    def test_rewrites_episode_index_and_chunk(self):
        table = _make_test_table(5, episode_index=3)
        result = _rewrite_video_struct_paths_vectorized(table, "observation.images.cam_left", 7)

        paths = result.column("observation.images.cam_left")
        for i in range(5):
            struct = paths[i].as_py()
            assert "episode_000007" in struct["path"]
            assert "chunk-000" in struct["path"]

    def test_preserves_timestamp(self):
        table = _make_test_table(3, episode_index=0)
        result = _rewrite_video_struct_paths_vectorized(table, "observation.images.cam_left", 5)

        paths = result.column("observation.images.cam_left")
        for i in range(3):
            struct = paths[i].as_py()
            assert struct["timestamp"] == pytest.approx(i * 0.1)

    def test_non_struct_column_unchanged(self):
        table = pa.table({"action": pa.array([1, 2, 3])})
        result = _rewrite_video_struct_paths_vectorized(table, "action", 5)
        assert result.equals(table)


class TestProcessParquet:
    def test_reindexes_columns(self):
        table = _make_test_table(10, episode_index=5)
        parquet_bytes = _table_to_bytes(table)

        mapping = _make_mapping(src_idx=5, new_idx=2, frame_count=10, cumulative_offset=100)

        s3 = _mock_s3_get("test-bucket", {
            "collections/test-coll/data/chunk-000/episode_000005.parquet": parquet_bytes,
        })

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            (tmp / "data" / "chunk-000").mkdir(parents=True)
            (tmp / "videos" / "chunk-000" / "observation.images.cam_left").mkdir(parents=True)

            _process_parquet(s3, "test-bucket", tmp, mapping, ["cam_left"])

            out_path = tmp / "data" / "chunk-000" / "episode_000002.parquet"
            assert out_path.exists()

            result = pq.read_table(str(out_path))
            assert result.column("episode_index")[0].as_py() == 2
            assert result.column("task_index")[0].as_py() == 0
            assert result.column("index")[0].as_py() == 100
            assert result.column("index")[9].as_py() == 109


class TestCacheEpisodeStats:
    def test_caches_per_collection(self):
        stats_lines = "\n".join([
            json.dumps({"episode_index": 0, "mean_jerk": 1.5}),
            json.dumps({"episode_index": 1, "mean_jerk": 2.0}),
            json.dumps({"episode_index": 2, "mean_jerk": 0.5}),
        ])

        mappings = [
            _make_mapping(src_prefix="coll/a", src_idx=0),
            _make_mapping(src_prefix="coll/a", src_idx=1),
            _make_mapping(src_prefix="coll/a", src_idx=2),
            _make_mapping(src_prefix="coll/b", src_idx=0),
        ]

        s3 = _mock_s3_get("bucket", {
            "coll/a/meta/episodes_stats.jsonl": stats_lines.encode(),
            "coll/b/meta/episodes_stats.jsonl": json.dumps({"episode_index": 0, "mean_jerk": 3.0}).encode(),
        })

        cache = _cache_episode_stats(s3, "bucket", mappings)

        # Should have downloaded only 2 files (2 unique prefixes)
        assert s3.get_object.call_count == 2
        assert len(cache) == 4  # 3 from coll/a + 1 from coll/b
        assert cache[("coll/a", 1)]["mean_jerk"] == 2.0
        assert cache[("coll/b", 0)]["mean_jerk"] == 3.0


class TestServerSideCopyVideos:
    def test_parallel_copy(self):
        s3 = MagicMock()
        s3.head_object.return_value = {"ContentLength": 1024}
        s3.copy_object.return_value = {}

        mappings = [
            _make_mapping(src_idx=0, new_idx=0),
            _make_mapping(src_idx=1, new_idx=1),
        ]

        total = _server_side_copy_videos(s3, "bucket", "datasets/test", mappings, ["cam_left"])

        assert s3.copy_object.call_count == 2
        assert total == 2048  # 2 × 1024


class TestMetadataWriters:
    def test_episodes_jsonl(self):
        mappings = [
            _make_mapping(new_idx=0, frame_count=10),
            _make_mapping(new_idx=1, frame_count=20),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            (tmp / "meta").mkdir()
            _write_episodes_jsonl(tmp, mappings)

            content = (tmp / "meta" / "episodes.jsonl").read_text()
            lines = [json.loads(l) for l in content.strip().split("\n")]
            assert len(lines) == 2
            assert lines[0]["episode_index"] == 0
            assert lines[0]["length"] == 10
            assert lines[1]["episode_index"] == 1
            assert lines[1]["length"] == 20

    def test_info_json(self):
        mappings = [
            _make_mapping(new_idx=0, frame_count=100),
            _make_mapping(new_idx=1, frame_count=200),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            (tmp / "meta").mkdir()
            _write_info_json(tmp, {"fps": 30}, mappings, "pick_towel", ["cam_left", "cam_right"])

            info = json.loads((tmp / "meta" / "info.json").read_text())
            assert info["total_episodes"] == 2
            assert info["total_frames"] == 300
            assert info["total_videos"] == 4  # 2 episodes × 2 cameras
            assert info["task"] == "pick_towel"
            assert info["fps"] == 30


class TestParallelUploadDirectory:
    def test_excludes_prefix(self):
        s3 = MagicMock()
        s3.upload_file = MagicMock()

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            (tmp / "data").mkdir()
            (tmp / "videos").mkdir()
            (tmp / "meta").mkdir()
            (tmp / "data" / "test.parquet").write_bytes(b"parquet")
            (tmp / "videos" / "test.mp4").write_bytes(b"video")
            (tmp / "meta" / "info.json").write_bytes(b"info")

            total = _parallel_upload_directory(s3, "bucket", "prefix", tmp, exclude_prefix="videos")

            # Should upload data + meta, NOT videos
            uploaded_keys = [call[0][2] for call in s3.upload_file.call_args_list]
            assert any("data" in k for k in uploaded_keys)
            assert any("meta" in k for k in uploaded_keys)
            assert not any("videos" in k for k in uploaded_keys)


# ---------------------------------------------------------------------------
# Gap function tests (Task 2 additions)
# ---------------------------------------------------------------------------


class TestSlugify:
    def test_basic_slugification(self):
        assert _slugify("Pick & Place Task") == "pick-place-task"

    def test_truncation_at_60(self):
        result = _slugify("a" * 100)
        assert len(result) <= 60

    def test_whitespace_and_underscores(self):
        assert _slugify("my_task name") == "my-task-name"

    def test_empty_string(self):
        result = _slugify("")
        assert isinstance(result, str)
        assert len(result) <= 60

    def test_unicode_characters(self):
        result = _slugify("Aufgabe fur Roboter")
        assert result.isascii() or all(c in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in result)
        assert "aufgabe" in result

    def test_strips_leading_trailing_hyphens(self):
        result = _slugify("  hello world  ")
        assert not result.startswith("-")
        assert not result.endswith("-")


class TestDownloadInfoJson:
    def test_returns_parsed_json(self):
        data = {"fps": 30, "robot_type": "single_arm"}
        body = MagicMock()
        body.read.return_value = json.dumps(data).encode()
        s3 = MagicMock()
        s3.get_object.return_value = {"Body": body}

        result = _download_info_json(s3, "bucket", "collections/test")
        assert result == data

    def test_missing_file_returns_empty_dict(self):
        s3 = MagicMock()
        s3.get_object.side_effect = Exception("not found")

        result = _download_info_json(s3, "bucket", "collections/test")
        assert result == {}

    def test_reads_from_correct_key(self):
        body = MagicMock()
        body.read.return_value = b"{}"
        s3 = MagicMock()
        s3.get_object.return_value = {"Body": body}

        _download_info_json(s3, "my-bucket", "datasets/pick-towel")
        s3.get_object.assert_called_once_with(
            Bucket="my-bucket", Key="datasets/pick-towel/meta/info.json"
        )


class TestExtractCameraNames:
    def _mock_paginator(self, s3, keys):
        """Set up a mock paginator returning objects with given keys."""
        paginator = MagicMock()
        paginator.paginate.return_value = [
            {"Contents": [{"Key": k} for k in keys]}
        ]
        s3.get_paginator.return_value = paginator
        return s3

    def test_extracts_from_video_paths(self):
        s3 = MagicMock()
        keys = [
            "prefix/videos/chunk-000/observation.images.cam_left/episode_000000.mp4",
        ]
        self._mock_paginator(s3, keys)

        result = _extract_camera_names(s3, "bucket", "prefix", 0)
        assert result == ["cam_left"]

    def test_multiple_cameras(self):
        s3 = MagicMock()
        keys = [
            "prefix/videos/chunk-000/observation.images.cam_left/episode_000000.mp4",
            "prefix/videos/chunk-000/observation.images.cam_right/episode_000000.mp4",
            "prefix/videos/chunk-000/observation.images.cam_env/episode_000000.mp4",
        ]
        self._mock_paginator(s3, keys)

        result = _extract_camera_names(s3, "bucket", "prefix", 0)
        assert result == ["cam_env", "cam_left", "cam_right"]  # sorted

    def test_no_videos_returns_empty(self):
        s3 = MagicMock()
        paginator = MagicMock()
        paginator.paginate.return_value = [{"Contents": []}]
        s3.get_paginator.return_value = paginator

        result = _extract_camera_names(s3, "bucket", "prefix", 0)
        assert result == []

    def test_paginator_failure_returns_empty(self):
        s3 = MagicMock()
        paginator = MagicMock()
        paginator.paginate.side_effect = Exception("network error")
        s3.get_paginator.return_value = paginator

        result = _extract_camera_names(s3, "bucket", "prefix", 0)
        assert result == []


class TestWriteEpisodesStatsJsonl:
    def test_writes_jsonl_file(self):
        mappings = [
            _make_mapping(src_prefix="coll/a", src_idx=5, new_idx=0, frame_count=100),
            _make_mapping(src_prefix="coll/a", src_idx=10, new_idx=1, frame_count=200),
        ]
        stats_cache = {
            ("coll/a", 5): {"episode_index": 5, "mean_jerk": 1.5, "duration_secs": 3.0},
            ("coll/a", 10): {"episode_index": 10, "mean_jerk": 2.0, "duration_secs": 4.0},
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            (tmp / "meta").mkdir()
            _write_episodes_stats_jsonl(tmp, mappings, stats_cache)

            content = (tmp / "meta" / "episodes_stats.jsonl").read_text()
            lines = [json.loads(line) for line in content.strip().split("\n") if line.strip()]
            assert len(lines) == 2
            for line in lines:
                assert isinstance(line, dict)

    def test_correct_fields_per_line(self):
        mappings = [
            _make_mapping(src_prefix="coll/a", src_idx=5, new_idx=0, frame_count=100),
            _make_mapping(src_prefix="coll/a", src_idx=10, new_idx=1, frame_count=200),
        ]
        stats_cache = {
            ("coll/a", 5): {"episode_index": 5, "mean_jerk": 1.5, "duration_secs": 3.0},
            ("coll/a", 10): {"episode_index": 10, "mean_jerk": 2.0, "duration_secs": 4.0},
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            (tmp / "meta").mkdir()
            _write_episodes_stats_jsonl(tmp, mappings, stats_cache)

            content = (tmp / "meta" / "episodes_stats.jsonl").read_text()
            lines = [json.loads(line) for line in content.strip().split("\n") if line.strip()]

            assert lines[0]["episode_index"] == 0
            assert lines[1]["episode_index"] == 1
            assert lines[0]["mean_jerk"] == 1.5
            assert lines[1]["mean_jerk"] == 2.0

    def test_skips_missing_stats(self):
        mappings = [
            _make_mapping(src_prefix="coll/a", src_idx=5, new_idx=0, frame_count=100),
            _make_mapping(src_prefix="coll/b", src_idx=0, new_idx=1, frame_count=200),
        ]
        # Only first mapping has stats
        stats_cache = {
            ("coll/a", 5): {"episode_index": 5, "mean_jerk": 1.5},
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            (tmp / "meta").mkdir()
            _write_episodes_stats_jsonl(tmp, mappings, stats_cache)

            content = (tmp / "meta" / "episodes_stats.jsonl").read_text()
            lines = [json.loads(line) for line in content.strip().split("\n") if line.strip()]
            assert len(lines) == 1

    def test_does_not_mutate_source_stats(self):
        mappings = [_make_mapping(src_prefix="coll/a", src_idx=5, new_idx=0, frame_count=100)]
        original_stats = {"episode_index": 5, "mean_jerk": 1.5}
        stats_cache = {("coll/a", 5): original_stats}

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            (tmp / "meta").mkdir()
            _write_episodes_stats_jsonl(tmp, mappings, stats_cache)

            assert original_stats["episode_index"] == 5
