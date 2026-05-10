# Requirements: Teleop Manager v1.1 Model Evaluation Pipeline

**Defined:** 2026-02-13
**Core Value:** Clients can upload VLA checkpoints and have operators run autonomous evaluation trials with task-specific success conditions and auto-derived results, receiving structured results with video evidence.

## v1.1 Requirements

Requirements for Model Evaluation Pipeline milestone. Each maps to roadmap phases.

### VLA Inference

- [ ] **VLA-01**: Station runs a VLA inference Dora operator that loads a model checkpoint, receives camera frames + robot state, and outputs action commands
- [ ] **VLA-02**: Inference operator wraps LeRobot's PreTrainedPolicy interface — supports any LeRobot-compatible policy (SmolVLA, ACT, PI0, GR00T, Diffusion, etc.) without code changes. Dummy mode for testing without GPU/LeRobot deps.
- [ ] **VLA-03**: Action chunk expansion converts VLA output (5Hz, N-step chunks) to robot control rate (60Hz) via hold-last replay
- [ ] **VLA-04**: Inference operator reports latency metrics (ms per chunk, actions/sec) via IPC status broadcasts
- [ ] **VLA-05**: Inference operator handles model loading failures gracefully (VRAM exhaustion, corrupt checkpoint, incompatible architecture) with user-visible error messages

### Control Mode

- [ ] **CTL-01**: Control node supports mode switching between teleop (leader arm drives follower) and policy (VLA drives follower) via IPC command
- [ ] **CTL-02**: Mode switching is atomic — no gap where neither teleop nor policy controls the robot
- [ ] **CTL-03**: E-stop immediately halts policy execution and engages safe position, regardless of control mode
- [ ] **CTL-04**: Operator can take over mid-trial (switch from policy to teleop) at any time via button or keyboard shortcut

### GPU Detection

- [ ] **GPU-01**: Station detects NVIDIA GPU(s) on startup — vendor, model, VRAM total, CUDA version
- [ ] **GPU-02**: GPU info reported to API via heartbeat and displayed in station info panel
- [ ] **GPU-03**: Model compatibility check compares Model.min_vram_mb against station VRAM before allowing model load
- [ ] **GPU-04**: Eval features hidden/disabled on stations without a capable GPU

### Model Delivery

- [ ] **MDL-01**: Manager can register a model via webapp with name, version, model_type, checkpoint location, config, and min VRAM
- [ ] **MDL-02**: Client can upload model checkpoint files to MinIO (models/ bucket prefix), manager registers checkpoint_path pointing to MinIO location
- [ ] **MDL-03**: System can pull model checkpoints from HuggingFace Hub given a repo_id and optional revision
- [ ] **MDL-04**: Station downloads and caches model checkpoints locally before loading to GPU
- [ ] **MDL-05**: Model loading shows progress feedback to operator (download %, GPU load status) — not a frozen UI during 30-60s loads

### Eval Trial Workflow

- [ ] **EVAL-01**: Operator selects a model_eval task, loaded model, and starts a trial — system creates Trial record and begins video recording
- [ ] **EVAL-02**: Policy drives robot autonomously while operator monitors camera feeds and inference stats
- [ ] **EVAL-03**: Trial ends on: operator judgment (success/failure/partial), timeout, operator e-stop, or policy error
- [ ] **EVAL-04**: Each intervention (e-stop or manual takeover) is timestamped and logged to Trial.intervention_events
- [ ] **EVAL-05**: Trial video is recorded using existing streaming encoder infrastructure (all cameras)
- [ ] **EVAL-06**: Trial video is uploaded to MinIO and viewable in dashboard via proxy video viewer
- [ ] **EVAL-07**: Configurable per-task trial timeout with countdown visible in station UI — auto-terminates and records as failure on expiry

### Success Conditions & Scoring

- [ ] **RBR-01**: Manager defines ordered success conditions per model_eval task — each is binary (yes/no), categorical (pick from options), or numeric (value with min/max). Binary conditions marked `required_for_success` form ordered sub-task stages.
- [ ] **RBR-02**: Task wizard provides condition templates (pick-and-place, insertion, wiping, pouring, assembly) as starting points. Manager can customize conditions or build from scratch.
- [ ] **RBR-03**: Station UI renders condition form after trial ends — binary toggles, categorical dropdowns, numeric inputs. Trial result (success/failure) and progress (0.0–1.0) auto-derived from required conditions. No subjective judgment prompt.
- [ ] **RBR-04**: Condition responses stored in Trial.metrics JSONB. API auto-sets Trial.result (all required pass → success, else failure) and Trial.progress (stages_passed / stages_total) when metrics contain condition data.
- [ ] **RBR-05**: Operator can add free-text notes per trial

### Webapp Model Registry

- [ ] **REG-01**: Model list page showing all registered models with name, version, type, min VRAM, creation date
- [ ] **REG-02**: Model detail page showing config, checkpoint location, associated trials, creation metadata
- [ ] **REG-03**: Model registration form accessible from model list page

### Webapp Trial Management

- [ ] **TRL-01**: Trial list page with filters by collection, model, station, result, and date range
- [ ] **TRL-02**: Trial detail page showing result, condition responses, progress, stage funnel, duration, intervention count/events, operator notes, video playback
- [ ] **TRL-03**: Batch CSV export of trial results for client reporting

### Eval Task Wizard

