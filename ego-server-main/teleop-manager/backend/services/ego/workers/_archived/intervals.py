"""Intervals worker: run ego-qc activity proposals + MediaPipe hand detection
on episodes to produce suggested_intervals for the review workflow.

Runnable standalone:
    PYTHONPATH=. python -m services.ego.workers.intervals
"""

import json
import os
import subprocess
import sys
import tempfile
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from services.ego.workers.base import (
    SCRATCH_DIR,
    R2_BUCKET,
    get_r2_client,
    get_sync_session,
    get_ego_qc,
    install_signal_handlers,
    is_shutdown_requested,
    r2_key_to_local_path,
)

# --- Constants ---

HAND_SAMPLE_FPS = 5.0
HAND_MIN_AREA_FRACTION = 0.01
HAND_MAX_SEGMENT_S = 20.0
HAND_MIN_DETECTION_CONFIDENCE = 0.5
INTERVAL_MIN_GAP_S = 8.0
INTERVAL_MIN_DURATION_S = 1.5
INTERVAL_PAD_S = 0.5

MEDIAPIPE_MODEL_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task"


# --- Hand detection dataclass ---

@dataclass(frozen=True)
class HandPresenceSample:
    timestamp_s: float
    hand_count: int
    max_area_fraction: float

    @property
    def present(self) -> bool:
        return self.hand_count > 0 and self.max_area_fraction >= HAND_MIN_AREA_FRACTION


# --- Utility functions ---

def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(value, upper))


def landmarks_area_fraction(landmarks: list) -> float:
    xs = [clamp(float(point.x), 0.0, 1.0) for point in landmarks]
    ys = [clamp(float(point.y), 0.0, 1.0) for point in landmarks]
    if not xs or not ys:
        return 0.0
    return max(0.0, (max(xs) - min(xs)) * (max(ys) - min(ys)))


def _get_hand_score(handedness: Any, idx: int) -> float:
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


# --- MediaPipe model download ---

def ensure_mediapipe_model() -> Path:
    cache_dir = SCRATCH_DIR / ".cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    model_path = cache_dir / "hand_landmarker.task"
    if model_path.exists():
        return model_path

    print(f"  [mediapipe] Downloading hand_landmarker.task to {model_path}...")
    import urllib.request
    urllib.request.urlretrieve(MEDIAPIPE_MODEL_URL, str(model_path))
    print(f"  [mediapipe] Downloaded ({model_path.stat().st_size} bytes)")
    return model_path


# --- Hand detection ---

_gpu_available: bool | None = None


def _try_gpu_delegate() -> bool:
    try:
        from mediapipe.tasks import python as mp_tasks
        from mediapipe.tasks.python import vision as mp_vision

        model_path = ensure_mediapipe_model()
        base_options = mp_tasks.BaseOptions(
            model_asset_path=str(model_path),
            delegate=mp_tasks.BaseOptions.Delegate.GPU,
        )
        options = mp_vision.HandLandmarkerOptions(
            base_options=base_options, num_hands=1,
        )
        with mp_vision.HandLandmarker.create_from_options(options) as _:
            pass
        return True
    except Exception:
        return False


def detect_hand_presence(mp4_path: str, sample_fps: float) -> list[HandPresenceSample]:
    """Run MediaPipe HandLandmarker on sampled frames from an MP4 file."""
    global _gpu_available
    import cv2
    import numpy as np
    import mediapipe as mp
    from mediapipe.tasks import python as mp_tasks
    from mediapipe.tasks.python import vision as mp_vision

    model_path = ensure_mediapipe_model()

    cap = cv2.VideoCapture(mp4_path)
    if not cap.isOpened():
        print(f"  [warning] Could not open MP4: {mp4_path}")
        return []

    source_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frame_step = max(int(round(source_fps / max(sample_fps, 0.1))), 1)

    if _gpu_available is None:
        _gpu_available = _try_gpu_delegate()
        print(f"  [mediapipe] GPU delegate: {'available' if _gpu_available else 'not available, using CPU'}")

    use_gpu = _gpu_available and os.environ.get("INTERVALS_NO_GPU") != "1"
    delegate = mp_tasks.BaseOptions.Delegate.GPU if use_gpu else mp_tasks.BaseOptions.Delegate.CPU
    base_options = mp_tasks.BaseOptions(
        model_asset_path=str(model_path),
        delegate=delegate,
    )
    options = mp_vision.HandLandmarkerOptions(
        base_options=base_options,
        num_hands=2,
        min_hand_detection_confidence=HAND_MIN_DETECTION_CONFIDENCE,
        min_hand_presence_confidence=HAND_MIN_DETECTION_CONFIDENCE,
        min_tracking_confidence=HAND_MIN_DETECTION_CONFIDENCE,
    )
    samples: list[HandPresenceSample] = []

    with mp_vision.HandLandmarker.create_from_options(options) as landmarker:
        frame_idx = 0
        while True:
            ret, bgr = cap.read()
            if not ret:
                break
            if frame_idx % frame_step != 0:
                frame_idx += 1
                continue

            timestamp_s = frame_idx / source_fps
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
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
            frame_idx += 1

    cap.release()
    return samples


