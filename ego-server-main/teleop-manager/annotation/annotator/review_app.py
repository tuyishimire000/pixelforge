"""Streamlit app for reviewing annotated episodes across a dataset.

Styled to visually match the webapp annotation editor page: dark theme,
two-column layout (main + sidebar), colored timeline bar, segment inspector,
vocabulary legend, and episode info panel.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from annotator.primitives import LABEL_COLOR_PALETTE

st.set_page_config(page_title="Annotation Review", layout="wide")

# ── Dark theme CSS matching webapp tokens ─────────────────────────────────────

_CUSTOM_CSS = """
<style>
/* Dark background and text */
.stApp {
    background-color: #0a0a0c;
    color: rgba(255,255,255,0.87);
}

/* Sidebar dark styling */
section[data-testid="stSidebar"] {
    background-color: rgba(22,22,26,0.95);
    border-right: 1px solid rgba(255,255,255,0.10);
}
section[data-testid="stSidebar"] .stRadio label {
    font-size: 13px;
    color: rgba(255,255,255,0.7);
}
section[data-testid="stSidebar"] .stRadio label:hover {
    color: rgba(255,255,255,1.0);
}

/* Card-style containers */
.review-card {
    background: rgba(22,22,26,0.7);
    border: 1px solid rgba(255,255,255,0.10);
    border-radius: 12px;
    padding: 16px;
    margin-bottom: 12px;
}

/* Section headers */
.section-header {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
}
.section-header h4 {
    font-size: 12px;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: rgba(255,255,255,0.5);
    margin: 0;
}

/* Timeline bar container */
.timeline-bar {
    display: flex;
    width: 100%;
    height: 44px;
    background: rgba(255,255,255,0.04);
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 12px;
    overflow: hidden;
    position: relative;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.06);
}
.timeline-segment {
    display: flex;
    align-items: center;
    justify-content: center;
    height: 100%;
    overflow: hidden;
    position: relative;
    transition: opacity 0.15s;
    cursor: default;
    border-right: 1px solid rgba(0,0,0,0.25);
}
.timeline-segment:last-child {
    border-right: none;
}
.timeline-segment-label {
    font-size: 10px;
    font-weight: 500;
    color: rgba(255,255,255,0.9);
    text-shadow: 0 1px 2px rgba(0,0,0,0.5);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    padding: 0 4px;
}

/* Vocabulary legend */
.vocab-item {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 2px 0;
}
.vocab-dot {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    flex-shrink: 0;
}
.vocab-name {
    font-size: 12px;
    flex: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: rgba(255,255,255,0.87);
}
.vocab-count {
    font-size: 11px;
    font-family: 'JetBrains Mono', 'SF Mono', 'Fira Code', monospace;
    color: rgba(255,255,255,0.5);
    font-variant-numeric: tabular-nums;
}

/* Info grid */
.info-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 4px 16px;
    font-size: 12px;
}
.info-label {
    color: rgba(255,255,255,0.5);
}
.info-value {
    font-family: 'JetBrains Mono', 'SF Mono', 'Fira Code', monospace;
    font-variant-numeric: tabular-nums;
    color: rgba(255,255,255,0.87);
}

/* Segment inspector panel */
.inspector-row {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 12px;
}
.inspector-label {
    color: rgba(255,255,255,0.5);
    flex-shrink: 0;
}
.inspector-value {
    color: rgba(255,255,255,0.87);
    font-family: 'JetBrains Mono', 'SF Mono', 'Fira Code', monospace;
    font-variant-numeric: tabular-nums;
}

/* Confidence breakdown */
.confidence-chip {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    background: rgba(255,255,255,0.06);
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 8px;
    padding: 4px 10px;
    font-size: 11px;
    font-family: 'JetBrains Mono', 'SF Mono', 'Fira Code', monospace;
    color: rgba(255,255,255,0.6);
}

