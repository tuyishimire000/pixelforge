//! Edge-side QC (quality control) analysis for recorded episodes.
//!
//! Reads parquet data from local disk and computes the same quality metrics
//! as the backend (`backend/core/domains/qc/analysis.py`):
//! - Frame rate consistency & dropped frames
//! - Frozen frame detection (state AND action constant)
//! - Action-state alignment (position + velocity control, lag search)
//! - Jerk analysis (3rd-order finite difference of states)
//! - Action magnitude & idle detection
//! - Video-parquet frame alignment
//!
//! Results are written as `meta/qc_stats.json` in the episode directory.
//! The normal upload includes this file, allowing the backend to skip its
//! expensive S3-based recomputation.

use arrow::array::{Array, AsArray};
use arrow::datatypes::Float32Type;
use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;
use serde::{Deserialize, Serialize};
use std::fs::File;
use std::path::Path;

// ---------------------------------------------------------------------------
// Thresholds — MUST match backend/core/domains/qc/analysis.py
// ---------------------------------------------------------------------------
const MIN_FPS: f64 = 15.0;
const MAX_FPS: f64 = 120.0;
const DROPPED_FRAMES_PCT: f64 = 0.05;
const FROZEN_THRESHOLD: f64 = 1e-4;
const FROZEN_MIN_RUN: usize = 15;
const FROZEN_FLAG_TOTAL: u64 = 30;
const FROZEN_TRIM_FRAMES: usize = 10;
const ALIGNMENT_FLAG: f64 = 0.5;
const MIN_DURATION_SECS: f64 = 1.0;
const ALIGNMENT_LAG_RANGE: std::ops::Range<usize> = 1..4; // lags 1, 2, 3
const IDLE_THRESHOLD: f64 = 0.01;
const IDLE_FLAG_PCT: f64 = 0.30;
const VIDEO_FRAME_TOLERANCE: i64 = 2;

// ---------------------------------------------------------------------------
// QcStats output struct
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct QcStats {
    pub frame_count: u64,
    pub duration_secs: f64,
    pub hz_measured: f64,
    pub dropped_frames: u64,
    pub frozen_frame_count: u64,
    pub alignment_score: Option<f64>,
    pub mean_jerk: Option<f64>,
    pub max_jerk: Option<f64>,
    pub mean_action_norm: Option<f64>,
    pub max_action_norm: Option<f64>,
    pub idle_frame_count: u64,
    pub start_state: Option<Vec<f64>>,
    pub end_state: Option<Vec<f64>>,
    pub parquet_frame_count: u64,
    pub video_frame_count: Option<u64>,
    pub video_frame_aligned: Option<bool>,
    pub flags: Vec<String>,
    pub status: String,
    pub notes: Option<String>,
    pub computed_at: String,
}

// ---------------------------------------------------------------------------
// Main entry point
// ---------------------------------------------------------------------------

