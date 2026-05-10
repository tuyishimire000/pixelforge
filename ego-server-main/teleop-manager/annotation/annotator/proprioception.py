"""Proprioception extraction from episode parquet files.

Reads observation.state columns from LeRobot v2.1 parquet data and produces:
- Discrete events via per-arm PELT on speed and gripper signals
- Coarse motion phases (approach, active_manipulation, retract, idle)
- Unified changepoint list for the description grid
- Raw joint positions (gripper-stripped) for backward compatibility

Handles both single-arm (7-DOF) and bimanual (14-DOF) configurations.
"""

from __future__ import annotations

import numpy as np
import pyarrow.parquet as pq

from annotator.schemas import (
    MotionPhase,
    PipelineConfig,
    ProprioceptionEvent,
    ProprioceptionResult,
    seconds_to_frames,
)


def extract_proprioception(
    parquet_path: str,
    fps: float = 30.0,
    config: PipelineConfig | None = None,
) -> ProprioceptionResult:
    """Extract proprioception data from an episode parquet file.

    Parameters
    ----------
    parquet_path:
        Path to a LeRobot v2.1 episode parquet file containing an
        ``observation.state`` column of ``list<float>``.
    fps:
        Recording frame rate (used for time conversion).
    config:
        Pipeline configuration (thresholds). Uses defaults if *None*.

    Returns
    -------
    ProprioceptionResult
        Events, motion phases, frame count, bimanual flag, unified
        changepoints, and raw joint positions.
    """
    if config is None:
        config = PipelineConfig()

    # ------------------------------------------------------------------
    # 1. Read parquet and extract observation.state
    # ------------------------------------------------------------------
    table = pq.read_table(parquet_path)
    state_col = table.column("observation.state")
    states = np.array([row.as_py() for row in state_col])

    n_frames = states.shape[0]
    n_dims = states.shape[1]

    # ------------------------------------------------------------------
    # 2. Detect dimensionality
    # ------------------------------------------------------------------
    if n_dims == 14:
        is_bimanual = True
    elif n_dims == 7:
        is_bimanual = False
    elif n_dims == 8:
        # 6 joints + 2 gripper values (e.g. left/right finger) → merge to 7
        is_bimanual = False
        states = np.column_stack([
            states[:, :6],
            states[:, 6:8].mean(axis=1),
        ])
        n_dims = 7
    else:
        raise ValueError(
            f"Unexpected observation.state dimensionality: {n_dims}. "
            "Expected 7 (single-arm), 8 (single-arm + 2-finger gripper), or 14 (bimanual)."
        )

    # ------------------------------------------------------------------
    # 3. Per-arm PELT-based event detection
    # ------------------------------------------------------------------
    events: list[ProprioceptionEvent] = []
    all_changepoints: list[int] = []
    per_arm_speed_data: dict[str, tuple[np.ndarray, list[int]]] = {}

    # Convert seconds-based config to frame counts at this episode's FPS
    speed_min_size = seconds_to_frames(config.pelt_speed_min_seconds, fps)
    gripper_min_size = seconds_to_frames(config.pelt_gripper_min_seconds, fps)
    smoothing_window = seconds_to_frames(config.speed_smoothing_seconds, fps, floor=0)

    if is_bimanual:
        arms = [("left", states[:, 0:7]), ("right", states[:, 7:14])]
    else:
        arms = [("single", states[:, 0:7])]

    for arm_name, arm_states in arms:
        speed, gripper = _prepare_arm_signals(
            arm_states, fps, smoothing_window
        )

        # PELT on speed signal
        speed_cps = _run_pelt_on_signal(
            speed,
            penalty_range=config.pelt_speed_penalty_range,
            min_size=speed_min_size,
            cost_model=config.pelt_cost_model_speed,
            use_crops=config.use_crops,
            crops_n_steps=config.crops_n_steps,
        )
        events.extend(
            _classify_speed_changepoints(
                speed, speed_cps, arm_name, fps,
                min_delta=config.speed_event_min_delta,
                min_size=speed_min_size,
                still_threshold=config.still_speed_threshold,
            )
        )
        all_changepoints.extend(speed_cps)

        # Store per-arm speed data for motion segments
        per_arm_speed_data[arm_name] = (speed, speed_cps)

        # PELT on gripper signal
        gripper_cps = _run_pelt_on_signal(
            gripper,
            penalty_range=config.pelt_gripper_penalty_range,
            min_size=gripper_min_size,
            cost_model=config.pelt_cost_model_gripper,
            use_crops=config.use_crops,
            crops_n_steps=config.crops_n_steps,
        )
        events.extend(
            _classify_gripper_changepoints(
                gripper, gripper_cps, arm_name, fps,
                min_delta=config.gripper_event_min_delta,
                min_size=gripper_min_size,
            )
        )
        all_changepoints.extend(gripper_cps)

        # Return-to-home (heuristic, not PELT)
        rth = _detect_return_home(arm_states, speed, arm_name, fps)
        if rth is not None:
            events.append(rth)

    # Deduplicate and sort changepoints
    changepoints = sorted(set(all_changepoints))

    # ------------------------------------------------------------------
    # 4. Motion segments (PELT-based, per-arm)
    # ------------------------------------------------------------------
    per_arm_phases: dict[str, list[MotionPhase]] = {}
    for arm_name, (speed, speed_cps) in per_arm_speed_data.items():
        per_arm_phases[arm_name] = _build_pelt_segments(
            speed, speed_cps, fps, arm_name,
            still_threshold=config.still_speed_threshold,
            min_delta=config.speed_event_min_delta,
        )

    # Global motion phases = single-arm segments or merged for display
    if is_bimanual:
        # For bimanual, global phases are less useful; use first arm as fallback
        motion_phases = next(iter(per_arm_phases.values()), [])
    else:
        arm_key = next(iter(per_arm_phases.keys()), None)
        motion_phases = per_arm_phases.get(arm_key, []) if arm_key else []

    # ------------------------------------------------------------------
    # 5. Joint positions (backward compatibility)
    # ------------------------------------------------------------------
    joint_positions = extract_joint_positions(states, is_bimanual)

    # ------------------------------------------------------------------
    # 6. Sort events and return
    # ------------------------------------------------------------------
    events.sort(key=lambda e: e.frame_index)

    # ------------------------------------------------------------------
    # 7. Gripper home-state detection
    # ------------------------------------------------------------------
    gripper_home_states = detect_gripper_home_state(
        states, fps, is_bimanual, per_arm_phases,
    )

    return ProprioceptionResult(
        events=events,
        motion_phases=motion_phases,
        frame_count=n_frames,
        is_bimanual=is_bimanual,
        fps=fps,
        joint_positions=joint_positions,
        changepoints=changepoints,
        per_arm_motion_phases=per_arm_phases if is_bimanual else None,
        gripper_home_states=gripper_home_states,
    )


