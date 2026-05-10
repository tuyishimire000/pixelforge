# v1.1 Model Evaluation Pipeline Research Summary

**Project:** Teleop Manager - VLA Model Evaluation Pipeline
**Domain:** Robot policy evaluation as a service - VLA inference + autonomous trials + rubric scoring
**Researched:** 2026-02-13
**Confidence:** HIGH

> **PIVOT NOTE (2026-02-15):** This document describes the original plan with a custom adapter
> framework and client-server inference architecture. **Phase 15 has been revised to use LeRobot's
> native `PreTrainedPolicy` interface directly** — no custom adapter layer, no separate VLA server
> processes. References to `OpenPiAdapter`, `SmolVlaAdapter`, `DummyVlaAdapter`, per-model adapter
> files, and the client-server VLA pattern are superseded. LeRobot natively supports PI0/PI0.5 as
> `PreTrainedPolicy` subclasses (no separate server needed). The phase dependency analysis, control
> architecture, and trial workflow remain valid. See `15-CONTEXT.md` for the revised approach.

## Executive Summary

This milestone adds autonomous model evaluation to a proven teleoperation platform. The platform already has robust data collection (Dora dataflow, Rust recorder, streaming video), task management, and operator infrastructure. v1.1 extends this with VLA inference, GPU-aware model loading, autonomous trial execution, and standardized evaluation rubrics.

**The recommended approach** is client-server VLA inference with control mode muxing in the existing control_node. All three major VLA families (OpenPI, SmolVLA, OpenVLA) naturally support server-based inference. The Dora inference operator becomes a lightweight client, keeping ML dependencies out of the core dataflow. GPU capability tiering (No GPU / SmolVLA-only / Standard / Full) gates model loading based on station VRAM. Model checkpoints flow from HuggingFace Hub or MinIO to station cache, then load on-demand. Eval trials combine recording (reusing existing pipeline), policy execution (new mux), and manual rubric scoring (operator judges success, smoothness, speed, safety plus custom dimensions).

**Key risks are control architecture (mode switching, E-stop propagation), GPU memory management (VRAM exhaustion, CUDA context overhead), and action space adaptation (model outputs vs robot joint space).** Mitigations: single control mux with stop-then-switch pattern, pre-load VRAM checks with capability tiering enforcement, adapter validation with range checking and dry-run mode. The existing E-stop must propagate to VLA inference, not just teleop_controller. The control_node is the natural mux point — it already handles IPC commands, mode state, and passes actions to followers.

## Key Findings

### Recommended Stack

VLA inference requires significant new dependencies, but the platform architecture remains intact. The core insight: **separate VLA inference from the Dora control loop**. All three VLA families (OpenPI, SmolVLA, OpenVLA/X-VLA) provide or naturally support server-mode inference. The Dora operator embeds a lightweight client, while the GPU-heavy model runs in a separate process or machine.

**Core technology decisions:**

- **VLA Inference Architecture:** Client-server pattern. OpenPI ships with `serve_policy.py` (WebSocket server) and `openpi-client` (lightweight client). SmolVLA and OpenVLA need custom FastAPI wrappers. The Dora `vla_inference_node.py` is a thin client with no torch/transformers imports — only `openpi-client`, `websockets`, `httpx` for network calls. Total footprint: <10MB.

- **OpenPI Adapter:** Use the native OpenPI server + `openpi-client`. Server runs as separate process (JAX 0.5.3 or PyTorch 2.7.1 backend). Client publishes actions to Dora at 5-10Hz. Action chunks (16-25 steps) executed open-loop. Minimum 8GB VRAM for pi0-FAST.

- **SmolVLA Adapter:** LeRobot native (`lerobot[smolvla]>=0.4.3`). 450M parameters fit in 2-4GB VRAM, can run on consumer GPUs or even CPU (slow). Wrap in custom FastAPI server. Lightest VLA available, ideal for stations with limited GPU.

- **OpenVLA/X-VLA:** HuggingFace transformers AutoModel. X-VLA (0.9B) has built-in HTTP server via `model.run()`. OpenVLA (7B) needs custom wrapper, 15GB VRAM minimum. Flash Attention 2 recommended for 2x speedup.

- **GPU Detection:** `nvml-wrapper` crate (Rust, station) and `nvidia-ml-py` (Python, API). Graceful fallback when no GPU present. Init NVML once at startup (expensive), reuse instance. Reports GPU name, VRAM total/free, CUDA version.

- **Model Checkpoints:** Two delivery paths: (1) MinIO upload (custom models, S3 multipart to `s3://teleop-models/{model_id}/`), (2) HuggingFace Hub pull (public models, `huggingface-hub>=1.4.0`). Station caches to `~/.cache/teleop-models/{model_id}/`, downloads on-demand when collection assigned. Checkpoint sizes: SmolVLA ~900MB, X-VLA ~2GB, pi0 ~8GB, OpenVLA ~14GB.

