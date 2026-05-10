# Roadmap: Teleop Manager

## Milestones

- v1.0 Full Data Collection Pipeline (shipped 2026-02-11) -- see .planning/MILESTONES.md
- v1.1 Model Evaluation Pipeline (in progress) -- Phases 13-18
- v1.2 Hardware Integration & Platform Hardening (planned) -- Phases 8-12

## Overview

v1.1 enables clients to upload VLA checkpoints and have operators run autonomous evaluation trials with task-specific success conditions and auto-derived results. The milestone builds in dependency order: control mode muxing and E-stop propagation first (the riskiest 60Hz hot path change), then GPU detection and model checkpoint delivery (prerequisite for any inference), then VLA inference via LeRobot's native PreTrainedPolicy interface (supports SmolVLA, ACT, PI0, GR00T, and any LeRobot-compatible policy without code changes), then the eval trial workflow with condition-based scoring (the operator-facing integration), then webapp model registry and trial management (client-facing results), and finally eval analytics and inference monitoring (operational polish). v1.2 hardware integration (Phases 8-12) follows once eval is stable.

## Phases

**Phase Numbering:**
- v1.0: Phases 0-7 (shipped)
- Internal refactoring: Phases 01-02 (post-v1.0 codebase improvements)
- v1.2 Hardware: Phases 8-12 (planned, on hold)
- v1.1 Eval: Phases 13-18 (active)
- Decimal phases (13.1, 13.2): Urgent insertions if needed

### Internal Refactoring (Post-v1.0)

### Phase 02: Repository Layer
**Goal**: Every model has an exhaustive CRUD repository in core/repository/, all db.execute() calls in routers and services migrated to repository method calls
**Depends on**: Nothing (pure internal refactoring of existing backend)
**Requirements**: REPO-01, REPO-02, REPO-03
**Success Criteria** (what must be TRUE):
  1. All 25 SQLAlchemy model classes have corresponding repository classes with at minimum get, list, create, update, delete operations
  2. Every repository method accepts AsyncSession as first parameter and never creates its own engine or session
  3. All db.execute() calls in api/routers/ and api/services/ are replaced with repository method calls (grep returns zero results)
  4. All existing API tests pass without modification
**Plans:** 5 plans (4 complete, 1 gap closure pending)
Plans:
- [x] 02-01-PLAN.md -- BaseRepository + all 25 model-specific repository classes
- [x] 02-02-PLAN.md -- Migrate user/auth domain routers (me.py, dashboard.py, auth.py, users.py, stations.py, middleware)
- [x] 02-03-PLAN.md -- Migrate data domain routers (tasks.py, collections.py, episodes.py, trials.py, uploads.py, sync.py, qc.py, models.py, services)
- [x] 02-04-PLAN.md -- Migrate annotation domain routers + remaining files + final zero-db.execute verification
- [ ] 02-05-PLAN.md -- Gap closure: replace 26 remaining db.add() calls with Repo.create() across 15 router files

### v1.2 Hardware Integration & Platform Hardening (Planned -- On Hold)

- [x] **Phase 8: Hardware Discovery & Stable Naming** - Station auto-detects CAN interfaces and cameras, provides operator assignment UI, generates udev rules for stable device paths *(delivered via monolith port 2026-02-27)*
- [x] **Phase 9: Dataflow Generation & Dora Lifecycle** - Station generates Dora YAML from hardware config, manages daemon lifecycle, runs pre-flight validation before session start *(delivered via monolith port 2026-02-27)*
- [ ] **Phase 10: Joint Offset Calibration** - Operator recalibrates joint offsets via home-position procedure with persistence, drift tracking, and safety interlocks
- [ ] **Phase 11: Recording Robustness & Edge-Side QC** - Real-time recording quality feedback with RAM monitoring, frame drop warnings, frozen detection, and post-episode smoothness scoring
- [ ] **Phase 12: Server-Side QC Analysis** - Automated smoothness scoring, per-joint anomaly detection, action magnitude checks, and cross-episode consistency scoring

### v1.1 Model Evaluation Pipeline (Active)

