# QC (Quality Control) Checks

Automated quality analysis runs on every episode after upload to S3/MinIO. Each check is independent — if one fails, the others still run. Results feed into a review queue where operators can approve or reject flagged episodes.

## Status Flow

```
pending → auto_passed → approved
                      → rejected
        → flagged     → approved
                      → rejected
```

- **auto_passed**: all checks passed, no flags raised
- **flagged**: one or more checks failed — requires manual review

---

## Checks

### 1. Manifest Verification

Verifies that every file listed in the upload manifest exists in S3 and matches the expected byte size.

| | |
|---|---|
| **Reads** | `{prefix}/manifests/episode_{index:06d}.json` |
| **Method** | `head_object` on each file, compare `ContentLength` |
| **Flag** | Any file missing or size mismatch |

### 2. Parquet Structure

Validates that the episode parquet file has the required columns and contains no NaN values.

| | |
|---|---|
| **Required columns** | `observation.state`, `action` |
| **Flag** | Missing columns or NaN detected in state/action data |

### 3. Sample Rate (Hz)

Measures actual frames per second from parquet row count and episode duration.

| | |
|---|---|
| **Formula** | `actual_fps = parquet_rows / duration_secs` |
| **Flag** | `< 15 fps` or `> 120 fps` |

The parquet row count is used as ground truth because the DB `frame_count` may double-count across cameras.

### 4. Dropped Frames

Estimates frames lost during recording by comparing actual vs expected frame count.

| | |
|---|---|
| **Formula** | `dropped = max(0, expected_frames - actual_frames)` where `expected = duration × nominal_fps` |
| **Flag** | `dropped / actual_frames > 5%` |

### 5. Frozen Frames

Detects sustained periods where both state AND action are constant (robot not moving).

| | |
|---|---|
| **Method** | Max absolute diff between consecutive frames for both state and action |
| **Frozen threshold** | `< 1e-4` for both channels simultaneously |
| **Minimum run** | 15 consecutive frozen frames to count as a run |
| **Trim** | First/last 10 frames excluded (intentional start/end pauses) |
| **Flag** | Total frozen frames `> 30` (~1s at 30fps) |

### 6. Alignment Score

Measures how well the robot follows commanded actions — correlation between actions and resulting state changes.

| | |
|---|---|
| **Position mode** | Correlate `action[t] - state[t]` with `state[t+1] - state[t]` |
| **Velocity mode** | Correlate `action[t]` with `state[t+lag] - state[t]` |
| **Lags tested** | 1, 2, 3 frames |
| **Result** | Best mean correlation across all joints (higher of position/velocity mode) |
| **Flag** | Score `< 0.5` |

### 7. Mean Jerk

Average smoothness of the state trajectory (3rd derivative). Lower is smoother.

| | |
|---|---|
| **Formula** | `mean(‖diff(states, n=3) / dt³‖₂)` where `dt = 1/fps` |
| **Flag** | `max_jerk > 500 × (fps / 30)³` (scales with sample rate) |

### 8. Max Jerk

Peak jerk value — same computation as mean jerk but takes the maximum instead of the mean. Flagged by the same threshold as above.

### 9. Action Magnitude (Mean / Max Norm)

L2 norm of action vectors across the episode.

| | |
|---|---|
| **Mean** | `mean(‖action[t]‖₂)` — informational |
| **Max** | `max(‖action[t]‖₂)` |
| **Flag** | Max norm `> 50.0` |

### 10. Idle Frames

Frames where the action magnitude is near zero (robot commanded to do nothing).

| | |
|---|---|
| **Threshold** | `‖action[t]‖₂ < 0.01` |
| **Flag** | Idle frames `> 30%` of total frames |

### 11. Duration

Episode length sanity check plus statistical outlier detection.

| | |
|---|---|
| **Flag** | Duration `< 1.0 seconds` |
| **UI z-score** | Computed against collection mean/std for relative comparison |

### 12. Video Frame Alignment

Verifies that the video file frame count matches the parquet row count.

| | |
|---|---|
| **Method** | Probe video with PyAV, compare frame count to parquet rows |
| **Tolerance** | ±2 frames |
| **Flag** | Mismatch exceeds tolerance |

### 13. Start & End State

Extracts the first and last observation state vectors. Informational only — no pass/fail. Displayed in the review panel with deviation from the collection mean.

---

## Thresholds Reference

| Constant | Value | Purpose |
|---|---|---|
| `MIN_FPS` | 15.0 | Flag low sample rate |
| `MAX_FPS` | 120.0 | Flag abnormally high sample rate |
| `DROPPED_FRAMES_PCT` | 0.05 | 5% dropped frame threshold |
| `FROZEN_THRESHOLD` | 1e-4 | Max abs diff to count as frozen |
| `FROZEN_MIN_RUN` | 15 | Min consecutive frames for a frozen run |
| `FROZEN_FLAG_TOTAL` | 30 | Total frozen frames to flag |
| `FROZEN_TRIM_FRAMES` | 10 | Frames trimmed from start/end |
| `ALIGNMENT_FLAG` | 0.5 | Minimum acceptable alignment score |
| `ALIGNMENT_LAG_RANGE` | 1–3 | Frame lags tested for alignment |
| `MIN_DURATION_SECS` | 1.0 | Minimum episode duration |
| `MIN_FRAMES` | 10 | Minimum episode frame count |
| `IDLE_THRESHOLD` | 0.01 | L2 norm below this = idle |
| `IDLE_FLAG_PCT` | 0.30 | Flag if >30% idle |
| `MAX_JERK_BASE` | 500.0 | Jerk threshold at 30fps |
| `JERK_REFERENCE_FPS` | 30.0 | Reference fps for jerk scaling |
| `MAX_ACTION_NORM_ABS` | 50.0 | Max allowed action L2 norm |
| `VIDEO_FRAME_TOLERANCE` | 2 | Allowed video/parquet frame mismatch |

---

## UI Display

### QC Queue Table

Columns: Episode ID, Collection, Episode #, Status, Sample Rate, Alignment, Dropped, Frozen, Auto-checked date. Cells are color-coded by severity.

### QC Review Panel

Left side shows metric cards with color-coded status:

| Metric | Green | Yellow | Red |
|---|---|---|---|
| Sample Rate | 25–120 fps | 15–25 fps | <15 or >120 fps |
| Alignment | ≥90% | 80–90% | <80% |
| Dropped Frames | 0 | 1–3 | >3 |
| Frozen Frames | 0 | 1–3 | >3 |
| Jerk | z ≤ 2 | z 2–3 | z > 3 |
| Idle Frames | <30% | 30–50% | >50% |
| Video Aligned | Yes | — | No |
| Duration | z ≤ 2 | z 2–3 | z > 3 |

Right side shows a multi-camera video player. Bottom has approve/reject buttons with a notes field.

---

## Key Files

| Purpose | Path |
|---|---|
| QC computation engine | `api/services/qc_analysis.py` |
| QC API endpoints | `api/routers/qc.py` |
| QC schemas | `api/schemas/qc.py` |
| QC database model | `api/models/upload.py` |
| State machine rules | `api/services/state_machines.py` |
| Frontend queue table | `station/src/components/qc/qc-columns.tsx` |
| Frontend review panel | `station/src/components/qc/qc-review-panel.tsx` |
| Frontend API client | `station/src/lib/api/qc.ts` |
