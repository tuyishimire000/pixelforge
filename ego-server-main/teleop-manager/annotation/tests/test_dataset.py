from __future__ import annotations

import json
from pathlib import Path

import pytest

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

from annotator.dataset import (
    build_task_context,
    remap_data_to_video_frames,
    resolve_local_episode,
    _resolve_video_fps,
    _probe_video_fps,
)


def _write_min_episode_parquet(path: Path) -> None:
    table = pa.table(
        {
            "observation.state": pa.array(
                [[0.0] * 7, [0.1] * 7, [0.2] * 7],
                type=pa.list_(pa.float32()),
            ),
            "timestamp": pa.array([0.0, 0.02, 0.04], type=pa.float64()),
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path)


def test_resolve_local_episode_and_task_context(tmp_path: Path) -> None:
    root = tmp_path / "demo-dataset"
    parquet = root / "data" / "chunk-000" / "episode_000000.parquet"
    video = (
        root
        / "videos"
        / "chunk-000"
        / "observation.images.cam_high"
        / "episode_000000.mp4"
    )
    info = root / "meta" / "info.json"
    tasks = root / "meta" / "tasks.jsonl"

    _write_min_episode_parquet(parquet)
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"")
    info.parent.mkdir(parents=True, exist_ok=True)
    info.write_text(json.dumps({"fps": 50, "task": "Fold towel"}), encoding="utf-8")
    tasks.write_text('{"task_index": 0, "task": "Fold towel"}\n', encoding="utf-8")

    episode = resolve_local_episode(root, episode_index=0)
    assert episode.frame_count == 3
    assert episode.fps == 50.0
    assert "observation.images.cam_high" in episode.video_paths
    assert episode.parquet_path.name == "episode_000000.parquet"

    context = build_task_context(root)
    assert context["name"] == "Fold towel"
    assert context["description"] == "Fold towel"


def test_resolve_local_episode_populates_video_fps(tmp_path: Path) -> None:
    """video_fps is populated even when info.json has no per-camera features."""
    root = tmp_path / "ds"
    parquet = root / "data" / "chunk-000" / "episode_000000.parquet"
    video = root / "videos" / "chunk-000" / "observation.images.cam0" / "episode_000000.mp4"
    info = root / "meta" / "info.json"

    _write_min_episode_parquet(parquet)
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"")  # empty stub — _probe_video_fps will fail, fallback to data fps
    info.parent.mkdir(parents=True, exist_ok=True)
    info.write_text(json.dumps({"fps": 10}), encoding="utf-8")

    episode = resolve_local_episode(root, episode_index=0)
    assert episode.video_fps == {"observation.images.cam0": 10.0}


# --- _resolve_video_fps tests ---


def test_resolve_video_fps_from_info_json() -> None:
    """Fractal-style features[cam]["info"]["video.fps"]."""
    dataset_info = {
        "features": {
            "observation.images.cam0": {
                "info": {"video.fps": 30.0},
            },
        }
    }
    video_paths = {"observation.images.cam0": "/fake/cam0.mp4"}
    result = _resolve_video_fps(dataset_info, video_paths, data_fps=3.0)
    assert result == {"observation.images.cam0": 30.0}


def test_resolve_video_fps_from_video_info() -> None:
    """Aloha-style features[cam]["video_info"]["video.fps"]."""
    dataset_info = {
        "features": {
            "observation.images.cam0": {
                "video_info": {"video.fps": 15.0},
            },
        }
    }
    video_paths = {"observation.images.cam0": "/fake/cam0.mp4"}
    result = _resolve_video_fps(dataset_info, video_paths, data_fps=5.0)
    assert result == {"observation.images.cam0": 15.0}


def test_resolve_video_fps_missing_features() -> None:
    """Falls back to data FPS when features are absent."""
    result = _resolve_video_fps({}, {"cam0": "/fake/cam0.mp4"}, data_fps=25.0)
    # _probe_video_fps will fail on a nonexistent file, so fallback to data_fps
    assert result == {"cam0": 25.0}


# --- remap_data_to_video_frames tests ---


def test_remap_identity() -> None:
    """Same FPS returns input unchanged."""
    indices = [0, 5, 10, 100]
    assert remap_data_to_video_frames(indices, 30.0, 30.0) is indices


def test_remap_10x() -> None:
    """data=3, video=30 → frame 10 maps to 100."""
    result = remap_data_to_video_frames([0, 10, 50], 3.0, 30.0)
    assert result == [0, 100, 500]


def test_remap_near_unity_no_tolerance() -> None:
    """29.97 vs 30 at frame 3000 → maps to 2997 (drift handled correctly)."""
    result = remap_data_to_video_frames([3000], 30.0, 29.97)
    # 3000 * 29.97 / 30.0 = 2997.0
    assert result == [2997]


def test_remap_clamps_to_video_length() -> None:
    """Remapped index capped to video_frame_count - 1."""
    result = remap_data_to_video_frames([100], 3.0, 30.0, video_frame_count=500)
    # 100 * 30 / 3 = 1000 → clamped to 499
    assert result == [499]


def test_remap_zero_fps_passthrough() -> None:
    """Zero or negative FPS returns input unchanged."""
    indices = [0, 5, 10]
    assert remap_data_to_video_frames(indices, 0.0, 30.0) is indices
    assert remap_data_to_video_frames(indices, 30.0, 0.0) is indices
    assert remap_data_to_video_frames(indices, -1.0, 30.0) is indices


def test_probe_video_fps_nonexistent_file() -> None:
    """Returns None for nonexistent file."""
    assert _probe_video_fps("/nonexistent/file.mp4") is None
