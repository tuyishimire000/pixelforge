"""Proxy stage — generate browser-playable MP4 from .egorec.

Uses ego-qc mp4 for full decode or ego-qc proxy for H.264 remux (no decode).
Falls back to ffmpeg pipe if ego-qc doesn't support the proxy subcommand.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

from common import StageContext, register_stage, run_ego_qc

logger = logging.getLogger(__name__)


@register_stage("proxy")
class ProxyStage:
    """Generate a proxy MP4 from a .egorec file."""

    def run(self, ctx: StageContext) -> dict[str, Any]:
        egorec_path = ctx.download_input()
        mp4_path = ctx.tmp_dir / "proxy.mp4"

        try:
            run_ego_qc(["mp4", str(egorec_path), "--output", str(ctx.tmp_dir), "--quiet"])
            generated = list(ctx.tmp_dir.glob("*.mp4"))
            if generated:
                mp4_path = generated[0]
            else:
                raise FileNotFoundError("ego-qc mp4 produced no output")
        except (subprocess.CalledProcessError, FileNotFoundError, RuntimeError) as exc:
            logger.warning("ego-qc mp4 failed (%s), falling back to ffmpeg remux", exc)
            mp4_path = self._ffmpeg_remux(egorec_path, mp4_path)

        output_key = ctx.upload_file(mp4_path, "proxy.mp4", "video/mp4")
        return {
            "output_key": output_key,
            "size_bytes": mp4_path.stat().st_size,
        }

    @staticmethod
    def _ffmpeg_remux(egorec_path: Path, output_path: Path) -> Path:
        """Extract H.264 stream from .egorec and remux to MP4 via ffmpeg."""
        cmd = [
            "ffmpeg", "-y",
            "-f", "h264", "-i", str(egorec_path),
            "-c", "copy",
            str(output_path),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        return output_path