- [x] **Phase 13: Control Mode Infrastructure** - Control mux in control_node with teleop/policy mode switching, E-stop propagation to all action sources, action chunk player, DummyVla for testing
- [x] **Phase 14: GPU Detection & Model Checkpoint Delivery** - NVIDIA GPU detection with capability tiering, GPU info in heartbeat, model checkpoint download from MinIO and HuggingFace Hub, station-side cache, model registration (completed 2026-02-15)
- [ ] **Phase 15: VLA Inference Node (LeRobot-Native)** - Dora VLA inference operator wrapping LeRobot's PreTrainedPolicy directly (no custom adapter layer), supports any LeRobot policy (SmolVLA, ACT, PI0, GR00T, etc.), async model loading, latency monitoring, action validation
- [x] **Phase 16: Eval Trial Workflow** - Autonomous trial lifecycle (start/monitor/end), task-specific success conditions with auto-derived results, trial video recording and upload, station eval UI with trial controls and conditions form (completed 2026-02-18)
- [ ] **Phase 17: Dashboard Integration** - Webapp model registry (list/detail/registration), trial management (list/detail/export), eval-aware task wizard with model selection and condition builder
- [ ] **Phase 18: Eval Analytics & Inference Monitoring** - Success rate charts with confidence intervals, stage completion funnels, failure mode distributions, intervention analytics, real-time inference latency display in station UI

## Phase Details

### Internal Refactoring Phases

<details>
<summary>Phase 01-02: Post-v1.0 codebase improvements</summary>

#### Phase 01: API Cleanup
Completed. See .planning/phases/01-api-cleanup/ for details.

#### Phase 02: Repository Layer
See Phase 02 details above.

</details>

### v1.2 Hardware Phases (On Hold)

<details>
<summary>Phase 8-12: Hardware Integration (planned, on hold pending v1.1 completion)</summary>

#### Phase 8: Hardware Discovery & Stable Naming ✓ (ported 2026-02-27)
**Goal**: Operator sees all connected hardware (CAN interfaces, cameras) with stable identifiers and can assign cameras to logical roles before starting a session
**Depends on**: Nothing (first phase of v1.2; builds on existing Tauri station app)
**Requirements**: DISC-01, DISC-02, DISC-03, DISC-04, DISC-05, DISC-06, DISC-08
**Delivered via**: Direct port from monolith station (70+ commits of improvements). 6 Rust hardware files (camera.rs, can.rs, hotplug.rs, preview.rs, udev_rules.rs, mod.rs), 12 Tauri commands, hardware-setup.tsx (1,279 lines), hardwareStore.ts, polkit policy, pkexec helper script.

#### Phase 9: Dataflow Generation & Dora Lifecycle ✓ (ported 2026-02-27)
**Goal**: Operator clicks one button to validate hardware, generate the dataflow, and start a Dora session -- no terminal commands required
**Depends on**: Phase 8 (requires HardwareProfile and camera mappings from discovery)
**Requirements**: DISC-07, DORA-01, DORA-02, DORA-03, DORA-04, PREFLT-01, PREFLT-02, PREFLT-03
**Delivered via**: Direct port from monolith station. 8 Rust dora_lifecycle files (session.rs, process.rs, rpc.rs, yaml_gen.rs, preflight.rs, health.rs, log_stream.rs, mod.rs), 9 Tauri commands, session-home.tsx, session-controls.tsx, session-badge.tsx, preflight-checklist.tsx, crash-recovery.tsx, log-viewer.tsx, sessionStore.ts. Path adjustments: 3-level derive_project_root(), operators at backend/products/station/dora/operators/python/.

#### Phase 10: Joint Offset Calibration
**Goal**: Operator can recalibrate joint offsets so that the follower arm tracks the leader accurately, even after power cycles or encoder drift
**Depends on**: Phase 9 (requires working Dora session for end-to-end calibration flow; calibration operator logic can be built in parallel)
**Requirements**: CALIB-01, CALIB-02, CALIB-03, CALIB-04, CALIB-05, CALIB-06, CALIB-07, CALIB-08, CALIB-09
**Success Criteria** (what must be TRUE):
  1. Operator triggers recalibration from a grey outline button in the station UI, follower moves to home position (velocity-limited), operator positions leader at home, and per-joint offsets are captured
  2. Captured offsets are applied during normal teleop so follower tracks leader accurately (command = leader_joints + offset)
  3. Recalibration is blocked during active recording and aborted immediately by emergency stop (preserving previous offset)
  4. Calibration offsets persist across sessions and are loaded automatically on next startup
  5. Station warns when offset drift between consecutive calibrations exceeds a threshold