# ======================================================================
# Signal preparation
# ======================================================================


def _prepare_arm_signals(
    arm_states: np.ndarray,
    fps: float,
    smoothing_window: int = 7,
) -> tuple[np.ndarray, np.ndarray]:
    """Prepare per-arm speed and gripper signals for PELT.

    Parameters
    ----------
    arm_states:
        Array of shape (N, 7) — 6 joints + 1 gripper.
    fps:
        Recording frame rate.
    smoothing_window:
        Rolling mean window for speed signal. 0 to disable.

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        (speed, gripper) both shape (N,).
    """
    joints = arm_states[:, :6]
    gripper = arm_states[:, 6]
    n = len(arm_states)

    if n < 2:
        return np.zeros(n), gripper

    # Joint velocities → speed (L2 norm)
    velocities = np.diff(joints, axis=0) * fps
    speed_raw = np.linalg.norm(velocities, axis=1)
    # Prepend 0 so shape matches frame count
    speed = np.concatenate([[0.0], speed_raw])

    # Optional rolling mean smoothing
    if smoothing_window > 1 and len(speed) > smoothing_window:
        kernel = np.ones(smoothing_window) / smoothing_window
        speed = np.convolve(speed, kernel, mode="same")

    return speed, gripper


# ======================================================================
# PELT wrapper
# ======================================================================


