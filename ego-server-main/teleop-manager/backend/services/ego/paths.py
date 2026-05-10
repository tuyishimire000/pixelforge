"""R2 key path helpers for the ego pipeline.

Pure functions — no config, no I/O. Ported from local-ego/config.py.
"""

from pathlib import Path

# R2 key prefixes
RAW_PREFIX = ""
PREVIEW_PREFIX = "previews/"
CLEAN_PREFIX = "clean/"
HAMER_PREFIX = "hamer/"
RRD_PREFIX = "rrd/"


def r2_key_to_preview_key(r2_key: str) -> str:
    """raw/station-1/ep_042.egorec -> previews/station-1/ep_042.mp4"""
    rel = r2_key.removeprefix(RAW_PREFIX)
    return PREVIEW_PREFIX + str(Path(rel).with_suffix(".mp4"))


def r2_key_to_browse_key(r2_key: str) -> str:
    """raw/station-1/ep_042.egorec -> previews/station-1/ep_042.browse.mp4"""
    rel = r2_key.removeprefix(RAW_PREFIX)
    stem = Path(rel).stem
    parent = str(Path(rel).parent)
    path = f"{parent}/{stem}.browse.mp4" if parent != "." else f"{stem}.browse.mp4"
    return PREVIEW_PREFIX + path


def r2_key_to_depth_key(r2_key: str) -> str:
    """raw/station-1/ep_042.egorec -> previews/station-1/ep_042.depth.mp4"""
    rel = r2_key.removeprefix(RAW_PREFIX)
    stem = Path(rel).stem
    parent = str(Path(rel).parent)
    path = f"{parent}/{stem}.depth.mp4" if parent != "." else f"{stem}.depth.mp4"
    return PREVIEW_PREFIX + path


def r2_key_to_meta_key(r2_key: str) -> str:
    """raw/station-1/ep_042.egorec -> previews/station-1/ep_042.meta.json"""
    rel = r2_key.removeprefix(RAW_PREFIX)
    stem = Path(rel).stem
    parent = str(Path(rel).parent)
    path = f"{parent}/{stem}.meta.json" if parent != "." else f"{stem}.meta.json"
    return PREVIEW_PREFIX + path


def r2_key_to_clean_key(r2_key: str, segment_id: int | str) -> str:
    """raw/station-1/ep_042.egorec -> clean/station-1/ep_042_seg12.egorec"""
    rel = r2_key.removeprefix(RAW_PREFIX)
    p = Path(rel)
    return CLEAN_PREFIX + str(p.with_stem(f"{p.stem}_seg{segment_id}"))


def r2_key_to_hamer_prefix(clean_key: str) -> str:
    """clean/station-1/ep_042_seg5.egorec -> hamer/station-1/ep_042_seg5/"""
    rel = clean_key.removeprefix(CLEAN_PREFIX)
    return HAMER_PREFIX + str(Path(rel).with_suffix("")) + "/"


def hamer_prefix_to_rrd_key(hamer_key: str) -> str:
    """hamer/station-1/ep_042_seg5/ -> rrd/station-1/ep_042_seg5.rrd"""
    rel = hamer_key.removeprefix(HAMER_PREFIX).rstrip("/")
    return RRD_PREFIX + rel + ".rrd"


def clean_key_to_output_prefix(clean_key: str) -> str:
    """clean/station-1/ep_042_seg5.egorec -> station-1/ep_042_seg5/"""
    rel = clean_key.removeprefix(CLEAN_PREFIX)
    return str(Path(rel).with_suffix("")) + "/"


def hamer_key_to_output_prefix(hamer_key: str) -> str:
    """hamer/station-1/ep_042_seg5/ -> station-1/ep_042_seg5/"""
    return hamer_key.removeprefix(HAMER_PREFIX)