**Plans**: TBD

#### Phase 11: Recording Robustness & Edge-Side QC
**Goal**: Operator gets real-time quality feedback during and immediately after recording, with early warnings for resource pressure and data quality issues
**Depends on**: Nothing (extends existing recording pipeline; independent of Phases 8-10)
**Requirements**: REC-01, REC-02, REC-03, REC-04, EQC-01, EQC-02, EQC-03
**Success Criteria** (what must be TRUE):
  1. Operator sees system RAM usage during recording with warnings at 85% and critical alerts at 95%
  2. Frame drops are reported to the operator in real-time (not discovered after episode ends)
  3. If the robot is stationary for more than 1 second during recording, operator sees a frozen-detection warning overlay
  4. After episode finishes, operator sees a color-coded quality badge (green/yellow/red) based on smoothness score
  5. Episodes shorter than the configured threshold prompt the operator to discard
**Plans**: TBD

#### Phase 12: Server-Side QC Analysis
**Goal**: Manager dashboard shows automated quality analysis for uploaded episodes using hardware-calibrated metrics
**Depends on**: Phase 11 (edge-side QC provides smoothness score infrastructure; server-side needs real hardware recordings for threshold calibration)
**Requirements**: SQC-01, SQC-02, SQC-03, SQC-04
**Success Criteria** (what must be TRUE):
  1. QC pipeline computes jerk-based smoothness score with Savitzky-Golay filtering for every uploaded episode
  2. Per-joint anomaly detection flags velocity spikes (MAD-based z-score > 3.5) and surfaces them in QC review
  3. "Did nothing" episodes are automatically flagged when action path length is below threshold
  4. Collections with 5+ episodes show cross-episode consistency scores (duration, action range, jerk profile similarity)
**Plans**: TBD

</details>

### v1.1 Eval Phases (Active)

### Phase 13: Control Mode Infrastructure
**Goal**: Robot control supports clean switching between teleop and policy modes with E-stop working in both, so VLA inference can safely drive the robot
**Depends on**: Nothing (first phase of v1.1 eval; builds on existing control_node and IPC protocol)
**Requirements**: CTL-01, CTL-02, CTL-03, CTL-04, VLA-03
**Success Criteria** (what must be TRUE):
  1. Operator can switch between teleop and policy control modes via UI button or keyboard shortcut, with no gap or oscillation during the transition
  2. E-stop immediately halts robot motion regardless of whether teleop or policy is the active control source
  3. Mode switch between teleop and policy is atomic — transition completes within one control cycle with no gap in follower control
  4. Action chunk player expands 5Hz VLA action chunks to 60Hz follower commands, holding the last action when the chunk queue is exhausted
  5. DummyVla node produces deterministic sinusoidal actions for testing the mux without a real model or GPU
**Plans:** 4 plans
Plans:
- [ ] 13-01-PLAN.md -- IPC protocol extension (Python + Rust + TypeScript types)
- [ ] 13-02-PLAN.md -- Action chunk player, teleop controller mux, E-stop propagation
- [ ] 13-03-PLAN.md -- DummyVla node and eval test dataflow
- [ ] 13-04-PLAN.md -- Station UI (mode badge, keyboard shortcut, store, Tauri command)

### Phase 14: GPU Detection & Model Checkpoint Delivery
**Goal**: Station knows its GPU capabilities, managers can register models, and stations download and cache model checkpoints before operators attempt inference
**Depends on**: Nothing (independent of Phase 13; can be built in parallel)
**Requirements**: GPU-01, GPU-02, GPU-03, GPU-04, MDL-01, MDL-02, MDL-03, MDL-04, MDL-05
**Success Criteria** (what must be TRUE):
  1. Station detects NVIDIA GPU on startup and reports vendor, model, VRAM, and CUDA version in the station info panel and heartbeat to API
  2. Eval features (model loading, trial controls) are hidden on stations without a capable GPU
  3. Manager can register a model in the webapp with checkpoint location (MinIO path or HuggingFace repo_id), and model appears in the registry
  4. Station downloads a model checkpoint (from MinIO or HuggingFace Hub) to local cache, with progress feedback visible to the operator (download %, not a frozen UI)
  5. Model compatibility check prevents loading a model that requires more VRAM than the station has available, showing a clear error message