/* Narration block */
.narration-block {
    background: rgba(255,255,255,0.04);
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 8px;
    padding: 10px 12px;
    font-size: 13px;
    line-height: 1.5;
    color: rgba(255,255,255,0.7);
    font-style: italic;
}

/* Arm actions */
.arm-badge {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    background: rgba(255,255,255,0.06);
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
}
.arm-badge-key {
    font-weight: 600;
    text-transform: uppercase;
    font-size: 10px;
    color: rgba(255,255,255,0.5);
    letter-spacing: 0.04em;
}
.arm-badge-val {
    color: rgba(255,255,255,0.8);
}

/* Review flag */
.review-flag {
    display: flex;
    align-items: center;
    gap: 8px;
    background: rgba(250,200,50,0.1);
    border: 1px solid rgba(250,200,50,0.2);
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 12px;
    color: rgba(250,200,50,0.9);
}

/* Header styling */
.ep-title {
    font-size: 20px;
    font-weight: 700;
    color: rgba(255,255,255,0.95);
    margin: 0;
    font-family: Georgia, 'Times New Roman', serif;
}
.ep-task {
    font-size: 13px;
    color: rgba(255,255,255,0.5);
    margin: 2px 0 0 0;
}

/* Camera tabs row */
.cam-tabs {
    display: flex;
    gap: 4px;
    margin-bottom: 8px;
}

/* Hide default streamlit header padding */
.block-container {
    padding-top: 1rem !important;
}

