"""On-demand ego HLS streaming with a small local fragment cache."""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import logging
import math
import os
import shutil
import subprocess
import struct
import tempfile
import time
import threading
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from core.infrastructure.config import settings
from core.infrastructure.r2 import R2Client

logger = logging.getLogger(__name__)
_HELPER_BUILD_LOCK = threading.Lock()
_DEPLOY_HELPER_PATH = Path("/usr/local/bin/egorec-mp4")

EGOREC_FILE_MAGIC = b"EGOREC\x02\x00"
EGOREC_INDEX_MAGIC = 0x58444E49
EGOREC_FOOTER_MAGIC = 0x454E4F44
EGOREC_HEADER_SIZE = 472
EGOREC_FOOTER_SIZE = 36
EGOREC_INDEX_ENTRY_SIZE = 24
EGOREC_FRAME_BLOCK_HEADER_SIZE = 36
STREAMABLE_RGB_CODEC = 2
DEFAULT_FPS = 30.0
DEFAULT_SAMPLE_DELTA = 1000
DEFAULT_TIMESCALE = 30000
SEGMENT_DURATION_SECONDS = 2.0
KEYFRAME_PROBE_PAYLOAD_BYTES = 48

COLOR_WIDTH_OFFSET = 100
COLOR_HEIGHT_OFFSET = 104
RGB_CODEC_OFFSET = 340

# H.264 NAL unit types that indicate a keyframe access unit.
_H264_NAL_TYPE_IDR = 5
_H264_NAL_TYPE_SPS = 7


class EgoVideoBuildError(RuntimeError):
    """Raised when an egorec stream artifact cannot be built."""


class EgoVideoUnsupportedError(EgoVideoBuildError):
    """Raised when the source egorec cannot be streamed in-browser."""


@dataclass(frozen=True)
class EgoVideoCacheEntry:
    cache_key: str
    directory: Path
    header_path: Path
    stream_index_path: Path
    init_path: Path
    segments_dir: Path
    lock_path: Path

    def segment_path(self, segment_index: int) -> Path:
        return self.segments_dir / f"{segment_index}.m4s"

    def segment_lock_path(self, segment_index: int) -> Path:
        return self.segments_dir / f"{segment_index}.lock"


@dataclass(frozen=True)
class StreamFrame:
    frame_index: int
    frame_number: int
    timestamp_us: int
    file_offset: int
    block_size: int


@dataclass(frozen=True)
class StreamSegment:
    segment_index: int
    start_frame_index: int
    end_frame_index: int
    frame_count: int
    start_offset: int
    end_offset_exclusive: int
    duration_seconds: float
    base_decode_time: int


@dataclass(frozen=True)
class EgoStreamIndex:
    width: int
    height: int
    rgb_codec: int
    total_frames: int
    total_duration_us: int
    fps: float
    timescale: int
    sample_delta: int
    average_frame_duration_us: float
    keyframe_interval: int
    frames_per_segment: int
    frames: list[StreamFrame]
    segments: list[StreamSegment]
    source_size: int = 0
    s3_key: str = ""
    bucket: str = ""


class AsyncFileLock:
    """Cross-process exclusive lock backed by flock()."""

    def __init__(self, lock_path: Path):
        self._lock_path = lock_path
        self._fh: object | None = None

    async def __aenter__(self) -> "AsyncFileLock":
        self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self._lock_path, "a+b")
        await asyncio.to_thread(fcntl.flock, self._fh.fileno(), fcntl.LOCK_EX)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._fh is None:
            return
        await asyncio.to_thread(fcntl.flock, self._fh.fileno(), fcntl.LOCK_UN)
        self._fh.close()
        self._fh = None


def build_cache_entry(
    *,
    episode_id: str,
    s3_key: str,
    updated_at: datetime | None,
    source_size: int,
) -> EgoVideoCacheEntry:
    updated_at_token = updated_at.isoformat() if updated_at else ""
    raw_key = f"{episode_id}:{updated_at_token}:{s3_key}:{source_size}"
    cache_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    cache_root = Path(settings.ego_video_cache_dir)
    directory = cache_root / cache_key
    return EgoVideoCacheEntry(
        cache_key=cache_key,
        directory=directory,
        header_path=directory / "header.bin",
        stream_index_path=directory / "stream_index.json",
        init_path=directory / "init.mp4",
        segments_dir=directory / "segments",
        lock_path=directory / "build.lock",
    )


async def touch_path(path: Path) -> None:
    await asyncio.to_thread(os.utime, path, None)


