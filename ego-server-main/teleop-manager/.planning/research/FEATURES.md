# Feature Landscape: v1.1 Model Evaluation Pipeline

**Domain:** VLA policy evaluation as a service -- operators run client model checkpoints on real robots, judge trial outcomes, report rubric scores
**Researched:** 2026-02-13
**Milestone scope:** End-to-end autonomous eval trial lifecycle, rubric scoring, model registry, trial analytics, checkpoint delivery

> **PIVOT NOTE (2026-02-15):** References to "adapter pattern" and per-model adapters in feature
> descriptions below are superseded. Phase 15 now uses LeRobot's native `PreTrainedPolicy` interface
> directly — no custom adapter framework. The feature scope (inference, model loading, metrics) is
> unchanged; only the implementation approach differs. See `15-CONTEXT.md`.

## Table Stakes

Features clients expect from a credible evaluation service. Missing any of these makes the service unusable or untrustworthy.

### TS-1: Eval Trial Lifecycle (Start -> Execute -> Judge -> Record)

| Attribute | Detail |
|-----------|--------|
| **Why expected** | The core product loop. Without a structured trial lifecycle, operators are just "running the robot" with no systematic data collection. AutoEval (CoRL 2025), RoboChallenge, and RoboArena all define explicit trial workflows: policy execution -> outcome observation -> success/failure judgment -> data recording. |
| **What it includes** | (a) Operator selects a model_eval task and loaded model. (b) System starts a trial (creates Trial record, begins video recording). (c) Policy drives the robot autonomously while operator monitors. (d) Trial ends on: task completion, timeout, operator e-stop, or policy error. (e) Operator judges outcome (success/failure/partial/error). (f) Trial data saved: video, duration, result, operator notes. |
| **Complexity** | HIGH -- touches Dora dataflow (new inference node), station UI (new eval mode), API (trial lifecycle state machine), and IPC protocol (new message types for inference control) |
| **Depends on** | Existing: Trial model (has result, duration_secs, metrics, intervention_count, intervention_events, notes). New: VLA inference Dora operator, eval mode in station UI. |
| **References** | AutoEval (Zhou et al., CoRL 2025) -- users submit eval jobs, system executes policy and returns detailed reports. RoboArena -- evaluators run policies back-to-back with matched initial conditions. |

### TS-2: Operator E-Stop and Intervention Tracking

| Attribute | Detail |
|-----------|--------|
| **Why expected** | Safety is non-negotiable when running autonomous policies on real hardware. Every real-world eval system has manual override. The existing platform already has emergency stop for teleop -- eval mode needs the same, plus tracking of how often the operator had to intervene. Intervention count is a first-class metric in HRI literature (Steinfeld et al., HRI 2006) and is already a column in the Trial model. |
| **What it includes** | (a) E-stop immediately halts policy execution and engages safe position. (b) Operator can "take over" mid-trial (switch from autonomous to teleop control). (c) Each intervention is timestamped and logged to intervention_events JSONB. (d) intervention_count auto-incremented. (e) Trial can be marked as having interventions (partial result if operator had to help). |
| **Complexity** | MEDIUM -- extends existing e-stop infrastructure; new IPC messages for switching control authority between policy and operator |
| **Depends on** | Existing: Emergency stop (keyboard shortcut), teleop controls, Trial.intervention_count and Trial.intervention_events columns. |
| **References** | Common HRI metrics -- intervention frequency, human-initiated autonomy switches (Steinfeld et al., HRI 2006). AutoEval tracks "motor failure recovery statistics" and "required human intervention frequency." |

### TS-3: Binary + Graded Trial Outcome Scoring