**Critical version requirements:**
- Python >=3.11 (OpenPI requirement)
- PyTorch >=2.2.0 for SmolVLA/OpenVLA
- JAX 0.5.3 + CUDA 12 for OpenPI (separate venv, cannot mix with PyTorch venv)
- transformers >=4.40.0 for all HF-based models
- nvml-wrapper 0.11 (Rust), nvidia-ml-py >=13.590.48 (Python)

**What NOT to add:**
- No torch/transformers in Dora operator venv (keep it lightweight, VLA server handles ML)
- No `hf-hub` Rust crate (delegate downloads to API, avoid duplicating auth logic)
- No TensorRT/vLLM (premature optimization, add later if latency becomes issue)
- No Octo support (JAX-only, superseded by SmolVLA)

### Expected Features

The platform already has 90% of eval infrastructure: trial lifecycle (Trial table with result/metrics/rubric_scores), recording pipeline (reuses existing recorder_node), task management (Task.eval_criteria JSONB for custom rubric), and operator workflow. The gap is VLA inference, GPU awareness, and eval-specific UI.

**Must have (table stakes for a credible evaluation service):**

- **TS-9: VLA Inference Dora Operator** — the core technical component. Adapter pattern for model types (OpenPiAdapter, SmolVlaAdapter, extensible to others). Receives camera frames + robot state, outputs action chunks. 5-10Hz inference with 16-25 step chunks executed open-loop at 60Hz. Highest complexity, longest lead time.

- **TS-8: GPU Detection & Capability Tiering** — stations report GPU info in heartbeat. Model.min_vram_mb vs station VRAM gating. Four tiers: NoGPU (eval hidden), Insufficient (<6GB, dummy only), SmolVlaOnly (6-12GB), Standard (12-24GB), Full (24GB+). Prevents cryptic CUDA OOM errors.

- **TS-7: Model Checkpoint Delivery** — MinIO upload path (client-owned models) + HuggingFace Hub pull (open-source). Station caches locally, downloads on collection assignment. Model registry (Model table already exists with checkpoint_path, config JSONB, min_vram_mb).

- **TS-1: Eval Trial Lifecycle** — start_trial (begins recording + inference + policy mode), operator monitors, end_trial (stops, judges outcome). Trial state machine: IDLE -> TRIAL_ACTIVE -> judged. Compound operation orchestrating recording, inference, control mode.

- **TS-2: E-Stop & Intervention Tracking** — emergency stop must work during policy execution (not just teleop). E-stop propagates to VLA inference node, not only teleop_controller. Intervention count/events already in Trial model (intervention_count, intervention_events JSONB). Each takeover timestamped.

- **TS-3/TS-4: Binary + Graded Scoring + Standard Rubric** — success/failure/partial/error (existing Trial.result enum). Standard rubric: success (bool), progress (0-100), smoothness (1-5), speed (1-5), safety (1-5). All operator-judged. Store in Trial.metrics JSONB.

- **TS-5: Custom Rubric Dimensions** — client defines task-specific metrics in Task.eval_criteria JSONB (e.g., "grasp_quality", "spill_amount" for pouring). Station UI renders dynamically. Trial.metrics stores custom scores alongside standard.

- **TS-6: Trial Video Recording** — reuses existing streaming encoder (ffmpeg per camera). Trial links to episode (Trial.episode_id FK). Video uploaded to MinIO, playback in dashboard (reuse proxy viewer). Initial + final frames for thumbnails.

- **TS-10/TS-11: Model Registry + Trial Management (webapp)** — Model list/detail/registration form. Trial list with filters (by collection/model/station/result/date), detail page (result, scores, video, notes), batch CSV export. Follows existing task/collection page patterns.

- **TS-12: Eval-Aware Task Wizard** — extends existing wizard with model_eval task type. Steps: model selection, eval_criteria config (standard rubric toggle + custom dimension builder), intervention conditions, target trial count. Task.model_id FK, Task.eval_criteria, Task.intervention_conditions already exist.

**Should have (differentiators, significant value):**

- **D-1: Eval Analytics Dashboard** — success rate by model, over trials (line chart shows improvement/degradation), per-rubric distributions (box plots), per-task breakdowns, intervention rate, duration histograms, model A vs B comparison view. Turns raw trial data into actionable insights.

- **D-6: Configurable Timeout + Auto-Termination** — per-task timeout in eval_criteria/intervention_conditions. Countdown in UI, auto-terminate on timeout (safe stop, record as failure). Optional idle detection (no movement -> auto-stop). Low complexity, huge operational impact — prevents operators from babysitting hung policies.

