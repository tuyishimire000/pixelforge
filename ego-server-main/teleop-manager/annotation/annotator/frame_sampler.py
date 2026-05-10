"""Adaptive PELT-driven frame sampling for the ensemble VLM pipeline.

Builds a **common description grid** shared by ALL VLMs -- dense (2Hz) near
PELT-detected transition regions and sparse (1Hz) elsewhere, with
proprioception event frames always included.  Per-adapter visual input helpers
control what each VLM *sees* (not what it *describes*).

CROPS penalty selection auto-tunes PELT's penalty parameter per episode by
sweeping a range and detecting the elbow in the penalty-vs-changepoints curve.
"""

from __future__ import annotations

import numpy as np
import ruptures

from annotator.schemas import (
    FrameSample,
    PipelineConfig,
    ProprioceptionEvent,
    ProprioceptionResult,
    seconds_to_frames,
)


# ======================================================================
# CROPS penalty selection
# ======================================================================


def select_penalty_crops(
    signal: np.ndarray,
    min_pen: float,
    max_pen: float,
    min_size: int,
    cost_model: str = "l2",
    n_steps: int = 20,
    fallback_penalty: float | None = None,
) -> tuple[float, list[int]]:
    """Select PELT penalty via CROPS-style elbow detection.

    Fits PELT once, then sweeps *n_steps* penalty values in
    ``[min_pen, max_pen]``.  The optimal penalty is chosen at the point of
    maximum curvature (second derivative) in the normalised
    (penalty, n_changepoints) curve.

    Parameters
    ----------
    signal:
        Input signal array of shape ``(N, D)``.
    min_pen, max_pen:
        Penalty sweep range.
    min_size:
        Minimum segment length passed to ``ruptures.Pelt``.
    cost_model:
        Cost model string (e.g. ``"l2"``, ``"rbf"``).
    n_steps:
        Number of penalty values to evaluate.
    fallback_penalty:
        Used when the curve is flat (same n_cp for all penalties).
        If *None*, defaults to ``(min_pen + max_pen) / 2``.

    Returns
    -------
    tuple[float, list[int]]
        ``(optimal_penalty, changepoint_indices)`` where changepoint
        indices **exclude** the terminal breakpoint.
    """
    if fallback_penalty is None:
        fallback_penalty = (min_pen + max_pen) / 2

    algo = ruptures.Pelt(model=cost_model, min_size=min_size).fit(signal)

    penalties = np.linspace(min_pen, max_pen, n_steps)
    n_cps: list[int] = []

    for p in penalties:
        bkps = algo.predict(pen=float(p))
        # ruptures includes the terminal index (len(signal)); exclude it
        n_cps.append(len(bkps) - 1)

    n_cps_arr = np.array(n_cps, dtype=float)

    # Check for flat curve (same n_cp for all penalties)
    if n_cps_arr.max() == n_cps_arr.min():
        bkps = algo.predict(pen=fallback_penalty)
        cps = [b for b in bkps if b < len(signal)]
        return fallback_penalty, cps

    # Normalise both axes to [0, 1] for meaningful second derivative
    pen_norm = (penalties - penalties.min()) / (penalties.max() - penalties.min())
    cp_norm = (n_cps_arr - n_cps_arr.min()) / (n_cps_arr.max() - n_cps_arr.min())

    # Find elbow via max absolute second derivative
    if len(pen_norm) >= 3:
        # Second derivative of normalised curve
        d2 = np.abs(np.diff(cp_norm, n=2))
        # The second derivative is defined at indices 0..len-3;
        # the elbow index in the original array is offset by 1
        elbow_idx = int(np.argmax(d2)) + 1
    else:
        elbow_idx = len(penalties) // 2

    optimal_penalty = float(penalties[elbow_idx])
    bkps = algo.predict(pen=optimal_penalty)
    cps = [b for b in bkps if b < len(signal)]

    return optimal_penalty, cps


# ======================================================================
# Common description grid
# ======================================================================