def _run_pelt_on_signal(
    signal: np.ndarray,
    penalty_range: tuple[float, float],
    min_size: int,
    cost_model: str,
    use_crops: bool,
    crops_n_steps: int,
) -> list[int]:
    """Run PELT changepoint detection on a 1-D signal.

    Returns changepoint frame indices (terminal excluded).
    """
    from annotator.frame_sampler import select_penalty_crops

    if len(signal) < 2 * min_size:
        return []

    signal_2d = signal.reshape(-1, 1)

    if use_crops:
        _penalty, cps = select_penalty_crops(
            signal=signal_2d,
            min_pen=penalty_range[0],
            max_pen=penalty_range[1],
            min_size=min_size,
            cost_model=cost_model,
            n_steps=crops_n_steps,
            fallback_penalty=(penalty_range[0] + penalty_range[1]) / 2,
        )
    else:
        import ruptures

        algo = ruptures.Pelt(model=cost_model, min_size=min_size).fit(signal_2d)
        bkps = algo.predict(pen=(penalty_range[0] + penalty_range[1]) / 2)
        cps = [b for b in bkps if b < len(signal)]

    return cps


# ======================================================================
# Changepoint classification — speed
# ======================================================================


def _classify_speed_changepoints(
    speed: np.ndarray,
    changepoints: list[int],
    arm_name: str,
    fps: float,
    min_delta: float,
    min_size: int,
    still_threshold: float = 0.05,
) -> list[ProprioceptionEvent]:
    """Classify speed changepoints into velocity_zero / velocity_onset events.

    At each changepoint, compare mean speed before vs after.
    - high→low (delta < -min_delta) → velocity_zero
    - low→high (delta > +min_delta) → velocity_onset
    - Sub-threshold delta → no event (changepoint still feeds grid)

    Boundary segments (first/last) are checked against ``still_threshold``
    to cover the PELT ``min_size`` blind zone at signal edges.
    """
    events: list[ProprioceptionEvent] = []
    n = len(speed)

    # Build segment boundaries: [0, cp1, cp2, ..., n]
    boundaries = [0] + changepoints + [n]

    # -- Edge: first segment (PELT can't place a cp within first min_size
    #    frames, so an arm already moving at t=0 would go undetected) --
    first_seg_end = boundaries[1]
    if float(np.mean(speed[0:first_seg_end])) > still_threshold:
        events.append(
            ProprioceptionEvent(
                frame_index=0,
                seconds=0.0,
                event_type="velocity_onset",
                arm=arm_name,
                details={"speed_rad_s": round(float(np.mean(speed[0:first_seg_end])), 4)},
            )
        )

    for i, cp in enumerate(changepoints):
        seg_before_start = boundaries[i]
        seg_after_end = boundaries[i + 2]

        before = speed[seg_before_start:cp]
        after = speed[cp:seg_after_end]

        if len(before) == 0 or len(after) == 0:
            continue

        mean_before = float(np.mean(before))
        mean_after = float(np.mean(after))
        delta = mean_after - mean_before

        if delta < -min_delta:
            # Speed dropped → velocity_zero
            events.append(
                ProprioceptionEvent(
                    frame_index=cp,
                    seconds=round(cp / fps, 3),
                    event_type="velocity_zero",
                    arm=arm_name,
                    details={"speed_rad_s": round(mean_after, 4)},
                )
            )
        elif delta > min_delta:
            # Speed increased → velocity_onset
            events.append(
                ProprioceptionEvent(
                    frame_index=cp,
                    seconds=round(cp / fps, 3),
                    event_type="velocity_onset",
                    arm=arm_name,
                    details={"speed_rad_s": round(mean_after, 4)},
                )
            )

    return events


