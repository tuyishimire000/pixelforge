"""Streamlit-based visualization and segment editing tool for standalone runs."""

from __future__ import annotations

import argparse
import copy
import json
import uuid
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st


st.set_page_config(page_title="Local Annotation Editor", layout="wide")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--run-dir", default="")
    parser.add_argument("--segments-file", default="")
    return parser.parse_known_args()[0]


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _find_latest_run(output_root: Path) -> Path | None:
    if not output_root.exists():
        return None
    candidates = [p for p in output_root.glob("**/run_*") if p.is_dir()]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _resolve_segments_path(run_dir: Path, explicit: str = "") -> Path:
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"Segments file not found: {path}")
        return path

    for name in ("10_segments_edited.json", "08_segments_final.json", "06_segments_pre_review.json"):
        candidate = run_dir / name
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        f"No segment file found in {run_dir}. Expected one of: "
        "10_segments_edited.json, 08_segments_final.json, 06_segments_pre_review.json"
    )


def _extract_arm_label(seg: dict, arm: str) -> str:
    arm_actions = seg.get("arm_actions") or {}
    if not isinstance(arm_actions, dict):
        return ""
    item = arm_actions.get(arm)
    if isinstance(item, dict):
        return str(item.get("label") or "").strip()
    if isinstance(item, str):
        return item.strip()
    return ""


def _segments_to_df(segments: list[dict], fps: float) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for idx, seg in enumerate(segments):
        start_s = seg.get("start_seconds")
        end_s = seg.get("end_seconds")
        if start_s is None:
            start_s = float(seg.get("start_frame", 0) or 0) / fps
        if end_s is None:
            end_s = float(seg.get("end_frame", 0) or 0) / fps

        label = str(seg.get("label_text") or seg.get("label") or "other").strip() or "other"
        rows.append(
            {
                "idx": idx,
                "id": str(seg.get("id") or ""),
                "start_seconds": round(float(start_s), 3),
                "end_seconds": round(float(end_s), 3),
                "label_text": label,
                "narration": str(seg.get("narration") or ""),
                "confidence": float(seg.get("confidence", 0.0) or 0.0),
                "left_label": _extract_arm_label(seg, "left"),
                "right_label": _extract_arm_label(seg, "right"),
                "single_label": _extract_arm_label(seg, "single"),
            }
        )

    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(
            columns=[
                "idx",
                "id",
                "start_seconds",
                "end_seconds",
                "label_text",
                "narration",
                "confidence",
                "left_label",
                "right_label",
                "single_label",
            ]
        )
    return df.sort_values("start_seconds", kind="stable").reset_index(drop=True)


def _validate_df(df: pd.DataFrame) -> list[str]:
    issues: list[str] = []
    if df.empty:
        return ["No segments loaded."]

    sorted_df = df.sort_values("start_seconds", kind="stable").reset_index(drop=True)
    prev_end = None
    for i, row in sorted_df.iterrows():
        start = float(row["start_seconds"])
        end = float(row["end_seconds"])
        if end <= start:
            issues.append(
                f"Segment row {i+1} has end_seconds <= start_seconds ({end} <= {start})."
            )
        if prev_end is not None and start < prev_end:
            issues.append(
                f"Segment row {i+1} overlaps previous segment ({start} < {prev_end})."
            )
        prev_end = end
    return issues


def _row_to_segment(
    row: pd.Series,
    *,
    original_by_id: dict[str, dict],
    fps: float,
) -> dict:
    row_id = str(row.get("id") or "").strip() or str(uuid.uuid4())
    base = copy.deepcopy(original_by_id.get(row_id, {}))

    start_seconds = round(float(row.get("start_seconds", 0.0) or 0.0), 3)
    end_seconds = round(float(row.get("end_seconds", 0.0) or 0.0), 3)
    label_text = str(row.get("label_text") or "other").strip() or "other"
    narration = str(row.get("narration") or "")
    confidence = round(float(row.get("confidence", 0.0) or 0.0), 4)

    base["id"] = row_id
    base["start_seconds"] = start_seconds
    base["end_seconds"] = end_seconds
    base["start_frame"] = int(round(start_seconds * fps))
    base["end_frame"] = int(round(end_seconds * fps))
    base["label_text"] = label_text
    base["label"] = label_text
    base["narration"] = narration
    base["confidence"] = confidence

    arm_actions = copy.deepcopy(base.get("arm_actions") or {})
    if not isinstance(arm_actions, dict):
        arm_actions = {}

    for arm_key in ("left", "right", "single"):
        col = f"{arm_key}_label"
        arm_label = str(row.get(col) or "").strip()
        if arm_label:
            existing = arm_actions.get(arm_key)
            if not isinstance(existing, dict):
                existing = {}
            existing["label"] = arm_label
            existing.setdefault("confidence", confidence)
            arm_actions[arm_key] = existing
        else:
            arm_actions.pop(arm_key, None)

    if arm_actions:
        base["arm_actions"] = arm_actions
    elif "arm_actions" in base:
        base.pop("arm_actions", None)

    return base