def build_description_grid(
    proprio_result: ProprioceptionResult,
    config: PipelineConfig | None = None,
) -> list[FrameSample]:
    """Build the common description grid shared by ALL VLMs.

    Returns ONE list of :class:`FrameSample` -- every VLM describes these
    exact frame indices.  This follows the literature consensus (TimeLens
    2 FPS, VTG-LLM 96 uniform, ROVER ~3 FPS, proprioception paper
    every-20-frames): all models describe the same frame set.

    Grid density is adaptive:
    - **Dense** (``config.dense_grid_hz``, default 2 Hz) within
      ``+/- config.transition_zone_seconds`` of each PELT changepoint.
    - **Sparse** (``config.sparse_grid_hz``, default 1 Hz) elsewhere.
    - **Event frames** (gripper, velocity) always included.
    """
    if config is None:
        config = PipelineConfig()

    fps = proprio_result.fps
    n_frames = proprio_result.frame_count

    if n_frames == 0:
        return []

    # ------------------------------------------------------------------
    # 1. Use unified PELT changepoints from proprioception extraction
    # ------------------------------------------------------------------
    changepoints = proprio_result.changepoints or []

    # ------------------------------------------------------------------
    # 2. Identify transition zones
    # ------------------------------------------------------------------
    zone_radius_frames = int(config.transition_zone_seconds * fps)
    in_transition = np.zeros(n_frames, dtype=bool)

    for cp in changepoints:
        lo = max(0, cp - zone_radius_frames)
        hi = min(n_frames, cp + zone_radius_frames + 1)
        in_transition[lo:hi] = True

    # ------------------------------------------------------------------
    # 3. Build grid: dense in transition zones, sparse elsewhere
    # ------------------------------------------------------------------
    dense_interval = max(1, int(round(fps / config.dense_grid_hz)))
    sparse_interval = max(1, int(round(fps / config.sparse_grid_hz)))

    # Collect frame indices with their trigger reason
    # Use a dict: frame_index -> trigger (keep most specific)
    grid_map: dict[int, str] = {}

    # Sparse grid across entire episode
    frame_idx = 0
    while frame_idx < n_frames:
        if in_transition[frame_idx]:
            # Dense sampling in transition zone
            grid_map[frame_idx] = "transition_zone"
            frame_idx += dense_interval
        else:
            # Sparse sampling outside transition zone
            grid_map.setdefault(frame_idx, "sparse")
            frame_idx += sparse_interval

    # Ensure dense coverage of entire transition zones (fill gaps)
    for cp in changepoints:
        lo = max(0, cp - zone_radius_frames)
        hi = min(n_frames, cp + zone_radius_frames + 1)
        for f in range(lo, hi, dense_interval):
            if f not in grid_map:
                grid_map[f] = "transition_zone"

    # ------------------------------------------------------------------
    # 4. Add event frames (most specific trigger wins)
    # ------------------------------------------------------------------
    trigger_priority = {
        "gripper_event": 4,
        "velocity_event": 3,
        "transition_zone": 2,
        "sparse": 1,
    }

    grid_arm_map: dict[int, str] = {}

    for event in proprio_result.events:
        fi = event.frame_index
        if fi < 0 or fi >= n_frames:
            continue

        if event.event_type in ("gripper_close", "gripper_open"):
            new_trigger = "gripper_event"
            grid_arm_map[fi] = event.arm
        else:
            new_trigger = "velocity_event"

        existing = grid_map.get(fi)
        if existing is None or trigger_priority.get(new_trigger, 0) > trigger_priority.get(existing, 0):
            grid_map[fi] = new_trigger

    # ------------------------------------------------------------------
    # 5. Always include first, last, and near-boundary bookend frames
    # ------------------------------------------------------------------
    bookend_offset = seconds_to_frames(config.bookend_offset_seconds, fps, floor=1)
    grid_map.setdefault(0, "bookend")
    if n_frames > 2 * bookend_offset:
        grid_map.setdefault(bookend_offset, "bookend")
    if n_frames > 4 * bookend_offset:
        grid_map.setdefault(n_frames - 1 - bookend_offset, "bookend")
    grid_map.setdefault(n_frames - 1, "bookend")

    # ------------------------------------------------------------------
    # 6. Sort and build FrameSample list
    # ------------------------------------------------------------------
    grid: list[FrameSample] = []
    for fi in sorted(grid_map.keys()):
        grid.append(
            FrameSample(
                frame_index=fi,
                seconds=round(fi / fps, 3),
                trigger=grid_map[fi],
                arm=grid_arm_map.get(fi, ""),
            )
        )

    return grid