/// Compute QC stats from a local episode directory.
///
/// `episode_dir` is the dataset root (e.g. `/home/user/recordings/pick-cup-batch-1`).
/// The parquet file is expected at `data/chunk-NNN/episode_NNNNNN.parquet`.
pub fn compute_qc_stats(
    episode_dir: &Path,
    frame_count: u64,
    duration_secs: f64,
    target_fps: f64,
    video_frame_count: Option<u64>,
    episode_index: u32,
) -> Result<QcStats, String> {
    let mut flags: Vec<String> = Vec::new();
    let mut notes_parts: Vec<String> = Vec::new();

    // Duration sanity check
    if duration_secs < MIN_DURATION_SECS {
        flags.push(format!("Duration anomaly: {duration_secs:.1}s"));
    }

    // 1. Find the parquet file: data/chunk-NNN/episode_NNNNNN.parquet
    let chunk = episode_index / 1000;
    let parquet_path = episode_dir
        .join("data")
        .join(format!("chunk-{chunk:03}"))
        .join(format!("episode_{episode_index:06}.parquet"));

    if !parquet_path.exists() {
        return Err(format!(
            "Parquet file not found: {}",
            parquet_path.display()
        ));
    }

    // 2. Read parquet
    let (states, actions, parquet_rows) = read_episode_parquet(&parquet_path)?;

    // Use parquet row count as ground truth for fps computation (matches Python behavior)
    let effective_frames = parquet_rows as u64;

    // 3. Hz & dropped frames
    let (hz_measured, dropped_frames) =
        compute_hz_and_dropped(effective_frames, duration_secs, Some(target_fps));

    if let Some(fps) = hz_measured {
        if fps < MIN_FPS {
            flags.push(format!("Low sample rate: {fps:.1} fps (<{MIN_FPS})"));
        } else if fps > MAX_FPS {
            flags.push(format!("Abnormal sample rate: {fps:.1} fps (>{MAX_FPS})"));
        }
    }

    if let (Some(dropped), true) = (dropped_frames, effective_frames > 0) {
        let pct = dropped as f64 / effective_frames.max(1) as f64;
        if pct > DROPPED_FRAMES_PCT {
            flags.push(format!(
                "Dropped frames: {dropped} ({:.1}%)",
                pct * 100.0
            ));
        }
    }

    // 4. Frozen frame detection
    let frozen_frame_count = if !states.is_empty() && !actions.is_empty() {
        let frozen = compute_frozen_frames(&states, &actions);
        if frozen > FROZEN_FLAG_TOTAL {
            flags.push(format!(
                "Frozen frames: {frozen} (>{FROZEN_FLAG_TOTAL})"
            ));
        }
        frozen
    } else {
        0
    };

    // 5. Alignment
    let alignment_score = if states.len() > 3 && !actions.is_empty() {
        let (score, best_lag) = compute_alignment(&states, &actions);
        if best_lag != 1 {
            notes_parts.push(format!("alignment_best_lag={best_lag}"));
        }
        if let Some(s) = score {
            if s < ALIGNMENT_FLAG {
                flags.push(format!("Low alignment: {s:.3} (<{ALIGNMENT_FLAG})"));
            }
        }
        score
    } else {
        None
    };

    // 6. Jerk analysis
    let (mean_jerk, max_jerk) = if !states.is_empty() && duration_secs > 0.0 {
        let fps = effective_frames as f64 / duration_secs;
        compute_jerk(&states, fps)
    } else {
        (None, None)
    };

    // 7. Action magnitude & idle detection
    let (mean_action_norm, max_action_norm, idle_frame_count) = if !actions.is_empty() {
        let (mean_n, max_n, idle) = compute_action_magnitude(&actions);
        if let Some(idle_count) = idle {
            let idle_pct = idle_count as f64 / actions.len() as f64;
            if idle_pct > IDLE_FLAG_PCT {
                flags.push(format!(
                    "High idle: {idle_count}/{} ({:.0}% >{:.0}%)",
                    actions.len(),
                    idle_pct * 100.0,
                    IDLE_FLAG_PCT * 100.0,
                ));
            }
        }
        (mean_n, max_n, idle.unwrap_or(0) as u64)
    } else {
        (None, None, 0)
    };

    // 8. Start/end state
    let (start_state, end_state) = if !states.is_empty() {
        extract_start_end_state(&states)
    } else {
        (None, None)
    };

    // 9. Video-parquet frame alignment
    let video_frame_aligned = video_frame_count.map(|vid_count| {
        let diff = (vid_count as i64 - parquet_rows as i64).abs();
        let aligned = diff <= VIDEO_FRAME_TOLERANCE;
        if !aligned {
            flags.push(format!(
                "Video-parquet mismatch: video={vid_count} parquet={parquet_rows}"
            ));
        }
        aligned
    });

    // 10. Finalize: set status based on flags
    let status = if flags.is_empty() {
        "needs_review".to_string()
    } else {
        "flagged".to_string()
    };

    let notes = if flags.is_empty() && notes_parts.is_empty() {
        None
    } else {
        let mut all_parts = notes_parts;
        if !flags.is_empty() {
            all_parts.push(flags.join("; "));
        }
        Some(all_parts.join("; "))
    };

    Ok(QcStats {
        frame_count,
        duration_secs,
        hz_measured: hz_measured.unwrap_or(0.0),
        dropped_frames: dropped_frames.unwrap_or(0),
        frozen_frame_count,
        alignment_score,
        mean_jerk,
        max_jerk,
        mean_action_norm,
        max_action_norm,
        idle_frame_count,
        start_state,
        end_state,
        parquet_frame_count: parquet_rows as u64,
        video_frame_count,
        video_frame_aligned,
        flags,
        status,
        notes,
        computed_at: chrono::Utc::now().to_rfc3339(),
    })
}