def _df_to_segments(
    df: pd.DataFrame,
    *,
    original_by_id: dict[str, dict],
    fps: float,
) -> list[dict]:
    rows = df.sort_values("start_seconds", kind="stable").reset_index(drop=True)
    return [
        _row_to_segment(row, original_by_id=original_by_id, fps=fps)
        for _, row in rows.iterrows()
    ]


def _choose_primary_video(video_paths: dict[str, str]) -> str | None:
    if not isinstance(video_paths, dict):
        return None

    ordered = sorted(video_paths.keys())
    for name in ordered:
        lower = name.lower()
        if "wrist" not in lower and any(x in lower for x in ("env", "high", "low", "overhead")):
            path = Path(str(video_paths[name]))
            if path.exists():
                return str(path)

    for name in ordered:
        path = Path(str(video_paths[name]))
        if path.exists():
            return str(path)
    return None


def _timeline_figure(df: pd.DataFrame):
    if df.empty:
        return None
    rows = df.sort_values("start_seconds", kind="stable").reset_index(drop=True).copy()
    rows["segment"] = [f"S{i+1}" for i in range(len(rows))]
    rows["hover"] = rows["narration"].fillna("").astype(str).str.slice(0, 120)
    fig = px.timeline(
        rows,
        x_start="start_seconds",
        x_end="end_seconds",
        y="segment",
        color="label_text",
        hover_data={"hover": True, "start_seconds": True, "end_seconds": True},
    )
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(
        xaxis_title="Seconds",
        yaxis_title="Segment",
        legend_title="Label",
        height=max(280, 80 + len(rows) * 28),
        margin={"l": 10, "r": 10, "t": 20, "b": 10},
    )
    return fig