# ======================================================================
# Changepoint classification — gripper
# ======================================================================


def _classify_gripper_changepoints(
    gripper: np.ndarray,
    changepoints: list[int],
    arm_name: str,
    fps: float,
    min_delta: float,
    min_size: int,
) -> list[ProprioceptionEvent]:
    """Classify gripper changepoints into gripper_open / gripper_close events.

    At each changepoint, compare mean gripper position before vs after.
    Increasing → gripper_open, Decreasing → gripper_close.
    """
    events: list[ProprioceptionEvent] = []
    n = len(gripper)

    boundaries = [0] + changepoints + [n]

    for i, cp in enumerate(changepoints):
        seg_before_start = boundaries[i]
        seg_after_end = boundaries[i + 2]

        before = gripper[seg_before_start:cp]
        after = gripper[cp:seg_after_end]

        if len(before) == 0 or len(after) == 0:
            continue

        mean_before = float(np.mean(before))
        mean_after = float(np.mean(after))
        delta = mean_after - mean_before

        if abs(delta) < min_delta:
            continue

        event_type = "gripper_open" if delta > 0 else "gripper_close"
        events.append(
            ProprioceptionEvent(
                frame_index=cp,
                seconds=round(cp / fps, 3),
                event_type=event_type,
                arm=arm_name,
                details={
                    "position_before": round(mean_before, 4),
                    "position_after": round(mean_after, 4),
                },
            )
        )

    return events


# ======================================================================
# Return-to-home detection (heuristic)
# ======================================================================


def _detect_return_home(
    arm_states: np.ndarray,
    speed: np.ndarray,
    arm_name: str,
    fps: float,
) -> ProprioceptionEvent | None:
    """Detect return-to-home at end of episode.

    Heuristic: final 10% of frames have low speed and position is
    within 0.1 rad of the initial position. PELT can't reason about
    global trajectory shape, so this stays separate.
    """
    joints = arm_states[:, :6]
    n = len(joints)

    if n < 2:
        return None

    tail_start = int(n * 0.9)
    if tail_start >= n - 1:
        return None

    # Use a simple speed threshold: median * 0.1 or 0.02, whichever is larger
    median_speed = float(np.median(speed))
    threshold = max(0.02, median_speed * 0.1)

    tail_speed = speed[tail_start:]
    if len(tail_speed) == 0 or not np.all(tail_speed < threshold):
        return None

    position_diff = np.linalg.norm(joints[-1] - joints[0])
    if position_diff >= 0.1:
        return None

    # Find the frame where speed first drops in the tail
    first_drop = tail_start
    for j in range(tail_start, len(speed)):
        if speed[j] < threshold:
            first_drop = j
            break

    return ProprioceptionEvent(
        frame_index=first_drop,
        seconds=round(first_drop / fps, 3),
        event_type="return_home",
        arm=arm_name,
        details={"position_diff_rad": round(float(position_diff), 4)},
    )


# ======================================================================
# PELT-based motion segments
# ======================================================================