// ---------------------------------------------------------------------------
// Parquet reading
// ---------------------------------------------------------------------------

/// Read observation.state and action columns from an episode parquet file.
///
/// Returns (states, actions, total_row_count) where states and actions are
/// Vec<Vec<f64>> (one inner vec per frame, each containing joint values).
fn read_episode_parquet(path: &Path) -> Result<(Vec<Vec<f64>>, Vec<Vec<f64>>, usize), String> {
    let file = File::open(path).map_err(|e| format!("Cannot open parquet: {e}"))?;
    let builder = ParquetRecordBatchReaderBuilder::try_new(file)
        .map_err(|e| format!("Cannot read parquet: {e}"))?;

    let reader = builder.build().map_err(|e| format!("Cannot build reader: {e}"))?;

    let mut states: Vec<Vec<f64>> = Vec::new();
    let mut actions: Vec<Vec<f64>> = Vec::new();
    let mut total_rows = 0usize;

    for batch_result in reader {
        let batch = batch_result.map_err(|e| format!("Batch read error: {e}"))?;
        total_rows += batch.num_rows();

        // Extract observation.state column (list<float32>)
        if let Ok(col_idx) = batch.schema().index_of("observation.state") {
            let list_array = batch.column(col_idx).as_list::<i32>();
            for i in 0..list_array.len() {
                if list_array.is_null(i) {
                    continue;
                }
                let values = list_array.value(i);
                let float_arr = values.as_primitive::<Float32Type>();
                let row: Vec<f64> = float_arr.iter().map(|v| v.unwrap_or(0.0) as f64).collect();
                states.push(row);
            }
        }

        // Extract action column (list<float32>)
        if let Ok(col_idx) = batch.schema().index_of("action") {
            let list_array = batch.column(col_idx).as_list::<i32>();
            for i in 0..list_array.len() {
                if list_array.is_null(i) {
                    continue;
                }
                let values = list_array.value(i);
                let float_arr = values.as_primitive::<Float32Type>();
                let row: Vec<f64> = float_arr.iter().map(|v| v.unwrap_or(0.0) as f64).collect();
                actions.push(row);
            }
        }
    }

    Ok((states, actions, total_rows))
}

// ---------------------------------------------------------------------------
// Individual computation functions
// ---------------------------------------------------------------------------

/// Compute actual fps and estimate dropped frames.
///
/// Returns (actual_fps, dropped_estimate). When target_fps is provided
/// it is used directly instead of guessing via round(actual_fps).
fn compute_hz_and_dropped(
    frame_count: u64,
    duration_secs: f64,
    target_fps: Option<f64>,
) -> (Option<f64>, Option<u64>) {
    if duration_secs <= 0.0 || frame_count == 0 {
        return (None, None);
    }

    let actual_fps = frame_count as f64 / duration_secs;
    let nominal_fps = target_fps.unwrap_or_else(|| actual_fps.round());
    let expected_frames = (duration_secs * nominal_fps).round() as u64;
    let dropped = expected_frames.saturating_sub(frame_count);

    (Some(round_f64(actual_fps, 2)), Some(dropped))
}