- **D-7: Inference Latency Monitoring** — real-time latency display (ms per chunk), percentiles per trial (p50/p95/p99), actions/second, GPU utilization/VRAM. Helps distinguish policy problems from latency problems. Store in Trial.metrics.

**Defer (premature or out of scope):**

- **AF-1: Automated Success Detection (ML-based)** — AutoEval fine-tunes PaliGemma on ~1k labeled images per task. Requires per-task ML classifiers and training infrastructure (don't have, shouldn't build). Manual operator judgment is accurate, fast, sufficient for v1.1 trial volumes.

- **AF-3: DAgger / Online Learning** — explicitly out of scope per PROJECT.md. DAgger requires stable VLA inference (v1.1 prerequisite), uncertainty estimation, different operator workflow. Mixing eval and learning contaminates results. Next milestone after v1.1.

- **AF-7: Remote Inference Server** — OpenPI documents this (policy server on GPU machine, robot queries via network). Adds network latency (0.5-1s), deployment complexity, network partition failure mode. For v1.1, models run on station's local GPU. Valid scaling optimization later when stations outnumber GPUs.

### Architecture Approach

**Control mode muxing is the central architectural decision.** The existing platform has a single action source: teleop_controller reads leader arms, publishes commands to followers at 60Hz. Adding VLA creates a second action source. The system must switch cleanly between teleop and policy modes without race conditions, follower oscillation, or broken E-stop.

**The mux lives in control_node.py** (recommended over separate mux_node or modifying teleop_controller). Rationale: (1) control_node already handles all IPC commands, adding `set_control_mode` follows the pattern. (2) control_node already receives `command` (teleop action) as input, adding `policy_action` (VLA action) is natural. (3) No modification to teleop_controller or follower_node needed. (4) Single point of truth for control state.

**Major components:**

1. **vla_inference_node.py (new Dora operator)** — lightweight client, no ML dependencies. Receives camera frames (30Hz cached from camera_node) + robot state (60Hz from teleop_controller/state_combined) + inference_control commands (from control_node). Publishes policy_action (5-10Hz action chunks) + inference_status (1Hz heartbeat). Adapter pattern: OpenPiAdapter (WebSocket to openpi server), SmolVlaAdapter (LeRobot direct load), DummyVlaAdapter (testing). Each adapter implements: load(), infer(obs), unload(), action_horizon, action_dim, min_vram_mb.

2. **Control mux in control_node.py (modified)** — extends existing control_node with mode state (TELEOP/POLICY/DAGGER-future). New inputs: teleop_command_left/right/combined (from teleop_controller), policy_action (from vla_inference_node). New outputs: muxed_command_left/right/combined (to followers + recorder), inference_control (to vla_inference_node). Mode switching: stop-then-switch-then-start pattern (disable current source, wait for ack, hold position 200ms dead zone, enable new source). Action chunk player: expands 5Hz VLA chunks to 60Hz follower commands (repeat each action for 12 ticks, hold last if queue exhausted).

3. **IPC protocol extensions** — new commands: load_model (model_type, checkpoint_path, config, task_instruction), unload_model, start_inference, stop_inference, set_control_mode (teleop/policy), start_trial (trial_index), end_trial (result, notes, rubric_scores). New broadcasts: vla_status (model_loaded, inference_active, inference_hz, gpu_util, vram_used/total), eval_status (control_mode, trial_index, successes/failures, duration). All VLA commands join LEASE_REQUIRED_TYPES.

4. **Station eval UI (new Tauri components)** — Model selector dropdown (fetches from API, filters by station GPU capability). Trial controls (Start Trial / End Trial buttons, countdown timer, pause/resume). Rubric scoring form (success checkbox, 1-5 sliders for standard dimensions, dynamically rendered custom dimensions from Task.eval_criteria). Real-time inference display (Hz, latency, queue depth). Trial progress (N/total, success rate, latest result).

5. **Dashboard model/trial pages (new webapp)** — Model registry: list/detail/registration form (name, version, type, checkpoint_path, config JSON, min_vram_mb). Trial pages: list with filters (collection/model/station/result/date), detail (result, rubric scores, video embed, operator notes, duration, interventions). Analytics: success rate charts, rubric distributions, model comparison.

**Dataflow wiring changes:**

```yaml
# Before (teleop only):
follower_left: inputs: command: teleop_controller/command_left
recorder: inputs: command: teleop_controller/command_combined

# After (muxed for eval):
control:
  inputs:
    teleop_command_combined: teleop_controller/command_combined
    policy_action: vla_inference/policy_action
  outputs: [muxed_command_left, muxed_command_right, muxed_command, inference_control]

follower_left: inputs: command: control/muxed_command_left
follower_right: inputs: command: control/muxed_command_right
recorder: inputs: command: control/muxed_command

vla_inference:
  inputs: [camera_wrist_left, camera_wrist_right, camera_env1, camera_env2,
           follower_state: teleop_controller/state_combined,
           inference_control: control/inference_control,
           tick: dora/timer/millis/200]
  outputs: [policy_action, inference_status]
```

