"""Standalone test runner for dataset aggregation — no pytest dependency."""
import io
import json
import tempfile
import traceback
from pathlib import Path
from unittest.mock import MagicMock

import pyarrow as pa
import pyarrow.parquet as pq

import sys
sys.path.insert(0, "/tmp/teleop-worktrees/aggregation-opt")

from core.workflows.dataset_aggregation import (
    EpisodeMapping,
    _cache_episode_stats,
    _process_parquet,
    _rewrite_video_struct_paths_vectorized,
    _server_side_copy_videos,
    _parallel_upload_directory,
    _write_episodes_jsonl,
    _write_info_json,
    _write_tasks_jsonl,
)


def _make_test_table(num_rows=10, episode_index=0):
    return pa.table({
        "index": pa.array(range(num_rows), type=pa.int64()),
        "episode_index": pa.array([episode_index] * num_rows, type=pa.int64()),
        "task_index": pa.array([0] * num_rows, type=pa.int64()),
        "observation.images.cam_left": pa.StructArray.from_arrays(
            [
                pa.array(
                    [f"videos/chunk-000/observation.images.cam_left/episode_{episode_index:06d}.mp4"] * num_rows,
                    type=pa.string(),
                ),
                pa.array([i * 0.1 for i in range(num_rows)], type=pa.float64()),
            ],
            names=["path", "timestamp"],
        ),
        "action": pa.array([[0.1, 0.2]] * num_rows, type=pa.list_(pa.float32())),
    })


def _table_to_bytes(table):
    buf = io.BytesIO()
    pq.write_table(table, buf)
    return buf.getvalue()


def _make_mapping(src_prefix="collections/test-coll", src_idx=0, new_idx=0, frame_count=10, cumulative_offset=0):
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


def _mock_s3(key_to_data):
    s3 = MagicMock()
    s3.exceptions = MagicMock()
    s3.exceptions.NoSuchKey = type("NoSuchKey", (Exception,), {})

    def get_object(Bucket, Key):
        if Key in key_to_data:
            body = MagicMock()
            body.read.return_value = key_to_data[Key]
            return {"Body": body}
        raise s3.exceptions.NoSuchKey({}, "NoSuchKey")

    s3.get_object = MagicMock(side_effect=get_object)
    return s3


passed = 0
failed = 0


def test(name, fn):
    global passed, failed
    try:
        fn()
        print(f"  ✅ {name}")
        passed += 1
    except Exception as e:
        print(f"  ❌ {name}: {e}")
        traceback.print_exc()
        failed += 1


# ---- Tests ----

def test_rewrite_paths():
    table = _make_test_table(5, episode_index=3)
    result = _rewrite_video_struct_paths_vectorized(table, "observation.images.cam_left", 7)
    for i in range(5):
        s = result.column("observation.images.cam_left")[i].as_py()
        assert "episode_000007" in s["path"], f"Expected episode_000007, got {s['path']}"
        assert "chunk-000" in s["path"]
        assert abs(s["timestamp"] - i * 0.1) < 0.001


def test_process_parquet():
    table = _make_test_table(10, episode_index=5)
    parquet_bytes = _table_to_bytes(table)
    mapping = _make_mapping(src_idx=5, new_idx=2, frame_count=10, cumulative_offset=100)
    s3 = _mock_s3({"collections/test-coll/data/chunk-000/episode_000005.parquet": parquet_bytes})

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        (tmp / "data" / "chunk-000").mkdir(parents=True)
        (tmp / "videos" / "chunk-000" / "observation.images.cam_left").mkdir(parents=True)
        _process_parquet(s3, "test-bucket", tmp, mapping, ["cam_left"])

        out = pq.read_table(str(tmp / "data" / "chunk-000" / "episode_000002.parquet"))
        assert out.column("episode_index")[0].as_py() == 2
        assert out.column("index")[0].as_py() == 100
        assert out.column("index")[9].as_py() == 109


def test_cache_stats():
    stats = "\n".join([
        json.dumps({"episode_index": 0, "jerk": 1.5}),
        json.dumps({"episode_index": 1, "jerk": 2.0}),
    ])
    mappings = [
        _make_mapping(src_prefix="a", src_idx=0),
        _make_mapping(src_prefix="a", src_idx=1),
        _make_mapping(src_prefix="b", src_idx=0),
    ]
    s3 = _mock_s3({
        "a/meta/episodes_stats.jsonl": stats.encode(),
        "b/meta/episodes_stats.jsonl": json.dumps({"episode_index": 0, "jerk": 3.0}).encode(),
    })
    cache = _cache_episode_stats(s3, "bucket", mappings)
    assert s3.get_object.call_count == 2, f"Expected 2 calls, got {s3.get_object.call_count}"
    assert len(cache) == 3
    assert cache[("a", 1)]["jerk"] == 2.0
    assert cache[("b", 0)]["jerk"] == 3.0


def test_server_side_copy():
    s3 = MagicMock()
    s3.head_object.return_value = {"ContentLength": 1024}
    s3.copy_object.return_value = {}
    mappings = [_make_mapping(src_idx=0, new_idx=0), _make_mapping(src_idx=1, new_idx=1)]
    total = _server_side_copy_videos(s3, "bucket", "datasets/t", mappings, ["cam_left"])
    assert s3.copy_object.call_count == 2
    assert total == 2048


def test_upload_excludes_videos():
    s3 = MagicMock()
    s3.upload_file = MagicMock()
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        (tmp / "data").mkdir(); (tmp / "videos").mkdir(); (tmp / "meta").mkdir()
        (tmp / "data" / "t.parquet").write_bytes(b"p")
        (tmp / "videos" / "t.mp4").write_bytes(b"v")
        (tmp / "meta" / "info.json").write_bytes(b"i")
        _parallel_upload_directory(s3, "bucket", "pfx", tmp, exclude_prefix="videos")
        keys = [c[0][2] for c in s3.upload_file.call_args_list]
        assert not any("videos" in k for k in keys), f"Videos should be excluded: {keys}"
        assert any("data" in k for k in keys)


def test_metadata_writers():
    mappings = [_make_mapping(new_idx=0, frame_count=100), _make_mapping(new_idx=1, frame_count=200)]
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        (tmp / "meta").mkdir()
        _write_episodes_jsonl(tmp, mappings)
        _write_info_json(tmp, {"fps": 30}, mappings, "pick", ["cam_left"])
        _write_tasks_jsonl(tmp, "pick")

        eps = [json.loads(l) for l in (tmp / "meta" / "episodes.jsonl").read_text().strip().split("\n")]
        assert len(eps) == 2
        assert eps[0]["length"] == 100

        info = json.loads((tmp / "meta" / "info.json").read_text())
        assert info["total_episodes"] == 2
        assert info["total_frames"] == 300

        tasks = json.loads((tmp / "meta" / "tasks.jsonl").read_text().strip())
        assert tasks["task"] == "pick"


print("\n🧪 Dataset Aggregation Tests\n")
test("rewrite_video_struct_paths (vectorized)", test_rewrite_paths)
test("process_parquet (re-index)", test_process_parquet)
test("cache_episode_stats (per-collection)", test_cache_stats)
test("server_side_copy_videos (parallel)", test_server_side_copy)
test("upload_excludes_videos", test_upload_excludes_videos)
test("metadata_writers", test_metadata_writers)
print(f"\n{'='*40}")
print(f"Results: {passed} passed, {failed} failed")
if failed:
    sys.exit(1)