/// Count frozen frames: runs where both state AND action are constant.
///
/// Excludes first/last FROZEN_TRIM_FRAMES to avoid false positives from
/// intentional start/end pauses.
fn compute_frozen_frames(states: &[Vec<f64>], actions: &[Vec<f64>]) -> u64 {
    let min_len = states.len().min(actions.len());
    if min_len < FROZEN_MIN_RUN + 2 * FROZEN_TRIM_FRAMES {
        return 0;
    }

    // Trim start/end
    let trimmed_states = &states[FROZEN_TRIM_FRAMES..min_len - FROZEN_TRIM_FRAMES];
    let trimmed_actions = &actions[FROZEN_TRIM_FRAMES..min_len - FROZEN_TRIM_FRAMES];

    // Compute max abs diff per consecutive pair for both state and action
    let n = trimmed_states.len() - 1;
    let mut total_frozen: u64 = 0;
    let mut run_length: usize = 0;

    for i in 0..n {
        let state_max_diff = max_abs_diff(&trimmed_states[i], &trimmed_states[i + 1]);
        let action_max_diff = max_abs_diff(&trimmed_actions[i], &trimmed_actions[i + 1]);

        // Both state AND action must be frozen
        let is_frozen = state_max_diff < FROZEN_THRESHOLD && action_max_diff < FROZEN_THRESHOLD;

        if is_frozen {
            run_length += 1;
        } else {
            if run_length >= FROZEN_MIN_RUN {
                total_frozen += run_length as u64;
            }
            run_length = 0;
        }
    }
    // Final run
    if run_length >= FROZEN_MIN_RUN {
        total_frozen += run_length as u64;
    }

    total_frozen
}

/// Compute action-state alignment, trying both control modes.
///
/// Runs both position-control and velocity-control alignment and returns
/// whichever produces the higher score. This avoids relying on the
/// control-mode heuristic which can misclassify borderline cases.
fn compute_alignment(states: &[Vec<f64>], actions: &[Vec<f64>]) -> (Option<f64>, usize) {
    let (pos_score, pos_lag) = alignment_position_control(states, actions);
    let (vel_score, vel_lag) = alignment_velocity_control(states, actions);

    // Pick the mode that produced a higher score
    match (pos_score, vel_score) {
        (Some(ps), Some(vs)) => {
            if ps >= vs {
                (Some(ps), pos_lag)
            } else {
                (Some(vs), vel_lag)
            }
        }
        (Some(ps), None) => (Some(ps), pos_lag),
        (None, Some(vs)) => (Some(vs), vel_lag),
        (None, None) => (None, 1),
    }
}

/// Alignment for position-controlled robots.
///
/// Correlates commanded displacement (action[t] - state[t]) with actual
/// displacement (state[t+lag] - state[t]). High correlation means the robot
/// faithfully tracks the target position.
fn alignment_position_control(states: &[Vec<f64>], actions: &[Vec<f64>]) -> (Option<f64>, usize) {
    let n_joints = joint_count(states, actions);
    if n_joints == 0 || states.len() < 3 {
        return (None, 1);
    }

    let mut best_score: f64 = -1.0;
    let mut best_lag: usize = 1;

    for lag in ALIGNMENT_LAG_RANGE {
        if states.len() <= lag {
            continue;
        }
        let n = states.len() - lag;
        let action_n = actions.len().min(n);
        if action_n < 2 {
            continue;
        }

        let mut corrs: Vec<f64> = Vec::new();
        for j in 0..n_joints {
            // cmd_delta[t] = action[t,j] - state[t,j]
            // actual_delta[t] = state[t+lag,j] - state[t,j]
            let cmd_delta: Vec<f64> = (0..action_n)
                .map(|t| get_joint(&actions[t], j) - get_joint(&states[t], j))
                .collect();
            let actual_delta: Vec<f64> = (0..action_n)
                .map(|t| get_joint(&states[t + lag], j) - get_joint(&states[t], j))
                .collect();

            if std_dev(&cmd_delta) < 1e-10 || std_dev(&actual_delta) < 1e-10 {
                continue;
            }
            if let Some(corr) = pearson_correlation(&cmd_delta, &actual_delta) {
                if !corr.is_nan() {
                    corrs.push(corr);
                }
            }
        }

        if !corrs.is_empty() {
            let mean_corr = corrs.iter().sum::<f64>() / corrs.len() as f64;
            if mean_corr > best_score {
                best_score = mean_corr;
                best_lag = lag;
            }
        }
    }

    if best_score < 0.0 {
        (None, 1)
    } else {
        (Some(round_f64(best_score, 4)), best_lag)
    }
}