**Backward compatibility:** Default mode is TELEOP. VLA node absence tolerated (policy_action input never fires, fine). Separate YAMLs: `teleop_recording_bimanual.yaml` unchanged for pure data collection, `eval_bimanual.yaml` adds VLA node + mux wiring.

**Recording during eval:** Yes, essential. Provides video evidence, parquet data for analysis, potential training data. Recorder_node unchanged — records whatever flows through inputs. New metadata fields: episode.source = "eval", episode.model_id FK, episode.trial_id FK. Trial record has result, rubric_scores, intervention_count.

### Critical Pitfalls

These are the high-severity mistakes that cause rewrites, safety incidents, or system-wide failures:

1. **Control Mode Switching Race Condition (Pitfall 1)** — When switching teleop->policy or vice versa, both action sources briefly emit commands. Follower receives conflicting position targets in the same cycle, causing jumps/oscillation/collisions. Root cause: teleop_controller publishes at 60Hz whenever enabled, no "yield to policy" concept. VLA publishes on inference completion. Both outputs reach follower simultaneously via Dora wiring. **Prevention:** Single mux in control_node. Stop-then-switch-then-start pattern (disable current source, wait ack, 200ms hold, enable new). Sequence numbers on actions, mux rejects stale. Velocity-limited transition (apply MAX_SYNC_VELOCITY logic from teleop_controller to policy startup).