# ======================================================================
# Per-adapter visual input helpers
# ======================================================================


def get_visual_frames_gemini(grid: list[FrameSample]) -> list[FrameSample]:
    """Return the grid unchanged -- Gemini gets full video upload.

    Gemini describes at grid timestamps from the native video stream.
    """
    return grid


def get_visual_frames_claude(
    grid: list[FrameSample],
    events: list[ProprioceptionEvent],
    config: PipelineConfig | None = None,
) -> list[int]:
    """Return grid frame indices PLUS visual context frames around events.

    The extra frames are for Claude's visual input only (providing image
    context) -- Claude still describes only the grid frames.

    Returns a deduplicated, sorted list of frame indices.
    """
    if config is None:
        config = PipelineConfig()

    frame_set: set[int] = set()

    # All grid frames
    for fs in grid:
        frame_set.add(fs.frame_index)

    # Add +/- context frames around event frames
    ctx = config.claude_visual_context_frames
    for event in events:
        for offset in range(-ctx, ctx + 1):
            fi = event.frame_index + offset
            if fi >= 0:
                frame_set.add(fi)

    return sorted(frame_set)


def get_visual_frames_gpt(grid: list[FrameSample]) -> list[FrameSample]:
    """Return the grid unchanged -- GPT-5-mini gets grid frames as low-detail images."""
    return grid


# ======================================================================
# Prompt formatting helpers
# ======================================================================


