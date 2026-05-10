"""Local LeRobot dataset discovery helpers for standalone annotation runs."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq

logger = logging.getLogger(__name__)


_EPISODE_FILE_TEMPLATE = "episode_{episode_index:06d}.parquet"
_EPISODE_VIDEO_TEMPLATE = "episode_{episode_index:06d}.mp4"


@dataclass(frozen=True)
class EpisodeFiles:
    """Resolved local files for one episode in a LeRobot dataset."""

    dataset_root: Path
    episode_index: int
    chunk_index: int
    parquet_path: Path
    video_paths: dict[str, str]
    fps: float
    frame_count: int
    dataset_info: dict[str, Any] = field(default_factory=dict)
    video_fps: dict[str, float] = field(default_factory=dict)


def resolve_local_episode(
    dataset_root: str | Path,
    *,
    episode_index: int,
    chunk_index: int | None = None,
    fps_override: float | None = None,
) -> EpisodeFiles:
    """Resolve parquet/video paths and metadata for one local LeRobot episode."""
    root = Path(dataset_root).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Dataset root not found: {root}")

    parquet_path = _resolve_parquet_path(
        root,
        episode_index=episode_index,
        chunk_index=chunk_index,
    )
    resolved_chunk = _parse_chunk_index(parquet_path)
    if resolved_chunk is None:
        raise ValueError(
            f"Could not infer chunk index from parquet path: {parquet_path}"
        )

    video_paths = _resolve_video_paths(
        root,
        episode_index=episode_index,
        chunk_index=resolved_chunk,
    )
    if not video_paths:
        raise FileNotFoundError(
            "No episode videos found. Expected paths like "
            f"`videos/chunk-{resolved_chunk:03d}/observation.images.<camera>/"
            f"{_EPISODE_VIDEO_TEMPLATE.format(episode_index=episode_index)}`"
        )

    frame_count = int(pq.ParquetFile(parquet_path).metadata.num_rows)
    dataset_info = load_dataset_info(root)
    fps = _resolve_fps(
        parquet_path=parquet_path,
        dataset_info=dataset_info,
        fps_override=fps_override,
    )

    video_fps_map = _resolve_video_fps(dataset_info, video_paths, fps)
    for cam_name, vfps in video_fps_map.items():
        if vfps != fps:
            logger.warning(
                "FPS mismatch for %s: data_fps=%.1f, video_fps=%.1f (ratio=%.2fx)",
                cam_name, fps, vfps, vfps / fps,
            )

    return EpisodeFiles(
        dataset_root=root,
        episode_index=episode_index,
        chunk_index=resolved_chunk,
        parquet_path=parquet_path,
        video_paths=video_paths,
        fps=fps,
        frame_count=frame_count,
        dataset_info=dataset_info,
        video_fps=video_fps_map,
    )


def load_dataset_info(dataset_root: str | Path) -> dict[str, Any]:
    """Load LeRobot `meta/info.json` when present."""
    root = Path(dataset_root).expanduser().resolve()
    info_path = root / "meta" / "info.json"
    if not info_path.exists():
        return {}
    try:
        data = json.loads(info_path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Failed to parse %s: %s", info_path, exc)
        return {}
    return data if isinstance(data, dict) else {}


def build_task_context(
    dataset_root: str | Path,
    *,
    context_file: str | Path | None = None,
    description: str | None = None,
    objects: list[str] | None = None,
    vocabulary_labels: list[str] | None = None,
) -> dict[str, Any]:
    """Build task context for prompt construction."""
    info = load_dataset_info(dataset_root)

    inferred_task = _read_task_name(dataset_root)
    if not inferred_task:
        inferred_task = str(info.get("task") or "").strip()

    context: dict[str, Any] = {
        "name": inferred_task or "",
        "description": inferred_task or "",
        "objects": [],
        "vocabulary_labels": [],
        "expected_action_sequence": [],
        "setup_notes": "",
    }

    if context_file:
        path = Path(context_file).expanduser().resolve()
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"Task context file must contain a JSON object: {path}")
        context["name"] = str(payload.get("name", context["name"])).strip()
        context["description"] = str(payload.get("description", context["description"])).strip()
        context["objects"] = _normalize_list(payload.get("objects"))
        context["vocabulary_labels"] = _normalize_list(
            payload.get("vocabulary_labels", payload.get("vocabulary"))
        )
        context["expected_action_sequence"] = _normalize_list(
            payload.get("expected_action_sequence")
        )
        context["setup_notes"] = str(payload.get("setup_notes", "")).strip()

    if description is not None:
        context["description"] = str(description).strip()
    if objects is not None:
        context["objects"] = [x for x in _normalize_list(objects) if x]
    if vocabulary_labels is not None:
        context["vocabulary_labels"] = [
            x for x in _normalize_list(vocabulary_labels) if x
        ]

    context["objects"] = _dedupe_keep_order(
        [o.replace("_", " ") for o in context["objects"]]
    )
    context["vocabulary_labels"] = _dedupe_keep_order(
        [v.replace("_", " ") for v in context["vocabulary_labels"]]
    )
    context["expected_action_sequence"] = _dedupe_keep_order(
        _normalize_list(context.get("expected_action_sequence"))
    )
    context["setup_notes"] = str(context.get("setup_notes") or "").strip()
    return context


def parse_csv_list(value: str | None) -> list[str]:
    """Parse comma-separated CLI values into a trimmed list."""
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def _resolve_video_fps(
    dataset_info: dict[str, Any],
    video_paths: dict[str, str],
    data_fps: float,
) -> dict[str, float]:
    """Extract per-camera video FPS from info.json features, with PyAV fallback."""
    result: dict[str, float] = {}
    features = dataset_info.get("features") or {}

    for cam_name in video_paths:
        cam_features = features.get(cam_name) or {}
        # fractal/droid style: features[cam]["info"]["video.fps"]
        info_block = cam_features.get("info") or {}
        vfps = info_block.get("video.fps")
        if vfps is None:
            # aloha style: features[cam]["video_info"]["video.fps"]
            video_info_block = cam_features.get("video_info") or {}
            vfps = video_info_block.get("video.fps")
        if vfps is not None:
            try:
                val = float(vfps)
                if val > 0:
                    result[cam_name] = val
                    continue
            except (TypeError, ValueError):
                pass

        # PyAV fallback
        probed = _probe_video_fps(video_paths[cam_name])
        if probed is not None:
            result[cam_name] = probed
        else:
            result[cam_name] = data_fps

    return result


def _probe_video_fps(video_path: str) -> float | None:
    """Probe actual video FPS via PyAV. Returns None on failure."""
    try:
        import av
        with av.open(video_path) as container:
            rate = container.streams.video[0].average_rate
            if rate and rate.denominator != 0 and float(rate) > 0:
                return float(rate)
    except Exception:
        pass
    return None


def remap_data_to_video_frames(
    data_frame_indices: list[int],
    data_fps: float,
    video_fps: float,
    video_frame_count: int | None = None,
) -> list[int]:
    """Map data-space frame indices to video-space frame indices.

    When data_fps == video_fps, returns the input unchanged.
    Otherwise: video_frame = round(data_frame * video_fps / data_fps),
    clamped to [0, video_frame_count - 1] when video_frame_count is known.
    """
    if data_fps <= 0 or video_fps <= 0:
        return data_frame_indices
    if data_fps == video_fps:
        return data_frame_indices
    ratio = video_fps / data_fps
    remapped = [round(fi * ratio) for fi in data_frame_indices]
    if video_frame_count is not None and video_frame_count > 0:
        cap = video_frame_count - 1
        remapped = [min(fi, cap) for fi in remapped]
    return remapped


def _resolve_parquet_path(
    dataset_root: Path,
    *,
    episode_index: int,
    chunk_index: int | None,
) -> Path:
    episode_file = _EPISODE_FILE_TEMPLATE.format(episode_index=episode_index)
    if chunk_index is not None:
        candidate = (
            dataset_root / "data" / f"chunk-{chunk_index:03d}" / episode_file
        )
        if not candidate.exists():
            raise FileNotFoundError(f"Parquet not found: {candidate}")
        return candidate

    matches = sorted((dataset_root / "data").glob(f"chunk-*/{episode_file}"))
    if not matches:
        raise FileNotFoundError(
            f"Parquet not found for episode {episode_index}: "
            f"{dataset_root / 'data' / 'chunk-*' / episode_file}"
        )
    if len(matches) > 1:
        logger.warning(
            "Multiple parquet matches for episode %d; using first: %s",
            episode_index,
            matches[0],
        )
    return matches[0]


def _resolve_video_paths(
    dataset_root: Path,
    *,
    episode_index: int,
    chunk_index: int,
) -> dict[str, str]:
    episode_file = _EPISODE_VIDEO_TEMPLATE.format(episode_index=episode_index)
    videos_root = dataset_root / "videos" / f"chunk-{chunk_index:03d}"

    resolved: dict[str, str] = {}
    for mp4 in sorted(videos_root.glob(f"observation.images.*/{episode_file}")):
        camera_name = mp4.parent.name
        resolved[camera_name] = str(mp4)

    # Backward-compatible fallback for old nested layout:
    # videos/chunk-NNN/observation/images/<cam>/episode_XXXXXX.mp4
    for mp4 in sorted(videos_root.glob(f"observation/images/*/{episode_file}")):
        camera_suffix = mp4.parent.name
        camera_name = f"observation.images.{camera_suffix}"
        resolved.setdefault(camera_name, str(mp4))

    return resolved


def _parse_chunk_index(path: Path) -> int | None:
    match = re.search(r"chunk-(\d{3})", str(path))
    if not match:
        return None
    return int(match.group(1))


def _resolve_fps(
    *,
    parquet_path: Path,
    dataset_info: dict[str, Any],
    fps_override: float | None,
) -> float:
    if fps_override is not None and fps_override > 0:
        return float(fps_override)

    info_fps = dataset_info.get("fps")
    try:
        if info_fps is not None and float(info_fps) > 0:
            return float(info_fps)
    except (TypeError, ValueError):
        pass

    # Fallback: infer from timestamp column when available.
    try:
        table = pq.read_table(parquet_path, columns=["timestamp"])
        if table.num_rows >= 2:
            ts = np.asarray([row.as_py() for row in table.column("timestamp")], dtype=float)
            diffs = np.diff(ts)
            diffs = diffs[diffs > 0]
            if diffs.size > 0:
                median_dt = float(np.median(diffs))
                if median_dt > 0:
                    return 1.0 / median_dt
    except Exception:
        pass

    return 30.0


def _read_task_name(dataset_root: str | Path) -> str:
    path = Path(dataset_root).expanduser().resolve() / "meta" / "tasks.jsonl"
    if not path.exists():
        return ""
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                task = str(obj.get("task") or "").strip()
                if task:
                    return task
    except Exception as exc:
        logger.warning("Failed to parse tasks metadata %s: %s", path, exc)
    return ""


def _normalize_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return parse_csv_list(value)
    if isinstance(value, (list, tuple, set)):
        out: list[str] = []
        for item in value:
            text = str(item).strip()
            if text:
                out.append(text)
        return out
    return [str(value).strip()] if str(value).strip() else []


def _dedupe_keep_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out
