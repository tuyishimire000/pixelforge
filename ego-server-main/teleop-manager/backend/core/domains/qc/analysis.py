"""Real QC analysis for robotics episode data.

Reads parquet data from S3/MinIO and computes quality metrics:
- Manifest verification (all files exist + sizes match)
- Frame rate consistency & dropped frames
- Frozen frame detection (state AND action constant)
- Smoothness (jerk-based, normalized by action scale)
- Action-state alignment (Δstate correlation with lag search)
"""
import io
import json
import logging
from dataclasses import dataclass, field

import numpy as np
import pyarrow.parquet as pq

from core.infrastructure.s3_keys import (
    parquet_key as make_parquet_key,
    video_dir_prefix as make_video_dir_prefix,
    episode_video_suffix as make_episode_suffix,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Thresholds (tunable constants in one place)
# ---------------------------------------------------------------------------
MIN_FPS = 15.0                   # flag if below this
MAX_FPS = 120.0                  # flag if above this (likely a bug)
DROPPED_FRAMES_PCT = 0.05        # 5% of expected
FROZEN_THRESHOLD = 1e-4          # max abs diff to count as "frozen"
FROZEN_MIN_RUN = 15              # min consecutive frames for a frozen run
FROZEN_FLAG_TOTAL = 30           # total frozen frames to flag (>1s)
FROZEN_TRIM_FRAMES = 10          # ignore first/last N frames
ALIGNMENT_FLAG = 0.5             # below this -> flag
MIN_DURATION_SECS = 1.0          # flag episodes shorter than this
MIN_FRAMES = 10                  # flag episodes with fewer frames
ALIGNMENT_LAG_RANGE = range(1, 4)  # test lags 1, 2, 3

# --- V2 metric thresholds ---
IDLE_THRESHOLD = 0.01            # L2 norm below this = idle
IDLE_FLAG_PCT = 0.30             # flag if >30% idle
VIDEO_FRAME_TOLERANCE = 2        # allow +/-2 frames mismatch

# --- Z-score flagging (mean jerk & action magnitude) ---
ZSCORE_FLAG_THRESHOLD = 1.6      # flag if |z| > 1.6 std devs from collection mean
ZSCORE_MIN_SAMPLES = 5           # need at least N episodes before z-score flagging

REQUIRED_COLUMNS = {"observation.state", "action"}


@dataclass
class EdgeQcStats:
    """Pre-computed QC stats from station (edge)."""
    frame_count: int = 0
    duration_secs: float = 0.0
    hz_measured: float = 0.0
    dropped_frames: int = 0
    frozen_frame_count: int = 0
    alignment_score: float | None = None
    mean_jerk: float | None = None
    max_jerk: float | None = None
    mean_action_norm: float | None = None
    max_action_norm: float | None = None
    idle_frame_count: int = 0
    start_state: list[float] | None = None
    end_state: list[float] | None = None
    parquet_frame_count: int = 0
    video_frame_count: int | None = None
    video_frame_aligned: bool | None = None
    flags: list[str] = field(default_factory=list)
    status: str = "needs_review"
    notes: str | None = None


@dataclass
class QcMetrics:
    """Container for all QC metric results."""
    status: str = "needs_review"
    manifest_verified: bool | None = None
    hz_variance: float | None = None
    dropped_frames: int | None = None
    frozen_frame_count: int | None = None
    alignment_score: float | None = None
    # V2 metrics
    mean_jerk: float | None = None
    max_jerk: float | None = None
    mean_action_norm: float | None = None
    max_action_norm: float | None = None
    idle_frame_count: int | None = None
    start_state: list[float] | None = None
    end_state: list[float] | None = None
    video_frame_aligned: bool | None = None
    video_frame_count: int | None = None
    parquet_frame_count: int | None = None
    notes: str | None = None
    flags: list[str] = field(default_factory=list)

    def add_flag(self, msg: str) -> None:
        self.flags.append(msg)

    def finalize(self) -> None:
        if self.flags:
            self.status = "flagged"
            existing = self.notes or ""
            flag_text = "; ".join(self.flags)
            self.notes = f"{existing}; {flag_text}".strip("; ") if existing else flag_text


# ---------------------------------------------------------------------------
# Edge QC stats (pre-computed on station)
# ---------------------------------------------------------------------------

def try_load_edge_qc_stats(
    s3_client,
    bucket: str,
    s3_prefix: str,
    episode_index: int = 0,
) -> EdgeQcStats | None:
    """Try to load pre-computed QC stats from edge (station).

    Returns EdgeQcStats if found and valid, None otherwise.

    Looks for the per-episode file first (meta/qc_stats/episode_NNNNNN.json),
    then falls back to the legacy shared file (meta/qc_stats.json) for
    uploads from older station builds.
    """
    per_episode_key = f"{s3_prefix}/meta/qc_stats/episode_{episode_index:06d}.json"
    legacy_key = f"{s3_prefix}/meta/qc_stats.json"

    for key in (per_episode_key, legacy_key):
        try:
            resp = s3_client.get_object(Bucket=bucket, Key=key)
            data = json.loads(resp["Body"].read())
            stats = EdgeQcStats(
                frame_count=data.get("frame_count", 0),
                duration_secs=data.get("duration_secs", 0.0),
                hz_measured=data.get("hz_measured", 0.0),
                dropped_frames=data.get("dropped_frames", 0),
                frozen_frame_count=data.get("frozen_frame_count", 0),
                alignment_score=data.get("alignment_score"),
                mean_jerk=data.get("mean_jerk"),
                max_jerk=data.get("max_jerk"),
                mean_action_norm=data.get("mean_action_norm"),
                max_action_norm=data.get("max_action_norm"),
                idle_frame_count=data.get("idle_frame_count", 0),
                start_state=data.get("start_state"),
                end_state=data.get("end_state"),
                parquet_frame_count=data.get("parquet_frame_count", 0),
                video_frame_count=data.get("video_frame_count"),
                video_frame_aligned=data.get("video_frame_aligned"),
                flags=data.get("flags", []),
                status=data.get("status", "needs_review"),
                notes=data.get("notes"),
            )
            # Reject edge stats with 0 parquet rows — the station read
            # the parquet before it was written or this is a stale shared
            # file from a different (empty) episode.
            if stats.parquet_frame_count == 0:
                logger.warning(
                    "Ignoring edge QC from %s: parquet_frame_count=0", key,
                )
                continue
            return stats
        except s3_client.exceptions.NoSuchKey:
            continue  # try next key
        except Exception:
            logger.debug("Could not load edge QC stats from %s", key, exc_info=True)
            continue  # try next key
    return None


def edge_stats_to_metrics(edge: EdgeQcStats) -> QcMetrics:
    """Convert edge-computed stats to QcMetrics for uniform processing."""
    metrics = QcMetrics(
        status=edge.status,
        manifest_verified=True,  # Station verified locally before upload
        hz_variance=edge.hz_measured,
        dropped_frames=edge.dropped_frames,
        frozen_frame_count=edge.frozen_frame_count,
        alignment_score=edge.alignment_score,
        mean_jerk=edge.mean_jerk,
        max_jerk=edge.max_jerk,
        mean_action_norm=edge.mean_action_norm,
        max_action_norm=edge.max_action_norm,
        idle_frame_count=edge.idle_frame_count,
        start_state=edge.start_state,
        end_state=edge.end_state,
        video_frame_aligned=edge.video_frame_aligned,
        video_frame_count=edge.video_frame_count,
        parquet_frame_count=edge.parquet_frame_count,
        flags=list(edge.flags),  # copy
    )
    if edge.notes:
        metrics.notes = edge.notes
    return metrics


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------
def run_qc_analysis(
    s3_client,
    bucket: str,
    s3_prefix: str,
    episode_index: int,
    frame_count: int,
    duration_secs: float,
    target_fps: int | None = None,
) -> QcMetrics:
    """Run all QC checks and return metrics + flags.

    Each check is wrapped in try/except — failures are logged and noted,
    other checks continue. Never fail-silent.
    """
    metrics = QcMetrics()

    # --- Manifest verification ---
    try:
        metrics.manifest_verified = check_manifest(
            s3_client, bucket, s3_prefix, episode_index
        )
        if not metrics.manifest_verified:
            metrics.add_flag("Manifest: files missing or size mismatch")
    except Exception as exc:
        logger.exception("Manifest check failed for episode %d", episode_index)
        metrics.manifest_verified = False
        metrics.add_flag(f"qc_error: manifest check failed: {_short(exc)}")

    # --- Read parquet for data-based checks ---
    # Read parquet FIRST so we can use its row count for hz/dropped.
    states = None
    actions = None
    parquet_rows: int | None = None
    try:
        table = _read_parquet_from_s3(s3_client, bucket, s3_prefix, episode_index)
        if table is not None:
            parquet_rows = len(table)

            # Parquet structure verification
            parquet_ok, parquet_issues = check_parquet_structure(table)
            if not parquet_ok:
                metrics.add_flag(f"Parquet structure: {parquet_issues}")

            # Extract numpy arrays
            if "observation.state" in table.column_names:
                states = _list_to_numpy(table.column("observation.state"))
            if "action" in table.column_names:
                actions = _list_to_numpy(table.column("action"))
    except Exception as exc:
        logger.exception("Parquet read failed for episode %d", episode_index)
        metrics.add_flag(f"qc_error: parquet read failed: {_short(exc)}")

    # --- Derive duration from parquet + target_fps when DB has duration=0 ---
    # This happens when the station's update_episode call (which sets
    # frame_count/duration_secs) failed silently after the create call.
    if duration_secs <= 0 and parquet_rows and parquet_rows > 0:
        fps_guess = target_fps or 30
        duration_secs = parquet_rows / fps_guess
        logger.info(
            "Derived duration_secs=%.1f from parquet_rows=%d / fps=%d for episode %d",
            duration_secs, parquet_rows, fps_guess, episode_index,
        )

    # Duration sanity check
    if duration_secs < MIN_DURATION_SECS:
        metrics.add_flag(f"Duration anomaly: {duration_secs:.1f}s")

    # --- Hz & dropped frames ---
    # Use parquet row count as ground truth when available, because the DB
    # frame_count double-counts across cameras (N cameras × actual frames).
    try:
        effective_frames = parquet_rows if parquet_rows is not None else frame_count
        actual_fps, dropped = compute_hz_and_dropped(effective_frames, duration_secs, target_fps=target_fps)
        metrics.hz_variance = actual_fps  # store the measured fps
        metrics.dropped_frames = dropped
        if actual_fps is not None:
            if actual_fps < MIN_FPS:
                metrics.add_flag(f"Low sample rate: {actual_fps:.1f} fps (<{MIN_FPS})")
            elif actual_fps > MAX_FPS:
                metrics.add_flag(f"Abnormal sample rate: {actual_fps:.1f} fps (>{MAX_FPS})")
        if dropped is not None and effective_frames > 0:
            if dropped / max(effective_frames, 1) > DROPPED_FRAMES_PCT:
                metrics.add_flag(f"Dropped frames: {dropped} ({dropped / effective_frames * 100:.1f}%)")
    except Exception as exc:
        logger.exception("Hz/dropped check failed for episode %d", episode_index)
        metrics.add_flag(f"qc_error: hz/dropped check failed: {_short(exc)}")

    # --- Frozen frame detection ---
    if states is not None and actions is not None:
        try:
            metrics.frozen_frame_count = compute_frozen_frames(states, actions)
            if metrics.frozen_frame_count > FROZEN_FLAG_TOTAL:
                metrics.add_flag(
                    f"Frozen frames: {metrics.frozen_frame_count} (>{FROZEN_FLAG_TOTAL})"
                )
        except Exception as exc:
            logger.exception("Frozen check failed for episode %d", episode_index)
            metrics.add_flag(f"qc_error: frozen check failed: {_short(exc)}")

    # --- Alignment ---
    if states is not None and actions is not None and len(states) > 3:
        try:
            score, best_lag = compute_alignment(states, actions)
            metrics.alignment_score = score
            if best_lag != 1:
                existing = metrics.notes or ""
                lag_note = f"alignment_best_lag={best_lag}"
                metrics.notes = f"{existing}; {lag_note}".strip("; ") if existing else lag_note
            if score is not None and score < ALIGNMENT_FLAG:
                metrics.add_flag(
                    f"Low alignment: {score:.3f} (<{ALIGNMENT_FLAG})"
                )
        except Exception as exc:
            logger.exception("Alignment check failed for episode %d", episode_index)
            metrics.add_flag(f"qc_error: alignment check failed: {_short(exc)}")

    # --- Store parquet row count ---
    metrics.parquet_frame_count = parquet_rows

    # --- Jerk analysis ---
    # Raw metrics computed here; flagging is done via z-score in apply_zscore_flags()
    if states is not None and duration_secs > 0:
        try:
            effective_frames = parquet_rows if parquet_rows is not None else frame_count
            fps = effective_frames / duration_secs if duration_secs > 0 else 30.0
            mean_j, max_j = compute_jerk(states, fps)
            metrics.mean_jerk = mean_j
            metrics.max_jerk = max_j
        except Exception as exc:
            logger.exception("Jerk check failed for episode %d", episode_index)
            metrics.add_flag(f"qc_error: jerk check failed: {_short(exc)}")

    # --- Action magnitude ---
    # Raw metrics computed here; flagging for mean_action_norm done via z-score
    # in apply_zscore_flags(). Idle % flag remains absolute.
    if actions is not None:
        try:
            mean_norm, max_norm, idle_count = compute_action_magnitude(actions)
            metrics.mean_action_norm = mean_norm
            metrics.max_action_norm = max_norm
            metrics.idle_frame_count = idle_count
            if idle_count is not None and len(actions) > 0:
                idle_pct = idle_count / len(actions)
                if idle_pct > IDLE_FLAG_PCT:
                    metrics.add_flag(f"High idle: {idle_count}/{len(actions)} ({idle_pct:.0%} >{IDLE_FLAG_PCT:.0%})")
        except Exception as exc:
            logger.exception("Action magnitude check failed for episode %d", episode_index)
            metrics.add_flag(f"qc_error: action magnitude check failed: {_short(exc)}")

    # --- Start/end state ---
    if states is not None and len(states) > 0:
        try:
            start, end = extract_start_end_state(states)
            metrics.start_state = start
            metrics.end_state = end
        except Exception as exc:
            logger.exception("Start/end state extraction failed for episode %d", episode_index)
            metrics.add_flag(f"qc_error: start/end state failed: {_short(exc)}")

    # --- Video-parquet frame alignment ---
    if parquet_rows is not None:
        try:
            aligned, vid_frames = check_video_frame_alignment(
                s3_client, bucket, s3_prefix, episode_index, parquet_rows
            )
            metrics.video_frame_aligned = aligned
            metrics.video_frame_count = vid_frames
            if aligned is False:
                metrics.add_flag(
                    f"Video-parquet mismatch: video={vid_frames} parquet={parquet_rows}"
                )
        except Exception as exc:
            logger.exception("Video alignment check failed for episode %d", episode_index)
            metrics.add_flag(f"qc_error: video alignment check failed: {_short(exc)}")

    # NOTE: finalize() is NOT called here. Callers must apply z-score flags
    # (via apply_zscore_flags) then call metrics.finalize() themselves.
    return metrics


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------

def check_manifest(
    s3_client, bucket: str, prefix: str, episode_index: int
) -> bool:
    """Read per-episode manifest JSON from S3, head_object each file, verify sizes.

    Station uploader writes manifests at:
        {prefix}/manifests/episode_{index:06d}.json
    Each entry uses 'relative_path' (relative to prefix) and 'size'.
    """
    manifest_key = f"{prefix}/manifests/episode_{episode_index:06d}.json"
    try:
        resp = s3_client.get_object(Bucket=bucket, Key=manifest_key)
        manifest = json.loads(resp["Body"].read())
    except s3_client.exceptions.NoSuchKey:
        logger.warning("No manifest at %s", manifest_key)
        return False
    except Exception:
        logger.warning("Could not read manifest at %s", manifest_key, exc_info=True)
        return False

    files = manifest.get("files", manifest if isinstance(manifest, list) else [])
    if not files:
        return False

    for entry in files:
        # Station writes 'relative_path' (relative to dataset prefix)
        rel_path = (
            entry.get("relative_path")
            or entry.get("key")
            or entry.get("path", "")
        )
        if not rel_path:
            continue
        # Build full S3 key from prefix + relative path
        full_key = f"{prefix}/{rel_path}" if not rel_path.startswith(prefix) else rel_path
        expected_size = entry.get("size")
        try:
            head = s3_client.head_object(Bucket=bucket, Key=full_key)
            if expected_size is not None and head["ContentLength"] != expected_size:
                logger.warning(
                    "Size mismatch for %s: expected %d, got %d",
                    full_key, expected_size, head["ContentLength"],
                )
                return False
        except Exception:
            logger.warning("File missing in S3: %s", full_key)
            return False

    return True


def check_parquet_structure(table) -> tuple[bool, str]:
    """Verify required columns exist and no NaN in state/action."""
    issues = []
    col_names = set(table.column_names)
    missing = REQUIRED_COLUMNS - col_names
    if missing:
        issues.append(f"missing columns: {missing}")

    for col_name in ("observation.state", "action"):
        if col_name not in col_names:
            continue
        arr = _list_to_numpy(table.column(col_name))
        if arr is not None and np.isnan(arr).any():
            issues.append(f"NaN in {col_name}")

    if issues:
        return False, "; ".join(issues)
    return True, ""


def compute_hz_and_dropped(
    frame_count: int,
    duration_secs: float,
    target_fps: int | None = None,
) -> tuple[float | None, int | None]:
    """Compute actual fps and estimate dropped frames.

    Returns (actual_fps, dropped_estimate). When target_fps is provided
    (e.g. from the recorder's known 30 fps), it is used directly instead
    of guessing via round(actual_fps).
    """
    if duration_secs <= 0 or frame_count <= 0:
        return None, None

    actual_fps = frame_count / duration_secs
    nominal_fps = target_fps if target_fps is not None else round(actual_fps)
    expected_frames = round(duration_secs * nominal_fps)
    dropped = max(0, expected_frames - frame_count)
    return round(actual_fps, 2), dropped


def compute_frozen_frames(states: np.ndarray, actions: np.ndarray) -> int:
    """Count frozen frames: runs where both state AND action are constant.

    Excludes first/last FROZEN_TRIM_FRAMES to avoid false positives from
    intentional start/end pauses.
    """
    if len(states) < FROZEN_MIN_RUN + 2 * FROZEN_TRIM_FRAMES:
        return 0

    # Trim start/end
    trimmed_states = states[FROZEN_TRIM_FRAMES:-FROZEN_TRIM_FRAMES]
    trimmed_actions = actions[FROZEN_TRIM_FRAMES:-FROZEN_TRIM_FRAMES]

    # Max abs diff per consecutive pair
    state_diffs = np.max(np.abs(np.diff(trimmed_states, axis=0)), axis=1)
    action_diffs = np.max(np.abs(np.diff(trimmed_actions, axis=0)), axis=1)

    # Both state AND action must be frozen
    frozen_mask = (state_diffs < FROZEN_THRESHOLD) & (action_diffs < FROZEN_THRESHOLD)

    # Count frames in runs of length >= FROZEN_MIN_RUN
    total_frozen = 0
    run_length = 0
    for is_frozen in frozen_mask:
        if is_frozen:
            run_length += 1
        else:
            if run_length >= FROZEN_MIN_RUN:
                total_frozen += run_length
            run_length = 0
    if run_length >= FROZEN_MIN_RUN:
        total_frozen += run_length

    return total_frozen


def _is_position_control(states: np.ndarray, actions: np.ndarray) -> bool:
    """Detect if actions are absolute position targets (vs velocity commands).

    Position control: action[t] ≈ state[t] (same space, small offset).
    Velocity control: action[t] ≈ Δstate (different magnitude/distribution).
    """
    n_joints = min(states.shape[1], actions.shape[1])
    corrs = []
    for j in range(n_joints):
        if np.std(actions[:, j]) < 1e-10 or np.std(states[:, j]) < 1e-10:
            continue
        corr = np.corrcoef(actions[:, j], states[:, j])[0, 1]
        if not np.isnan(corr):
            corrs.append(corr)
    if not corrs:
        return False
    return float(np.mean(corrs)) > 0.95


def _alignment_position_control(
    states: np.ndarray, actions: np.ndarray
) -> tuple[float | None, int]:
    """Alignment for position-controlled robots.

    Correlates commanded displacement (action[t] - state[t]) with actual
    displacement (state[t+1] - state[t]).  High correlation means the robot
    faithfully tracks the target position.
    """
    n_joints = min(states.shape[1], actions.shape[1])
    if n_joints == 0 or len(states) < 3:
        return None, 1

    best_score = -1.0
    best_lag = 1

    for lag in ALIGNMENT_LAG_RANGE:
        if len(states) <= lag:
            continue
        cmd_delta = actions[:-lag, :n_joints] - states[:-lag, :n_joints]
        actual_delta = states[lag:, :n_joints] - states[:-lag, :n_joints]
        corrs = []
        for j in range(n_joints):
            if np.std(cmd_delta[:, j]) < 1e-10 or np.std(actual_delta[:, j]) < 1e-10:
                continue
            corr = np.corrcoef(cmd_delta[:, j], actual_delta[:, j])[0, 1]
            if not np.isnan(corr):
                corrs.append(corr)
        if corrs:
            mean_corr = float(np.mean(corrs))
            if mean_corr > best_score:
                best_score = mean_corr
                best_lag = lag

    if best_score < 0:
        return None, 1
    return round(best_score, 4), best_lag


def _alignment_velocity_control(
    states: np.ndarray, actions: np.ndarray
) -> tuple[float | None, int]:
    """Alignment for velocity-controlled robots.

    Correlates action[t] with Δstate (state[t+lag] - state[t+lag-1]).
    """
    n_joints = min(states.shape[1], actions.shape[1])
    if n_joints == 0:
        return None, 1

    best_score = -1.0
    best_lag = 1

    for lag in ALIGNMENT_LAG_RANGE:
        if len(states) <= lag + 1 or len(actions) <= lag:
            continue

        delta_state = states[lag:] - states[lag - 1:-1]
        max_len = min(len(delta_state), len(actions) - lag + 1)
        if max_len < 2:
            continue
        a = actions[:max_len, :n_joints]
        ds = delta_state[:max_len, :n_joints]

        corrs = []
        for j in range(n_joints):
            a_j = a[:, j]
            ds_j = ds[:, j]
            if np.std(a_j) < 1e-10 or np.std(ds_j) < 1e-10:
                continue
            corr = np.corrcoef(a_j, ds_j)[0, 1]
            if not np.isnan(corr):
                corrs.append(corr)

        if corrs:
            mean_corr = float(np.mean(corrs))
            if mean_corr > best_score:
                best_score = mean_corr
                best_lag = lag

    if best_score < 0:
        return None, 1
    return round(best_score, 4), best_lag


def compute_alignment(
    states: np.ndarray, actions: np.ndarray
) -> tuple[float | None, int]:
    """Compute action-state alignment, trying both control modes.

    Runs both position-control and velocity-control alignment and returns
    whichever produces the higher score. This avoids relying on the
    control-mode heuristic which can misclassify borderline cases
    (e.g. position-controlled robots with action-state correlation ~0.85).
    """
    pos_score, pos_lag = _alignment_position_control(states, actions)
    vel_score, vel_lag = _alignment_velocity_control(states, actions)

    # Pick the mode that produced a higher score
    if pos_score is not None and vel_score is not None:
        if pos_score >= vel_score:
            return pos_score, pos_lag
        return vel_score, vel_lag
    if pos_score is not None:
        return pos_score, pos_lag
    if vel_score is not None:
        return vel_score, vel_lag
    return None, 1


# ---------------------------------------------------------------------------
# V2 checks
# ---------------------------------------------------------------------------

def compute_jerk(states: np.ndarray, fps: float) -> tuple[float | None, float | None]:
    """Compute mean and max jerk (3rd derivative of state), normalized by fps.

    Returns (mean_jerk, max_jerk). Needs at least 4 frames for 3-order diff.
    """
    if len(states) < 4 or fps <= 0:
        return None, None

    dt = 1.0 / fps
    # 3rd order finite difference
    d3 = np.diff(states, n=3, axis=0)
    # Normalize by dt^3
    d3_normalized = d3 / (dt ** 3)
    # L2 norm per frame
    norms = np.linalg.norm(d3_normalized, axis=1)
    return round(float(np.mean(norms)), 4), round(float(np.max(norms)), 4)


def compute_action_magnitude(
    actions: np.ndarray,
) -> tuple[float | None, float | None, int | None]:
    """Compute mean/max L2 norm of action vectors and count idle frames.

    Returns (mean_norm, max_norm, idle_count).
    """
    if len(actions) == 0:
        return None, None, None

    norms = np.linalg.norm(actions, axis=1)
    idle_count = int(np.sum(norms < IDLE_THRESHOLD))
    return (
        round(float(np.mean(norms)), 4),
        round(float(np.max(norms)), 4),
        idle_count,
    )


def apply_zscore_flags(
    metrics: QcMetrics,
    collection_stats: dict[str, tuple[float, float, int]],
) -> None:
    """Flag mean_jerk and mean_action_norm if they exceed ZSCORE_FLAG_THRESHOLD
    standard deviations from the collection mean.

    collection_stats maps metric name -> (mean, std, count).
    Skips flagging when count < ZSCORE_MIN_SAMPLES or std ~ 0.
    Must be called before metrics.finalize().
    """
    checks = [
        ("mean_jerk", metrics.mean_jerk, "High mean jerk"),
        ("mean_action_norm", metrics.mean_action_norm, "High action magnitude"),
    ]
    for key, value, label in checks:
        if value is None or key not in collection_stats:
            continue
        mean, std, count = collection_stats[key]
        if count < ZSCORE_MIN_SAMPLES or std < 1e-10:
            continue
        z = (value - mean) / std
        if abs(z) > ZSCORE_FLAG_THRESHOLD:
            metrics.add_flag(f"{label}: z={z:+.2f} (>{ZSCORE_FLAG_THRESHOLD}\u03c3, val={value:.1f}, \u03bc={mean:.1f})")


def extract_start_end_state(
    states: np.ndarray,
) -> tuple[list[float], list[float]]:
    """Extract the first and last frame state vectors."""
    return states[0].tolist(), states[-1].tolist()


def check_video_frame_alignment(
    s3_client,
    bucket: str,
    prefix: str,
    episode_index: int,
    parquet_rows: int,
) -> tuple[bool | None, int | None]:
    """Compare video frame count against parquet row count.

    Uses PyAV to probe the first video file found for this episode.
    Returns (aligned, video_frame_count). Gracefully handles missing PyAV.
    """
    try:
        import av
    except ImportError:
        logger.debug("PyAV not installed, skipping video frame alignment check")
        return True, None

    video_prefix = make_video_dir_prefix(prefix, episode_index)
    episode_suffix = make_episode_suffix(episode_index)

    try:
        resp = s3_client.list_objects_v2(Bucket=bucket, Prefix=video_prefix)
    except Exception:
        logger.warning("Failed to list video objects for alignment check", exc_info=True)
        return None, None

    # Find first matching video
    for obj in resp.get("Contents", []):
        key = obj["Key"]
        if not key.endswith(episode_suffix):
            continue
        try:
            video_resp = s3_client.get_object(Bucket=bucket, Key=key)
            video_bytes = video_resp["Body"].read()

            container = av.open(io.BytesIO(video_bytes))
            stream = container.streams.video[0]
            vid_frames = stream.frames

            # Fragmented MP4 (frag_keyframe+empty_moov) doesn't store
            # the frame count in the header — stream.frames is 0.
            # Fall back to demuxing packets to count frames.
            if vid_frames <= 0:
                vid_frames = sum(
                    1 for _ in container.demux(stream)
                    if _.size > 0
                )

            container.close()

            if vid_frames <= 0:
                return None, None

            aligned = abs(vid_frames - parquet_rows) <= VIDEO_FRAME_TOLERANCE
            return aligned, vid_frames
        except Exception:
            logger.warning("Failed to probe video %s", key, exc_info=True)
            return None, None

    # No video files found
    return None, None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _read_parquet_from_s3(s3_client, bucket: str, prefix: str, episode_index: int):
    """Read the episode parquet file from S3. Returns pyarrow Table or None."""
    key = make_parquet_key(prefix, episode_index)

    try:
        resp = s3_client.get_object(Bucket=bucket, Key=key)
        buf = io.BytesIO(resp["Body"].read())
        # Only read required columns if they exist
        pf = pq.ParquetFile(buf)
        # Use Arrow-level names (not flattened parquet names) so that
        # nested types like list<float> keep their real column name
        # (e.g. "observation.state") instead of the child name ("item").
        available = set(pf.schema_arrow.names)
        columns = list(REQUIRED_COLUMNS & available)
        # Also include index and frame_index if present
        for extra in ("index", "frame_index"):
            if extra in available:
                columns.append(extra)
        return pf.read(columns=columns) if columns else pf.read()
    except s3_client.exceptions.NoSuchKey:
        logger.warning("Parquet not found at %s", key)
        return None
    except Exception:
        logger.warning("Failed to read parquet at %s", key, exc_info=True)
        return None


def _list_to_numpy(column) -> np.ndarray | None:
    """Convert a pyarrow list<float> column to a 2D numpy array."""
    try:
        # Each row is a list of floats
        arrays = [row.as_py() for row in column]
        if not arrays or arrays[0] is None:
            return None
        return np.array(arrays, dtype=np.float32)
    except Exception:
        logger.warning("Failed to convert column to numpy", exc_info=True)
        return None


def _short(exc: Exception, max_len: int = 200) -> str:
    """Sanitize exception message for notes based on environment."""
    from core.infrastructure.config import settings
    if settings.debug:
        msg = str(exc)
        return msg[:max_len] if len(msg) > max_len else msg
    else:
        return "Internal error occurred"
