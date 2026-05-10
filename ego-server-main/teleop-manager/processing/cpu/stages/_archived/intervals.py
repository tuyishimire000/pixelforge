"""Intervals stage — ego-qc activity proposals + MediaPipe hand detection.

Adapted from ego_curate.py cmd_intervals. Downloads the .egorec, runs
ego-qc intervals for activity proposals, then MediaPipe Hands for hand
presence detection, and intersects them to produce hand-activity intervals.
"""

from __future__ import annotations

import json
import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from common import StageContext, register_stage, run_ego_qc

logger = logging.getLogger(__name__)

HAND_SAMPLE_FPS = 5.0
HAND_MIN_AREA_FRACTION = 0.01
HAND_MAX_SEGMENT_S = 20.0
HAND_MIN_DETECTION_CONFIDENCE = 0.5
INTERVAL_MIN_GAP_S = 1.0
INTERVAL_MIN_DURATION_S = 1.5
INTERVAL_PAD_S = 0.5


@dataclass(frozen=True)
class HandPresenceSample:
    timestamp_s: float
    hand_count: int
    max_area_fraction: float

    @property
    def present(self) -> bool:
        return self.hand_count > 0 and self.max_area_fraction >= HAND_MIN_AREA_FRACTION


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(value, upper))


def landmarks_area_fraction(landmarks: list) -> float:
    xs = [clamp(float(point.x), 0.0, 1.0) for point in landmarks]
    ys = [clamp(float(point.y), 0.0, 1.0) for point in landmarks]
    if not xs or not ys:
        return 0.0
    return max(0.0, (max(xs) - min(xs)) * (max(ys) - min(ys)))


def _get_hand_score(handedness: Any, idx: int) -> float:
    """Extract max classification score from Tasks API handedness structure."""
    try:
        h = handedness[idx]
        if hasattr(h, "categories") and h.categories:
            return max(float(c.score) for c in h.categories)
        if hasattr(h, "__getitem__"):
            cats = h[0] if isinstance(h, (list, tuple)) else h
            if hasattr(cats, "score"):
                return float(cats.score)
        return 1.0
    except (IndexError, TypeError, AttributeError):
        return 1.0


def detect_hand_presence(egorec_path: Path, sample_fps: float) -> list[HandPresenceSample]:
    """Run MediaPipe Tasks HandLandmarker on sampled frames from an .egorec file."""
    import numpy as np

    try:
        import importlib
        egorec_reader = importlib.import_module("egorec_reader")
    except ImportError:
        logger.warning("egorec_reader not available, skipping hand detection")
        return []

    try:
        import mediapipe as mp
        from mediapipe.tasks import python as mp_tasks
        from mediapipe.tasks.python import vision as mp_vision
    except ImportError as e:
        logger.warning("mediapipe.tasks not available: %s", e)
        return []

    model_path = Path("/app/hand_landmarker.task")
    if not model_path.exists():
        logger.warning("hand_landmarker.task not found at %s", model_path)
        return []

    reader = egorec_reader.EgorecFile(str(egorec_path))
    frame_count = int(reader.frame_count())
    header = reader.header()
    duration_s = float(header.get("duration_s", 0.0) or 0.0)
    source_fps = frame_count / duration_s if frame_count > 0 and duration_s > 0.0 else 30.0
    frame_step = max(int(round(source_fps / max(sample_fps, 0.1))), 1)

    base_options = mp_tasks.BaseOptions(model_asset_path=str(model_path))
    options = mp_vision.HandLandmarkerOptions(
        base_options=base_options,
        num_hands=2,
        min_hand_detection_confidence=HAND_MIN_DETECTION_CONFIDENCE,
        min_hand_presence_confidence=HAND_MIN_DETECTION_CONFIDENCE,
        min_tracking_confidence=HAND_MIN_DETECTION_CONFIDENCE,
    )
    samples: list[HandPresenceSample] = []

    with mp_vision.HandLandmarker.create_from_options(options) as landmarker:
        for frame_idx, frame in enumerate(reader.frames()):
            if frame_idx % frame_step != 0:
                continue
            timestamp_s = frame_idx / source_fps
            rgb = frame["rgb"]
            arr = np.ascontiguousarray(rgb) if not rgb.flags["C_CONTIGUOUS"] else rgb
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=arr)
            result = landmarker.detect(mp_image)

            hand_count = 0
            max_area = 0.0
            h_landmarks = result.hand_landmarks or []
            handedness = result.handedness or []
            for idx, landmarks in enumerate(h_landmarks):
                score = _get_hand_score(handedness, idx)
                area = landmarks_area_fraction(list(landmarks))
                if score >= HAND_MIN_DETECTION_CONFIDENCE and area >= HAND_MIN_AREA_FRACTION:
                    hand_count += 1
                    max_area = max(max_area, area)
            samples.append(HandPresenceSample(
                timestamp_s=round(timestamp_s, 6),
                hand_count=hand_count,
                max_area_fraction=round(max_area, 6),
            ))
    return samples


