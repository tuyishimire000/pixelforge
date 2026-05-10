"""Hand tracking stage — HaMeR inference on .egorec, upload hands.npz.

Throughput-optimized: configurable fps downsampling and detect-every-N.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

from common import StageContext, register_stage

logger = logging.getLogger(__name__)

# Throughput presets: balanced (default) vs fast
# fast: 10 fps, detect every 4 frames — ~4x faster, suitable for batch
PRESETS = {
    "quality": {"fps": 30.0, "detect_every": 1},
    "balanced": {"fps": 15.0, "detect_every": 2},
    "fast": {"fps": 10.0, "detect_every": 4},
}
DEFAULT_PRESET = "balanced"
DEFAULT_FPS = 15.0
DEFAULT_DETECT_EVERY = 2
DEFAULT_DEPTH = False
DEFAULT_SMOOTH = False


@register_stage("hand_tracking")
class HandTrackingStage:
    """Run HaMeR on .egorec, produce hands.npz."""

    def run(self, ctx: StageContext) -> dict[str, Any]:
        egorec_path = ctx.download_input()
        output_dir = ctx.tmp_dir / "hamer_out"
        output_dir.mkdir(parents=True, exist_ok=True)

        preset = ctx.config.get("preset", DEFAULT_PRESET)
        preset_config = PRESETS.get(preset, PRESETS[DEFAULT_PRESET])
        fps = float(ctx.config.get("fps", preset_config["fps"]))
        detect_every = int(ctx.config.get("detect_every", preset_config["detect_every"]))
        depth = ctx.config.get("depth", DEFAULT_DEPTH)
        smooth = ctx.config.get("smooth", DEFAULT_SMOOTH)

        cmd = [
            "python", "-m", "run_pipeline",
            "--input", str(egorec_path),
            "--output", str(output_dir),
            "--fps", str(fps),
            "--detect-every", str(detect_every),
        ]
        if depth:
            cmd.append("--depth")
        if smooth:
            cmd.append("--smooth")

        logger.info("Running HaMeR: fps=%.1f detect_every=%d", fps, detect_every)
        logger.info("$ %s", " ".join(cmd))

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        if result.returncode != 0:
            err = result.stderr or result.stdout or "Unknown error"
            raise RuntimeError(f"HaMeR failed (exit {result.returncode}): {err[:500]}")

        hands_npz = output_dir / "hands.npz"
        if not hands_npz.exists():
            raise RuntimeError("HaMeR produced no hands.npz")

        output_key = ctx.upload_file(hands_npz, "hands.npz")
        frame_count = _count_frames_from_egorec(egorec_path)

        return {
            "output_key": output_key,
            "frame_count": frame_count,
            "fps": fps,
            "detect_every": detect_every,
            "size_bytes": hands_npz.stat().st_size,
        }


def _count_frames_from_egorec(path: Path) -> int:
    """Read frame count from .egorec without full decode."""
    try:
        import egorec_reader  # noqa: F401
    except ImportError:
        return 0
    try:
        f = egorec_reader.EgorecFile(str(path))
        return int(f.frame_count())
    except Exception:
        return 0