/* Style dataframe */
.stDataFrame {
    border-radius: 12px;
    overflow: hidden;
}
</style>
"""


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--output-dir", default="")
    return parser.parse_known_args()[0]


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _discover_episodes(output_dir: Path) -> dict[str, Path]:
    """Find all episodes with completed runs. Returns {ep_id: latest_run_dir}."""
    episodes: dict[str, Path] = {}
    if not output_dir.is_dir():
        return episodes

    for ep_dir in sorted(output_dir.iterdir()):
        if not ep_dir.is_dir():
            continue
        runs = sorted(ep_dir.glob("run_*"), key=lambda p: p.name)
        for run_dir in reversed(runs):
            if (run_dir / "08_segments_final.json").exists():
                episodes[ep_dir.name] = run_dir
                break
    return episodes


def _load_segments(run_dir: Path) -> list[dict]:
    for name in ("10_segments_edited.json", "08_segments_final.json", "06_segments_pre_review.json"):
        path = run_dir / name
        if path.exists():
            data = _load_json(path)
            if isinstance(data, list):
                return data
    return []


def _choose_primary_video(video_paths: dict[str, str]) -> str | None:
    ordered = sorted(video_paths.keys())
    for name in ordered:
        lower = name.lower()
        if "wrist" not in lower:
            path = Path(video_paths[name])
            if path.exists():
                return str(path)
    for name in ordered:
        path = Path(video_paths[name])
        if path.exists():
            return str(path)
    return None


def _segments_to_df(segments: list[dict], fps: float) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for idx, seg in enumerate(segments):
        start_s = seg.get("start_seconds")
        end_s = seg.get("end_seconds")
        if start_s is None:
            start_s = float(seg.get("start_frame", 0) or 0) / fps
        if end_s is None:
            end_s = float(seg.get("end_frame", 0) or 0) / fps

        label = str(seg.get("label_text") or seg.get("label") or "other").strip()

        arm_actions = seg.get("arm_actions") or {}
        arm_parts: list[str] = []
        if isinstance(arm_actions, dict):
            for arm in sorted(arm_actions.keys()):
                arm_label = str((arm_actions.get(arm) or {}).get("label", ""))
                if arm_label:
                    arm_parts.append(f"{arm}={arm_label}")
        arm_text = ", ".join(arm_parts) if arm_parts else ""

        rows.append({
            "idx": idx + 1,
            "start": round(float(start_s), 2),
            "end": round(float(end_s), 2),
            "dur": round(float(end_s) - float(start_s), 2),
            "label": label,
            "arms": arm_text,
            "narration": str(seg.get("narration") or ""),
            "confidence": round(float(seg.get("confidence", 0.0) or 0.0), 3),
        })
    return pd.DataFrame(rows)


def _build_label_color_map(segments: list[dict], vocab: dict | None) -> dict[str, str]:
    """Build label_text -> color map from vocabulary or palette fallback."""
    color_map: dict[str, str] = {}

    # First, use vocabulary colors if available
    if vocab:
        for label_entry in vocab.get("labels", []):
            name = label_entry.get("name", "")
            color = label_entry.get("color", "")
            if name and color:
                color_map[name] = color

    # Assign fallback colors for labels not in vocabulary
    used_idx = len(color_map)
    for seg in segments:
        label = str(seg.get("label_text") or seg.get("label") or "other").strip()
        if label not in color_map:
            color_map[label] = LABEL_COLOR_PALETTE[used_idx % len(LABEL_COLOR_PALETTE)]
            used_idx += 1

    return color_map


def _render_timeline_bar(segments: list[dict], fps: float, color_map: dict[str, str]) -> str:
    """Render an HTML timeline bar with colored segment blocks."""
    if not segments:
        return ""

    # Compute total duration
    last_end = 0.0
    for seg in segments:
        end_s = seg.get("end_seconds")
        if end_s is None:
            end_s = float(seg.get("end_frame", 0) or 0) / fps
        last_end = max(last_end, float(end_s))

    if last_end <= 0:
        return ""

    blocks: list[str] = []
    for seg in segments:
        start_s = seg.get("start_seconds")
        end_s = seg.get("end_seconds")
        if start_s is None:
            start_s = float(seg.get("start_frame", 0) or 0) / fps
        if end_s is None:
            end_s = float(seg.get("end_frame", 0) or 0) / fps

        start_s = float(start_s)
        end_s = float(end_s)
        dur = end_s - start_s
        width_pct = (dur / last_end) * 100
        label = str(seg.get("label_text") or seg.get("label") or "other").strip()
        color = color_map.get(label, "#7f7f7f")
        confidence = float(seg.get("confidence", 0.8) or 0.8)
        opacity = max(0.5, min(1.0, 0.4 + confidence * 0.6))

        # Only show label text if block is wide enough
        show_label = width_pct > 5
        label_html = f'<span class="timeline-segment-label">{label}</span>' if show_label else ""

        blocks.append(
            f'<div class="timeline-segment" '
            f'style="width:{width_pct:.2f}%;background-color:{color};opacity:{opacity:.2f}" '
            f'title="{label} ({start_s:.1f}s - {end_s:.1f}s, conf {confidence:.0%})">'
            f'{label_html}</div>'
        )

    return f'<div class="timeline-bar">{"".join(blocks)}</div>'


def _render_vocab_legend(color_map: dict[str, str], segments: list[dict]) -> str:
    """Render vocabulary legend HTML with color dots, names, and counts."""
    # Count label occurrences
    counts: dict[str, int] = {}
    for seg in segments:
        label = str(seg.get("label_text") or seg.get("label") or "other").strip()
        counts[label] = counts.get(label, 0) + 1

    items: list[str] = []
    for label, color in color_map.items():
        count = counts.get(label, 0)
        count_html = f'<span class="vocab-count">{count}</span>' if count > 0 else ""
        items.append(
            f'<div class="vocab-item">'
            f'<span class="vocab-dot" style="background-color:{color}"></span>'
            f'<span class="vocab-name">{label}</span>'
            f'{count_html}'
            f'</div>'
        )

    return "".join(items)


def _render_segment_inspector(seg: dict, fps: float, color_map: dict[str, str]) -> str:
    """Render a segment inspector panel for the selected segment."""
    label = str(seg.get("label_text") or seg.get("label") or "other").strip()
    color = color_map.get(label, "#7f7f7f")
    start_frame = seg.get("start_frame", 0)
    end_frame = seg.get("end_frame", 0)
    start_s = seg.get("start_seconds")
    end_s = seg.get("end_seconds")
    if start_s is None:
        start_s = float(start_frame) / fps
    if end_s is None:
        end_s = float(end_frame) / fps
    confidence = float(seg.get("confidence", 0.0) or 0.0)

    parts: list[str] = []

    # Label with color dot
    parts.append(
        f'<div style="display:flex;align-items:center;gap:8px;margin-bottom:8px;">'
        f'<span class="vocab-dot" style="background-color:{color}"></span>'
        f'<span style="font-size:14px;font-weight:600;color:rgba(255,255,255,0.95)">{label}</span>'
        f'</div>'
    )

    # Time range
    parts.append(
        f'<div class="inspector-row" style="margin-bottom:6px">'
        f'<span class="inspector-label">Time</span>'
        f'<span class="inspector-value">{float(start_s):.1f}s &ndash; {float(end_s):.1f}s</span>'
        f'</div>'
    )

    # Frame range
    parts.append(
        f'<div class="inspector-row" style="margin-bottom:6px">'
        f'<span class="inspector-label">Frames</span>'
        f'<span class="inspector-value">{start_frame} &ndash; {end_frame}</span>'
        f'</div>'
    )

    # Confidence
    parts.append(
        f'<div class="inspector-row" style="margin-bottom:8px">'
        f'<span class="inspector-label">Score</span>'
        f'<span class="inspector-value">{confidence:.0%}</span>'
        f'</div>'
    )

    # Confidence breakdown
    breakdown = seg.get("confidence_breakdown")
    if breakdown and isinstance(breakdown, dict):
        components = breakdown.get("components", {})
        chips: list[str] = []
        for key, abbr in [("boundary", "B"), ("agreement", "A"), ("stability", "S")]:
            val = components.get(key)
            if val is not None:
                chips.append(f'<span class="confidence-chip">{abbr} {float(val)*100:.0f}%</span>')
        if chips:
            parts.append(f'<div style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:8px">{"".join(chips)}</div>')

    # Arm actions
    arm_actions = seg.get("arm_actions") or {}
    if isinstance(arm_actions, dict) and arm_actions:
        arm_html: list[str] = []
        for arm in sorted(arm_actions.keys()):
            arm_label = str((arm_actions.get(arm) or {}).get("label", ""))
            if arm_label:
                short = arm[0].upper() if arm in ("left", "right") else arm.upper()[:1]
                arm_html.append(
                    f'<span class="arm-badge">'
                    f'<span class="arm-badge-key">{short}</span>'
                    f'<span class="arm-badge-val">{arm_label}</span>'
                    f'</span>'
                )
        if arm_html:
            parts.append(f'<div style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:8px">{"".join(arm_html)}</div>')

    # Needs review flag
    if seg.get("needs_review"):
        parts.append(
            '<div class="review-flag">'
            '<span style="font-size:14px">&#9888;</span>'
            '<span>Low consensus &mdash; VLMs disagreed</span>'
            '</div>'
        )

    # Narration
    narration = seg.get("narration") or ""
    if narration:
        parts.append(f'<div class="narration-block">{narration}</div>')

    return "".join(parts)


def _render_episode_info(context: dict, segments: list[dict], summary: dict | None) -> str:
    """Render episode metadata as a 2-column grid."""
    fps = float(context.get("fps", 30.0) or 30.0)
    frame_count = context.get("frame_count", 0)
    duration = f"{frame_count / fps:.1f}s" if fps > 0 else "?"
    cameras = len(context.get("video_paths", {}))
    agreement = ""
    if summary:
        agreement = f"{float(summary.get('overall_agreement', 0)):.1%}"
    cost = ""
    if summary:
        cost_val = summary.get("total_cost_usd")
        if cost_val is not None:
            cost = f"${float(cost_val):.3f}"

    rows = [
        ("Duration", duration),
        ("Frames", str(frame_count)),
        ("FPS", str(fps)),
        ("Cameras", str(cameras)),
        ("Segments", str(len(segments))),
    ]
    if agreement:
        rows.append(("Agreement", agreement))
    if cost:
        rows.append(("Cost", cost))

    adapters = (summary or {}).get("adapters")
    if adapters and isinstance(adapters, list):
        rows.append(("Adapters", ", ".join(adapters)))

    grid_items = "".join(
        f'<span class="info-label">{k}</span><span class="info-value">{v}</span>'
        for k, v in rows
    )
    return f'<div class="info-grid">{grid_items}</div>'


def main() -> None:
    args = _parse_args()

    # Inject custom CSS
    st.markdown(_CUSTOM_CSS, unsafe_allow_html=True)

    # Default to benchmark/output if exists, otherwise output/
    script_dir = Path(__file__).resolve().parent.parent
    default_dirs = [
        script_dir / "benchmark" / "output",
        script_dir / "output",
    ]
    default_output = ""
    for d in default_dirs:
        if d.is_dir():
            default_output = str(d)
            break

    output_dir_input = st.sidebar.text_input(
        "Output Directory",
        value=args.output_dir or default_output,
    )

    if not output_dir_input:
        st.warning("Provide an output directory containing annotated episodes.")
        return

    output_dir = Path(output_dir_input).expanduser().resolve()
    episodes = _discover_episodes(output_dir)

    if not episodes:
        st.warning(f"No completed runs found in `{output_dir}`")
        return

    # ── Sidebar: Episode navigation ──────────────────────────────────────────

    ep_ids = list(episodes.keys())
    st.sidebar.markdown("---")
    st.sidebar.markdown(
        f'<div class="section-header"><h4>Episodes ({len(ep_ids)})</h4></div>',
        unsafe_allow_html=True,
    )

    if "ep_index" not in st.session_state:
        st.session_state.ep_index = 0

    selected_ep = st.sidebar.radio(
        "Select episode",
        ep_ids,
        index=st.session_state.ep_index,
        label_visibility="collapsed",
    )
    st.session_state.ep_index = ep_ids.index(selected_ep)

    # Navigation buttons
    col_prev, col_next = st.sidebar.columns(2)
    with col_prev:
        if st.button("Prev", use_container_width=True, disabled=st.session_state.ep_index == 0):
            st.session_state.ep_index -= 1
            st.rerun()
    with col_next:
        if st.button("Next", use_container_width=True, disabled=st.session_state.ep_index >= len(ep_ids) - 1):
            st.session_state.ep_index += 1
            st.rerun()

    # ── Load episode data ────────────────────────────────────────────────────

    run_dir = episodes[selected_ep]
    context = _load_json(run_dir / "00_context.json") if (run_dir / "00_context.json").exists() else {}
    fps = float(context.get("fps", 30.0) or 30.0)
    segments = _load_segments(run_dir)
    task_context = context.get("task_context") or {}

    # Load vocabulary
    vocab: dict | None = None
    vocab_path = run_dir / "00a_generated_vocabulary.json"
    if vocab_path.exists():
        vocab = _load_json(vocab_path)

    # Load summary
    summary: dict | None = None
    summary_path = run_dir / "09_summary.json"
    if summary_path.exists():
        summary = _load_json(summary_path)

    # Build color map
    color_map = _build_label_color_map(segments, vocab)

    # ── Two-column layout ────────────────────────────────────────────────────

    main_col, sidebar_col = st.columns([3, 1])

    # ── LEFT COLUMN: Main content ────────────────────────────────────────────

    with main_col:
        # Header
        task_name = task_context.get("name") or task_context.get("description") or ""
        st.markdown(
            f'<p class="ep-title">{selected_ep}</p>'
            + (f'<p class="ep-task">{task_name}</p>' if task_name else ""),
            unsafe_allow_html=True,
        )

        # Video player with camera tabs
        video_paths = context.get("video_paths") or {}
        if video_paths:
            camera_names = sorted(video_paths.keys())
            display_names = [n.replace("observation.images.", "") for n in camera_names]

            selected_cam_display = st.radio(
                "Camera",
                display_names,
                horizontal=True,
                label_visibility="collapsed",
            )
            selected_cam = camera_names[display_names.index(selected_cam_display)]
            video_file = video_paths[selected_cam]

            if Path(video_file).exists():
                st.video(video_file)
            else:
                st.warning(f"Video file not found: {video_file}")

        # Timeline bar
        st.markdown(
            '<div class="section-header"><h4>Timeline</h4></div>',
            unsafe_allow_html=True,
        )
        timeline_html = _render_timeline_bar(segments, fps, color_map)
        if timeline_html:
            st.markdown(timeline_html, unsafe_allow_html=True)
        else:
            st.info("No segments to display.")

        # Segment table
        st.markdown(
            '<div class="section-header" style="margin-top:16px"><h4>Segments</h4></div>',
            unsafe_allow_html=True,
        )
        df = _segments_to_df(segments, fps)
        if not df.empty:
            st.dataframe(
                df,
                width="stretch",
                hide_index=True,
                column_config={
                    "idx": st.column_config.NumberColumn("#", width="small"),
                    "start": st.column_config.NumberColumn("Start (s)", format="%.2f"),
                    "end": st.column_config.NumberColumn("End (s)", format="%.2f"),
                    "dur": st.column_config.NumberColumn("Dur (s)", format="%.2f"),
                    "label": st.column_config.TextColumn("Label"),
                    "arms": st.column_config.TextColumn("Arms"),
                    "narration": st.column_config.TextColumn("Narration", width="large"),
                    "confidence": st.column_config.NumberColumn("Conf", format="%.3f"),
                },
            )
        else:
            st.info("No segments found.")

    # ── RIGHT COLUMN: Sidebar panels ─────────────────────────────────────────

    with sidebar_col:
        # Segment inspector
        st.markdown(
            '<div class="review-card">'
            '<div class="section-header"><h4>Segment Inspector</h4></div>',
            unsafe_allow_html=True,
        )

        if segments:
            seg_labels = [
                f"#{i+1} {str(s.get('label_text') or s.get('label') or '?')[:30]}"
                for i, s in enumerate(segments)
            ]
            selected_seg_label = st.selectbox(
                "Select segment",
                seg_labels,
                label_visibility="collapsed",
            )
            seg_idx = seg_labels.index(selected_seg_label)
            inspector_html = _render_segment_inspector(segments[seg_idx], fps, color_map)
            st.markdown(inspector_html, unsafe_allow_html=True)
        else:
            st.markdown(
                '<p style="color:rgba(255,255,255,0.4);font-size:12px;text-align:center;padding:16px 0">'
                'No segments to inspect</p>',
                unsafe_allow_html=True,
            )

        st.markdown('</div>', unsafe_allow_html=True)

        # Vocabulary legend
        st.markdown(
            '<div class="review-card">'
            '<div class="section-header"><h4>Vocabulary</h4></div>',
            unsafe_allow_html=True,
        )
        legend_html = _render_vocab_legend(color_map, segments)
        if legend_html:
            st.markdown(legend_html, unsafe_allow_html=True)
        else:
            st.markdown(
                '<p style="color:rgba(255,255,255,0.4);font-size:12px">No labels</p>',
                unsafe_allow_html=True,
            )
        st.markdown('</div>', unsafe_allow_html=True)

        # Episode info
        st.markdown(
            '<div class="review-card">'
            '<div class="section-header"><h4>Episode Info</h4></div>',
            unsafe_allow_html=True,
        )
        info_html = _render_episode_info(context, segments, summary)
        st.markdown(info_html, unsafe_allow_html=True)
        st.markdown('</div>', unsafe_allow_html=True)

    # Run info in sidebar
    st.sidebar.markdown("---")
    st.sidebar.caption(f"Run: `{run_dir.name}`")


if __name__ == "__main__":
    main()