# --- Activity proposals from ego-qc ---

def load_activity_proposals(egorec_path: str) -> list[dict[str, Any]]:
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
        cmd = [
            get_ego_qc(),
            "intervals", egorec_path,
            "--output", tmp.name,
            "--min-gap", str(INTERVAL_MIN_GAP_S),
            "--min-duration", str(INTERVAL_MIN_DURATION_S),
            "--pad", str(INTERVAL_PAD_S),
        ]
        print(f"  [ego-qc] {' '.join(cmd)}")
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"ego-qc intervals failed (exit {result.returncode}):\n{result.stderr}")
        payload = json.loads(Path(tmp.name).read_text())
        os.unlink(tmp.name)
        report = payload[0] if payload else None
        return report.get("proposals", []) if report else []


# --- Span merging logic ---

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


# --- File location helpers ---

def locate_egorec(r2_key: str) -> str:
    local_path = r2_key_to_local_path(r2_key)
    if local_path.exists():
        return str(local_path)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"  [download egorec] {r2_key} -> {local_path}")
    get_r2_client().download_file(R2_BUCKET, r2_key, str(local_path))
    return str(local_path)


def locate_mp4(episode) -> str | None:
    proxy_key = episode.proxy_video_key
    if not proxy_key:
        return None

    local_mp4 = SCRATCH_DIR / proxy_key
    if local_mp4.exists():
        return str(local_mp4)

    tmp_dir = SCRATCH_DIR / ".intervals_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    local_path = tmp_dir / Path(proxy_key).name
    print(f"  [download mp4] {proxy_key} -> {local_path}")
    get_r2_client().download_file(R2_BUCKET, proxy_key, str(local_path))
    return str(local_path)


# --- Main processing ---

def process_episode(episode) -> None:
    r2_key = episode.s3_key
    if not r2_key:
        raise ValueError(f"Episode {episode.id} has no s3_key")

    # 1. Locate .egorec
    egorec_path = locate_egorec(r2_key)

    # 2. Locate MP4
    mp4_path = locate_mp4(episode)
    if mp4_path is None:
        raise FileNotFoundError(f"MP4 not found for episode {episode.id}")

    # 3. Run ego-qc intervals on .egorec
    proposals = load_activity_proposals(str(egorec_path))
    print(f"  [proposals] {len(proposals)} activity proposals from ego-qc")

    # 4. Run MediaPipe on MP4
    hand_samples = detect_hand_presence(mp4_path, HAND_SAMPLE_FPS)
    present_count = sum(1 for s in hand_samples if s.present)
    print(f"  [hands] {len(hand_samples)} samples, {present_count} with hands present")

    # 5. Intersect
    duration_s = 0.0
    if proposals:
        duration_s = max(float(p["end_s"]) for p in proposals)

    intervals = intersect_proposals_with_hands(
        duration_s, proposals, hand_samples, HAND_SAMPLE_FPS
    )
    print(f"  [intervals] {len(intervals)} hand-activity intervals")

    # 6. Store in DB
    intervals_json = {
        "proposals": proposals,
        "hand_samples_count": len(hand_samples),
        "hand_present_count": present_count,
        "intervals": intervals,
    }
    with get_sync_session() as session:
        from core.domains.ego_episode.model import EgoEpisode
        ep = session.get(EgoEpisode, episode.id)
        if ep:
            ep.suggested_intervals = intervals_json
            session.commit()
    print(f"  [done] episode {episode.id} -> {len(intervals)} suggested intervals")


def main():
    install_signal_handlers()

    print("Intervals worker starting...")
    print(f"  ego-qc:      {get_ego_qc()}")
    print(f"  scratch dir: {SCRATCH_DIR}")
    print(f"  R2 bucket:   {R2_BUCKET}")
    print()

    from core.domains.ego_episode.repository import EgoEpisodeRepo

    processed = 0
    while not is_shutdown_requested():
        with get_sync_session() as session:
            episode = EgoEpisodeRepo.claim_for_intervals_sync(session)
            if episode is None:
                print("No more episodes needing intervals. Done.")
                break

            print(f"Processing episode {episode.id}: {episode.s3_key}")
            # Snapshot needed fields
            ep_id = episode.id
            ep_s3_key = episode.s3_key
            ep_proxy_video_key = episode.proxy_video_key
            session.commit()

        class _Ep:
            pass
        ep = _Ep()
        ep.id = ep_id
        ep.s3_key = ep_s3_key
        ep.proxy_video_key = ep_proxy_video_key

        try:
            process_episode(ep)
            processed += 1
        except Exception:
            tb = traceback.format_exc()
            print(f"  [error] {tb}", file=sys.stderr)

    print(f"\nIntervals worker finished. Processed {processed} episodes.")


if __name__ == "__main__":
    main()