def _build_pelt_segments(
    speed: np.ndarray,
    speed_cps: list[int],
    fps: float,
    arm_name: str,
    still_threshold: float = 0.05,
    min_delta: float = 0.05,
) -> list[MotionPhase]:
    """Build motion segments from PELT speed changepoints.

    Labels each segment 'Moving' or 'Still' using the same delta-direction
    logic as :func:`_classify_speed_changepoints`:

    - **First segment**: absolute threshold (``still_threshold``).
    - **Subsequent segments**: if the mean speed *increased* at this
      changepoint → Moving; *decreased* → Still.  Sub-threshold deltas
      fall back to the absolute threshold.

    This is immune to the skewed-distribution failure that occurs when
    using the episode median (a mostly-still arm has median ≈ 0, so sensor
    noise causes every segment to be labeled Moving).

    Parameters
    ----------
    speed:
        Smoothed speed signal of shape (N,).
    speed_cps:
        PELT changepoint frame indices (from event detection).
    fps:
        Recording frame rate.
    arm_name:
        Arm label ("left", "right", or "single").
    still_threshold:
        Absolute speed (rad/s) below which a segment is considered still.
        Used for the first segment and as a tiebreaker for ambiguous deltas.
    min_delta:
        Minimum mean-speed delta at a changepoint to trust the direction.
        Below this, fall back to the absolute threshold.
    """
    n = len(speed)
    if n == 0:
        return []

    # Build boundaries: [0, cp1, cp2, ..., n]
    boundaries = sorted(set([0] + speed_cps + [n]))

    segments: list[MotionPhase] = []
    for i in range(len(boundaries) - 1):
        sf = boundaries[i]
        ef = boundaries[i + 1] - 1  # inclusive end frame
        if ef < sf:
            continue

        seg_mean = float(np.mean(speed[sf : boundaries[i + 1]]))

        if i == 0:
            # First segment: no previous segment to compare against
            label = "Moving" if seg_mean > still_threshold else "Still"
        else:
            # Compare mean speed before vs after this changepoint
            prev_mean = float(np.mean(speed[boundaries[i - 1] : boundaries[i]]))
            delta = seg_mean - prev_mean
            if delta > min_delta:
                label = "Moving"
            elif delta < -min_delta:
                label = "Still"
            else:
                # Sub-threshold delta: fall back to absolute threshold
                label = "Moving" if seg_mean > still_threshold else "Still"

        start_s = round(sf / fps, 1)
        end_s = round(ef / fps, 1)
        desc = f"{label}: {start_s}-{end_s}s (frames {sf}-{ef})"

        segments.append(
            MotionPhase(
                name=label.lower(),
                start_frame=sf,
                end_frame=ef,
                start_seconds=start_s,
                end_seconds=end_s,
                description=desc,
                arm=arm_name,
            )
        )

    return segments


# ======================================================================
# Joint position extraction (backward compatibility)
# ======================================================================


def extract_joint_positions(states: np.ndarray, is_bimanual: bool) -> np.ndarray:
    """Strip gripper columns to produce raw joint positions.

    Parameters
    ----------
    states:
        Full observation.state array of shape (N, 7) or (N, 14).
    is_bimanual:
        Whether the episode uses bimanual (14-DOF) configuration.

    Returns
    -------
    np.ndarray
        Joint positions with shape (N, 6) for single-arm or (N, 12) for
        bimanual.  Gripper columns are excluded.
    """
    if is_bimanual:
        # Left arm joints [0:6] + right arm joints [7:13], skip grippers [6] and [13]
        return np.hstack([states[:, :6], states[:, 7:13]])
    else:
        # Single arm joints [0:6], skip gripper [6]
        return states[:, :6]


# ======================================================================
# Gripper home-state detection
# ======================================================================

