"""Lightweight proxy video generation for ego episodes.

Builds a browser-playable review proxy from .egorec input using a reduced
frame rate and resolution so uploads and playback are lighter in the UI.

Flow:
1. Download .egorec from R2 to a temp directory
2. Parse header + footer, extract raw H.264 NALs to a temp file
3. Re-encode a lightweight H.264 MP4 proxy with ffmpeg
4. Upload proxy MP4 to R2
"""

import logging
import struct
import subprocess
import tempfile
from pathlib import Path

from core.infrastructure.r2 import R2Client

logger = logging.getLogger(__name__)

FRAME_MAGIC = 0x46524D45  # 'FRME'
FOOTER_MAGIC = 0x454E4F44  # 'DONE'
INDEX_MAGIC = 0x58444E49  # 'INDX'
HEADER_SIZE = 472
FOOTER_SIZE = 36
FRAME_BLOCK_HEADER_SIZE = 36
IMU_SAMPLE_SIZE = 32

FRAME_BLOCK_FMT = "<IIQQIIHH"  # magic, block_size, ts, frame_num, rgb_sz, depth_sz, imu_cnt, flags

MIN_FRAME_YIELD_RATIO = 0.5
TARGET_PROXY_FPS = 5
TARGET_PROXY_MAX_HEIGHT = 480
TARGET_PROXY_CRF = 30
TARGET_PROXY_PRESET = "veryfast"
TARGET_PROXY_GOP = TARGET_PROXY_FPS * 2

# Browse proxy: smaller files for review/segmentation over constrained networks
BROWSE_PROXY_FPS = 10
BROWSE_PROXY_MAX_HEIGHT = 480
BROWSE_PROXY_CRF = 32
BROWSE_PROXY_PRESET = "veryfast"
BROWSE_PROXY_GOP = BROWSE_PROXY_FPS * 2


def _parse_footer(data: bytes) -> tuple[int, int, int]:
    """Parse footer, return (index_offset, total_frames, total_duration_us)."""
    index_magic, index_offset, _, total_frames, total_duration_us, footer_magic = (
        struct.unpack_from("<IQIQQI", data, 0)
    )
    if footer_magic != FOOTER_MAGIC:
        raise ValueError(f"Invalid footer magic: 0x{footer_magic:08X}")
    if index_magic != INDEX_MAGIC:
        raise ValueError(f"Invalid index magic: 0x{index_magic:08X}")
    return index_offset, total_frames, total_duration_us


def _parse_rgb_codec(data: bytes) -> int:
    """Extract rgb_codec byte from the header (offset 340)."""
    return data[340]


def transcode_egorec_to_proxy_mp4(egorec_path: Path, mp4_path: Path) -> None:
    """Build a lightweight MP4 proxy from a local .egorec file.

    Two-phase approach for robustness and speed:
    1. Extract raw H.264 NALs to a temp file (streaming, no pipe)
    2. Re-encode a lighter review proxy with ffmpeg

    Avoids subprocess pipe flush issues (Python 3.11) and lets ffmpeg
    read at full disk speed instead of being paced by our writes.
    """
    file_size = egorec_path.stat().st_size
    if file_size < HEADER_SIZE + FOOTER_SIZE:
        raise ValueError(
            f"File too small ({file_size} bytes) for a valid .egorec "
            f"(need at least {HEADER_SIZE + FOOTER_SIZE})"
        )

    raw_path = mp4_path.with_suffix(".raw.h264")

    with open(egorec_path, "rb") as f:
        header_data = f.read(HEADER_SIZE)
        if len(header_data) < HEADER_SIZE:
            raise ValueError("File too small for .egorec header")

        rgb_codec = _parse_rgb_codec(header_data)
        if rgb_codec != 2:
            raise ValueError(f"rgb_codec={rgb_codec} (need 2 for H.264 remux)")

        f.seek(file_size - FOOTER_SIZE)
        footer_data = f.read(FOOTER_SIZE)
        index_offset, total_frames, total_duration_us = _parse_footer(footer_data)

        if total_frames == 0:
            raise ValueError("Footer reports 0 frames — nothing to remux")

        duration_s = total_duration_us / 1_000_000
        fps = total_frames / duration_s if duration_s > 0 else 30.0

        logger.info(
            "Encoding lightweight proxy for %s: %d frames, %.1fs, source %.3f fps",
            egorec_path.name, total_frames, duration_s, fps,
        )

        f.seek(HEADER_SIZE)
        block_header_buf = bytearray(FRAME_BLOCK_HEADER_SIZE)
        frames_written = 0

        with open(raw_path, "wb") as out:
            for frame_idx in range(total_frames):
                n = f.readinto(block_header_buf)
                if n < FRAME_BLOCK_HEADER_SIZE:
                    logger.warning(
                        "Truncated frame header at frame %d/%d — file may be corrupt",
                        frame_idx, total_frames,
                    )
                    break

                (magic, block_size, _ts, _fnum,
                 rgb_sz, depth_sz, imu_cnt, _flags) = struct.unpack_from(
                    FRAME_BLOCK_FMT, block_header_buf
                )
                if magic != FRAME_MAGIC:
                    raise ValueError(f"Bad frame magic at frame {frame_idx}: 0x{magic:08X}")

                if rgb_sz > 0:
                    h264_data = f.read(rgb_sz)
                    if len(h264_data) != rgb_sz:
                        raise ValueError(
                            f"Short read at frame {frame_idx}: expected {rgb_sz}, got {len(h264_data)}"
                        )
                    out.write(h264_data)

                skip = depth_sz + imu_cnt * IMU_SAMPLE_SIZE
                if skip > 0:
                    f.seek(skip, 1)

                frames_written += 1

            if total_frames > 0:
                yield_ratio = frames_written / total_frames
                if yield_ratio < MIN_FRAME_YIELD_RATIO:
                    raise ValueError(
                        f"Only extracted {frames_written}/{total_frames} frames — file likely corrupt"
                    )
                if frames_written < total_frames:
                    logger.warning(
                        "Extracted %d/%d frames — proxy will be truncated",
                        frames_written, total_frames,
                    )

            current_pos = f.tell()
            trailing = index_offset - current_pos
            if trailing > 0:
                out.write(f.read(trailing))

    try:
        result = subprocess.run(
            [
                "ffmpeg", "-y",
                "-f", "h264",
                "-r", f"{fps:.6f}",
                "-i", str(raw_path),
                "-vf", f"fps={TARGET_PROXY_FPS},scale=-2:min({TARGET_PROXY_MAX_HEIGHT}\\,ih)",
                "-an",
                "-c:v", "libx264",
                "-preset", TARGET_PROXY_PRESET,
                "-crf", str(TARGET_PROXY_CRF),
                "-pix_fmt", "yuv420p",
                "-g", str(TARGET_PROXY_GOP),
                "-keyint_min", str(TARGET_PROXY_GOP),
                "-sc_threshold", "0",
                "-movflags", "+faststart",
                "-f", "mp4",
                str(mp4_path),
            ],
            capture_output=True,
            timeout=1800,
            check=False,
        )
        if result.returncode != 0:
            stderr = result.stderr.decode(errors="replace")[-1000:]
            raise RuntimeError(f"ffmpeg exited with code {result.returncode}: {stderr}")
    finally:
        raw_path.unlink(missing_ok=True)

    proxy_size = mp4_path.stat().st_size
    if proxy_size == 0:
        raise RuntimeError("ffmpeg produced an empty MP4 file")

    logger.info(
        "Proxy generated: %s (%.1f MB, %d/%d frames, %dfps max %dp)",
        mp4_path.name,
        proxy_size / 1e6,
        frames_written,
        total_frames,
        TARGET_PROXY_FPS,
        TARGET_PROXY_MAX_HEIGHT,
    )