- [ ] **WIZ-01**: Task wizard shows model_eval-specific steps when task type is model_eval: model selection, success condition builder (with templates), trial timeout, target trials
- [ ] **WIZ-02**: Rubric builder allows toggling standard dimensions and adding custom dimensions with name, description, and scoring type
- [ ] **WIZ-03**: Target trials count tracked on collection (TaskCollection.target_trials / completed_trials)

### Eval Analytics

- [ ] **ANL-01**: Success rate by model displayed as bar chart on eval dashboard
- [ ] **ANL-02**: Stage completion funnel (pass rate per sub-task stage) and failure mode distributions displayed as aggregated charts per model or collection
- [ ] **ANL-03**: Intervention rate and duration distribution per model/collection
- [ ] **ANL-04**: Real-time inference latency display in station UI during policy execution (ms per chunk, GPU utilization)

## Future Requirements

Deferred to later milestones. Tracked but not in current roadmap.

### DAgger Workflow

- **DAG-01**: Robot-gated intervention with uncertainty estimation
- **DAG-02**: Uncertainty estimator operator with novelty/risk scoring
- **DAG-03**: Extended parquet schema with control_source, intervention_id, novelty/risk scores
- **DAG-04**: DAgger-specific station UI with intervention timeline and uncertainty gauges

### Advanced Eval

- **AEVAL-01**: Automated success detection via VLM classifiers
- **AEVAL-02**: Stagewise progress tracking with funnel visualization
- **AEVAL-03**: Multi-model head-to-head comparison with statistical significance
- **AEVAL-04**: PDF evaluation report export with charts
- **AEVAL-05**: Trial video annotation with timestamped notes
- **AEVAL-06**: Model version lineage tracking
- **AEVAL-07**: Operator scoring consistency tracking (inter-rater agreement)

## Out of Scope

Explicitly excluded. Documented to prevent scope creep.

| Feature | Reason |
|---------|--------|
| Automated success detection (ML-based) | Requires per-task labeled datasets and ML training infrastructure — manual judging sufficient for v1.1 |
| Simulation-based pre-screening | Our value proposition is real robot evaluation, not simulation approximations |
| DAgger / online learning during eval | Next milestone; mixing eval and learning contaminates evaluation results |
| Real-time automated smoothness scoring | Competes for CPU/GPU with inference; condition-based scoring sufficient |
| Autonomous scene reset | Per-task reset policy development is significant ML effort; operators reset manually |
| VLM-assisted failure categorization | Research contribution, not production feature; structured dropdown sufficient |
| Remote inference server | Adds latency and deployment complexity; local GPU inference for v1.1 |
| Model training or fine-tuning | Clients train their own models, we only evaluate |
| Statistical power analysis | Over-engineering for 20-50 trial evaluations; show confidence intervals instead |

## Traceability

Which phases cover which requirements. Updated during roadmap creation.

| Requirement | Phase | Status |
|-------------|-------|--------|
| VLA-01 | Phase 15 | Pending |
| VLA-02 | Phase 15 | Pending |
| VLA-03 | Phase 13 | Pending |
| VLA-04 | Phase 15 | Pending |
| VLA-05 | Phase 15 | Pending |
| CTL-01 | Phase 13 | Pending |
| CTL-02 | Phase 13 | Pending |
| CTL-03 | Phase 13 | Pending |
| CTL-04 | Phase 13 | Pending |
| GPU-01 | Phase 14 | Pending |
| GPU-02 | Phase 14 | Pending |
| GPU-03 | Phase 14 | Pending |
| GPU-04 | Phase 14 | Pending |
| MDL-01 | Phase 14 | Pending |
| MDL-02 | Phase 14 | Pending |
| MDL-03 | Phase 14 | Pending |
| MDL-04 | Phase 14 | Pending |
| MDL-05 | Phase 14 | Pending |
| EVAL-01 | Phase 16 | Pending |
| EVAL-02 | Phase 16 | Pending |
| EVAL-03 | Phase 16 | Pending |
| EVAL-04 | Phase 16 | Pending |
| EVAL-05 | Phase 16 | Pending |
| EVAL-06 | Phase 16 | Pending |
| EVAL-07 | Phase 16 | Pending |
| RBR-01 | Phase 16 | Pending |
| RBR-02 | Phase 16 | Pending |
| RBR-03 | Phase 16 | Pending |
| RBR-04 | Phase 16 | Pending |
| RBR-05 | Phase 16 | Pending |
| REG-01 | Phase 17 | Pending |
| REG-02 | Phase 17 | Pending |
| REG-03 | Phase 17 | Pending |
| TRL-01 | Phase 17 | Pending |
| TRL-02 | Phase 17 | Pending |
| TRL-03 | Phase 17 | Pending |
| WIZ-01 | Phase 17 | Pending |
| WIZ-02 | Phase 17 | Pending |
| WIZ-03 | Phase 17 | Pending |
| ANL-01 | Phase 18 | Pending |
| ANL-02 | Phase 18 | Pending |
| ANL-03 | Phase 18 | Pending |
| ANL-04 | Phase 18 | Pending |

**Coverage:**
- v1.1 requirements: 43 total
- Mapped to phases: 43
- Unmapped: 0

---
*Requirements defined: 2026-02-13*
*Last updated: 2026-02-13 after roadmap creation (all 43 requirements mapped to Phases 13-18)*