def main() -> None:
    args = _parse_args()
    repo_root = Path(__file__).resolve().parents[2]
    default_output_root = repo_root / "output"
    latest_run = _find_latest_run(default_output_root)
    default_run = (
        Path(args.run_dir).expanduser().resolve()
        if args.run_dir
        else latest_run
    )

    st.sidebar.title("Run Selection")
    run_dir_input = st.sidebar.text_input(
        "Run Directory",
        value=str(default_run) if default_run else "",
        help="Path to a standalone run directory containing 08_segments_final.json",
    )
    segments_file_override = st.sidebar.text_input(
        "Segments File (optional)",
        value=str(args.segments_file or ""),
        help="Optional explicit segment file path.",
    )

    if not run_dir_input:
        st.warning("Provide a run directory to begin.")
        return

    run_dir = Path(run_dir_input).expanduser().resolve()
    if not run_dir.exists():
        st.error(f"Run directory not found: {run_dir}")
        return

    try:
        context_path = run_dir / "00_context.json"
        context = _load_json(context_path) if context_path.exists() else {}
        fps = float(context.get("fps", 30.0) or 30.0)
        segments_path = _resolve_segments_path(run_dir, explicit=segments_file_override)
        raw_segments = _load_json(segments_path)
        if not isinstance(raw_segments, list):
            st.error(f"Segment file must contain a JSON list: {segments_path}")
            return
    except Exception as exc:
        st.error(str(exc))
        return

    st.title("Standalone Segment Editor")
    st.caption(f"Run: `{run_dir}` | Segments: `{segments_path.name}` | FPS: `{fps}`")

    video_paths = context.get("video_paths") or {}
    primary_video = _choose_primary_video(video_paths)
    if primary_video:
        with st.expander("Primary Video Preview", expanded=False):
            st.video(primary_video)

    df = _segments_to_df(raw_segments, fps=fps)
    original_by_id = {
        str(seg.get("id") or ""): seg
        for seg in raw_segments
        if isinstance(seg, dict) and str(seg.get("id") or "").strip()
    }

    left, right = st.columns([2, 1], vertical_alignment="top")
    with left:
        st.subheader("Timeline")
        fig = _timeline_figure(df)
        if fig is not None:
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No segments to visualize.")

    with right:
        st.subheader("Quick Actions")
        split_idx = st.number_input("Split Segment Row", min_value=1, value=1, step=1)
        split_at = st.number_input("Split At Seconds", min_value=0.0, value=0.0, step=0.1)
        do_split = st.button("Split", use_container_width=True)

        merge_idx = st.number_input("Merge Row With Next", min_value=1, value=1, step=1)
        do_merge = st.button("Merge With Next", use_container_width=True)

        if do_split and not df.empty:
            i = int(split_idx) - 1
            if 0 <= i < len(df):
                row = df.iloc[i]
                start = float(row["start_seconds"])
                end = float(row["end_seconds"])
                t = float(split_at)
                if t <= start or t >= end:
                    st.error("Split time must be inside the segment interval.")
                else:
                    row_a = row.copy()
                    row_b = row.copy()
                    row_a["end_seconds"] = round(t, 3)
                    row_b["start_seconds"] = round(t, 3)
                    row_b["id"] = str(uuid.uuid4())
                    top = df.iloc[:i]
                    bot = df.iloc[i + 1 :]
                    df = pd.concat([top, pd.DataFrame([row_a, row_b]), bot], ignore_index=True)
                    st.success("Segment split applied.")
            else:
                st.error("Invalid split row index.")

        if do_merge and len(df) >= 2:
            i = int(merge_idx) - 1
            if 0 <= i < len(df) - 1:
                row_a = df.iloc[i].copy()
                row_b = df.iloc[i + 1].copy()
                row_a["end_seconds"] = max(float(row_a["end_seconds"]), float(row_b["end_seconds"]))
                row_a["narration"] = str(row_a["narration"] or "").strip() or str(row_b["narration"] or "").strip()
                top = df.iloc[:i]
                bot = df.iloc[i + 2 :]
                df = pd.concat([top, pd.DataFrame([row_a]), bot], ignore_index=True)
                st.success("Segments merged.")
            else:
                st.error("Invalid merge row index.")

    st.subheader("Editable Segments")
    edited_df = st.data_editor(
        df,
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        column_config={
            "idx": st.column_config.NumberColumn("source_idx", disabled=True),
            "id": st.column_config.TextColumn("id"),
            "start_seconds": st.column_config.NumberColumn("start_s", step=0.01, format="%.3f"),
            "end_seconds": st.column_config.NumberColumn("end_s", step=0.01, format="%.3f"),
            "label_text": st.column_config.TextColumn("label"),
            "narration": st.column_config.TextColumn("narration", width="large"),
            "confidence": st.column_config.NumberColumn("confidence", step=0.01, format="%.4f"),
            "left_label": st.column_config.TextColumn("left_label"),
            "right_label": st.column_config.TextColumn("right_label"),
            "single_label": st.column_config.TextColumn("single_label"),
        },
    )

    issues = _validate_df(edited_df)
    if issues:
        st.error("Validation issues:")
        for issue in issues:
            st.write(f"- {issue}")
    else:
        st.success("Validation passed.")

    output_path = st.text_input(
        "Save Path",
        value=str(run_dir / "10_segments_edited.json"),
    )
    col_a, col_b = st.columns(2)
    with col_a:
        if st.button("Save Edited Segments", use_container_width=True, disabled=bool(issues)):
            out = Path(output_path).expanduser().resolve()
            out.parent.mkdir(parents=True, exist_ok=True)
            segments = _df_to_segments(edited_df, original_by_id=original_by_id, fps=fps)
            out.write_text(json.dumps(segments, indent=2), encoding="utf-8")
            st.success(f"Saved: {out}")

    with col_b:
        if not issues:
            segments = _df_to_segments(edited_df, original_by_id=original_by_id, fps=fps)
            st.download_button(
                "Download JSON",
                data=json.dumps(segments, indent=2),
                file_name="segments_edited.json",
                mime="application/json",
                use_container_width=True,
            )


if __name__ == "__main__":
    main()
