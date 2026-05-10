# QC Literature Review & Implementation Recommendations

## Current Implementation

The server-side QC pipeline (`api/services/qc_analysis.py`) runs 6 checks after upload:

| Metric | What it measures | Flag threshold |
|---|---|---|
| **Manifest verification** | S3 file existence + size match | any mismatch |
| **Hz variance** | Actual FPS from parquet rows / duration | <15 or >120 Hz |
| **Dropped frames** | Expected − actual frames | >5% |
| **Frozen frames** | Runs of 15+ frames where both state AND action delta < 1e-4 | >30 frames |
| **Smoothness** | Jerk-based (3rd finite diff), normalized by P95 action scale | <0.3 |
| **Alignment** | Pearson correlation of action[t] vs Δstate[t+lag] | <0.5 |

**No edge-side QC exists** — the station records raw data and uploads blindly.

---

## Key Findings from the Literature

### 1. Consistency is the #1 predictor of policy success

[Consistency Matters: Defining Demonstration Data Quality Metrics (Dec 2024)](https://arxiv.org/abs/2412.14309) found that **consistency metrics alone predict 70–89% of task success rates**. They measured six features: Cartesian jerk, joint jerk, Cartesian path length, joint path length, effort, and execution time. The key insight is not just whether one episode is smooth, but whether episodes for the same task are **similar to each other**.

**Gap in our system**: We score each episode in isolation. There are no cross-episode consistency metrics.

### 2. Curated subsets outperform full datasets

[CUPID (CoRL 2025)](https://arxiv.org/abs/2506.19121) showed that training on **<33% of curated data** yields SOTA diffusion policies. They use influence functions to identify which demonstrations actually help or hurt the policy. The implication: bad data actively degrades performance — it's not just neutral noise.

**Gap**: We flag bad episodes but don't rank good ones. There's no concept of "this episode is particularly valuable for training."

### 3. Edge-time detection prevents wasted upload bandwidth

[UMI](https://arxiv.org/abs/2402.10329) achieves **99% usable data and 0 dropped demonstrations** by doing kinematic constraint validation *during* collection. [COBALT](https://cobalt-teleop.github.io/) logs real-time metrics to filter suboptimal demonstrations automatically before they're even saved.

**Gap**: The station uploads everything, then the server flags problems. A 2-minute episode with frozen joints wastes upload time and reviewer attention.

### 4. Multi-camera temporal sync matters

[RealSource](https://www.therobotreport.com/realman-robotics-open-sources-realsource-robot-dataset/) targets **<0.5% frame loss** with hardware-level spatiotemporal synchronization. Cross-camera timestamp drift is a silent quality killer for vision-based policies.

**Gap**: We check total frame count but not per-camera synchronization or timestamp consistency.

### 5. Visual quality directly impacts policy learning

Research from [OpenLORIS](https://lifelong-robotic-vision.github.io/dataset/object.html) and video-based failure detection work shows that blur, occlusion, and lighting significantly affect learned representations. Blurry frames during critical manipulation moments degrade the visual features the policy relies on.

**Gap**: No visual quality checks at all.

### 6. Task success detection is becoming automated

[I-FailSense](https://arxiv.org/html/2509.16072) achieves 90% accuracy detecting semantic manipulation failures using vision-language models. This is moving from research to practical tooling.

**Gap**: The system has no concept of task success/failure — just data quality metrics.

---

## Detailed Literature Context

### DROID Dataset (Toyota Research)

[DROID](https://droid-dataset.github.io/) is the largest distributed robot manipulation dataset: 76,000 trajectories (350 hours) across 564 scenes, 86 tasks, 13 institutions. Quality approach:

- **Hardware standardization**: Identical Franka Panda + Zed 2 cameras across all sites reduces cross-institutional variability
- **Multi-annotation**: Up to 3 independently labeled natural language instructions per episode via crowdsourcing (tasq.ai), covering 95% of successful episodes
- **Implicit filtering**: Only successful episodes receive full annotation

### Open X-Embodiment / RT-X

[Open X-Embodiment](https://robotics-transformer-x.github.io/) consolidated 60+ datasets from 34 labs. Key finding: RT-1-X models outperform single-dataset RT-1 by **50% in small-data domains**. Focused on format standardization (RLDS) rather than quality filtering — data diversity and scale compensate for quality variations.

### ACT / ALOHA

[ACT](https://tonyzhaozh.github.io/aloha/) achieves **80–96% success rates with just 50 demonstrations** (10 minutes of data). This extreme data efficiency implies that *each demonstration matters enormously* — a few bad episodes in a 50-episode dataset is catastrophic. Action chunking (predicting k=100 future actions) smooths over noise but can't fix fundamentally bad demonstrations.

### Diffusion Policy

[Diffusion Policy](https://diffusion-policy.cs.columbia.edu/) achieves 46.9% average improvement over SOTA across 12 tasks. The diffusion formulation itself provides smoothness through denoising — designed to be robust to demonstration variability rather than requiring stringent quality filtering. Still, garbage in = garbage out.

### UMI (Universal Manipulation Interface)

[UMI](https://umi-gripper.github.io/) achieves **99% usable data** through:
- Automatic kinematic constraint validation during collection
- Fisheye lenses + side mirrors for visual coverage
- SLAM-based pose estimation with automatic success/failure detection

### Quantifying Demonstration Quality

[Bilal et al. 2022](https://arxiv.org/pdf/2203.13843) propose six core quality features: manipulability, Cartesian jerk, joint jerk, Cartesian path length, joint path length, execution time. Combined into a single score for ranking and filtering demonstrations.

### Data Quality in Imitation Learning

[Data Quality in IL (2023)](https://arxiv.org/abs/2306.02437) formalizes two fundamental properties:
- **Action divergence**: Mismatch between expert and learned policy actions
- **Transition diversity**: Noise in state transitions for given state-action pairs

Key finding: in robotics, lacking internet-scale data makes **high-quality datasets necessary** — especially for imitation learning, which is sample-efficient but sensitive to data quality.

### Jerk and Smoothness Research

From motion planning literature ([Time-Jerk Optimal Planning](https://www.mdpi.com/2076-0825/14/6/272), [Jerk-Constrained Time-Optimal](https://arxiv.org/abs/2404.07889)):
- Jerk constraints reduce peak power by ~25% and RMS torque by 50%
- Lower jerk = less vibration, less mechanical stress, less energy consumption
- Standard deviation of joint velocity/acceleration/jerk is the standard quantitative metric

### Trajectory Outlier Detection

[Trajectory Outlier Detection survey](https://dl.acm.org/doi/10.1145/3399631) covers:
- **Whole trajectory outliers** (entire episode anomalous) vs **sub-trajectory outliers** (specific segments)
- Methods: statistical, Kalman/particle filters, clustering-based, graph-based, speed/acceleration heuristics
- Tools: Movetk (optimal speed-bounded algorithms), scikit-mobility (heuristic filtering)

### Success Detection

- [I-FailSense](https://arxiv.org/html/2509.16072): VLM for failure detection, 90% accuracy, generalizes to unseen tasks
- [Neural Task Success Classifiers](https://repository.lincoln.ac.uk/articles/conference_contribution/Neural_Task_Success_Classifiers_for_Robotic_Manipulation_from_Few_Real_Demonstrations/25177925): Few-shot task completion classification
- [Video-Based Robot Failure Detection](https://arxiv.org/html/2508.18705v1): CNN features (ResNet-18) on before/after frames

---

## Concrete Recommendations

### Tier 1: High-Impact, Implement Now (Edge-Side)

These run on the station **during or immediately after** recording, before upload.

#### 1a. Real-Time Frozen Detection

The server already detects frozen frames, but by then we've wasted upload time. Move a lightweight version to the recorder.

**Implementation**: In `recorder_node.py` or the Rust recorder, maintain a rolling window counter. If the last N frames have `max(|Δstate|) < threshold` AND `max(|Δaction|) < threshold`, show a warning in the station UI ("Robot appears frozen — check teleoperation link").

```python
# In recorder_node.py, after receiving each frame:
frozen_run_length = 0
FROZEN_WARN_FRAMES = 30  # 1 second at 30fps

def on_frame(state, action, prev_state, prev_action):
    global frozen_run_length
    if prev_state is not None:
        max_delta = max(abs(state - prev_state).max(), abs(action - prev_action).max())
        if max_delta < 1e-4:
            frozen_run_length += 1
            if frozen_run_length == FROZEN_WARN_FRAMES:
                emit_warning("frozen_detected")
        else:
            frozen_run_length = 0
```

**Value**: Operator can immediately stop and re-do the demonstration instead of discovering the problem hours later in QC review.

#### 1b. Edge-Side Smoothness / Jerk Monitor

Compute jerk stats locally right after `finalize_episode`. This takes <10ms on typical episode data and can be stored as local metadata before upload.

```python
# Compute at finalize time from the in-memory action buffer
jerk = np.diff(actions, n=3, axis=0) / (dt**3)
mean_abs_jerk_per_joint = np.mean(np.abs(jerk), axis=0)
episode_jerk_score = float(np.median(mean_abs_jerk_per_joint))
```

Store in the episode's local metadata (e.g. `episodes.jsonl` or a separate sidecar). Surface in station UI as a quick quality indicator: green/yellow/red badge on the episode list.

#### 1c. Duration & Frame Count Sanity

We already have `frame_count` and `duration_secs` locally. Apply the same thresholds as the server (<1s, <10 frames) immediately at the edge. Show a warning dialog: "This episode was only 0.3s — discard?"

---

### Tier 2: High-Impact, Implement Next (Server-Side)

#### 2a. Cross-Episode Consistency Scoring

This is the single highest-impact addition based on the literature. For each episode in a collection, compute how similar it is to the other episodes **for the same task**.

**Metrics to compare across episodes**:
- **Action trajectory DTW distance** (Dynamic Time Warping) — how similar is the action path shape?
- **Episode duration z-score** — is this episode unusually fast/slow?
- **Per-joint action range similarity** — does this episode use the same workspace as others?
- **Jerk profile similarity** — is the smoothness consistent?

```python
def compute_consistency_score(
    episode_actions: np.ndarray,
    episode_duration: float,
    episode_jerk: float,
    collection_stats: dict,  # pre-computed from other episodes
) -> float:
    """Score how consistent this episode is with its collection peers.

    Returns 0-1 where 1 = perfectly consistent with peers.
    """
    scores = []

    # Duration z-score (how many std devs from collection mean?)
    dur_z = abs(episode_duration - collection_stats["duration_mean"]) / (
        collection_stats["duration_std"] + 1e-8
    )
    scores.append(1.0 / (1.0 + dur_z))

    # Action range overlap (per-joint min/max vs collection P10/P90)
    ep_min = episode_actions.min(axis=0)
    ep_max = episode_actions.max(axis=0)
    range_overlap = compute_range_overlap(
        ep_min, ep_max,
        collection_stats["action_p10"],
        collection_stats["action_p90"],
    )
    scores.append(range_overlap)

    # Jerk profile similarity
    jerk_z = abs(episode_jerk - collection_stats["jerk_mean"]) / (
        collection_stats["jerk_std"] + 1e-8
    )
    scores.append(1.0 / (1.0 + jerk_z))

    return float(np.mean(scores))
```

**DB column**: Add `consistency_score: Float` to `QcResult`.

**When to compute**: After upload, but requires at least ~5 episodes in the collection to have meaningful stats. Re-compute as collection grows (batch job or on-demand).

#### 2b. Per-Joint Anomaly Detection

The current smoothness score uses `median across joints`, which is intentionally robust to outlier joints. But an outlier joint is often *the* signal — a single joint spiking while others are smooth indicates a control issue, cable snag, or encoder glitch.

```python
def compute_per_joint_anomalies(actions: np.ndarray, fps: float) -> dict:
    dt = 1.0 / fps
    jerk = np.diff(actions, n=3, axis=0) / (dt**3)
    per_joint_jerk = np.mean(np.abs(jerk), axis=0)

    median_jerk = np.median(per_joint_jerk)
    mad = np.median(np.abs(per_joint_jerk - median_jerk))  # robust spread

    anomalous_joints = []
    for j, jk in enumerate(per_joint_jerk):
        # Modified z-score using MAD
        z = 0.6745 * (jk - median_jerk) / (mad + 1e-8)
        if abs(z) > 3.5:
            anomalous_joints.append({
                "joint": j,
                "z_score": round(float(z), 2),
                "jerk": round(float(jk), 4),
            })

    return {
        "per_joint_jerk": per_joint_jerk.tolist(),
        "anomalous_joints": anomalous_joints,
    }
```

**Storage**: Add a JSONB `detailed_metrics` column to `QcResult` for structured per-joint data. Keep scalar `smoothness_score` for sorting/filtering.

#### 2c. Action Magnitude / Workspace Utilization

Check whether the robot actually **did something meaningful**. An episode where action values barely deviate from zero is probably the operator not engaging.

```python
def compute_action_magnitude(actions: np.ndarray) -> dict:
    """Measure how much the robot actually moved."""
    # Total path length in joint space
    deltas = np.diff(actions, axis=0)
    path_length = float(np.sum(np.linalg.norm(deltas, axis=1)))

    # Action range (max - min per joint, then sum)
    action_range = float(np.sum(actions.max(axis=0) - actions.min(axis=0)))

    return {
        "path_length_joint": round(path_length, 4),
        "action_range_sum": round(action_range, 4),
    }
```

**Flag**: Episodes with very low path length relative to collection mean (z-score > 2) — the robot barely moved.

#### 2d. Velocity / Acceleration Limit Checks

If the robot's kinematic limits are known (max joint velocity, max acceleration), validate that the recorded actions don't exceed them. Violations indicate either recording artifacts or unsafe operation.

```python
def check_kinematic_limits(
    actions: np.ndarray,
    fps: float,
    max_velocity: np.ndarray,       # per-joint, rad/s
    max_acceleration: np.ndarray,    # per-joint, rad/s²
) -> dict:
    dt = 1.0 / fps
    velocity = np.diff(actions, axis=0) / dt
    acceleration = np.diff(velocity, axis=0) / dt

    vel_violations = np.any(np.abs(velocity) > max_velocity[None, :], axis=0)
    acc_violations = np.any(np.abs(acceleration) > max_acceleration[None, :], axis=0)

    return {
        "velocity_violations": [int(j) for j in np.where(vel_violations)[0]],
        "acceleration_violations": [int(j) for j in np.where(acc_violations)[0]],
        "max_velocity_ratio": float(np.max(np.abs(velocity) / max_velocity[None, :])),
        "max_acceleration_ratio": float(
            np.max(np.abs(acceleration) / max_acceleration[None, :])
        ),
    }
```

---

### Tier 3: Medium-Impact, Valuable Additions (Server-Side)

#### 3a. Video Quality Analysis

After upload, sample frames from the episode video and check visual quality. Simple OpenCV metrics — no deep learning required.

```python
import cv2
import numpy as np

def analyze_video_quality(video_path: str, sample_every_n: int = 30) -> dict:
    cap = cv2.VideoCapture(video_path)
    blur_scores = []
    brightness_scores = []
    frame_idx = 0

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break
        if frame_idx % sample_every_n == 0:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            # Laplacian variance = blur detection (lower = blurrier)
            blur_scores.append(cv2.Laplacian(gray, cv2.CV_64F).var())
            brightness_scores.append(gray.mean())
        frame_idx += 1
    cap.release()

    return {
        "blur_score_mean": float(np.mean(blur_scores)),
        "blur_score_min": float(np.min(blur_scores)),       # worst frame
        "brightness_mean": float(np.mean(brightness_scores)),
        "brightness_std": float(np.std(brightness_scores)),  # lighting stability
        "n_blurry_frames": int(sum(1 for b in blur_scores if b < 100)),
    }
```

**Implementation note**: Requires downloading the video from S3 to a temp file. Run as an async background task. Store results in the `detailed_metrics` JSONB column.

**Flag**: Mean blur score < 100 (heavily blurred) or brightness std > 50 (unstable lighting).

#### 3b. Camera Synchronization Check

If multiple cameras are used, verify their frame counts match and timestamps are aligned.

```python
def check_camera_sync(
    s3_client,
    bucket: str,
    prefix: str,
    episode_index: int,
    camera_names: list[str],
) -> dict:
    """Compare video frame counts and durations across cameras."""
    frame_counts = []
    durations = []

    for cam in camera_names:
        chunk = episode_index // 1000
        video_key = (
            f"{prefix}/videos/chunk-{chunk:03d}/"
            f"observation.images.{cam}/episode_{episode_index:06d}.mp4"
        )
        # Get video metadata (duration, frame count) via ffprobe or cv2
        fc, dur = _probe_video(s3_client, bucket, video_key)
        frame_counts.append(fc)
        durations.append(dur)

    max_frame_diff = max(frame_counts) - min(frame_counts)
    max_duration_diff = max(durations) - min(durations)

    return {
        "camera_frame_counts": dict(zip(camera_names, frame_counts)),
        "max_frame_diff": max_frame_diff,
        "max_duration_diff_ms": round(max_duration_diff * 1000, 1),
        "synced": max_frame_diff <= 2 and max_duration_diff < 0.1,
    }
```

#### 3c. Parquet-Video Alignment

Verify the parquet row count matches the video frame count (they should be equal in LeRobot v2.1). A mismatch means the data modalities are out of sync — a critical issue for vision-motor policies.

```python
def check_parquet_video_alignment(parquet_rows: int, video_frame_count: int) -> dict:
    diff = abs(parquet_rows - video_frame_count)
    return {
        "parquet_rows": parquet_rows,
        "video_frames": video_frame_count,
        "frame_diff": diff,
        "aligned": diff <= 1,  # allow 1 frame tolerance
    }
```

#### 3d. Action Distribution Analysis

Detect if action distributions have unexpected modality (bimodal actions can indicate the operator switched strategies mid-episode) or extreme skew.

```python
from scipy import stats

def check_action_distribution(actions: np.ndarray) -> dict:
    results = {"per_joint": []}
    for j in range(actions.shape[1]):
        col = actions[:, j]
        results["per_joint"].append({
            "joint": j,
            "skewness": round(float(stats.skew(col)), 3),
            "kurtosis": round(float(stats.kurtosis(col)), 3),
        })
    return results
```

---

### Tier 4: Advanced / Future (Requires More Infrastructure)

#### 4a. Learned Quality Scoring (CUPID-style)

Once policies are trained, use influence functions to score which demonstrations helped most. Requires:
1. A trained policy checkpoint
2. Evaluation rollouts (sim or real)
3. Computing per-demonstration influence on policy return

This is the gold standard but requires a training pipeline in the loop. Consider for v2.

#### 4b. VLM-Based Task Success Detection

Use a vision-language model to classify whether the task was completed successfully by examining the first and last frames of each camera.

```python
# Pseudocode — requires VLM API access
def check_task_success(first_frame, last_frame, task_description: str) -> dict:
    prompt = f"""
    Task: {task_description}
    Image 1 is the scene BEFORE the robot acted.
    Image 2 is the scene AFTER the robot acted.
    Was the task completed successfully? Answer YES, NO, or UNCERTAIN.
    """
    response = vlm.complete(prompt, images=[first_frame, last_frame])
    return {"success_prediction": response}
```

Could run on flagged episodes to help reviewers prioritize.

#### 4c. Operator Performance Tracking

Aggregate QC metrics per operator over time. Some operators consistently produce smoother, more successful demonstrations. This data helps with:
- Training new operators (show them metrics from top performers)
- Weighting demonstrations during training (up-weight from skilled operators)
- Identifying when an operator is fatigued (declining smoothness over a session)

---

## Recommended Schema Additions

```python
# New JSONB column for rich, extensible metrics
detailed_metrics: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

# New scalar columns for sortable/filterable metrics
consistency_score: Mapped[float | None] = mapped_column(Float, nullable=True)
path_length: Mapped[float | None] = mapped_column(Float, nullable=True)
action_range: Mapped[float | None] = mapped_column(Float, nullable=True)
```

The `detailed_metrics` JSONB field stores per-joint breakdowns, video quality analysis, camera sync results, etc. — anything useful for drilling into but that doesn't need SQL filtering.

---

## Priority Summary

| Priority | Check | Where | Effort | Impact |
|---|---|---|---|---|
| **P0** | Real-time frozen detection | Edge | Small | Prevents wasted recordings |
| **P0** | Edge-side jerk/smoothness | Edge | Small | Instant operator feedback |
| **P1** | Cross-episode consistency | Server | Medium | Best predictor of policy success |
| **P1** | Per-joint anomaly detection | Server | Small | Catches single-joint failures |
| **P1** | Action magnitude / path length | Server | Small | Catches "did nothing" episodes |
| **P2** | Kinematic limit validation | Server | Medium | Catches unsafe / artifactual data |
| **P2** | Video blur detection | Server | Medium | Visual quality for vision policies |
| **P2** | Camera sync check | Server | Medium | Multi-view consistency |
| **P2** | Parquet-video alignment | Server | Small | Critical data integrity check |
| **P3** | Action distribution analysis | Server | Small | Catches strategy switches |
| **P3** | Operator performance tracking | Server | Medium | Long-term quality improvement |
| **P4** | VLM task success detection | Server | Large | Semantic quality understanding |
| **P4** | CUPID influence scoring | Server | Large | Optimal data selection for training |

The P0 items (edge-side detection) have the highest ROI because they prevent bad data from being created in the first place, following UMI's philosophy of validating during collection rather than filtering post-hoc.

---

## Sources

### Major Datasets and Frameworks
- [LeRobot (HuggingFace)](https://github.com/huggingface/lerobot) — [v3.0 format](https://huggingface.co/docs/lerobot/en/lerobot-dataset-v3) — [community datasets](https://huggingface.co/blog/lerobot-datasets)
- [DROID](https://droid-dataset.github.io/) — [arXiv](https://arxiv.org/abs/2403.12945)
- [Open X-Embodiment](https://robotics-transformer-x.github.io/) — [arXiv](https://arxiv.org/abs/2310.08864)

### Methods
- [ACT / ALOHA](https://tonyzhaozh.github.io/aloha/) — [arXiv](https://arxiv.org/abs/2304.13705)
- [Mobile ALOHA](https://mobile-aloha.github.io/)
- [Diffusion Policy](https://diffusion-policy.cs.columbia.edu/) — [arXiv](https://arxiv.org/abs/2303.04137)
- [UMI](https://umi-gripper.github.io/) — [arXiv](https://arxiv.org/abs/2402.10329)

### Quality Metrics and Data Curation
- [Consistency Matters (Dec 2024)](https://arxiv.org/abs/2412.14309)
- [Quantifying Demonstration Quality (2022)](https://arxiv.org/pdf/2203.13843)
- [Data Quality in Imitation Learning (2023)](https://arxiv.org/abs/2306.02437)
- [CUPID (CoRL 2025)](https://arxiv.org/abs/2506.19121) — [GitHub](https://github.com/agiachris/cupid)

### Smoothness and Jerk
- [Time-Jerk Optimal Planning](https://www.mdpi.com/2076-0825/14/6/272)
- [Jerk-Constrained Time-Optimal](https://arxiv.org/abs/2404.07889)

### Outlier Detection
- [Trajectory Outlier Detection survey](https://dl.acm.org/doi/10.1145/3399631)

### Success Detection
- [I-FailSense](https://arxiv.org/html/2509.16072)
- [Vision-Language Models for Robot Success Detection (AAAI 2024)](https://ojs.aaai.org/index.php/AAAI/article/view/30552)
- [Video-Based Robot Failure Detection](https://arxiv.org/html/2508.18705v1)

### Visual Quality
- [OpenLORIS-Object](https://lifelong-robotic-vision.github.io/dataset/object.html)
- [RealSource Dataset](https://www.therobotreport.com/realman-robotics-open-sources-realsource-robot-dataset/)

### Kinematic Constraints
- [Leveraging Constraint Violation](https://arxiv.org/html/2502.10431v1)
- [Versatile Kinematics-Based Constraint Identification](https://www.frontiersin.org/journals/robotics-and-ai/articles/10.3389/frobt.2025.1574110/full)

### Data-Centric AI
- [awesome-open-data-centric-ai](https://github.com/Renumics/awesome-open-data-centric-ai)

### Teleoperation Quality
- [QP Framework for Improving Data Collection](https://arxiv.org/abs/2511.07720)
- [COBALT](https://cobalt-teleop.github.io/)

### Human-in-the-Loop
- [Human-in-the-Loop QA for Robotics](https://www.sapien.io/blog/human-in-the-loop-qa)
- [ILeSiA: Interactive Learning of Situational Awareness](https://arxiv.org/html/2409.20173v2)