def load_activity_proposals(
    egorec_path: str, profile_path: str | None = None
) -> list[dict[str, Any]]:
    """Run ego-qc intervals to get activity proposals."""
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
        cmd = [
            "intervals", egorec_path,
            "--output", tmp.name,
            "--min-gap", str(INTERVAL_MIN_GAP_S),
            "--min-duration", str(INTERVAL_MIN_DURATION_S),
            "--pad", str(INTERVAL_PAD_S),
        ]
        if profile_path:
            cmd.extend(["--profile", profile_path])
        run_ego_qc(cmd)
        payload = json.loads(Path(tmp.name).read_text())
        report = payload[0] if payload else None
        return report.get("proposals", []) if report else []


def build_presence_spans(
    samples: list[HandPresenceSample], sample_period_s: float, merge_gap_s: float
) -> list[tuple[float, float]]:
    present = [s for s in samples if s.present]
    if not present:
        return []
    spans: list[tuple[float, float]] = []
    start = present[0].timestamp_s
    last_end = start + sample_period_s
    for s in present[1:]:
        if s.timestamp_s - last_end <= merge_gap_s:
            last_end = s.timestamp_s + sample_period_s
        else:
            spans.append((start, last_end))
            start = s.timestamp_s
            last_end = s.timestamp_s + sample_period_s
    spans.append((start, last_end))
    return spans


def merge_spans(spans: list[tuple[float, float]], gap_s: float) -> list[tuple[float, float]]:
    if not spans:
        return []
    ordered = sorted(spans)
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        if start - merged[-1][1] <= gap_s:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def overlap_s(s1: float, e1: float, s2: float, e2: float) -> float:
    return max(0.0, min(e1, e2) - max(s1, s2))


def intersect_proposals_with_hands(
    duration_s: float,
    proposals: list[dict[str, Any]],
    hand_samples: list[HandPresenceSample],
    sample_fps: float,
) -> list[dict[str, Any]]:
    """Intersect ego-qc activity proposals with hand presence spans."""
    if not proposals or not hand_samples:
        return []

    sample_period = 1.0 / max(sample_fps, 0.1)
    presence_spans = build_presence_spans(hand_samples, sample_period, INTERVAL_MIN_GAP_S)
    if not presence_spans:
        return []

    raw_spans: list[tuple[float, float]] = []
    for prop in proposals:
        ps, pe = float(prop["start_s"]), float(prop["end_s"])
        for hs, he in presence_spans:
            os_ = max(ps, hs)
            oe = min(pe, he)
            if oe > os_:
                raw_spans.append((
                    clamp(os_ - INTERVAL_PAD_S, 0.0, duration_s),
                    clamp(oe + INTERVAL_PAD_S, 0.0, duration_s),
                ))

    merged = merge_spans(raw_spans, INTERVAL_MIN_GAP_S)
    final = [(s, e) for s, e in merged if e - s >= INTERVAL_MIN_DURATION_S]

    results = []
    for start, end in final:
        window_samples = [
            s for s in hand_samples
            if overlap_s(s.timestamp_s, s.timestamp_s + sample_period, start, end) > 0
        ]
        present_count = sum(1 for s in window_samples if s.present)
        hand_fraction = present_count / len(window_samples) if window_samples else 0.0
        results.append({
            "start_s": round(start, 6),
            "end_s": round(end, 6),
            "duration_s": round(end - start, 6),
            "hand_presence_fraction": round(hand_fraction, 6),
        })
    return results


@register_stage("intervals")
class IntervalsStage:
    """ego-qc activity proposals + MediaPipe hand detection."""

    def run(self, ctx: StageContext) -> dict[str, Any]:
        egorec_path = ctx.download_input()

        proposals = load_activity_proposals(str(egorec_path))
        logger.info("Got %d activity proposals from ego-qc", len(proposals))

        hand_samples = detect_hand_presence(egorec_path, HAND_SAMPLE_FPS)
        logger.info("Got %d hand samples (%d with hands present)",
                     len(hand_samples), sum(1 for s in hand_samples if s.present))

        duration_s = 0.0
        if proposals:
            duration_s = max(float(p["end_s"]) for p in proposals)

        intervals = intersect_proposals_with_hands(
            duration_s, proposals, hand_samples, HAND_SAMPLE_FPS
        )
        logger.info("Produced %d hand-activity intervals", len(intervals))

        output_path = ctx.tmp_dir / "intervals.json"
        output_path.write_text(json.dumps({
            "proposals": proposals,
            "hand_samples_count": len(hand_samples),
            "hand_present_count": sum(1 for s in hand_samples if s.present),
            "intervals": intervals,
        }, indent=2))

        output_key = ctx.upload_file(output_path, "intervals.json", "application/json")
        return {
            "output_key": output_key,
            "interval_count": len(intervals),
            "proposal_count": len(proposals),
            "hand_sample_count": len(hand_samples),
        }