**Plans:** 7 plans
Plans:
- [ ] 14-01-PLAN.md -- API Model schema extension, migration, enhanced CRUD, VRAM gating
- [ ] 14-02-PLAN.md -- Station GPU detection (nvml-wrapper), heartbeat GPU integration
- [ ] 14-03-PLAN.md -- Station model download + cache (MinIO + HuggingFace Hub)
- [ ] 14-04-PLAN.md -- Station UI: GPU info panel + model download modal
- [ ] 14-05-PLAN.md -- Webapp Models page + registration form
- [ ] 14-06-PLAN.md -- Webapp GPU gating + station detail GPU display
- [ ] 14-07-PLAN.md -- UAT gap closure: empty state icon fix + form validation polish

### Phase 15: VLA Inference Node (LeRobot-Native)
**Goal**: A VLA model can load on the station GPU, receive camera frames and robot state, and produce valid action commands through the control mux to drive the robot
**Depends on**: Phase 13 (control mux routes policy actions to followers), Phase 14 (GPU detection gates model loading, checkpoints cached locally)
**Requirements**: VLA-01, VLA-02, VLA-04, VLA-05
**Success Criteria** (what must be TRUE):
  1. LeRobot inference Dora operator loads any LeRobot-compatible policy (SmolVLA, ACT, PI0, GR00T, etc.) via `PreTrainedPolicy.from_pretrained()`, receives camera frames + robot state, and outputs action chunks that reach the followers via the control mux
  2. The inference node works with any LeRobot policy type without code changes — model-specific preprocessing is handled by LeRobot's `make_pre_post_processors()` factory
  3. Inference operator reports latency metrics (ms per chunk, actions/sec) via IPC status broadcasts visible in the station UI
  4. Model loading failures (VRAM exhaustion, corrupt checkpoint, incompatible architecture) show a clear error message to the operator instead of crashing the dataflow
**Plans:** 3 plans
Plans:
- [ ] 15-01-PLAN.md -- LeRobot inference Dora operator (wraps PreTrainedPolicy, lazy loading, E-stop, action clamping, metrics, dummy mode)
- [ ] 15-02-PLAN.md -- Control flow integration (load_model IPC, control_node routing, dataflow YAMLs)
- [ ] 15-03-PLAN.md -- Station UI inference metrics panel (latency, GPU utilization, loading stages)

### Phase 16: Eval Trial Workflow
**Goal**: Operator can run a complete eval trial -- policy drives the robot, operator evaluates the outcome against task-specific success conditions, and the trial is recorded with video evidence
**Depends on**: Phase 15 (VLA inference produces actions), Phase 14 (model loaded on station)
**Requirements**: EVAL-01, EVAL-02, EVAL-03, EVAL-04, EVAL-05, EVAL-06, EVAL-07, RBR-01, RBR-02, RBR-03, RBR-04, RBR-05
**Success Criteria** (what must be TRUE):
  1. Operator selects a model_eval task, confirms the loaded model, and starts a trial -- system begins recording, switches to policy mode, and the robot moves autonomously
  2. Trial ends when operator clicks End Trial, hits e-stop, trial times out, or policy errors -- each path correctly terminates recording and returns to teleop mode
  3. After trial ends, operator sees a conditions form with task-specific success conditions (binary, categorical, numeric). Result (success/failure) and progress (0.0–1.0) auto-derived from required conditions. Free-text notes available.
  4. Trial video (all cameras) is recorded via existing streaming encoder, uploaded to MinIO, and viewable in the dashboard proxy video viewer
  5. Configurable per-task trial timeout displays a countdown in the station UI and auto-terminates the trial as failure on expiry
