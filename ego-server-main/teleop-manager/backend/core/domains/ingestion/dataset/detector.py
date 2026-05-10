"""Dataset format detection — inspects files on disk and returns structured metadata."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class DetectionResult:
    format: str
    episode_count: int = 0
    robot_type: str | None = None
    cameras: list[str] | None = None
    fps: int | None = None
    confidence: float = 0.0


def detect_format(path: Path) -> DetectionResult:
    """Inspect *path* and return the detected dataset format and metadata."""

    # --- Robo-DM (.vla files at top level) ---
    vla_files = list(path.glob("*.vla"))
    if vla_files:
        return DetectionResult(
            format="robodm",
            episode_count=len(vla_files),
            confidence=1.0,
        )

    # --- LeRobot (meta/info.json) ---
    info_path = path / "meta" / "info.json"
    if info_path.exists():
        return _detect_lerobot(path, info_path)

    return DetectionResult(format="unknown", confidence=0.0)


def _detect_lerobot(path: Path, info_path: Path) -> DetectionResult:
    with open(info_path) as f:
        info = json.load(f)

    raw_version = info.get("codebase_version", "")
    normalised = raw_version.replace(".", "_").lstrip("v")
    format_name = f"lerobot_v{normalised}"

    parquet_files = list(path.glob("data/**/*.parquet"))
    episode_count = len(parquet_files)

    cameras: list[str] = []
    videos_dir = path / "videos"
    if videos_dir.is_dir():
        cam_dirs = {mp4.parent for mp4 in videos_dir.rglob("*.mp4")}
        cameras = sorted({d.name for d in cam_dirs})

    fps = info.get("fps")
    if fps is not None:
        fps = int(fps)

    robot_type = info.get("robot_type")

    return DetectionResult(
        format=format_name,
        episode_count=episode_count,
        robot_type=robot_type,
        cameras=cameras or None,
        fps=fps,
        confidence=1.0,
    )
