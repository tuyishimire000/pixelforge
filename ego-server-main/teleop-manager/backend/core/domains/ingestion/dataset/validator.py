"""Pre- and post-conversion dataset validation."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


@dataclass
class ValidationResult:
    valid: bool = True
    checks: list[Check] = field(default_factory=list)

    @property
    def failed(self) -> list[Check]:
        return [c for c in self.checks if not c.passed]

    def add(self, name: str, passed: bool, detail: str = "") -> None:
        self.checks.append(Check(name=name, passed=passed, detail=detail))
        if not passed:
            self.valid = False


# ---------------------------------------------------------------------------
# Pre-conversion: validate a LeRobot source dataset
# ---------------------------------------------------------------------------

def validate_lerobot(path: Path) -> ValidationResult:
    vr = ValidationResult()

    info_path = path / "meta" / "info.json"
    vr.add("info_json_exists", info_path.exists(), str(info_path))
    if not info_path.exists():
        return vr

    try:
        with open(info_path) as f:
            info = json.load(f)
        vr.add("info_json_valid", True)
    except (json.JSONDecodeError, OSError) as exc:
        vr.add("info_json_valid", False, str(exc))
        return vr

    for field_name in ("codebase_version", "fps", "robot_type"):
        vr.add(
            f"info_has_{field_name}",
            field_name in info,
            f"{'present' if field_name in info else 'missing'}",
        )

    version = info.get("codebase_version", "")
    valid_versions = {"v2.0", "v2.1", "v3.0", "2.0", "2.1", "3.0"}
    vr.add(
        "codebase_version_supported",
        version in valid_versions,
        f"got {version!r}",
    )

    fps_val = info.get("fps")
    vr.add("fps_positive", isinstance(fps_val, (int, float)) and fps_val > 0, f"fps={fps_val}")

    data_dir = path / "data"
    parquet_files = sorted(data_dir.glob("**/*.parquet")) if data_dir.is_dir() else []
    vr.add("data_has_parquets", len(parquet_files) > 0, f"{len(parquet_files)} files")

    for pf in parquet_files:
        try:
            import pyarrow.parquet as pq  # type: ignore[import-untyped]

            table = pq.read_table(pf)
            cols = set(table.column_names)
            vr.add(
                f"parquet_readable:{pf.name}",
                True,
                f"{table.num_rows} rows",
            )
            for req_col in ("action", "timestamp"):
                has_exact = req_col in cols
                has_prefixed = any(c.startswith(f"{req_col}.") for c in cols)
                vr.add(
                    f"parquet_has_{req_col}:{pf.name}",
                    has_exact or has_prefixed,
                    f"columns: {sorted(cols)}" if not (has_exact or has_prefixed) else "ok",
                )
            vr.add(
                f"parquet_not_empty:{pf.name}",
                table.num_rows > 0,
                f"{table.num_rows} rows",
            )
        except Exception as exc:
            vr.add(f"parquet_readable:{pf.name}", False, str(exc))

    videos_dir = path / "videos"
    mp4_files = list(videos_dir.glob("**/*.mp4")) if videos_dir.is_dir() else []
    vr.add("videos_have_mp4s", len(mp4_files) > 0, f"{len(mp4_files)} files")

    if videos_dir.is_dir():
        camera_dirs: list[Path] = []
        for candidate in videos_dir.rglob("*.mp4"):
            camera_dirs.append(candidate.parent)
        unique_cam_dirs = sorted({d for d in camera_dirs})
        for cam_dir in unique_cam_dirs:
            cam_name = cam_dir.name
            cam_mp4s = list(cam_dir.glob("*.mp4"))
            vr.add(
                f"camera_episode_count:{cam_name}",
                len(cam_mp4s) == len(parquet_files),
                f"mp4={len(cam_mp4s)} vs parquet={len(parquet_files)}",
            )

    episodes_jsonl = path / "meta" / "episodes.jsonl"
    if episodes_jsonl.exists():
        line_count = sum(1 for _ in open(episodes_jsonl))
        vr.add(
            "episodes_jsonl_count",
            line_count == len(parquet_files),
            f"jsonl_lines={line_count} vs parquets={len(parquet_files)}",
        )

    return vr


# ---------------------------------------------------------------------------
# Post-conversion: validate converted output against source
# ---------------------------------------------------------------------------

def validate_conversion(
    source_path: Path,
    converted_path: Path,
    source_info: dict | None = None,
) -> ValidationResult:
    vr = ValidationResult()

    vla_files = sorted(converted_path.glob("**/*.vla"))
    vr.add("vla_files_produced", len(vla_files) > 0, f"{len(vla_files)} files")

    source_parquets = sorted(source_path.glob("data/**/*.parquet"))
    if source_parquets:
        vr.add(
            "episode_count_matches",
            len(vla_files) == len(source_parquets),
            f"vla={len(vla_files)} vs parquet={len(source_parquets)}",
        )

    for vf in vla_files:
        size = vf.stat().st_size
        vr.add(f"vla_not_empty:{vf.name}", size > 0, f"{size} bytes")
        vr.add(
            f"vla_not_tiny:{vf.name}",
            size >= 1024,
            f"{size} bytes (min 1KB)",
        )

    all_source_files = list(source_path.rglob("*"))
    source_size = sum(f.stat().st_size for f in all_source_files if f.is_file())
    output_size = sum(f.stat().st_size for f in vla_files)
    if source_size > 0:
        ratio = output_size / source_size
        vr.add(
            "size_ratio_reasonable",
            0.005 <= ratio <= 50.0,
            f"ratio={ratio:.3f} (output={output_size}, source={source_size})",
        )

    try:
        import robodm  # type: ignore[import-untyped]

        read_fn = getattr(robodm, "open", None) or getattr(robodm, "read", None)
        if read_fn is None:
            vr.add("robodm_api_available", True, "skipped — no robodm.open/read")
        else:
            for vf in vla_files:
                try:
                    ds = read_fn(str(vf))
                    vr.add(f"vla_readable:{vf.name}", True, f"frames={len(ds)}")
                except Exception as exc:
                    vr.add(f"vla_readable:{vf.name}", False, str(exc))

            if source_parquets and vla_files:
                try:
                    import pyarrow.parquet as pq  # type: ignore[import-untyped]

                    for pf, vf in zip(source_parquets, vla_files, strict=False):
                        src_rows = pq.read_metadata(pf).num_rows
                        ds = read_fn(str(vf))
                        vr.add(
                            f"frame_count_match:{vf.name}",
                            len(ds) == src_rows,
                            f"vla={len(ds)} vs parquet={src_rows}",
                        )
                except Exception as exc:
                    vr.add("frame_count_comparison", False, str(exc))
    except ImportError:
        pass

    return vr