**Plans:** 4/4 plans complete
Plans:
- [ ] 16-01-PLAN.md -- API schema extensions, Rust/TS types, Tauri trial commands, taskStore eval wiring
- [ ] 16-02-PLAN.md -- Trial state machine (trialStore), countdown timer, keyboard shortcut integration
- [ ] 16-03-PLAN.md -- TrialView UI (trial controls, amber visual treatment, routing)
- [ ] 16-04-PLAN.md -- Conditions scoring form (binary/categorical/numeric inputs, auto-derived result, submit flow)

### Phase 17: Dashboard Integration
**Goal**: Managers and clients can register models, view trial results with video evidence, export data for reporting, and create eval tasks with success condition configurations
**Depends on**: Phase 16 (trials produce data to display), Phase 14 (model registration API exists)
**Requirements**: REG-01, REG-02, REG-03, TRL-01, TRL-02, TRL-03, WIZ-01, WIZ-02, WIZ-03
**Success Criteria** (what must be TRUE):
  1. Model list page shows all registered models with name, version, type, min VRAM, and creation date; model detail page shows config, checkpoint location, and associated trials
  2. Trial list page supports filtering by collection, model, station, result, and date range; trial detail page shows result, condition responses, progress, duration, interventions, operator notes, and embedded video playback
  3. Batch CSV export downloads trial results (all condition responses, metadata, and operator notes) for client reporting
  4. Task wizard shows model_eval-specific steps when creating a model_eval task: model selection, success condition builder (with templates), trial timeout, and target trial count
**Plans**: TBD

### Phase 18: Eval Analytics & Inference Monitoring
**Goal**: Managers see actionable analytics across eval trials (success trends, stage completion funnels, failure mode distributions, intervention patterns) and operators see real-time inference performance during policy execution
**Depends on**: Phase 17 (dashboard pages exist to host analytics), Phase 16 (trials produce metrics data)
**Requirements**: ANL-01, ANL-02, ANL-03, ANL-04
**Success Criteria** (what must be TRUE):
  1. Eval dashboard displays success rate by model as a bar chart, allowing managers to compare model performance at a glance
  2. Stage completion funnel shows pass rate per sub-task stage across trials. Failure mode distribution displayed as aggregated charts per model or collection
  3. Intervention rate and duration distribution per model/collection are visible, helping identify models that require frequent operator rescue
  4. Station UI displays real-time inference latency (ms per chunk) and GPU utilization during policy execution, so operators can distinguish policy problems from performance problems
**Plans**: TBD

## Progress

**Execution Order:**
v1.1 Eval phases execute: 13 -> 14 -> 15 -> 16 -> 17 -> 18
Note: Phase 14 has no dependency on Phase 13 and can be developed in parallel.
v1.2 Hardware phases: 8+9 complete (ported from monolith 2026-02-27), 10-12 on hold until v1.1 completes.
Internal refactoring phases (01-02) can run independently of milestone phases.

| Phase | Milestone | Plans Complete | Status | Completed |
|-------|-----------|----------------|--------|-----------|
| 02. Repository Layer | 4/4 | Complete   | 2026-02-21 | - |
| 8. Hardware Discovery | v1.2 | Ported | ✓ Complete (port) | 2026-02-27 |
| 9. Dataflow & Lifecycle | v1.2 | Ported | ✓ Complete (port) | 2026-02-27 |
| 10. Joint Calibration | v1.2 | 0/TBD | On hold | - |
| 11. Recording & Edge QC | v1.2 | 0/TBD | On hold | - |
| 12. Server-Side QC | v1.2 | 0/TBD | On hold | - |
| 13. Control Mode Infrastructure | v1.1 | 0/4 | Planning complete | - |
| 14. GPU Detection & Model Delivery | v1.1 | 7/7 | ✓ Complete | 2026-02-15 |
| 15. VLA Inference (LeRobot) | v1.1 | 0/3 | Planning complete | - |
| 16. Eval Trial Workflow | v1.1 | Complete    | 2026-02-18 | - |
| 17. Dashboard Integration | v1.1 | 0/TBD | Not started | - |
| 18. Eval Analytics & Monitoring | v1.1 | 0/TBD | Not started | - |