/// Alignment for velocity-controlled robots.
///
/// Correlates action[t] with delta_state (state[t+lag] - state[t+lag-1]).
fn alignment_velocity_control(states: &[Vec<f64>], actions: &[Vec<f64>]) -> (Option<f64>, usize) {
    let n_joints = joint_count(states, actions);
    if n_joints == 0 {
        return (None, 1);
    }

    let mut best_score: f64 = -1.0;
    let mut best_lag: usize = 1;

    for lag in ALIGNMENT_LAG_RANGE {
        if states.len() <= lag + 1 || actions.len() <= lag {
            continue;
        }

        // delta_state[i] = states[lag + i] - states[lag + i - 1]  for i in 0..
        let delta_len = states.len() - lag;
        let max_len = delta_len.min(actions.len() - lag + 1);
        if max_len < 2 {
            continue;
        }

        let mut corrs: Vec<f64> = Vec::new();
        for j in 0..n_joints {
            let a_j: Vec<f64> = (0..max_len).map(|i| get_joint(&actions[i], j)).collect();
            let ds_j: Vec<f64> = (0..max_len)
                .map(|i| get_joint(&states[lag + i], j) - get_joint(&states[lag + i - 1], j))
                .collect();

            if std_dev(&a_j) < 1e-10 || std_dev(&ds_j) < 1e-10 {
                continue;
            }
            if let Some(corr) = pearson_correlation(&a_j, &ds_j) {
                if !corr.is_nan() {
                    corrs.push(corr);
                }
            }
        }

        if !corrs.is_empty() {
            let mean_corr = corrs.iter().sum::<f64>() / corrs.len() as f64;
            if mean_corr > best_score {
                best_score = mean_corr;
                best_lag = lag;
            }
        }
    }

    if best_score < 0.0 {
        (None, 1)
    } else {
        (Some(round_f64(best_score, 4)), best_lag)
    }
}

/// Compute mean and max jerk (3rd derivative of state), normalized by fps.
///
/// Needs at least 4 frames for 3rd-order difference.
fn compute_jerk(states: &[Vec<f64>], fps: f64) -> (Option<f64>, Option<f64>) {
    if states.len() < 4 || fps <= 0.0 {
        return (None, None);
    }

    let dt = 1.0 / fps;
    let dt3 = dt * dt * dt;

    // 3rd order finite difference: d3[i] = states[i+3] - 3*states[i+2] + 3*states[i+1] - states[i]
    let n = states.len() - 3;
    let mut norms: Vec<f64> = Vec::with_capacity(n);

    for i in 0..n {
        let dim = states[i].len();
        let mut norm_sq = 0.0;
        for j in 0..dim {
            let s0 = get_joint(&states[i], j);
            let s1 = get_joint(&states[i + 1], j);
            let s2 = get_joint(&states[i + 2], j);
            let s3 = get_joint(&states[i + 3], j);
            let d3 = (s3 - 3.0 * s2 + 3.0 * s1 - s0) / dt3;
            norm_sq += d3 * d3;
        }
        norms.push(norm_sq.sqrt());
    }

    if norms.is_empty() {
        return (None, None);
    }

    let mean = norms.iter().sum::<f64>() / norms.len() as f64;
    let max = norms.iter().cloned().fold(f64::NEG_INFINITY, f64::max);

    (Some(round_f64(mean, 4)), Some(round_f64(max, 4)))
}