def format_proprio_events(
    events: list[ProprioceptionEvent],
    config: PipelineConfig | None = None,
    gripper_home_states: dict[str, dict] | None = None,
) -> str:
    """Format proprioception events for VLM prompts.

    When the event count exceeds ``config.max_proprio_events``, gripper
    events are always kept and velocity events are prioritised by the gap
    to their preceding event (largest gaps = most significant pauses).
    A summary line notes how many events were omitted.

    Output matches the PROMPTING_STRATEGY.md format::

        PROPRIOCEPTIVE EVENTS:
        - Frame 42 (1.40s): Left gripper closes (position: 0.82 -> 0.04)
    """
    if not events:
        return "PROPRIOCEPTIVE EVENTS:\n(none detected)"

    max_events = config.max_proprio_events if config else 30
    total = len(events)

    # ------------------------------------------------------------------
    # Cap: keep all gripper/return_home events, then velocity by gap
    # ------------------------------------------------------------------
    if total > max_events:
        gripper_events = [
            e for e in events
            if e.event_type in ("gripper_close", "gripper_open", "return_home")
        ]
        velocity_events = [
            e for e in events
            if e.event_type in ("velocity_zero", "velocity_onset")
        ]

        # Sort velocity events by gap to previous event (largest gap first)
        sorted_events = sorted(events, key=lambda e: e.frame_index)
        gap_map: dict[int, int] = {}  # event id -> gap to previous
        for idx, ev in enumerate(sorted_events):
            if idx == 0:
                gap_map[id(ev)] = ev.frame_index
            else:
                gap_map[id(ev)] = ev.frame_index - sorted_events[idx - 1].frame_index

        remaining_slots = max_events - len(gripper_events)
        if remaining_slots > 0:
            velocity_events.sort(key=lambda e: gap_map.get(id(e), 0), reverse=True)
            kept_velocity = velocity_events[:remaining_slots]
        else:
            kept_velocity = []

        kept = gripper_events + kept_velocity
        kept.sort(key=lambda e: e.frame_index)
        omitted = total - len(kept)
    else:
        kept = events
        omitted = 0

    # ------------------------------------------------------------------
    # Gripper home-state header
    # ------------------------------------------------------------------
    home_header_lines: list[str] = []
    if gripper_home_states:
        for arm_name in sorted(gripper_home_states.keys()):
            home = gripper_home_states[arm_name]
            label = home.get("home_label", "unknown")
            if label == "static":
                continue
            arm_label = arm_name.title() if arm_name != "single" else "Single"
            home_header_lines.append(
                f"NOTE: {arm_label} gripper home state is {label}. "
                f"A gripper-{label} after a release may be the trigger snapping back, "
                f"not a new grasp — especially if the gripper never opens again."
            )
        if home_header_lines:
            home_header_lines.append("")

    # ------------------------------------------------------------------
    # Format lines
    # ------------------------------------------------------------------
    lines = home_header_lines + ["PROPRIOCEPTIVE EVENTS:"]
    for e in kept:
        arm_prefix = f"{e.arm.title()} " if e.arm != "single" else ""

        if e.event_type == "gripper_close":
            pb = e.details.get("position_before", e.details.get("force_before", "?"))
            pa = e.details.get("position_after", e.details.get("force_after", "?"))
            desc = f"{arm_prefix}gripper closes (position: {pb} \u2192 {pa})"
        elif e.event_type == "gripper_open":
            pb = e.details.get("position_before", e.details.get("force_before", "?"))
            pa = e.details.get("position_after", e.details.get("force_after", "?"))
            desc = f"{arm_prefix}gripper opens (position: {pb} \u2192 {pa})"
        elif e.event_type == "velocity_zero":
            spd = e.details.get("speed_rad_s", "?")
            try:
                spd_value = float(spd)
            except (TypeError, ValueError):
                spd_value = None
            still_threshold = config.still_speed_threshold if config else 0.05
            if spd_value is not None and spd_value <= still_threshold:
                desc = f"{arm_prefix}arm velocity drops to near-zero ({spd} rad/s)"
            else:
                desc = f"{arm_prefix}arm speed drops ({spd} rad/s)"
        elif e.event_type == "velocity_onset":
            spd = e.details.get("speed_rad_s", "?")
            desc = f"{arm_prefix}arm begins moving ({spd} rad/s)"
        elif e.event_type == "return_home":
            diff = e.details.get("position_diff_rad", "?")
            desc = f"{arm_prefix}arm returns to home position (diff: {diff} rad)"
        else:
            desc = f"{arm_prefix}{e.event_type}"

        lines.append(f"- Frame {e.frame_index} ({e.seconds:.2f}s): {desc}")

    if omitted > 0:
        lines.append(
            f"(showing {len(kept)} of {total} events; "
            f"{omitted} low-significance velocity events omitted)"
        )

    return "\n".join(lines)


def format_motion_summary(
    phases: list["MotionPhase"],
    per_arm_phases: dict[str, list["MotionPhase"]] | None = None,
) -> str:
    """Format motion phases for VLM prompts.

    For bimanual episodes, produces per-arm phase timelines::

        MOTION SUMMARY:
        Left arm:
        - Approach phase: frames 0-30 (0.00-1.00s)
        - Active Manipulation phase: frames 30-120 (1.00-4.00s)
        Right arm:
        - Idle phase: frames 0-90 (0.00-3.00s)
        - Approach phase: frames 90-120 (3.00-4.00s)

    For single-arm episodes, produces the original flat format::

        MOTION SUMMARY:
        - Approach phase: frames 0-30 (0.00-1.00s)
    """
    from annotator.schemas import MotionPhase  # noqa: F811 -- local re-import for type hint

    if per_arm_phases:
        lines = ["MOTION SUMMARY:"]
        for arm_name in sorted(per_arm_phases.keys()):
            arm_phases = per_arm_phases[arm_name]
            lines.append(f"{arm_name.title()} arm:")
            if not arm_phases:
                lines.append("  (no phases detected)")
            else:
                for p in arm_phases:
                    lines.append(f"  - {p.description}")
        return "\n".join(lines)

    if not phases:
        return "MOTION SUMMARY:\n(no phases detected)"

    lines = ["MOTION SUMMARY:"]
    for p in phases:
        lines.append(f"- {p.description}")

    return "\n".join(lines)