def detect_gripper_home_state(
    states: np.ndarray,
    fps: float,
    is_bimanual: bool,
    per_arm_phases: dict[str, list[MotionPhase]] | None,
) -> dict[str, dict]:
    """Detect each gripper's spring-back home position.

    Physical grippers are trigger-operated: when the operator releases the
    trigger, the gripper springs to a default extreme (fully open or fully
    closed).  This identifies which extreme is "home" by checking where the
    gripper sits at episode boundaries and during arm-idle periods.

    Returns per-arm dicts with: home_position, home_label ("open" /
    "closed" / "static"), range, confidence.
    """
    n_frames = states.shape[0]
    if n_frames < 2:
        return {}

    if is_bimanual:
        arms = [("left", 6), ("right", 13)]
    else:
        arms = [("single", 6)]

    results: dict[str, dict] = {}
    for arm_name, gripper_idx in arms:
        gripper = states[:, gripper_idx].astype(np.float64)
        g_min, g_max = float(gripper.min()), float(gripper.max())
        g_range = g_max - g_min

        if g_range < 0.15:
            # Gripper barely moves — effectively static, always near home
            results[arm_name] = {
                "home_position": round(float(np.median(gripper)), 6),
                "home_label": "static",
                "range": [round(g_min, 6), round(g_max, 6)],
                "confidence": 1.0,
            }
            continue

        # --- Bookend heuristic: episode start + end are usually idle ---
        window = max(3, int(fps * 0.3))
        start_med = float(np.median(gripper[:window]))
        end_med = float(np.median(gripper[-window:]))
        start_norm = (start_med - g_min) / g_range
        end_norm = (end_med - g_min) / g_range

        # --- Still-phase heuristic: gripper position during arm-idle ---
        phases = (per_arm_phases or {}).get(arm_name, [])
        still_chunks: list[np.ndarray] = []
        for phase in phases:
            p_name = phase.name if hasattr(phase, "name") else str(phase.get("name", ""))
            if p_name == "still":
                s = phase.start_frame if hasattr(phase, "start_frame") else int(phase.get("start_frame", 0))
                e_raw = phase.end_frame if hasattr(phase, "end_frame") else int(phase.get("end_frame", 0))
                e = min(e_raw + 1, n_frames)
                if e > s:
                    still_chunks.append(gripper[s:e])

        still_arr = np.concatenate(still_chunks) if still_chunks else np.array([])

        # Count how much still-time is spent near each extreme
        near_min_thr = g_min + 0.25 * g_range
        near_max_thr = g_max - 0.25 * g_range

        if len(still_arr) >= max(1, int(fps * 0.5)):
            near_min_frac = float(np.mean(still_arr < near_min_thr))
            near_max_frac = float(np.mean(still_arr > near_max_thr))
        else:
            near_min_frac = 0.0
            near_max_frac = 0.0

        # --- Decide home extreme using bookend + still-phase agreement ---
        bookend_votes_low = (start_norm < 0.35) + (end_norm < 0.35)
        bookend_votes_high = (start_norm > 0.65) + (end_norm > 0.65)
        still_votes_low = near_min_frac > near_max_frac + 0.1
        still_votes_high = near_max_frac > near_min_frac + 0.1

        low_score = bookend_votes_low + (1.0 if still_votes_low else 0.0)
        high_score = bookend_votes_high + (1.0 if still_votes_high else 0.0)

        if low_score > high_score:
            # Home is near the closed / low end
            if len(still_arr) > 0 and near_min_frac > 0.1:
                home_pos = float(np.median(still_arr[still_arr < near_min_thr]))
            else:
                home_pos = (start_med + end_med) / 2
            home_label = "closed"
            confidence = min(1.0, 0.3 + 0.2 * bookend_votes_low + 0.3 * near_min_frac)
        elif high_score > low_score:
            # Home is near the open / high end
            if len(still_arr) > 0 and near_max_frac > 0.1:
                home_pos = float(np.median(still_arr[still_arr > near_max_thr]))
            else:
                home_pos = (start_med + end_med) / 2
            home_label = "open"
            confidence = min(1.0, 0.3 + 0.2 * bookend_votes_high + 0.3 * near_max_frac)
        else:
            # Tie — use the bookend average, label by which extreme it's closer to
            home_pos = (start_med + end_med) / 2
            home_norm = (home_pos - g_min) / g_range
            home_label = "closed" if home_norm < 0.5 else "open"
            confidence = 0.4

        results[arm_name] = {
            "home_position": round(home_pos, 6),
            "home_label": home_label,
            "range": [round(g_min, 6), round(g_max, 6)],
            "confidence": round(confidence, 3),
        }

    return results