/// Compute mean/max L2 norm of action vectors and count idle frames.
///
/// Returns (mean_norm, max_norm, idle_count).
fn compute_action_magnitude(actions: &[Vec<f64>]) -> (Option<f64>, Option<f64>, Option<u64>) {
    if actions.is_empty() {
        return (None, None, None);
    }

    let mut norms: Vec<f64> = Vec::with_capacity(actions.len());
    let mut idle_count: u64 = 0;

    for action in actions {
        let norm = l2_norm(action);
        if norm < IDLE_THRESHOLD {
            idle_count += 1;
        }
        norms.push(norm);
    }

    let mean = norms.iter().sum::<f64>() / norms.len() as f64;
    let max = norms.iter().cloned().fold(f64::NEG_INFINITY, f64::max);

    (
        Some(round_f64(mean, 4)),
        Some(round_f64(max, 4)),
        Some(idle_count),
    )
}

/// Extract the first and last frame state vectors.
fn extract_start_end_state(states: &[Vec<f64>]) -> (Option<Vec<f64>>, Option<Vec<f64>>) {
    if states.is_empty() {
        return (None, None);
    }
    (Some(states[0].clone()), Some(states[states.len() - 1].clone()))
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/// Max absolute element-wise difference between two vectors.
fn max_abs_diff(a: &[f64], b: &[f64]) -> f64 {
    a.iter()
        .zip(b.iter())
        .map(|(x, y)| (x - y).abs())
        .fold(0.0_f64, f64::max)
}

/// L2 (Euclidean) norm of a vector.
fn l2_norm(v: &[f64]) -> f64 {
    v.iter().map(|x| x * x).sum::<f64>().sqrt()
}

/// Pearson correlation coefficient between two equal-length slices.
fn pearson_correlation(x: &[f64], y: &[f64]) -> Option<f64> {
    let n = x.len();
    if n < 2 {
        return None;
    }
    let mean_x = x.iter().sum::<f64>() / n as f64;
    let mean_y = y.iter().sum::<f64>() / n as f64;
    let mut cov = 0.0;
    let mut var_x = 0.0;
    let mut var_y = 0.0;
    for i in 0..n {
        let dx = x[i] - mean_x;
        let dy = y[i] - mean_y;
        cov += dx * dy;
        var_x += dx * dx;
        var_y += dy * dy;
    }
    if var_x < 1e-20 || var_y < 1e-20 {
        return None;
    }
    Some(cov / (var_x.sqrt() * var_y.sqrt()))
}

/// Standard deviation of a slice.
fn std_dev(v: &[f64]) -> f64 {
    let n = v.len();
    if n < 2 {
        return 0.0;
    }
    let mean = v.iter().sum::<f64>() / n as f64;
    let variance = v.iter().map(|x| (x - mean) * (x - mean)).sum::<f64>() / n as f64;
    variance.sqrt()
}

/// Number of joints (minimum dimension across state and action vectors).
fn joint_count(states: &[Vec<f64>], actions: &[Vec<f64>]) -> usize {
    let state_dim = states.first().map(|v| v.len()).unwrap_or(0);
    let action_dim = actions.first().map(|v| v.len()).unwrap_or(0);
    state_dim.min(action_dim)
}

/// Safely get joint value at index j, defaulting to 0.0 if out of bounds.
fn get_joint(v: &[f64], j: usize) -> f64 {
    v.get(j).copied().unwrap_or(0.0)
}

/// Round a float to N decimal places.
fn round_f64(v: f64, decimals: u32) -> f64 {
    let factor = 10_f64.powi(decimals as i32);
    (v * factor).round() / factor
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_pearson_correlation_perfect() {
        let x = vec![1.0, 2.0, 3.0, 4.0, 5.0];
        let y = vec![2.0, 4.0, 6.0, 8.0, 10.0];
        let r = pearson_correlation(&x, &y).unwrap();
        assert!((r - 1.0).abs() < 1e-10);
    }

    #[test]
    fn test_pearson_correlation_negative() {
        let x = vec![1.0, 2.0, 3.0, 4.0, 5.0];
        let y = vec![10.0, 8.0, 6.0, 4.0, 2.0];
        let r = pearson_correlation(&x, &y).unwrap();
        assert!((r - (-1.0)).abs() < 1e-10);
    }

    #[test]
    fn test_pearson_correlation_constant() {
        let x = vec![1.0, 1.0, 1.0];
        let y = vec![2.0, 3.0, 4.0];
        assert!(pearson_correlation(&x, &y).is_none());
    }

    #[test]
    fn test_hz_and_dropped() {
        let (fps, dropped) = compute_hz_and_dropped(300, 10.0, Some(30.0));
        assert_eq!(fps, Some(30.0));
        assert_eq!(dropped, Some(0));
    }

    #[test]
    fn test_hz_and_dropped_with_missing() {
        let (fps, dropped) = compute_hz_and_dropped(280, 10.0, Some(30.0));
        assert_eq!(fps, Some(28.0));
        assert_eq!(dropped, Some(20));
    }

    #[test]
    fn test_frozen_frames_no_freeze() {
        // Generate non-frozen data: each frame has different values
        let n = 60; // enough frames after trimming
        let states: Vec<Vec<f64>> = (0..n).map(|i| vec![i as f64 * 0.1, i as f64 * 0.2]).collect();
        let actions: Vec<Vec<f64>> = (0..n).map(|i| vec![i as f64 * 0.05, i as f64 * 0.15]).collect();
        assert_eq!(compute_frozen_frames(&states, &actions), 0);
    }

    #[test]
    fn test_frozen_frames_with_freeze() {
        let n = 60;
        let mut states: Vec<Vec<f64>> = (0..n).map(|i| vec![i as f64 * 0.1, i as f64 * 0.2]).collect();
        let mut actions: Vec<Vec<f64>> = (0..n).map(|i| vec![i as f64 * 0.05, i as f64 * 0.15]).collect();
        // Make frames 15..45 frozen (inside the trimmed range)
        for i in 15..45 {
            states[i] = vec![1.5, 3.0];
            actions[i] = vec![0.75, 2.25];
        }
        let frozen = compute_frozen_frames(&states, &actions);
        assert!(frozen >= 15, "Expected at least 15 frozen frames, got {frozen}");
    }

    #[test]
    fn test_action_magnitude() {
        let actions = vec![
            vec![0.001, 0.002],  // idle
            vec![1.0, 0.0],
            vec![0.0, 2.0],
            vec![0.005, 0.003],  // idle
        ];
        let (mean, max, idle) = compute_action_magnitude(&actions);
        assert!(mean.is_some());
        assert!(max.is_some());
        assert_eq!(idle, Some(2));
    }

    #[test]
    fn test_jerk_basic() {
        // Linear motion should have zero jerk
        let states: Vec<Vec<f64>> = (0..10)
            .map(|i| vec![i as f64 * 0.1])
            .collect();
        let (mean_j, _max_j) = compute_jerk(&states, 30.0);
        assert!(mean_j.is_some());
        // Linear motion: 3rd derivative is 0
        assert!(mean_j.unwrap() < 1.0, "Linear motion should have near-zero jerk");
    }

    #[test]
    fn test_round_f64() {
        assert_eq!(round_f64(3.14159, 2), 3.14);
        assert_eq!(round_f64(3.14159, 4), 3.1416);
    }
}