2. **GPU VRAM Exhaustion Crashes Entire Dataflow (Pitfall 2)** — VLA inference runs as Dora operator. If model weights + CUDA context exceed VRAM, PyTorch OOM crashes the process. Because Dora operators are in a directed graph, crashed VLA can cascade to stalled downstream nodes (recorder, camera). Operator sees frozen UI, recording stops, mid-trial data lost. Each PyTorch process creates CUDA context (~500-700MB overhead). OpenVLA-7B float16 = ~14GB weights + context = ~15GB total. 16GB GPU runs at edge. **Prevention:** Pre-load VRAM check (query torch.cuda.mem_get_info(), compare Model.min_vram_mb, reject with user-friendly error). Isolate VLA as non-critical operator (crash doesn't kill teleop/recording). GPU capability tiering enforced in code (No GPU=hidden, 6-12GB=SmolVLA only, 12-24GB=+OpenPI, 24GB+=all). Quantization (int8) as default for large models.

3. **E-Stop Unresponsive During VLA Inference (Pitfall 3)** — Existing E-stop: Tauri UI -> IPC -> control_node -> teleop_control output -> teleop_controller disabled. Works for teleop. During policy execution, action source is vla_inference_node, not teleop_controller. If E-stop disables only teleop, robot keeps moving. Worse: if VLA inference is slow (200ms per step for large model), inference thread blocked on model.forward(), cannot process stop signal. Robot continues for up to 200ms after E-stop press. **Prevention:** E-stop propagates to ALL action sources (control_node sends to both teleop_control and inference_control outputs). Hardware E-stop required (Teensy/ESP32 via USB-Serial, sends SIGTERM to Dora). VLA inference in background thread (main Dora loop remains responsive, checks abort flag before publishing). Heartbeat-based watchdog (if no action from active source in 200ms, auto-switch to hold position). Velocity limits applied to ALL actions regardless of source.

4. **Action Space Mismatch — Silent Wrong Behavior (Pitfall 4)** — Robot uses 7-DOF joint position control (radians). VLA models output different formats: OpenVLA=7-DOF EE deltas (x,y,z,roll,pitch,yaw,gripper), OpenPI=flow-matching output (dataset-dependent), X-VLA=20-dim padded with action_mode registry, SmolVLA=dimensions per training config. If adapter doesn't transform correctly, robot receives semantically wrong positions (e.g., EE deltas interpreted as joint angles). Command array has right shape (7 floats) but values are garbage. Robot moves to nonsensical joint angles, collisions. Failure is silent (no error, data types correct). **Prevention:** Action space validation in adapter (declare output format: joint_position_absolute/ee_delta_relative/etc, mux validates match). Range checking on adapter output (reject if any joint exceeds robot limits, log raw model output). Dry-run mode (run model against recorded observations, display predicted vs actual actions for researcher review before real execution). Config-driven normalization (store norm_stats in Model.config JSONB, adapter loads at model load time).

5. **Model Loading Blocks Dora Event Loop 30-60s (Pitfall 5)** — Loading 7B checkpoint: download weights, allocate GPU memory, init model, optional torch.compile. Takes 30-60s. If vla_inference_node loads synchronously in main loop (standard Dora `for event in node:` pattern), loop blocked. No status updates, UI shows "not responding", operator thinks crashed. Dora health check may kill operator. 14GB checkpoint over 1Gbps LAN = 120s download. **Prevention:** Background thread for loading (main loop continues, sends status like `{"state": "loading", "progress": 45}`). Progress reporting stages (downloading, allocating GPU, loading weights, compiling). Pre-download checkpoints (when model assigned to collection, trigger async download before operator clicks Load). Cancellation support (background thread checks flag, frees partial GPU memory on cancel). Keepalive (send empty status during load to prevent Dora health check failure).

**Phase-specific risk mapping:**
- VLA Inference Node: Pitfalls 1, 3, 4 (control mux, E-stop, action space) — CRITICAL
- GPU Detection: Pitfall 2 (VRAM exhaustion) — CRITICAL for correctness
- Model Loading: Pitfall 5 (blocked event loop) — MODERATE
- Checkpoint Delivery: Pitfall 7 (compatibility hell), Pitfall 9 (network saturation) — MODERATE

## Implications for Roadmap

Research reveals three foundational systems that all other eval features depend on: control architecture (muxing + E-stop propagation), GPU management (detection + capability enforcement), and VLA inference (adapter pattern + client-server). These must be built first, tested thoroughly, before adding trial workflow or UI. The existing PITFALLS.md explicitly warns: "Build the control_mux as the FIRST deliverable... before model loading or inference. Test with DummyVlaAdapter."

### Recommended Phase Structure

#### Phase 1: Control Mode Infrastructure (Foundation)
**Rationale:** The mux is the riskiest component. It modifies the 60Hz hot path. Must be rock-solid before VLA models enter the picture. Pitfall 1 (race condition) and Pitfall 3 (E-stop unresponsive) are both CRITICAL and addressed here. Everything depends on this.

**Delivers:**
- Control mux in control_node.py (TELEOP/POLICY mode enum, mode switching logic)
- Stop-then-switch-then-start pattern implementation
- E-stop propagation to all action sources (new inference_control output)
- Action chunk player (5Hz chunks -> 60Hz commands, FIFO queue)
- Updated Dora YAML with mux wiring (`eval_bimanual.yaml`)
- DummyVlaAdapter (sinusoidal actions, no GPU, for testing)

**Addresses:**
- TS-1 (Trial Lifecycle) — prereq for start_trial/end_trial
- TS-2 (E-Stop & Interventions) — E-stop works in all modes
- Critical Pitfall 1 (control race condition)
- Critical Pitfall 3 (E-stop unresponsive)

**Test:** Switch teleop<->policy with dummy adapter. Verify followers track correct source. E-stop stops immediately in both modes. Recording captures dummy actions.

#### Phase 2: GPU Detection + Model Checkpoint Delivery
**Rationale:** VLA models require GPU. Must know what station has before attempting inference. Capability tiering prevents "model doesn't fit in VRAM" failures. Checkpoint delivery is independent of inference logic, can be built in parallel with Phase 1.

**Delivers:**
- GPU detection (Rust: nvml-wrapper, Python: nvidia-ml-py)
- Capability tiers (NoGpu/Insufficient/SmolVlaOnly/Standard/Full)
- GPU info in station heartbeat (name, VRAM total/free, CUDA version)
- Model checkpoint download (MinIO S3 GetObject, HuggingFace Hub snapshot_download)
- Station-side cache management (~/.cache/teleop-models/)
- Pre-download on collection assignment
- Model.checkpoint_size_bytes, Model.status fields

**Addresses:**
- TS-8 (GPU Detection & Capability Tiering)
- TS-7 (Model Checkpoint Delivery) — MinIO path first, HF Hub second
- Critical Pitfall 2 (VRAM exhaustion) — tiering prevents overload
- Moderate Pitfall 9 (network saturation) — staged rollout, pre-download

**Test:** On GPU station, detect correctly, show tier. On CPU-only, hide eval features. Download SmolVLA checkpoint (900MB) from MinIO, verify cache, re-load from cache.

#### Phase 3: VLA Inference Node + Adapter Framework
**Rationale:** Core technical component. Depends on control mux (Phase 1) and GPU detection (Phase 2). Start with DummyVlaAdapter (already built in Phase 1), add adapter framework, then one real adapter (SmolVLA recommended — smallest, simplest, runs anywhere).

**Delivers:**
- vla_inference_node.py skeleton (Dora operator boilerplate)
- VLAAdapter abstract base class (load/infer/unload/action_horizon/action_dim/min_vram_mb)
- DummyVlaAdapter (already tested in Phase 1)
- SmolVlaAdapter (LeRobot native, direct loading, 450M params, 2-4GB VRAM)
- Camera frame caching (thread-safe latest-only cache)
- Inference latency monitoring (timing per step, p50/p95/p99)
- Action validation (range checking, adapter output format validation)
- IPC: load_model, unload_model, start_inference, stop_inference commands
- Async model loading (background thread, progress reporting)

**Addresses:**
- TS-9 (VLA Inference Dora Operator) — highest complexity feature
- Critical Pitfall 4 (action space mismatch) — adapter validation
- Moderate Pitfall 5 (model loading blocks loop) — async loading
- Moderate Pitfall 6 (inference latency) — monitoring + rate enforcement

**Test:** Load SmolVLA, run inference, verify actions reach followers (muxed). Measure latency. Load 2nd time, verify cache hit. Hot-swap to DummyVLA, verify GPU memory freed.

#### Phase 4: Eval Trial Workflow (Station + API)
**Rationale:** With control mux, GPU detection, and VLA inference working, build the trial execution workflow. This is the operator-facing integration: start trial, watch policy, judge outcome.

**Delivers:**
- IPC: start_trial, end_trial commands
- Trial state machine in control_node (IDLE -> TRIAL_ACTIVE)
- Compound operation orchestration (start_trial = start_recording + set_control_mode + start_inference)
- Trial recording integration (episode.source="eval", episode.model_id, episode.trial_id)
- Rubric scoring schema (standard: success/progress/smoothness/speed/safety, custom from Task.eval_criteria)
- Station eval UI (trial controls, countdown, rubric form)
- Tauri commands (start_trial, end_trial with rubric_scores)
- API trial endpoints (POST with rubric_scores, rubric schema in Task.eval_criteria)

**Addresses:**
- TS-1 (Eval Trial Lifecycle)
- TS-3/TS-4 (Outcome Scoring + Standard Rubric)
- TS-5 (Custom Rubric Dimensions)
- TS-6 (Trial Video Recording) — reuses existing recorder

**Test:** Full trial loop with SmolVLA: start trial, policy runs 30s, operator ends with rubric, verify recording captured, video uploaded, API receives trial result + scores.

#### Phase 5: Dashboard Integration (Webapp)
**Rationale:** With trials running, clients need to see results. Model registry, trial list/detail, and basic analytics. Can be built in parallel with Phase 4 once API schema finalized.

**Delivers:**
- Dashboard model registry (list, detail, registration form)
- Model upload to MinIO (multipart S3 via dashboard)
- Dashboard trial pages (list with filters, detail with video embed)
- Basic analytics (success rate by model, trial count, simple charts)
- Eval task wizard (model_eval task type, model selector, eval_criteria builder)

**Addresses:**
- TS-10 (Webapp Model Registry)
- TS-11 (Webapp Trial Management)
- TS-12 (Eval-Aware Task Wizard)

**Test:** Register model via dashboard, upload checkpoint, assign to eval task, operator runs 10 trials, view results + video in dashboard, export CSV.

#### Phase 6: Polish + Differentiators
**Rationale:** MVP complete (Phases 1-5). Now add operational improvements and client-facing value-adds.

**Delivers:**
- D-6: Configurable timeout + auto-termination (low complexity, huge impact)
- D-7: Inference latency monitoring (already started in Phase 3, enhance UI)
- D-1: Eval analytics dashboard (success rate charts, rubric distributions, model comparison)
- Additional VLA adapters (OpenPiAdapter, XvlaAdapter if clients request)
- Station calibration protocol (camera position check, lighting requirements)

**Addresses:**
- D-6 (Configurable Timeout) — prevents operator babysitting hung policies
- D-1 (Analytics Dashboard) — actionable insights, not just raw trial data
- Moderate Pitfall 10 (cross-station reproducibility) — calibration protocol

**Test:** Set 30s timeout, policy hangs, verify auto-terminate. Run 20 trials across 2 stations, compare success rates with calibration vs without.

### Phase Ordering Rationale

**Why control mux comes first:** It touches the 60Hz control loop (highest risk). Any bug here affects teleop (existing functionality), not just eval. Must be stable before adding complex VLA inference. Pitfall 1 (race condition) is CRITICAL severity. Testing with DummyVLA (deterministic sinusoidal actions) isolates mux bugs from model bugs.

**Why GPU detection before VLA inference:** Models require GPU. Attempting to load without checking VRAM leads to cryptic OOM crashes (Pitfall 2, CRITICAL). Capability tiering gates the entire eval feature tree — without GPU, no point building VLA adapters or trial workflow.

**Why SmolVLA first (not OpenPI):** SmolVLA is simplest (direct LeRobot load, no external server), smallest (450M params, 2-4GB VRAM, runs on any GPU or CPU), and LeRobot-native (maintained framework). OpenPI requires external server process management, JAX/PyTorch version conflicts, and is larger (3.5GB). Build the simpler adapter first to validate the adapter pattern, then add OpenPI if clients request.

**Why trial workflow after inference works:** start_trial is a compound operation (recording + control mode + inference). If inference itself is unstable, trial workflow bugs are indistinguishable from inference bugs. Build inference + validate it works standalone (load model, run 1000 steps, measure latency, verify actions valid) before wrapping in trial lifecycle.

**Why dashboard last:** Dashboard consumes data that stations produce. Until trials are running and producing results (Phases 1-4), there's nothing to display. Dashboard can be built in parallel with Phase 4 once Trial schema finalized (rubric_scores JSONB structure).

### Research Flags

**Phases needing deeper research during planning:**
- **Phase 3 (VLA Inference Node):** First real VLA adapter may reveal action space issues not caught in research. When adding 2nd adapter (OpenPiAdapter), WebSocket protocol details and server lifecycle management need /gsd:research-phase (openpi client-server architecture).
- **Phase 5 (Dashboard):** Rubric visualization patterns for mixed data types (bool, 1-5 Likert, 0-100 scale, categorical). If adding advanced analytics (statistical comparison, confidence intervals), research A/B testing dashboards.

**Phases with standard patterns (skip research):**
- **Phase 1 (Control Mux):** Existing control_node pattern (IPC commands -> Dora outputs). Mode enum + state machine. Well-understood.
- **Phase 2 (GPU Detection):** nvidia-ml-py and nvml-wrapper are mature, documented. S3 download via boto3/aws-sdk-s3 is proven (existing codebase uses for datasets).
- **Phase 4 (Trial Workflow):** Reuses existing recording infrastructure. Tauri IPC commands. Standard CRUD (Trial model already exists).
- **Phase 6 (Polish):** Timeout is a timer + IPC message. Analytics are aggregation queries + chart components (existing dashboard has charts).

## Confidence Assessment

| Area | Confidence | Notes |
|------|------------|-------|
| Stack | **HIGH** | All VLA families (OpenPI, SmolVLA, OpenVLA) verified from official repos + docs. GPU detection libs (nvml-wrapper 0.11, nvidia-ml-py 13.590.48) are mature, documented. HuggingFace Hub integration is standard (huggingface-hub 1.4.1). Client-server architecture matches OpenPI's documented pattern. |
| Features | **HIGH** | Table stakes features (TS-1 through TS-12) validated against AutoEval, RoboArena, RoboEval papers. Trial lifecycle, rubric scoring, model registry are well-trodden paths. Anti-features (AF-1 automated success, AF-3 DAgger, AF-7 remote inference) correctly deferred. |
| Architecture | **HIGH** | Control mux in control_node verified against existing codebase (control_node.py structure, teleop_controller.py action flow, Dora operator lifecycle). Pitfall analysis references exact line numbers in existing code. Adapter pattern is proven (used in policy frameworks across RL literature). |
| Pitfalls | **HIGH** | Critical pitfalls (1-5) verified against codebase + VLA framework docs. Pitfall 1 (control race) references teleop_controller.py line 142 (continuous publishing). Pitfall 3 (E-stop) references control_node.py lines 539-544 (only sends to teleop_control). Pitfall 2 (VRAM exhaustion) cites PyTorch issue #42080 + CUDA context overhead. |

**Overall confidence:** **HIGH**

All four research files draw from official sources (OpenPI GitHub, SmolVLA docs, OpenVLA paper, HuggingFace Hub API) and the existing codebase (Dora operators, IPC protocol, control_node architecture). No speculative technologies. The recommended stack (client-server VLA, control mux in control_node, GPU tiering) aligns with how VLA frameworks are designed (OpenPI explicitly documents remote inference) and the platform's existing patterns (control_node as IPC bridge, Dora operator isolation).

The primary uncertainty is **action space adaptation complexity** (Pitfall 4). Each VLA family uses different action representations, and the research documents the formats but cannot predict every edge case. This is why the roadmap recommends: (1) DummyVlaAdapter first (test mux with known-good actions), (2) SmolVlaAdapter second (simplest real adapter), (3) adapter validation framework (range checking, dry-run mode) before real execution.

### Gaps to Address

- **OpenPI server lifecycle management:** Research documents that OpenPI provides `serve_policy.py` and the client is lightweight (`openpi-client`), but production details need investigation during Phase 3 or 6: (a) How does the server crash recovery work? (b) Should the server be a systemd service or spawned by Dora? (c) What happens if the network between client and server drops mid-trial? These are operational concerns, not blockers. Start with local server (same machine as Dora), add remote server support in Phase 6 if needed.

- **Cross-station reproducibility protocol:** Pitfall 10 identifies variance sources (camera calibration, lighting, robot zero-points). Research recommends a calibration protocol (fiducial markers, lux sensor, baseline model normalization). The SPECIFICS of this protocol should be co-designed with the first ML client during Phase 6 (when they have real models to evaluate). Don't over-engineer upfront.

- **Rubric schema validation:** The Task.eval_criteria JSONB will store custom rubric definitions (name, type, min/max, description). Research doesn't specify the exact JSON schema — this should be designed during Phase 4 (trial workflow) with input from ML researchers. Consider using JSON Schema for validation.

- **Model compatibility matrix:** Research documents PyTorch/CUDA/transformers version requirements per VLA family (PyTorch >=2.2.0, transformers >=4.40.0, etc). The station environment should be locked to ONE set of versions. Which versions? During Phase 2 (checkpoint delivery), decide: either (a) standardize on latest stable (PyTorch 2.5.1, CUDA 12.4, transformers 4.47) and reject incompatible checkpoints, or (b) containerize per model family (adds latency, solves all compatibility issues). Recommendation: try (a) first, fall back to (b) only if compatibility hell materializes (Pitfall 7).

## Sources

### Primary (HIGH confidence)

**VLA Frameworks:**
- OpenPI GitHub (https://github.com/Physical-Intelligence/openpi) — full repo with pyproject.toml, remote inference docs, openpi-client package
- OpenPI Remote Inference (https://github.com/Physical-Intelligence/openpi/blob/main/docs/remote_inference.md) — WebSocket server/client architecture
- SmolVLA Blog (https://huggingface.co/blog/smolvla) — 450M params, SmolVLM2 backbone, training/eval
- SmolVLA Docs (https://huggingface.co/docs/lerobot/smolvla) — installation, usage, model card
- OpenVLA GitHub (https://github.com/openvla/openvla) — 7B params, ~15GB VRAM, AutoModelForVision2Seq
- X-VLA GitHub (https://github.com/2toinf/X-VLA) — 0.9B params, action_mode registry, built-in HTTP server

**GPU and Infrastructure:**
- nvml-wrapper docs (https://docs.rs/nvml-wrapper/0.11.0/) — Rust NVML bindings
- nvidia-ml-py PyPI (https://pypi.org/project/nvidia-ml-py/) — v13.590.48, official NVIDIA Python bindings
- huggingface-hub PyPI (https://pypi.org/project/huggingface-hub/) — v1.4.1, snapshot_download, cache management
- HuggingFace Hub cache management (https://huggingface.co/docs/huggingface_hub/en/guides/manage-cache)

**Evaluation Research:**
- AutoEval (Zhou et al., CoRL 2025, https://arxiv.org/abs/2503.24278) — autonomous evaluation, success classifiers, reset policies
- RoboEval (Jul 2025, https://robo-eval.github.io/) — behavioral + outcome metrics, 4 metric classes
- RoboArena (Jun 2025, https://arxiv.org/abs/2506.18123) — pairwise comparison, 0-100 progress scores, VLM categorization
- Eval-Actions (Jan 2026, https://arxiv.org/abs/2601.18723) — expert grading, TCP-VI as quality predictor
- STAR-Gen Taxonomy (Mar 2025, https://arxiv.org/abs/2503.01238) — 22 evaluation axes, 1600+ real-world trials

**Codebase (direct file reading, verified):**
- control_node.py line 68: LEASE_REQUIRED_TYPES set
- control_node.py lines 539-544: E-stop only sends to teleop_control
- teleop_controller.py line 142: continuous command publishing when enabled
- recorder_node.py line 457: command input from teleop_controller
- Dora YAML files: teleop_recording_bimanual.yaml, test_full_stack.yaml

### Secondary (MEDIUM confidence)

- PyTorch CUDA context overhead (~500-700MB per process) — PyTorch issue #42080, NVIDIA MPS docs
- OpenVLA-OFT (25-50x speedup) — https://openvla-oft.github.io/
- MLflow Model Registry — https://mlflow.org/docs/latest/ml/model-registry
- Weights & Biases experiment tracking — https://wandb.ai/site/experiment-tracking/
- Octo GitHub (superseded by SmolVLA) — https://github.com/octo-models/octo

### Tertiary (research context, not critical)

- VLABench (ICCV 2025) — language-conditioned VLA benchmark
- RoboChallenge (Oct 2025) — 10-machine fleet, 30-task benchmark
- SimplerEnv — simulation-based policy evaluation
- Common HRI Metrics (Steinfeld et al., HRI 2006) — intervention counting foundations

---
*Research completed: 2026-02-13*
*Ready for roadmap: yes*
