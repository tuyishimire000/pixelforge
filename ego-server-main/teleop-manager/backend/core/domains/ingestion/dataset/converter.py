"""Dataset conversion via the Forge library (Python API with CLI fallback)."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

FORMAT_GLOB: dict[str, str] = {
    "robodm": "**/*.vla",
    "lerobot-v2": "**/*.parquet",
    "lerobot-v3": "**/*.parquet",
    "rlds": "**/*.tfrecord*",
    "hdf5": "**/*.hdf5",
    "zarr": "**/.zarray",
}

_FORGE_FORMAT_MAP: dict[str, str] = {
    "lerobot_v2_0": "lerobot-v2",
    "lerobot_v2_1": "lerobot-v2",
    "lerobot_v3_0": "lerobot-v3",
}


def _to_forge_format(name: str) -> str:
    """Normalise a detected format name to one forge recognises."""
    return _FORGE_FORMAT_MAP.get(name, name)


@dataclass
class ConversionResult:
    success: bool = False
    source_format: str = ""
    target_format: str = ""
    strategy: str = ""
    output_files: list[Path] = field(default_factory=list)
    episode_count: int = 0
    error: str | None = None


def convert(
    input_path: Path,
    output_path: Path,
    target_format: str = "robodm",
    source_format: str | None = None,
    workers: int = 4,
) -> ConversionResult:
    output_path.mkdir(parents=True, exist_ok=True)
    glob_pattern = FORMAT_GLOB.get(target_format, "**/*")
    errors: list[str] = []

    forge_source = _to_forge_format(source_format) if source_format else None

    # Strategy 1: Forge Python API
    try:
        import forge  # type: ignore[import-untyped]

        kwargs: dict = dict(
            target_format=target_format,
        )
        if forge_source:
            kwargs["source_format"] = forge_source

        forge.convert(str(input_path), str(output_path), **kwargs)

        output_files = sorted(output_path.glob(glob_pattern))
        if output_files:
            return ConversionResult(
                success=True,
                source_format=source_format or "auto",
                target_format=target_format,
                strategy="forge_python",
                output_files=output_files,
                episode_count=len(output_files),
            )
        errors.append("forge Python API produced no output files")
    except Exception as exc:
        errors.append(f"forge Python API: {exc}")

    # Strategy 2: Forge CLI fallback
    try:
        cmd = [
            "forge", "convert",
            str(input_path), str(output_path),
            "--format", target_format,
            "--workers", str(workers),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        if result.returncode != 0:
            errors.append(f"forge CLI exit {result.returncode}: {result.stderr.strip()}")
        else:
            output_files = sorted(output_path.glob(glob_pattern))
            if output_files:
                return ConversionResult(
                    success=True,
                    source_format=source_format or "auto",
                    target_format=target_format,
                    strategy="forge_cli",
                    output_files=output_files,
                    episode_count=len(output_files),
                )
            errors.append("forge CLI produced no output files")
    except Exception as exc:
        errors.append(f"forge CLI: {exc}")

    return ConversionResult(
        success=False,
        source_format=source_format or "auto",
        target_format=target_format,
        error=" | ".join(errors),
    )
