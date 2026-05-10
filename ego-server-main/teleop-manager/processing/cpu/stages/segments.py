"""Segments stage — extract accepted intervals as standalone .egorec clips.

Uses ego-qc clip to extract a time range from a .egorec file.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from common import StageContext, register_stage, run_ego_qc

logger = logging.getLogger(__name__)


@register_stage("segments")
class SegmentsStage:
    """Extract a segment from a .egorec file by time range."""

    def run(self, ctx: StageContext) -> dict[str, Any]:
        egorec_path = ctx.download_input()

        start_s = float(ctx.config.get("start_s", 0.0))
        end_s = float(ctx.config.get("end_s", 0.0))
        if end_s <= start_s:
            raise ValueError(f"Invalid time range: start_s={start_s}, end_s={end_s}")

        # Write to shared volume when provided so GPU HaMeR can read directly
        volume_seg = Path(ctx.volume_segment_path) if ctx.volume_segment_path else None
        segment_path = volume_seg if volume_seg else (ctx.tmp_dir / "segment.egorec")
        if volume_seg:
            segment_path.parent.mkdir(parents=True, exist_ok=True)
        run_ego_qc([
            "clip", str(egorec_path),
            "--start", f"{start_s:.6f}",
            "--end", f"{end_s:.6f}",
            "--output", str(segment_path),
        ])

        if not segment_path.exists():
            raise RuntimeError("ego-qc clip produced no output")

        output_key = ctx.upload_file(segment_path, "segment.egorec")
        return {
            "output_key": output_key,
            "start_s": start_s,
            "end_s": end_s,
            "duration_s": round(end_s - start_s, 6),
            "size_bytes": segment_path.stat().st_size,
        }


@register_stage("splice")
class SpliceStage:
    """Split a .egorec recording at idle gaps using ego-qc splice."""

    def run(self, ctx: StageContext) -> dict[str, Any]:
        egorec_path = ctx.download_input()
        output_dir = ctx.tmp_dir / "spliced"
        output_dir.mkdir()

        run_ego_qc(["splice", str(egorec_path), "--output", str(output_dir)])

        segments = sorted(output_dir.glob("*.egorec"))
        uploaded = []
        for seg in segments:
            key = ctx.upload_file(seg, seg.name)
            uploaded.append({"key": key, "size_bytes": seg.stat().st_size})

        return {
            "output_key": ctx.output_prefix,
            "segment_count": len(segments),
            "segments": uploaded,
        }


@register_stage("clip")
class ClipStage:
    """Extract a time-range clip — alias for segments with different naming."""

    def run(self, ctx: StageContext) -> dict[str, Any]:
        return SegmentsStage().run(ctx)