def transcode_mp4_to_browse_proxy(source_mp4: Path, browse_mp4: Path) -> None:
    """Re-encode an existing MP4 into a lighter browse proxy for review.

    10fps at 480p with higher CRF — still accurate enough for segmentation
    but significantly smaller for fast loading over constrained networks.
    """
    logger.info("Encoding browse proxy from %s", source_mp4.name)

    result = subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(source_mp4),
            "-vf", f"fps={BROWSE_PROXY_FPS},scale=-2:min({BROWSE_PROXY_MAX_HEIGHT}\\,ih)",
            "-an",
            "-c:v", "libx264",
            "-preset", BROWSE_PROXY_PRESET,
            "-crf", str(BROWSE_PROXY_CRF),
            "-pix_fmt", "yuv420p",
            "-g", str(BROWSE_PROXY_GOP),
            "-keyint_min", str(BROWSE_PROXY_GOP),
            "-sc_threshold", "0",
            "-movflags", "+faststart",
            "-f", "mp4",
            str(browse_mp4),
        ],
        capture_output=True,
        timeout=600,
        check=False,
    )
    if result.returncode != 0:
        stderr = result.stderr.decode(errors="replace")[-1000:]
        raise RuntimeError(f"ffmpeg browse proxy exited with code {result.returncode}: {stderr}")

    browse_size = browse_mp4.stat().st_size
    if browse_size == 0:
        raise RuntimeError("ffmpeg produced an empty browse proxy MP4")

    logger.info(
        "Browse proxy generated: %s (%.1f KB, %dfps max %dp)",
        browse_mp4.name,
        browse_size / 1e3,
        BROWSE_PROXY_FPS,
        BROWSE_PROXY_MAX_HEIGHT,
    )


async def generate_proxy_for_episode(
    s3_key: str,
    proxy_s3_key: str,
    *,
    bucket: str | None = None,
) -> int:
    """Download .egorec from R2, transcode review proxy, upload MP4."""
    r2 = R2Client()

    with tempfile.TemporaryDirectory(prefix="ego-proxy-") as tmp:
        tmp_dir = Path(tmp)
        egorec_path = tmp_dir / "input.egorec"
        mp4_path = tmp_dir / "proxy.mp4"

        logger.info("Downloading %s for proxy generation", s3_key)
        await r2.download_file(s3_key, egorec_path, bucket=bucket)

        transcode_egorec_to_proxy_mp4(egorec_path, mp4_path)

        logger.info("Uploading proxy to %s", proxy_s3_key)
        proxy_size = await r2.upload_file(
            mp4_path, proxy_s3_key, bucket=bucket, content_type="video/mp4",
        )

    return proxy_size