def resolve_helper_path() -> Path:
    configured = settings.ego_video_helper_path.strip()
    if not configured:
        raise EgoVideoBuildError("TELEOP_EGO_VIDEO_HELPER_PATH is not configured")

    candidates = _helper_candidates(configured)

    with _HELPER_BUILD_LOCK:
        for candidate in candidates:
            if candidate.exists() and os.access(candidate, os.X_OK):
                return candidate

        _maybe_build_helper_binary(candidates)

    for candidate in candidates:
        if candidate.exists() and os.access(candidate, os.X_OK):
            return candidate

    raise EgoVideoBuildError(
        "Ego video helper not found. Checked: "
        + ", ".join(str(candidate) for candidate in candidates)
    )


def _helper_candidates(configured: str) -> list[Path]:
    candidates = [Path(configured)]
    configured_path = candidates[0]
    if configured_path.name == "egorec-mp4" and configured_path.parent.name == "release":
        debug_candidate = configured_path.parent.parent / "debug" / configured_path.name
        if debug_candidate not in candidates:
            candidates.append(debug_candidate)
    if _DEPLOY_HELPER_PATH not in candidates:
        candidates.append(_DEPLOY_HELPER_PATH)
    return candidates


def _maybe_build_helper_binary(candidates: list[Path]) -> None:
    cargo = shutil.which("cargo")
    if not cargo:
        return

    for candidate in candidates:
        if candidate.name != "egorec-mp4":
            continue
        if candidate.parent.name not in {"release", "debug"}:
            continue

        workspace_dir = candidate.parent.parent.parent
        if not (workspace_dir / "Cargo.toml").exists():
            continue

        logger.info("Building egorec-mp4 helper in %s", workspace_dir)
        proc = subprocess.run(
            [cargo, "build", "-p", "egorec-mp4"],
            cwd=workspace_dir,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            error_output = (proc.stderr or proc.stdout).strip()
            raise EgoVideoBuildError(
                "Failed to build egorec-mp4 helper"
                + (f": {error_output}" if error_output else "")
            )
        return


def _parse_header(data: bytes) -> tuple[int, int, int]:
    if len(data) < EGOREC_HEADER_SIZE:
        raise EgoVideoBuildError(
            f"invalid .egorec header: expected {EGOREC_HEADER_SIZE} bytes, got {len(data)}"
        )
    if data[:8] != EGOREC_FILE_MAGIC:
        raise EgoVideoBuildError("invalid .egorec magic")

    header_size = struct.unpack_from("<I", data, 8)[0]
    if header_size != EGOREC_HEADER_SIZE:
        raise EgoVideoBuildError(f"unexpected egorec header size: {header_size}")

    color_width = struct.unpack_from("<I", data, COLOR_WIDTH_OFFSET)[0]
    color_height = struct.unpack_from("<I", data, COLOR_HEIGHT_OFFSET)[0]
    rgb_codec = struct.unpack_from("<B", data, RGB_CODEC_OFFSET)[0]
    return color_width, color_height, rgb_codec


def _parse_footer(data: bytes) -> tuple[int, int, int, int]:
    if len(data) < EGOREC_FOOTER_SIZE:
        raise EgoVideoBuildError(
            f"invalid .egorec footer: expected {EGOREC_FOOTER_SIZE} bytes, got {len(data)}"
        )

    index_magic, index_offset, index_entry_count, total_frames, total_duration_us, footer_magic = (
        struct.unpack_from("<IQIQQI", data, 0)
    )
    if index_magic != EGOREC_INDEX_MAGIC:
        raise EgoVideoBuildError(f"invalid egorec index magic: 0x{index_magic:08X}")
    if footer_magic != EGOREC_FOOTER_MAGIC:
        raise EgoVideoBuildError(f"invalid egorec footer magic: 0x{footer_magic:08X}")
    if index_entry_count <= 0 or total_frames <= 0:
        raise EgoVideoBuildError("egorec file has no indexed frames")
    return index_offset, index_entry_count, total_frames, total_duration_us


def _parse_index_entries(data: bytes, expected_count: int) -> list[tuple[int, int, int]]:
    expected_size = expected_count * EGOREC_INDEX_ENTRY_SIZE
    if len(data) != expected_size:
        raise EgoVideoBuildError(
            f"invalid egorec index size: expected {expected_size} bytes, got {len(data)}"
        )

    entries: list[tuple[int, int, int]] = []
    for i in range(expected_count):
        offset = i * EGOREC_INDEX_ENTRY_SIZE
        timestamp_us, file_offset, frame_number = struct.unpack_from("<QQQ", data, offset)
        entries.append((timestamp_us, file_offset, frame_number))
    return entries


def _derive_frames(
    index_entries: list[tuple[int, int, int]],
    index_offset: int,
) -> list[StreamFrame]:
    frames: list[StreamFrame] = []
    prev_offset = -1
    for frame_index, (timestamp_us, file_offset, frame_number) in enumerate(index_entries):
        if file_offset <= prev_offset:
            raise EgoVideoBuildError("egorec index offsets are not strictly increasing")
        next_offset = (
            index_entries[frame_index + 1][1]
            if frame_index + 1 < len(index_entries)
            else index_offset
        )
        block_size = next_offset - file_offset
        if block_size <= 0:
            raise EgoVideoBuildError("egorec frame block size must be positive")
        frames.append(
            StreamFrame(
                frame_index=frame_index,
                frame_number=int(frame_number),
                timestamp_us=int(timestamp_us),
                file_offset=int(file_offset),
                block_size=int(block_size),
            )
        )
        prev_offset = file_offset
    return frames


def _probe_is_keyframe(data: bytes) -> bool:
    """Check if the first H.264 NAL unit in Annex-B data indicates a keyframe."""
    i = 0
    end = len(data) - 1
    while i < end:
        # Look for 3- or 4-byte start code.
        if i + 3 < len(data) and data[i] == 0 and data[i + 1] == 0:
            nal_header_pos = -1
            if data[i + 2] == 1:
                nal_header_pos = i + 3
            elif i + 4 < len(data) and data[i + 2] == 0 and data[i + 3] == 1:
                nal_header_pos = i + 4
            if nal_header_pos >= 0 and nal_header_pos < len(data):
                nal_type = data[nal_header_pos] & 0x1F
                if nal_type in (_H264_NAL_TYPE_IDR, _H264_NAL_TYPE_SPS):
                    return True
                # Skip past this NAL and keep looking (might be AUD/SEI before SPS).
                i = nal_header_pos + 1
                continue
        i += 1
    return False


async def _detect_keyframe_interval(
    frames: list[StreamFrame],
    s3_key: str,
    bucket: str,
    fps: float,
) -> int:
    """Probe a few frames via small R2 range reads to find the real keyframe interval."""
    if len(frames) <= 1:
        return 1

    r2 = R2Client()

    # Probe positions: check at typical keyframe boundaries.
    # We need to find the first keyframe AFTER frame 0.
    probe_candidates = [1, 10, 15, 20, 24, 25, 30, 48, 50, 60, 90, 100, 120, 150, 250, 300]
    probe_candidates = [p for p in probe_candidates if p < len(frames)]

    async def _is_keyframe_at(idx: int) -> bool:
        frame = frames[idx]
        if frame.block_size <= EGOREC_FRAME_BLOCK_HEADER_SIZE:
            return False
        probe_start = frame.file_offset + EGOREC_FRAME_BLOCK_HEADER_SIZE
        probe_end = min(
            probe_start + KEYFRAME_PROBE_PAYLOAD_BYTES - 1,
            frame.file_offset + frame.block_size - 1,
        )
        try:
            data = await r2.get_object_range(
                s3_key, f"bytes={probe_start}-{probe_end}", bucket=bucket,
            )
            return _probe_is_keyframe(data)
        except Exception:
            return False

    # Probe all candidates in parallel — single round-trip latency instead of sequential.
    results = await asyncio.gather(*[_is_keyframe_at(pos) for pos in probe_candidates])
    for pos, is_kf in zip(probe_candidates, results):
        if is_kf:
            logger.info("Detected keyframe interval: %d frames (probed frame %d)", pos, pos)
            return pos

    # Could not detect; fall back to 1-per-second assumption.
    fallback = max(1, int(round(fps)))
    logger.warning("Could not detect keyframe interval, falling back to %d", fallback)
    return fallback


def _derive_stream_timing(
    total_frames: int,
    total_duration_us: int,
    keyframe_interval: int,
) -> tuple[float, int, int, float, int, int]:
    if total_frames > 0 and total_duration_us > 0:
        fps = total_frames / (total_duration_us / 1_000_000.0)
    else:
        fps = DEFAULT_FPS
    if not math.isfinite(fps) or fps <= 0:
        fps = DEFAULT_FPS

    sample_delta = DEFAULT_SAMPLE_DELTA
    timescale = max(1, int(round(fps * sample_delta)))
    if timescale <= 0:
        timescale = DEFAULT_TIMESCALE

    average_frame_duration_us = (
        total_duration_us / total_frames if total_frames > 0 else 1_000_000.0 / fps
    )
    segments_per_keyframe = max(1, int(round((SEGMENT_DURATION_SECONDS * fps) / keyframe_interval)))
    frames_per_segment = max(keyframe_interval, keyframe_interval * segments_per_keyframe)
    return fps, timescale, sample_delta, average_frame_duration_us, keyframe_interval, frames_per_segment


def _build_segments(
    frames: list[StreamFrame],
    *,
    timescale: int,
    sample_delta: int,
    frames_per_segment: int,
) -> list[StreamSegment]:
    segments: list[StreamSegment] = []
    for segment_index, start in enumerate(range(0, len(frames), frames_per_segment)):
        selected = frames[start:start + frames_per_segment]
        if not selected:
            continue
        frame_count = len(selected)
        segments.append(
            StreamSegment(
                segment_index=segment_index,
                start_frame_index=selected[0].frame_index,
                end_frame_index=selected[-1].frame_index,
                frame_count=frame_count,
                start_offset=selected[0].file_offset,
                end_offset_exclusive=selected[-1].file_offset + selected[-1].block_size,
                duration_seconds=(frame_count * sample_delta) / timescale,
                base_decode_time=selected[0].frame_index * sample_delta,
            )
        )
    return segments


def _stream_index_to_dict(index: EgoStreamIndex) -> dict:
    payload = asdict(index)
    payload["frames"] = [asdict(frame) for frame in index.frames]
    payload["segments"] = [asdict(segment) for segment in index.segments]
    return payload


def _stream_index_from_dict(payload: dict) -> EgoStreamIndex:
    return EgoStreamIndex(
        width=payload["width"],
        height=payload["height"],
        rgb_codec=payload["rgb_codec"],
        total_frames=payload["total_frames"],
        total_duration_us=payload["total_duration_us"],
        fps=payload["fps"],
        timescale=payload["timescale"],
        sample_delta=payload["sample_delta"],
        average_frame_duration_us=payload["average_frame_duration_us"],
        keyframe_interval=payload["keyframe_interval"],
        frames_per_segment=payload["frames_per_segment"],
        frames=[StreamFrame(**frame) for frame in payload["frames"]],
        segments=[StreamSegment(**segment) for segment in payload["segments"]],
        source_size=payload.get("source_size", 0),
        s3_key=payload.get("s3_key", ""),
        bucket=payload.get("bucket", ""),
    )


async def _write_bytes_atomic(path: Path, data: bytes) -> None:
    def _write() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(f"{path.name}.tmp")
        tmp_path.write_bytes(data)
        os.replace(tmp_path, path)

    await asyncio.to_thread(_write)


async def _write_json_atomic(path: Path, payload: dict) -> None:
    await _write_bytes_atomic(path, json.dumps(payload, sort_keys=True).encode("utf-8"))


async def _read_stream_index(path: Path) -> EgoStreamIndex:
    payload = await asyncio.to_thread(lambda: json.loads(path.read_text()))
    return _stream_index_from_dict(payload)


# In-memory cache for parsed EgoStreamIndex to avoid re-parsing large JSON on every segment request.
# Key: cache_key from EgoVideoCacheEntry. FIFO eviction when max size reached.
_STREAM_INDEX_MEMORY_CACHE: dict[str, EgoStreamIndex] = {}
_STREAM_INDEX_CACHE_LOCK = threading.Lock()
_STREAM_INDEX_CACHE_MAX_SIZE = 16


def _get_cached_stream_index(cache_key: str) -> EgoStreamIndex | None:
    with _STREAM_INDEX_CACHE_LOCK:
        return _STREAM_INDEX_MEMORY_CACHE.get(cache_key)


def _put_cached_stream_index(cache_key: str, index: EgoStreamIndex) -> None:
    with _STREAM_INDEX_CACHE_LOCK:
        if len(_STREAM_INDEX_MEMORY_CACHE) >= _STREAM_INDEX_CACHE_MAX_SIZE:
            oldest = next(iter(_STREAM_INDEX_MEMORY_CACHE))
            del _STREAM_INDEX_MEMORY_CACHE[oldest]
        _STREAM_INDEX_MEMORY_CACHE[cache_key] = index


# Secondary index: episode_id → cache_key (enables cache-first segment lookups without DB/R2).
_EPISODE_CACHE_KEY_MAP: dict[str, str] = {}
_EPISODE_CACHE_KEY_MAP_LOCK = threading.Lock()


def _register_episode_cache_key(episode_id: str, cache_key: str) -> None:
    with _EPISODE_CACHE_KEY_MAP_LOCK:
        _EPISODE_CACHE_KEY_MAP[episode_id] = cache_key


async def lookup_cached_stream_index(
    episode_id: str,
) -> tuple[EgoVideoCacheEntry, EgoStreamIndex] | None:
    """Return (cache_entry, stream_index) purely from memory/disk cache — no R2 or DB calls.

    Returns None on cache miss so the caller can fall back to the full path.
    """
    with _EPISODE_CACHE_KEY_MAP_LOCK:
        cache_key = _EPISODE_CACHE_KEY_MAP.get(episode_id)
    if cache_key is None:
        return None

    cache_root = Path(settings.ego_video_cache_dir)
    directory = cache_root / cache_key

    def _build_entry() -> EgoVideoCacheEntry:
        return EgoVideoCacheEntry(
            cache_key=cache_key,
            directory=directory,
            header_path=directory / "header.bin",
            stream_index_path=directory / "stream_index.json",
            init_path=directory / "init.mp4",
            segments_dir=directory / "segments",
            lock_path=directory / "build.lock",
        )

    # Memory cache (fastest).
    index = _get_cached_stream_index(cache_key)
    if index is not None and index.s3_key:
        return _build_entry(), index

    # Disk cache.
    stream_index_path = directory / "stream_index.json"
    header_path = directory / "header.bin"
    if await asyncio.to_thread(lambda: stream_index_path.exists() and header_path.exists()):
        try:
            index = await _read_stream_index(stream_index_path)
        except Exception:
            return None
        if not index.s3_key:
            # Old cache format without s3_key — cannot use cache-first path.
            return None
        _put_cached_stream_index(cache_key, index)
        await touch_path(stream_index_path)
        return _build_entry(), index

    # Stale map entry — clean up.
    with _EPISODE_CACHE_KEY_MAP_LOCK:
        _EPISODE_CACHE_KEY_MAP.pop(episode_id, None)
    return None


async def ensure_stream_index(
    *,
    episode_id: str,
    s3_key: str,
    updated_at: datetime | None,
    source_size: int,
    bucket: str,
) -> tuple[EgoVideoCacheEntry, EgoStreamIndex]:
    """Build and cache the header/footer/index metadata needed for HLS playback."""
    entry = build_cache_entry(
        episode_id=episode_id,
        s3_key=s3_key,
        updated_at=updated_at,
        source_size=source_size,
    )
    _register_episode_cache_key(episode_id, entry.cache_key)

    if entry.stream_index_path.exists() and entry.header_path.exists():
        await touch_path(entry.stream_index_path)
        cached = _get_cached_stream_index(entry.cache_key)
        if cached is not None:
            return entry, cached
        index = await _read_stream_index(entry.stream_index_path)
        _put_cached_stream_index(entry.cache_key, index)
        return entry, index

    entry.directory.mkdir(parents=True, exist_ok=True)

    async with AsyncFileLock(entry.lock_path):
        if entry.stream_index_path.exists() and entry.header_path.exists():
            await touch_path(entry.stream_index_path)
            cached = _get_cached_stream_index(entry.cache_key)
            if cached is not None:
                return entry, cached
            index = await _read_stream_index(entry.stream_index_path)
            _put_cached_stream_index(entry.cache_key, index)
            return entry, index

        if source_size < EGOREC_HEADER_SIZE + EGOREC_FOOTER_SIZE:
            raise EgoVideoBuildError("egorec file is too small to contain header and footer")

        r2 = R2Client()
        footer_start = source_size - EGOREC_FOOTER_SIZE
        header_bytes, footer_bytes = await asyncio.gather(
            r2.get_object_range(
                s3_key,
                f"bytes=0-{EGOREC_HEADER_SIZE - 1}",
                bucket=bucket,
            ),
            r2.get_object_range(
                s3_key,
                f"bytes={footer_start}-{source_size - 1}",
                bucket=bucket,
            ),
        )
        width, height, rgb_codec = _parse_header(header_bytes)
        if rgb_codec != STREAMABLE_RGB_CODEC:
            raise EgoVideoUnsupportedError(
                f"rgb_codec={rgb_codec} is not browser-streamable (need {STREAMABLE_RGB_CODEC} for H.264)"
            )
        index_offset, index_entry_count, total_frames, total_duration_us = _parse_footer(footer_bytes)
        expected_index_size = index_entry_count * EGOREC_INDEX_ENTRY_SIZE
        if index_offset < EGOREC_HEADER_SIZE:
            raise EgoVideoBuildError("egorec index offset is before the file header")
        if index_offset + expected_index_size > footer_start:
            raise EgoVideoBuildError("egorec index overlaps the file footer")

        index_bytes = await r2.get_object_range(
            s3_key,
            f"bytes={index_offset}-{index_offset + expected_index_size - 1}",
            bucket=bucket,
        )
        index_entries = _parse_index_entries(index_bytes, index_entry_count)
        frames = _derive_frames(index_entries, index_offset)

        # Detect the real H.264 keyframe interval by probing a few frames.
        detected_keyframe_interval = await _detect_keyframe_interval(
            frames, s3_key, bucket,
            fps=(total_frames / (total_duration_us / 1_000_000.0)
                 if total_frames > 0 and total_duration_us > 0
                 else DEFAULT_FPS),
        )
        fps, timescale, sample_delta, average_frame_duration_us, keyframe_interval, frames_per_segment = (
            _derive_stream_timing(total_frames, total_duration_us, detected_keyframe_interval)
        )
        segments = _build_segments(
            frames,
            timescale=timescale,
            sample_delta=sample_delta,
            frames_per_segment=frames_per_segment,
        )
        if not segments:
            raise EgoVideoBuildError("egorec file produced no HLS segments")

        stream_index = EgoStreamIndex(
            width=width,
            height=height,
            rgb_codec=rgb_codec,
            total_frames=total_frames,
            total_duration_us=total_duration_us,
            fps=fps,
            timescale=timescale,
            sample_delta=sample_delta,
            average_frame_duration_us=average_frame_duration_us,
            keyframe_interval=keyframe_interval,
            frames_per_segment=frames_per_segment,
            frames=frames,
            segments=segments,
            source_size=source_size,
            s3_key=s3_key,
            bucket=bucket,
        )

        await _write_bytes_atomic(entry.header_path, header_bytes)
        await _write_json_atomic(entry.stream_index_path, _stream_index_to_dict(stream_index))
        await touch_path(entry.stream_index_path)

        _put_cached_stream_index(entry.cache_key, stream_index)

    await evict_cache(active_cache_key=entry.cache_key)
    return entry, stream_index


async def _build_segment_egorec(
    *,
    cache_entry: EgoVideoCacheEntry,
    stream_index: EgoStreamIndex,
    segment: StreamSegment,
    s3_key: str,
    bucket: str,
) -> Path:
    header_bytes = await asyncio.to_thread(cache_entry.header_path.read_bytes)
    range_end = segment.end_offset_exclusive - 1
    payload_bytes = await R2Client().get_object_range(
        s3_key,
        f"bytes={segment.start_offset}-{range_end}",
        bucket=bucket,
    )

    selected_frames = stream_index.frames[
        segment.start_frame_index:segment.end_frame_index + 1
    ]
    if len(selected_frames) != segment.frame_count:
        raise EgoVideoBuildError("segment frame metadata is inconsistent")

    index_offset = EGOREC_HEADER_SIZE + len(payload_bytes)
    running_offset = EGOREC_HEADER_SIZE
    out = bytearray()
    out.extend(header_bytes)
    out.extend(payload_bytes)
    for frame in selected_frames:
        out.extend(struct.pack("<QQQ", frame.timestamp_us, running_offset, frame.frame_number))
        running_offset += frame.block_size

    segment_duration_us = int(round(segment.frame_count * stream_index.average_frame_duration_us))
    out.extend(
        struct.pack(
            "<IQIQQI",
            EGOREC_INDEX_MAGIC,
            index_offset,
            segment.frame_count,
            segment.frame_count,
            max(segment_duration_us, 1),
            EGOREC_FOOTER_MAGIC,
        )
    )

    fd, temp_path = tempfile.mkstemp(
        dir=cache_entry.directory,
        prefix=f"segment-{segment.segment_index}-",
        suffix=".egorec",
    )
    os.close(fd)
    temp_file = Path(temp_path)
    await asyncio.to_thread(temp_file.write_bytes, bytes(out))
    return temp_file


async def _run_helper(
    helper_path: Path,
    *args: str,
) -> None:
    try:
        proc = await asyncio.create_subprocess_exec(
            str(helper_path),
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise EgoVideoBuildError(f"Ego video helper not found at {helper_path}") from exc

    stdout, stderr = await proc.communicate()
    if proc.returncode == 0:
        return

    output = stderr.decode("utf-8", errors="replace").strip()
    if not output:
        output = stdout.decode("utf-8", errors="replace").strip()
    if not output:
        output = f"egorec-mp4 exited with code {proc.returncode}"

    if proc.returncode == 2:
        raise EgoVideoUnsupportedError(output)
    raise EgoVideoBuildError(output)


async def ensure_init_segment(
    *,
    cache_entry: EgoVideoCacheEntry,
    stream_index: EgoStreamIndex,
    s3_key: str,
    bucket: str,
) -> Path:
    """Build and cache the HLS init segment for an episode."""
    helper_path = resolve_helper_path()
    if cache_entry.init_path.exists():
        await touch_path(cache_entry.init_path)
        await touch_path(cache_entry.stream_index_path)
        return cache_entry.init_path

    async with AsyncFileLock(cache_entry.lock_path):
        if cache_entry.init_path.exists():
            await touch_path(cache_entry.init_path)
            await touch_path(cache_entry.stream_index_path)
            return cache_entry.init_path

        if not stream_index.segments:
            raise EgoVideoBuildError("no HLS segments available for init generation")

        cache_entry.segments_dir.mkdir(parents=True, exist_ok=True)
        temp_output = cache_entry.directory / "init.tmp.mp4"
        temp_output.unlink(missing_ok=True)
        temp_egorec = await _build_segment_egorec(
            cache_entry=cache_entry,
            stream_index=stream_index,
            segment=stream_index.segments[0],
            s3_key=s3_key,
            bucket=bucket,
        )
        try:
            await _run_helper(
                helper_path,
                "init",
                str(temp_egorec),
                str(temp_output),
                str(stream_index.timescale),
                str(stream_index.sample_delta),
            )
            await asyncio.to_thread(os.replace, temp_output, cache_entry.init_path)
        finally:
            temp_output.unlink(missing_ok=True)
            temp_egorec.unlink(missing_ok=True)

        await touch_path(cache_entry.init_path)
        await touch_path(cache_entry.stream_index_path)

    await evict_cache(active_cache_key=cache_entry.cache_key)
    return cache_entry.init_path


_PREFETCH_AHEAD = 2


async def _build_single_segment(
    *,
    cache_entry: EgoVideoCacheEntry,
    stream_index: EgoStreamIndex,
    s3_key: str,
    bucket: str,
    segment_index: int,
    helper_path: Path,
) -> Path:
    """Build and cache a single HLS media segment (no prefetching)."""
    segment_info = stream_index.segments[segment_index]
    segment_path = cache_entry.segment_path(segment_index)
    if segment_path.exists():
        await touch_path(segment_path)
        await touch_path(cache_entry.stream_index_path)
        return segment_path

    segment_lock = cache_entry.segment_lock_path(segment_index)
    async with AsyncFileLock(segment_lock):
        if segment_path.exists():
            await touch_path(segment_path)
            await touch_path(cache_entry.stream_index_path)
            return segment_path

        cache_entry.segments_dir.mkdir(parents=True, exist_ok=True)
        temp_output = cache_entry.segments_dir / f"{segment_index}.tmp.m4s"
        temp_output.unlink(missing_ok=True)
        temp_egorec = await _build_segment_egorec(
            cache_entry=cache_entry,
            stream_index=stream_index,
            segment=segment_info,
            s3_key=s3_key,
            bucket=bucket,
        )
        try:
            await _run_helper(
                helper_path,
                "segment",
                str(temp_egorec),
                str(temp_output),
                str(stream_index.timescale),
                str(stream_index.sample_delta),
                str(segment_index + 1),
                str(segment_info.base_decode_time),
            )
            await asyncio.to_thread(os.replace, temp_output, segment_path)
        finally:
            temp_output.unlink(missing_ok=True)
            temp_egorec.unlink(missing_ok=True)

        await touch_path(segment_path)
        await touch_path(cache_entry.stream_index_path)

    return segment_path


async def _prefetch_segment(
    *,
    cache_entry: EgoVideoCacheEntry,
    stream_index: EgoStreamIndex,
    s3_key: str,
    bucket: str,
    segment_index: int,
    helper_path: Path,
) -> None:
    """Build a segment in the background; errors are silently logged."""
    try:
        await _build_single_segment(
            cache_entry=cache_entry,
            stream_index=stream_index,
            s3_key=s3_key,
            bucket=bucket,
            segment_index=segment_index,
            helper_path=helper_path,
        )
    except Exception:
        logger.debug("Prefetch of segment %d failed (will retry on demand)", segment_index)


async def ensure_media_segment(
    *,
    cache_entry: EgoVideoCacheEntry,
    stream_index: EgoStreamIndex,
    s3_key: str,
    bucket: str,
    segment_index: int,
) -> Path:
    """Build and cache a single HLS media segment, prefetching the next ones."""
    helper_path = resolve_helper_path()
    if segment_index < 0 or segment_index >= len(stream_index.segments):
        raise EgoVideoBuildError(f"invalid HLS segment index: {segment_index}")

    segment_path = await _build_single_segment(
        cache_entry=cache_entry,
        stream_index=stream_index,
        s3_key=s3_key,
        bucket=bucket,
        segment_index=segment_index,
        helper_path=helper_path,
    )

    # Fire-and-forget prefetch of the next segments so they're ready when HLS.js asks.
    total_segments = len(stream_index.segments)
    for ahead in range(1, _PREFETCH_AHEAD + 1):
        next_idx = segment_index + ahead
        if next_idx >= total_segments:
            break
        if cache_entry.segment_path(next_idx).exists():
            continue
        asyncio.create_task(
            _prefetch_segment(
                cache_entry=cache_entry,
                stream_index=stream_index,
                s3_key=s3_key,
                bucket=bucket,
                segment_index=next_idx,
                helper_path=helper_path,
            ),
            name=f"prefetch-seg-{next_idx}",
        )

    await evict_cache(active_cache_key=cache_entry.cache_key)
    return segment_path


def build_hls_playlist(
    *,
    episode_id: str,
    stream_index: EgoStreamIndex,
    access_token: str | None = None,
) -> str:
    """Build a simple VOD HLS playlist referencing the cached init and media segments."""
    suffix = f"?access_token={quote(access_token)}" if access_token else ""
    target_duration = max(
        1,
        math.ceil(max(segment.duration_seconds for segment in stream_index.segments)),
    )
    base_path = f"/api/v1/ego/episodes/{episode_id}/video"
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:7",
        "#EXT-X-PLAYLIST-TYPE:VOD",
        "#EXT-X-INDEPENDENT-SEGMENTS",
        f"#EXT-X-TARGETDURATION:{target_duration}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        f'#EXT-X-MAP:URI="{base_path}/init.mp4{suffix}"',
    ]
    for segment in stream_index.segments:
        lines.append(f"#EXTINF:{segment.duration_seconds:.3f},")
        lines.append(f"{base_path}/segments/{segment.segment_index}.m4s{suffix}")
    lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


_last_eviction_time: float = 0.0
_EVICTION_MIN_INTERVAL_SECONDS = 60


async def evict_cache(active_cache_key: str | None = None) -> None:
    global _last_eviction_time
    now = time.time()
    if now - _last_eviction_time < _EVICTION_MIN_INTERVAL_SECONDS:
        return
    _last_eviction_time = now
    await asyncio.to_thread(_evict_cache_sync, Path(settings.ego_video_cache_dir), active_cache_key)


def _evict_cache_sync(cache_root: Path, active_cache_key: str | None) -> None:
    cache_root.mkdir(parents=True, exist_ok=True)
    evict_lock = cache_root / ".evict.lock"

    with open(evict_lock, "a+b") as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return

        now = time.time()
        ttl_seconds = max(0, settings.ego_video_cache_ttl_seconds)
        max_bytes = max(0, settings.ego_video_cache_max_bytes)

        protected_entries: list[tuple[Path, int, float]] = []
        evictable_entries: list[tuple[Path, int, float]] = []

        for child in cache_root.iterdir():
            if not child.is_dir():
                continue
            if child.name != active_cache_key and _dir_has_active_locks(child):
                protected_entries.append((child, _dir_size(child), _dir_last_used(child)))
                continue

            size = _dir_size(child)
            last_used = _dir_last_used(child)
            if size == 0:
                if child.name != active_cache_key and not _dir_has_active_locks(child):
                    shutil.rmtree(child, ignore_errors=True)
                continue

            entry = (child, size, last_used)
            if child.name == active_cache_key:
                protected_entries.append(entry)
                continue

            if ttl_seconds and (now - last_used) > ttl_seconds:
                shutil.rmtree(child, ignore_errors=True)
                continue

            evictable_entries.append(entry)

        total_bytes = sum(size for _, size, _ in protected_entries + evictable_entries)
        if max_bytes <= 0 or total_bytes <= max_bytes:
            return

        for directory, size, _last_used in sorted(evictable_entries, key=lambda item: item[2]):
            if total_bytes <= max_bytes:
                break
            shutil.rmtree(directory, ignore_errors=True)
            total_bytes -= size


def _dir_last_used(path: Path) -> float:
    latest = path.stat().st_mtime if path.exists() else 0.0
    for child in path.rglob("*"):
        if child.is_file():
            try:
                latest = max(latest, child.stat().st_mtime)
            except FileNotFoundError:
                continue
    return latest


def _dir_lock_available(lock_path: Path) -> bool:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+b") as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return True


def _dir_has_active_locks(path: Path) -> bool:
    lock_paths = list(path.rglob("*.lock"))
    if not lock_paths:
        lock_paths = [path / "build.lock"]
    return any(not _dir_lock_available(lock_path) for lock_path in lock_paths)


def _dir_size(path: Path) -> int:
    total = 0
    for child in path.rglob("*"):
        if child.is_file():
            try:
                total += child.stat().st_size
            except FileNotFoundError:
                continue
    return total