| Attribute | Detail |
|-----------|--------|
| **Why expected** | The Trial model already supports success/failure/partial/error results. Research consensus (RoboEval, Eval-Actions, STAR-Gen) is that binary success alone is insufficient -- it "fails to distinguish the superior trustworthiness of models" and is "uninformative for very easy or very hard tasks." The partial result type already exists to capture graded outcomes. Clients need to know not just "did it work" but "how well did it work." |
| **What it includes** | (a) Binary outcome: success/failure/error (operator judges). (b) Partial outcome with progress score: 0-100 scale indicating how far the task got (following RoboArena's 0-100 progress score). (c) Standard rubric dimensions scored per trial (see TS-4). (d) Free-text operator notes for qualitative context. |
| **Complexity** | LOW -- mostly UI work; the Trial model already has result enum and metrics JSONB for storing scores |
| **Depends on** | Existing: Trial.result (enum with success/failure/partial/error), Trial.metrics (JSONB), Trial.notes. |
| **References** | RoboArena uses 0-100 progress scores + binary preference + free-form language explanations. RoboEval defines stagewise progress indicators as "binary flags corresponding to discrete phases of the task." |

### TS-4: Standard Rubric Dimensions

| Attribute | Detail |
|-----------|--------|
| **Why expected** | Clients paying for evaluation expect consistent, comparable scoring dimensions across trials. Every major eval benchmark defines standard metrics beyond binary success. For a service where operators manually judge, we need a small set of well-defined dimensions that operators can reliably score. |
| **What it includes** | Default rubric dimensions, all operator-judged: (a) **Task completion** -- binary yes/no, the primary outcome. (b) **Progress** -- 0-100 scale, how far did the task get. (c) **Smoothness** -- 1-5 Likert scale, was the motion fluid or jerky (TCP Velocity Instability is the best predictor of task quality per Eval-Actions research, but manual judgment is acceptable for v1.1 since automated scoring is out of scope). (d) **Speed** -- 1-5 Likert scale, was execution appropriately fast (too slow or too fast are both bad). (e) **Safety** -- 1-5 Likert scale, were there near-collisions, excessive force, or risky movements. All stored in Trial.metrics JSONB under a standardized schema. |
| **Complexity** | MEDIUM -- needs rubric definition schema, scoring UI in station, validation logic, display in dashboard |
| **Depends on** | Existing: Trial.metrics (JSONB). New: Rubric schema definition, scoring form UI. |
| **References** | RoboEval metric classes: trajectory (path length, jerk), spatial (collisions, slips), coordination. Eval-Actions: Expert Grading with high/medium/low quality + Chain-of-Thought reasoning. TCP-VI emerged as most consistent predictor of task quality. |

### TS-5: Client-Defined Custom Rubric Dimensions

| Attribute | Detail |
|-----------|--------|
| **Why expected** | This is a service -- clients define what success means for their specific task. A client training a folding policy cares about "fold alignment." A client training a pouring policy cares about "spill amount." The Task model already has an eval_criteria JSONB column explicitly designed for this. |
| **What it includes** | (a) Client (manager) defines custom rubric dimensions when creating a model_eval task via the task wizard. Each dimension has: name, description, scoring type (binary, 1-5 Likert, 0-100 scale, categorical). (b) Custom dimensions are stored in Task.eval_criteria JSONB. (c) Station UI renders custom dimensions dynamically in the trial scoring form. (d) Trial.metrics stores custom dimension scores alongside standard ones. (e) Dashboard analytics aggregate custom dimensions same as standard ones. |
| **Complexity** | MEDIUM -- dynamic form rendering from schema, validation, aggregation |
| **Depends on** | Existing: Task.eval_criteria (JSONB), Task.intervention_conditions (JSONB). |
| **References** | RoboArena deliberately avoids rigid standardization -- evaluators can define diverse scenes and tasks. STAR-Gen provides 22 axes with human-interpretable factors. |

### TS-6: Trial Video Recording

| Attribute | Detail |
|-----------|--------|
| **Why expected** | Video evidence is essential for client trust ("show me what happened") and for debugging failure modes. AutoEval returns "rollout videos" with each evaluation report. Every major benchmark (STAR-Gen: 1,600+ real-world trials, RoboChallenge) records video of every trial. The platform already has streaming video encoding infrastructure from data collection. |
| **What it includes** | (a) All camera feeds recorded during eval trial (reuse existing streaming encoder -- ffmpeg per camera). (b) Trial record links to video files (via episode_id FK or direct path). (c) Videos uploaded to MinIO alongside trial data. (d) Dashboard provides video playback for each trial (reuse existing proxy video viewer). (e) Initial and final state frames captured for thumbnail/overview. |
| **Complexity** | LOW-MEDIUM -- reuses existing recording infrastructure, but needs to work in eval mode (policy driving vs operator driving) |
| **Depends on** | Existing: Streaming video encoding (ffmpeg per camera), MinIO upload pipeline, proxy video viewer in dashboard. Trial.episode_id FK for linking. |
| **References** | AutoEval records rollout videos with classifier results and initial/final frames. RoboArena cites specific evaluation episodes with video references for verification. |

### TS-7: Model Loading and Checkpoint Delivery

| Attribute | Detail |
|-----------|--------|
| **Why expected** | Clients must be able to get their model checkpoint onto our stations for evaluation. Two delivery paths cover the main workflows: (a) Client uploads checkpoint to our MinIO (for private/proprietary models), (b) System pulls from HuggingFace Hub (for open-source or HF-hosted models). The Model table already has checkpoint_path and config JSONB columns. |
| **What it includes** | (a) MinIO upload path: client uploads checkpoint files to a models/ bucket prefix, registers model via API with checkpoint_path pointing to MinIO location. (b) HuggingFace Hub pull: client provides repo_id and optional revision, station downloads checkpoint on demand or pre-caches. (c) Station shows model loading progress (download + GPU load). (d) Model readiness check before trial can start. (e) Checkpoint caching on station disk to avoid re-downloading. |
| **Complexity** | HIGH -- MinIO model storage is straightforward, but HF Hub integration adds download management, caching, and network failure handling |
| **Depends on** | Existing: Model.checkpoint_path, Model.config (JSONB), Model.min_vram_mb, MinIO infrastructure. New: HuggingFace Hub download logic, station-side model cache management. |
| **References** | HuggingFace Hub uses Git-based repositories with versioning, branches, and built-in caching. OpenPI documents remote inference server pattern with policy server IP. |

### TS-8: GPU Detection and Capability Tiering

| Attribute | Detail |
|-----------|--------|
| **Why expected** | Not all stations have GPUs, and GPU VRAM determines which models can run. A station with 8GB VRAM cannot load a 24GB model. The Model table already has min_vram_mb. Without GPU detection, operators will get cryptic CUDA OOM errors instead of a clear "this model requires more VRAM than your GPU has." |
| **What it includes** | (a) Station detects GPU(s) on startup: vendor, model, VRAM, CUDA version. (b) GPU info reported in heartbeat to API. (c) Model compatibility check: Model.min_vram_mb vs station's available VRAM. (d) UI shows clear "GPU: NVIDIA RTX 4090 (24GB)" or "No GPU detected" in station info. (e) Model eval features hidden/disabled on stations without capable GPU. (f) Warning when selecting a model that may not fit in VRAM. |
| **Complexity** | MEDIUM -- GPU detection is straightforward (nvidia-smi or pynvml), but tiering logic and UI integration across station and dashboard require coordination |
| **Depends on** | Existing: Model.min_vram_mb, station heartbeat. New: GPU detection module, heartbeat payload extension. |

### TS-9: VLA Inference Dora Operator

| Attribute | Detail |
|-----------|--------|
| **Why expected** | The core technical component. A new Dora operator that loads a VLA model checkpoint, receives camera observations, and outputs robot actions. Without this, there is no autonomous policy execution. |
| **What it includes** | (a) New Dora operator (Python) with adapter pattern for model types. (b) OpenPI adapter first (most requested), then SmolVLA. (c) Receives camera frames and robot state as inputs. (d) Outputs action commands to follower node. (e) Action chunking support (policy returns N steps, execute open-loop). (f) Inference latency monitoring (OpenPI typical: 0.5-1s per chunk over wired connection). (g) Graceful degradation on inference failures (safe stop, not crash). |
| **Complexity** | HIGH -- new Dora operator, model loading, GPU memory management, action format translation, latency-sensitive real-time loop |
| **Depends on** | Existing: Dora framework, follower_node.py (action execution), camera_node.py (image feed). New: Model adapter interface, inference loop, IPC messages for inference control. |
| **References** | OpenPI provides remote inference utilities -- policy server on GPU machine, robot queries via network. Action chunk shape: (action_horizon, action_dim), called every N steps. |

### TS-10: Webapp Model Registry

| Attribute | Detail |
|-----------|--------|
| **Why expected** | Managers need to see what models are registered, their metadata, and which ones are available for evaluation. The models API already exists with CRUD endpoints, but the dashboard has no UI for it. MLflow, W&B, and HuggingFace Hub all provide model registry UIs as table stakes. |
| **What it includes** | (a) Model list page showing all registered models with name, version, type, min VRAM, creation date. (b) Model detail page showing config, checkpoint location, creation metadata. (c) Model registration form (name, version, type selection from openpi/xvla/smolvla, checkpoint path, config JSON, min VRAM). (d) Filter/sort by model type, creation date, name. (e) Link from model detail to its associated trials. |
| **Complexity** | LOW-MEDIUM -- basic CRUD UI against existing API; follows patterns established in task/collection pages |
| **Depends on** | Existing: Models CRUD API (api/routers/models.py), Model DB table. |
| **References** | MLflow Model Registry provides centralized store with versioning, aliasing, metadata tagging. |

### TS-11: Webapp Trial Management Pages

| Attribute | Detail |
|-----------|--------|
| **Why expected** | Managers and clients need to see trial results. The trials API exists but the dashboard has no UI. This is how clients consume the evaluation service output -- without it, we are collecting data nobody can see. |
| **What it includes** | (a) Trial list page with filters: by collection, by model, by station, by result, by date range. (b) Trial detail page: result, scores (standard + custom rubric), duration, intervention count/events, operator notes, link to video. (c) Sortable columns: result, duration, date, model, operator. (d) Batch export (CSV) for client reporting. (e) Video playback embedded in trial detail (reuse proxy video viewer). |
| **Complexity** | MEDIUM -- more complex than model registry because of rubric score display, video integration, and filtering |
| **Depends on** | Existing: Trials CRUD API, proxy video viewer component. New: Rubric score rendering, filter UI. |

### TS-12: Eval-Aware Task Wizard

| Attribute | Detail |
|-----------|--------|
| **Why expected** | The existing task wizard creates data_collection tasks. For eval, managers need to specify: which model to evaluate, how many trials to run, what rubric dimensions to score, and what the success criteria are. The Task model already has task_type (model_eval), model_id FK, and eval_criteria JSONB -- the wizard just needs a new path for this task type. |
| **What it includes** | (a) Task type selection step (data_collection vs model_eval). (b) For model_eval: model selection dropdown, eval_criteria configuration (standard rubric on/off per dimension + custom dimension builder). (c) Intervention conditions: when should operator intervene (safety threshold, timeout, custom). (d) Target trials count (how many trials to run for this evaluation). (e) Task preview/summary before creation. |
| **Complexity** | MEDIUM -- extends existing wizard with new steps; dynamic rubric builder is the most complex part |
| **Depends on** | Existing: Task wizard (4-step), Task.task_type, Task.model_id, Task.eval_criteria, Task.intervention_conditions. |

## Differentiators

Features that set the platform apart from DIY evaluation setups. Not expected by every client, but create significant value.

### D-1: Eval Collection Analytics Dashboard

| Attribute | Detail |
|-----------|--------|
| **Value proposition** | Clients want to understand model quality trends, not just raw trial results. Success rate over time, per-task breakdowns, rubric dimension distributions, and failure mode clustering turn raw data into actionable insights. This is what makes us a service rather than just "some people running our robot." |
| **What it includes** | (a) Success rate by model (bar chart). (b) Success rate over trials (line chart -- shows improvement/degradation over evaluation run). (c) Per-rubric-dimension distributions (box plots or histograms). (d) Per-task breakdown when evaluating across multiple task variants. (e) Intervention rate over time. (f) Duration distribution (histogram). (g) Comparison view: model A vs model B on same task (see D-3). |
| **Complexity** | MEDIUM-HIGH -- aggregation queries, chart components, responsive layout; but no novel algorithms |
| **Depends on** | TS-3 (outcome scoring), TS-4/TS-5 (rubric dimensions), TS-11 (trial pages). |
| **References** | W&B provides interactive dashboards with experiment comparison. AutoEval returns success rates, episode durations, and intervention frequencies. |

### D-2: Stagewise Progress Tracking

| Attribute | Detail |
|-----------|--------|
| **Value proposition** | For multi-step manipulation tasks (pick -> place -> verify), knowing WHERE the policy fails is more valuable than knowing IF it fails. RoboEval demonstrates that "binary success often conceals critical weaknesses in policy behavior." Stagewise progress gives clients diagnostic information for model improvement -- "the policy picks up the object 90% of the time but fails at placement 60% of the time." |
| **What it includes** | (a) Task definition includes ordered stages (defined by manager in task wizard). (b) Operator marks which stages were completed during trial. (c) Per-stage success rate aggregation. (d) Funnel visualization: what percentage of trials pass each stage. (e) Stage-specific failure notes. |
| **Complexity** | MEDIUM -- schema extension for task stages, UI for stage marking, funnel aggregation |
| **Depends on** | TS-1 (trial lifecycle), TS-12 (task wizard for stage definition). |
| **References** | RoboEval's stagewise progress indicators: "binary flags corresponding to discrete phases of the task, enabling diagnostic breakdown of where failures occur within multi-step tasks." |

### D-3: Multi-Model Comparison

| Attribute | Detail |
|-----------|--------|
| **Value proposition** | Clients iterating on model architecture or training data want to compare checkpoints head-to-head. RoboArena's entire system is built around pairwise comparison with matched initial conditions. Being able to say "checkpoint v2.3 improves pick success from 65% to 82% but degrades smoothness" is the kind of insight that justifies paying for evaluation. |
| **What it includes** | (a) Comparison page: select 2-3 models evaluated on the same task. (b) Side-by-side metric comparison table. (c) Overlaid charts (success rate, rubric dimensions). (d) Statistical significance indicator when sample sizes are sufficient (chi-squared for binary, Mann-Whitney for ordinal). (e) Highlight which model is better on each dimension. |
| **Complexity** | MEDIUM -- aggregation queries comparing across model_id, chart overlay logic, basic statistical tests |
| **Depends on** | D-1 (analytics dashboard), TS-10 (model registry), TS-11 (trial pages). |
| **References** | RoboArena uses pairwise comparison with Bradley-Terry ranking. A/B testing literature recommends 5% significance level as industry standard. |

### D-4: Evaluation Report Export

| Attribute | Detail |
|-----------|--------|
| **Value proposition** | Clients need deliverables. A downloadable PDF or structured JSON report summarizing evaluation results is how we hand off findings to client engineering teams who may not have dashboard access. |
| **What it includes** | (a) Per-collection evaluation summary: model info, task description, N trials, success rate, rubric averages, intervention rate. (b) PDF export with charts and summary statistics. (c) JSON/CSV export for programmatic consumption. (d) Video links included in report. (e) Optional: branded report template. |
| **Complexity** | MEDIUM -- report generation logic, PDF rendering (server-side), chart embedding |
| **Depends on** | D-1 (analytics), TS-11 (trial data). |

### D-5: Trial Video Annotation and Timestamped Notes

| Attribute | Detail |
|-----------|--------|
| **Value proposition** | When reviewing a failure, being able to pinpoint "the policy lost the grasp at 3.2 seconds" with a timestamped annotation is far more useful than a generic "failure" label. Eval-Actions dataset includes temporal action boundaries and bounding boxes for task-relevant objects. |
| **What it includes** | (a) During trial: operator can press a key to mark a timestamp with a note (like intervention events but for observations). (b) After trial: reviewer can add annotations at specific video timestamps. (c) Timeline visualization showing intervention events, operator notes, and annotations overlaid on video. (d) Annotations stored in Trial.intervention_events or a new JSONB field. |
| **Complexity** | MEDIUM -- timestamp capture is simple, but video-synced annotation UI is non-trivial |
| **Depends on** | TS-6 (trial video), TS-2 (intervention tracking). |
| **References** | Eval-Actions: "annotating the temporal boundaries of the robot's actions." AutoEval provides rollout videos with "classifier results and initial/final frames." |

### D-6: Configurable Trial Timeout and Auto-Termination

| Attribute | Detail |
|-----------|--------|
| **Value proposition** | Policies can hang, loop, or drift. Without timeouts, operators must manually catch every stall. AutoEval implements automatic trial termination. This is a small feature with outsized operational impact -- operators running 50+ trials per day need automation for the boring cases. |
| **What it includes** | (a) Per-task configurable timeout (in eval_criteria or intervention_conditions). (b) Countdown timer visible in station UI during trial. (c) Auto-termination when timeout expires (safe stop, record as failure with timeout note). (d) Optional: idle detection (robot not moving for N seconds -> auto-terminate). |
| **Complexity** | LOW -- timer logic, IPC message for timeout stop, UI countdown |
| **Depends on** | TS-1 (trial lifecycle), TS-12 (timeout configured in task wizard). |

### D-7: Inference Latency and Performance Monitoring

| Attribute | Detail |
|-----------|--------|
| **Value proposition** | Clients want to know not just "does the policy work" but "is it fast enough for real deployment." Inference latency is a key metric for VLA deployment. OpenPI documents 0.5-1s per chunk latency as typical. Showing this in real-time helps operators understand whether jerky behavior is a policy problem or a latency problem. |
| **What it includes** | (a) Real-time inference latency display in station UI (ms per action chunk). (b) Latency percentiles logged per trial (p50, p95, p99). (c) Action frequency tracking (actions/second). (d) GPU utilization and VRAM usage during inference. (e) Latency data stored in Trial.metrics for analysis. |
| **Complexity** | LOW-MEDIUM -- timing instrumentation in inference operator, IPC messages for stats, small UI widget |
| **Depends on** | TS-9 (VLA inference operator), TS-8 (GPU detection for VRAM monitoring). |

### D-8: Model Version Lineage

| Attribute | Detail |
|-----------|--------|
| **Value proposition** | Clients often evaluate a sequence of checkpoints from the same training run. Tracking which model is a successor of which, and visualizing improvement over the lineage, adds significant insight. MLflow deprecated simple staging in favor of flexible aliasing and environment separation. |
| **What it includes** | (a) Optional parent_model_id FK on Model table. (b) Version lineage view: which checkpoints came from the same base model. (c) Performance trend across lineage (success rate chart over versions). (d) Model tagging/aliasing (e.g., "latest", "best", "baseline"). |
| **Complexity** | LOW -- schema addition, simple UI, leverages existing comparison infrastructure |
| **Depends on** | TS-10 (model registry), D-3 (multi-model comparison). |

### D-9: Operator Performance Tracking

| Attribute | Detail |
|-----------|--------|
| **Value proposition** | For an evaluation service, operator consistency matters. If Operator A scores "smoothness = 5" on the same trial where Operator B would score "3", the rubric is unreliable. Tracking inter-operator agreement and individual scoring patterns helps maintain service quality. |
| **What it includes** | (a) Per-operator trial counts and scoring distributions. (b) Inter-operator agreement metrics on shared evaluation tasks (if same task evaluated by multiple operators). (c) Scoring calibration dashboard for managers. (d) Flags for outlier scoring patterns. |
| **Complexity** | MEDIUM -- requires overlapping evaluations, statistical computation, dedicated dashboard view |
| **Depends on** | TS-4 (standard rubrics), TS-11 (trial pages with operator_id). |

## Anti-Features

Features to explicitly NOT build for v1.1. Common mistakes in this domain or premature optimizations.

### AF-1: Automated Success Detection (ML-Based)

| Feature | Automated success/failure classification using vision-language models |
|---------|------|
| **Why avoid** | AutoEval fine-tunes PaliGemma on ~1,000 labeled images per task for automatic success classification. This requires per-task labeled datasets and ML training infrastructure -- neither of which we have or should build. The PROJECT.md explicitly lists this as out of scope: "requires per-task ML classifiers, manual judging sufficient for v1.1." Manual operator judgment is accurate, fast, and does not require ML infrastructure. Build this only if trial volume exceeds what operators can judge manually (unlikely in v1.1). |
| **What to do instead** | Operator judges success/failure manually. Invest in making the judgment UI fast (one-click scoring, keyboard shortcuts) rather than automating it. |

### AF-2: Simulation-Based Pre-Screening

| Feature | Running policies in simulation before real-robot evaluation |
|---------|------|
| **Why avoid** | SIMPLER and Isaac Lab-Arena demonstrate that simulation can complement real-world eval for checkpoint selection. However, building a sim-to-real evaluation pipeline is an enormous infrastructure investment (physics engine, asset creation, visual matching). Our value proposition is REAL robot evaluation -- clients come to us because they want ground truth, not simulation approximations. |
| **What to do instead** | Focus on making real-robot trials efficient. Simulation-based screening is a potential v2+ feature if trial throughput becomes a bottleneck. |

### AF-3: DAgger / Online Learning During Evaluation

| Feature | Collecting corrective demonstrations during eval for DAgger-style online learning |
|---------|------|
| **Why avoid** | Explicitly out of scope per PROJECT.md. DAgger requires stable VLA inference (v1.1 prerequisite), uncertainty estimation, and a different operator workflow. Mixing eval and learning in the same trial contaminates evaluation results. |
| **What to do instead** | Keep evaluation pure. DAgger is the next milestone after v1.1, and it will build on the inference and intervention infrastructure from eval. |

### AF-4: Real-Time Automated Smoothness Scoring During Trials

| Feature | Computing jerk-based smoothness metrics in real-time during policy execution |
|---------|------|
| **Why avoid** | From v1 FEATURES.md research: "Running heavy analysis during recording competes for CPU with concurrent ffmpeg encoders and the control loop." The same applies to eval trials -- the inference operator is already consuming significant GPU/CPU resources. Automated smoothness metrics should be computed post-hoc from recorded data, not in the control loop. Operator Likert scoring of smoothness is sufficient for v1.1. |
| **What to do instead** | Operator judges smoothness via Likert scale during trial scoring. Post-hoc automated analysis is a v1.2+ feature that can analyze recorded trajectories offline. |

### AF-5: Autonomous Scene Reset

| Feature | Robot automatically resets the scene between trials (like AutoEval's reset policies) |
|---------|------|
| **Why avoid** | AutoEval achieves 24/7 operation by fine-tuning reset policies from foundation models. This requires per-task reset policy development, which is a significant ML engineering effort. Our operators are physically present -- manual scene reset is fast (30-60 seconds) and reliable. The cost of building reset policies far exceeds the labor saved at current trial volumes. |
| **What to do instead** | Operators manually reset scenes between trials. Focus on making the trial-to-trial transition fast in the UI (auto-advance to next trial after scoring). |

### AF-6: VLM-Assisted Trial Categorization

| Feature | Using VLMs to automatically categorize failure modes from trial videos |
|---------|------|
| **Why avoid** | RoboArena uses a three-stage VLM pipeline for categorizing trials and generating reports. This is a research contribution, not a production feature. VLM categorization achieves "approximately 95% accuracy" against human experts -- good but not perfect, and requires significant infrastructure (VLM inference, prompt engineering, verification). Operator-written notes are more trustworthy for client-facing reports. |
| **What to do instead** | Structured failure categories in the scoring form (e.g., dropdown: grasp_failure, placement_failure, collision, timeout, other). Operator selects category + writes notes. VLM-assisted categorization is a potential v2+ enhancement. |

### AF-7: Remote Inference Server Architecture

| Feature | Running VLA inference on a separate GPU server, with the station querying remotely |
|---------|------|
| **Why avoid** | OpenPI documents this pattern (policy server on GPU machine, robot queries via network). While architecturally clean, it adds network latency (0.5-1s per chunk over wired connection), deployment complexity (separate server process management), and a failure mode (network partition). For v1.1, models run on the station's local GPU. Remote inference is a valid scaling optimization for later when stations share GPU pools. |
| **What to do instead** | Local GPU inference on station. The VLA inference Dora operator runs on the same machine. Revisit remote inference when stations outnumber available GPUs. |

### AF-8: Model Training or Fine-Tuning Infrastructure

| Feature | Any capability to train, fine-tune, or modify models on the platform |
|---------|------|
| **Why avoid** | PROJECT.md: "clients train their own models, we only evaluate." Training infrastructure is a completely different product (compute management, hyperparameter tracking, dataset versioning). Our value is evaluation, not training. |
| **What to do instead** | Accept pre-trained checkpoints. Period. |

### AF-9: Statistical Power Analysis / Automatic Sample Size Recommendation

| Feature | Automatically recommending how many trials are needed for statistically significant comparison |
|---------|------|
| **Why avoid** | Correct power analysis requires knowing the expected effect size, which clients often do not know in advance. Over-engineering the statistical machinery when most evaluations will be 20-50 trials makes the UI more confusing, not more useful. The A/B testing literature recommends this for production ML systems with thousands of users, not for 30-trial robot evaluations. |
| **What to do instead** | Show confidence intervals when comparing models (D-3). Let clients choose trial counts. Add a simple note like "more trials increase confidence" rather than a statistical calculator. |

## Feature Dependencies

```
TS-9  VLA Inference Operator
  |
  v
TS-1  Trial Lifecycle  <----  TS-2  E-Stop & Interventions
  |                              |
  |--- TS-6  Trial Video         |
  |--- TS-3  Outcome Scoring     |
  |     |                        |
  |     |--- TS-4  Standard Rubric
  |     |--- TS-5  Custom Rubric
  |
  v
TS-7  Model Loading  ---->  TS-8  GPU Detection
  |
  v
TS-10  Model Registry (webapp)
TS-11  Trial Pages (webapp)  ---->  D-1  Analytics Dashboard
TS-12  Eval Task Wizard                    |
                                           |--- D-2  Stagewise Progress
                                           |--- D-3  Multi-Model Comparison
                                           |--- D-4  Report Export

Standalone:
  D-5  Video Annotation (depends on TS-6)
  D-6  Configurable Timeout (depends on TS-1)
  D-7  Inference Monitoring (depends on TS-9)
  D-8  Model Lineage (depends on TS-10)
  D-9  Operator Performance (depends on TS-4, TS-11)
```

## MVP Recommendation

For MVP (minimum viable evaluation service), prioritize:

1. **TS-9 VLA Inference Operator** -- nothing works without this
2. **TS-8 GPU Detection** -- must know if station can run eval before attempting
3. **TS-7 Model Loading** -- must get checkpoints onto stations (MinIO path first, HF Hub second)
4. **TS-1 Trial Lifecycle** -- the core workflow loop
5. **TS-2 E-Stop & Interventions** -- safety non-negotiable
6. **TS-6 Trial Video** -- evidence capture (reuses existing infrastructure)
7. **TS-3 + TS-4 Outcome Scoring + Standard Rubric** -- the minimum useful judgment
8. **TS-10 + TS-11 Model Registry + Trial Pages** -- clients need to see results
9. **TS-12 Eval Task Wizard** -- managers need to configure evaluations
10. **TS-5 Custom Rubric** -- client-specific scoring

**First differentiator to build:** D-6 (Configurable Timeout) -- very low complexity, huge operational impact.

**Defer to post-MVP within v1.1:**
- D-1 Analytics Dashboard: valuable but not blocking first evaluations
- D-2 Stagewise Progress: requires rubric system to be stable first
- D-3 Multi-Model Comparison: requires multiple models evaluated first
- D-4 Report Export: can use CSV export as stopgap
- D-5 Video Annotation: nice-to-have, operators can use notes field
- D-7 Inference Monitoring: helpful but not blocking
- D-8 Model Lineage: can add after basic registry works
- D-9 Operator Performance: requires significant trial volume to be meaningful

## Phasing Recommendation

Based on dependencies and risk:

**Phase A: Foundation (Dora + Station)**
- TS-9 VLA Inference Operator (highest risk, longest lead time)
- TS-8 GPU Detection
- TS-7 Model Loading (MinIO first)

**Phase B: Trial Workflow (Station + API)**
- TS-1 Trial Lifecycle
- TS-2 E-Stop & Interventions
- TS-6 Trial Video Recording
- D-6 Configurable Timeout

**Phase C: Scoring (Station + API)**
- TS-3 Binary + Graded Scoring
- TS-4 Standard Rubric
- TS-5 Custom Rubric

**Phase D: Dashboard (Webapp)**
- TS-10 Model Registry
- TS-11 Trial Pages
- TS-12 Eval Task Wizard
- D-1 Analytics Dashboard

**Phase E: Polish (All layers)**
- D-7 Inference Monitoring
- D-2 Stagewise Progress
- D-3 Multi-Model Comparison
- D-4 Report Export

## Sources

### Academic Papers and Benchmarks

- AutoEval (Zhou et al., CoRL 2025): [arxiv.org/abs/2503.24278](https://arxiv.org/abs/2503.24278) -- Autonomous evaluation system with success classifiers, reset policies, and 99% reduction in human evaluator time. HIGH confidence.
- RoboEval (Jul 2025): [robo-eval.github.io](https://robo-eval.github.io/) -- Structured evaluation with behavioral + outcome metrics, four metric classes, 59.4% of behavioral metrics correlate with success. HIGH confidence.
- RoboArena (Jun 2025): [arxiv.org/abs/2506.18123](https://arxiv.org/abs/2506.18123) -- Distributed pairwise comparison, 0-100 progress scores, VLM-assisted categorization at 95% accuracy. HIGH confidence.
- RoboChallenge (Oct 2025): [arxiv.org/abs/2510.17950](https://arxiv.org/abs/2510.17950) -- Fleet of 10 machines, 4 robot types, 30-task benchmark. MEDIUM confidence (less detailed on scoring).
- STAR-Gen Taxonomy (Mar 2025): [arxiv.org/abs/2503.01238](https://arxiv.org/abs/2503.01238) -- 22 evaluation axes, 1600+ real-world trials across 13 axes. HIGH confidence.
- Eval-Actions (Jan 2026): [arxiv.org/abs/2601.18723](https://arxiv.org/abs/2601.18723) -- Expert grading, rank-guided preferences, Chain-of-Thought annotations. TCP-VI as best quality predictor. HIGH confidence.
- VLABench (ICCV 2025): [openaccess.thecvf.com](https://openaccess.thecvf.com/content/ICCV2025/papers/Zhang_VLABench_A_Large-Scale_Benchmark_for_Language-Conditioned_Robotics_Manipulation_with_Long-Horizon_ICCV_2025_paper.pdf) -- Language-conditioned evaluation for VLAs. MEDIUM confidence.
- Common HRI Metrics (Steinfeld et al., HRI 2006): [ri.cmu.edu](https://www.ri.cmu.edu/pub_files/pub4/steinfeld_aaron_m_2006_1/steinfeld_aaron_m_2006_1.pdf) -- Intervention counting, human takeover metrics. HIGH confidence (foundational work).

### Industry Platforms

- MLflow Model Registry: [mlflow.org/docs/latest/ml/model-registry](https://mlflow.org/docs/latest/ml/model-registry/) -- Centralized model store with versioning, aliasing, tags. Deprecated staging in favor of flexible aliases. HIGH confidence.
- HuggingFace Hub Models: [huggingface.co/docs/hub/en/models-the-hub](https://huggingface.co/docs/hub/en/models-the-hub) -- Git-based model repositories with versioning, branches, caching. HIGH confidence.
- OpenPI Inference: [github.com/Physical-Intelligence/openpi](https://github.com/Physical-Intelligence/openpi) -- Remote inference server, 0.5-1s per chunk latency, action chunking. HIGH confidence.
- Weights & Biases: [wandb.ai](https://wandb.ai/site/experiment-tracking/) -- Experiment tracking dashboards, model comparison. MEDIUM confidence (general ML, not robot-specific).

---

*Feature landscape analysis: 2026-02-13. Supersedes v1.0 hardware features research for this milestone.*
