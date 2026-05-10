"""Render annotated episode video with segment labels burned in."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)


def _load_segments(run_dir: Path) -> list[dict]:
    for name in ("10_segments_edited.json", "08_segments_final.json", "06_segments_pre_review.json"):
        path = run_dir / name
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                logger.info("Loaded segments from %s (%d segments)", path.name, len(data))
                return data
    raise FileNotFoundError(f"No segment file found in {run_dir}")


def _load_context(run_dir: Path) -> dict:
    path = run_dir / "00_context.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def _choose_video(video_paths: dict[str, str]) -> str | None:
    """Pick the best third-person camera video."""
    ordered = sorted(video_paths.keys())
    # Prefer non-wrist cameras
    for name in ordered:
        lower = name.lower()
        if "wrist" not in lower:
            path = Path(video_paths[name])
            if path.exists():
                return str(path)
    # Fallback to any available
    for name in ordered:
        path = Path(video_paths[name])
        if path.exists():
            return str(path)
    return None


def _segment_at_time(segments: list[dict], t: float, fps: float) -> dict | None:
    """Find the segment active at time t."""
    for seg in segments:
        start = seg.get("start_seconds")
        end = seg.get("end_seconds")
        if start is None:
            start = float(seg.get("start_frame", 0)) / fps
        if end is None:
            end = float(seg.get("end_frame", 0)) / fps
        if start <= t <= end:
            return seg
    return None


def _get_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Try to load a TrueType font, fall back to default."""
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ]
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _draw_label_overlay(
    frame: np.ndarray,
    label: str,
    narration: str,
    confidence: float,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    small_font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> np.ndarray:
    """Draw annotation label and narration on a frame."""
    img = Image.fromarray(frame)
    draw = ImageDraw.Draw(img, "RGBA")
    w, h = img.size

    # Label bar at the top
    label_text = label.upper()
    conf_text = f"  ({confidence:.0%})" if confidence > 0 else ""
    full_label = f"{label_text}{conf_text}"

    bbox = draw.textbbox((0, 0), full_label, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    bar_h = text_h + 16
    bar_pad = 12

    # Semi-transparent background bar
    draw.rectangle([(0, 0), (w, bar_h)], fill=(0, 0, 0, 180))
    draw.text((bar_pad, 8), full_label, fill=(255, 255, 255, 255), font=font)

    # Narration at the bottom (truncated)
    if narration:
        display_narration = narration[:120] + ("..." if len(narration) > 120 else "")
        nbbox = draw.textbbox((0, 0), display_narration, font=small_font)
        ntext_h = nbbox[3] - nbbox[1]
        nbar_h = ntext_h + 12
        draw.rectangle([(0, h - nbar_h), (w, h)], fill=(0, 0, 0, 150))
        draw.text((bar_pad, h - nbar_h + 6), display_narration, fill=(220, 220, 220, 255), font=small_font)

    return np.array(img)


def render_annotated_video(
    run_dir: str | Path,
    *,
    output_path: str | Path | None = None,
    video_path: str | Path | None = None,
) -> Path:
    """Render a video with annotation labels burned in.

    Parameters
    ----------
    run_dir:
        Path to a pipeline run directory containing segments and context.
    output_path:
        Where to write the output MP4. Defaults to <run_dir>/annotated.mp4.
    video_path:
        Explicit source video path. Auto-detected from context if omitted.

    Returns
    -------
    Path to the rendered video.
    """
    run_dir = Path(run_dir).expanduser().resolve()
    segments = _load_segments(run_dir)
    context = _load_context(run_dir)
    fps = float(context.get("fps", 30.0) or 30.0)

    video_paths = context.get("video_paths") or {}
    if video_path:
        src_video = str(Path(video_path).expanduser().resolve())
    else:
        src_video = _choose_video(video_paths)
        if not src_video:
            raise FileNotFoundError(
                "No video found. Pass --video explicitly or ensure video_paths are in 00_context.json."
            )

    # Resolve video FPS from context metadata (camera_name → video_fps)
    context_video_fps: float | None = None
    ctx_vfps_map = context.get("video_fps") or {}
    if isinstance(ctx_vfps_map, dict):
        # Find camera name whose path matches the source video
        for cam_name, vpath in video_paths.items():
            if vpath and Path(vpath).resolve() == Path(src_video).resolve():
                vfps_val = ctx_vfps_map.get(cam_name)
                if vfps_val is not None:
                    try:
                        context_video_fps = float(vfps_val)
                    except (TypeError, ValueError):
                        pass
                break

    out_path = Path(output_path) if output_path else (run_dir / "annotated.mp4")
    out_path = out_path.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    logger.info("Source video: %s", src_video)
    logger.info("Output: %s", out_path)
    logger.info("Segments: %d, data FPS: %s", len(segments), fps)

    # Open source video
    in_container = av.open(src_video)
    in_stream = in_container.streams.video[0]

    # Probe actual video FPS for correct time mapping
    video_fps = fps  # fallback to data FPS
    rate = in_stream.average_rate
    if rate and rate.denominator != 0 and float(rate) > 0:
        video_fps = float(rate)
    elif context_video_fps is not None and context_video_fps > 0:
        video_fps = context_video_fps
    if video_fps != fps:
        logger.info("Video FPS: %.2f (data FPS: %.1f)", video_fps, fps)

    # Determine dimensions from first frame
    for packet in in_container.demux(in_stream):
        for frame in packet.decode():
            width = frame.width
            height = frame.height
            break
        break
    in_container.seek(0)

    # Font sizing based on video resolution
    font_size = max(14, min(height // 20, 32))
    small_font_size = max(11, min(height // 28, 22))
    font = _get_font(font_size)
    small_font = _get_font(small_font_size)

    # Open output — use video FPS for the output stream rate
    out_container = av.open(str(out_path), mode="w")
    out_stream = out_container.add_stream("h264", rate=video_fps)
    out_stream.width = width
    out_stream.height = height
    out_stream.pix_fmt = "yuv420p"

    frame_idx = 0
    for packet in in_container.demux(in_stream):
        for frame in packet.decode():
            # Use video FPS for wall-clock time; _segment_at_time uses data
            # FPS for segment boundary conversion, which is correct since
            # segment boundaries are in data-frame space.
            t = frame_idx / video_fps
            seg = _segment_at_time(segments, t, fps)

            arr = frame.to_ndarray(format="rgb24")

            if seg:
                label = str(seg.get("label_text") or seg.get("label") or "").strip()
                narration = str(seg.get("narration") or "").strip()
                confidence = float(seg.get("confidence", 0.0) or 0.0)
                arr = _draw_label_overlay(arr, label, narration, confidence, font, small_font)

            out_frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            for out_packet in out_stream.encode(out_frame):
                out_container.mux(out_packet)

            frame_idx += 1

    # Flush
    for out_packet in out_stream.encode():
        out_container.mux(out_packet)

    out_container.close()
    in_container.close()

    logger.info("Rendered %d frames → %s", frame_idx, out_path)
    return out_path


def main() -> int:
    import argparse

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Render annotated episode video with segment labels.",
    )
    parser.add_argument(
        "--run-dir", required=True,
        help="Path to a pipeline run directory.",
    )
    parser.add_argument(
        "--output", default=None,
        help="Output video path. Defaults to <run-dir>/annotated.mp4.",
    )
    parser.add_argument(
        "--video", default=None,
        help="Explicit source video path (auto-detected if omitted).",
    )
    args = parser.parse_args()

    out = render_annotated_video(
        args.run_dir,
        output_path=args.output,
        video_path=args.video,
    )
    print(f"Annotated video: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
