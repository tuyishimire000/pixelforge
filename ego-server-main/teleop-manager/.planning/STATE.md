# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-02-13)

**Core value:** Clients can upload VLA checkpoints and have operators run autonomous evaluation trials with standardized + custom rubric scoring, receiving structured results with video evidence.
**Current focus:** Station port complete (Phases 8+9 delivered via monolith port). Hardware discovery, Dora lifecycle, and all station UI ported to verlet-server.

## Current Position

Phase: 09 of 18 (Dataflow & Lifecycle — ported)
Plan: N/A (delivered via monolith port, not plan-by-plan)
Status: Phases 8+9 Complete (ported from monolith)
Last activity: 2026-02-27 — Ported Station Tauri app from monolith to verlet-server (hardware/, dora_lifecycle/, 21 commands, 8 components, 2 stores, path adjustments for verlet-server layout)

Progress: [#################] ~92% (22/~24 v1.1 plans) | Phase 02: 4/4 plans

## Performance Metrics

**Velocity:**
- Total plans completed: 23 (22 v1.1 + 1 internal)
- Average duration: 5min
- Total execution time: 109min

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| 02 | 4/4 | 50min | 13min |
| 13 | 4/4 | 11min | 3min |
| 14 | 7/7 | 21min | 3min |
| 15 | 3/3 | 11min | 4min |
| 16 | 4/4 | 16min | 4min |

## Accumulated Context

### Decisions

Decisions are logged in PROJECT.md Key Decisions table.
Recent decisions affecting current work:

- v1.1: Model eval before hardware — clients need eval capability now, GPUs available
- v1.1: LeRobot-native inference — use PreTrainedPolicy directly, no custom adapter framework (supports SmolVLA, ACT, PI0, GR00T, etc.)
- v1.1: Dual model delivery — S3/MinIO upload + HuggingFace Hub pull
- v1.1: Control mux in control_node — single point of truth for mode switching (not separate mux_node)
- v1.1: SmolVLA first test target — simplest, smallest LeRobot policy to validate inference pipeline
- 13-01: control_mode is a string not an enum — allows future mode additions without protocol version bump
- 13-01: set_control_mode requires lease — prevents unauthorized mode switching
- 13-01: ControlModeChangedBroadcast includes reason field for audit trail
- 13-02: ActionChunkPlayer uses hold-last replay (not interpolation) for simplicity
- 13-02: Mode switch clears action queue in both directions for clean slate
- 13-02: Servo relax delay 1.5s after E-stop before relaxing servos
- 13-02: POLICY_MAX_VELOCITY defaults to 0 (disabled) -- per-model safety via env
- 13-03: DummyVla uses math.sin not numpy -- simpler for 5Hz generation
- 13-03: test_full_stack.yaml kept without policy_actions -- Dora requires source nodes for wired inputs
- 14-01: Soft-delete for models (is_active=False) instead of hard delete
- 14-01: VRAM gating returns 422 with specific station/model names and VRAM amounts
- 14-01: for-station endpoint excludes all VRAM-requiring models when station has no GPU
- 14-01: Heartbeat GPU persistence is additive -- only updates when gpu_status.static is present
- 14-02: NVML init fresh per get_live_stats() call -- cheap at 5s, avoids lifetime issues
- 14-02: GPU detection synchronous in setup() before heartbeat -- prevents null gpu_status in early beats
- 14-02: gpu_static_sent resets on connectivity restore for API re-sync
- 14-04: GPU panel uses custom div bars (not shadcn Progress) to match disk-usage pattern and allow color coding
- 14-04: useGpuInfo hook enabled param gates polling -- no unnecessary NVML calls when panel hidden
- 14-04: Download modal prevents all radix Dialog dismiss events for blocking behavior
- 14-04: No auto-retry on download failure -- manual retry button per user decision
- 14-05: Model registration as Dialog form (not wizard, not page) -- consistent with codebase UX
- 14-05: Brain icon for Models sidebar nav -- semantically appropriate for ML models
- 14-05: Deactivate only on detail page, not list rows -- prevents accidental deactivation
- 14-06: Badge variant=chip (not outline) since design system has pill/inline/chip only
- 14-06: GPU name shortened by stripping NVIDIA/GeForce prefixes for compact inline display
- 14-03: S3 download uses ByteStream::next() for per-MB streaming with tokio::select! cancellation
- 14-03: HuggingFace download shells out to huggingface-cli subprocess (not library)
- 14-03: SHA-256 hashes largest .safetensors/.bin file for directory checkpoints
- 14-03: Single active_download CancellationToken prevents concurrent downloads
- 14-03: Disk space pre-check requires 2x checkpoint_size_bytes (research pitfall #4)
- 14-07: Dialog description uses "Fields marked with *" pattern for required field communication
- 15-01: Single file with three modes instead of adapter framework -- LeRobot IS the adapter layer
- 15-01: Camera-triggered inference (not timer-paced) -- ActionChunkPlayer handles timing
- 15-01: predict_action_chunk() for full chunks, not select_action() -- avoids double-queuing
- 15-01: Lazy imports of torch/lerobot inside load_model handler -- dummy mode works without ML deps
- 15-02: inference field as Option<serde_json::Value> -- dynamic schema passthrough avoids dedicated Rust struct
- 15-02: reset_policy does NOT require lease -- technical cleanup, not user-facing action
- 15-02: vla_estop handled identically to teleop_control via tuple match -- avoids code duplication
- 15-02: Replaced dummy_vla with lerobot_inference dummy mode in test_eval.yaml -- single inference pipeline
- 15-03: Individual zustand selectors in ActiveView sub-component -- minimizes re-renders for 5Hz inference updates
- 15-03: Panel self-hides on loadingStage=unloaded AND !modelLoaded -- prevents clutter in teleop-only workflow
- 15-03: Loading stages use progress dots (not bar) -- cannot determine percentage for sequential stages
- 15-03: Custom div bars for GPU/VRAM (not shadcn Progress) matching gpu-info-panel pattern
- 16-01: TaskContext.task_type defaults to data_collection via serde default function -- backward compatible
- 16-01: Trial commands use dedicated ApiClient methods (not exposed private helpers)
- 16-01: Station_id extraction for trial creation follows finalize_episode auth state pattern
- 16-02: subscribeWithSelector middleware added to doraStore for cross-store selector subscriptions
- 16-02: Cross-store subscription unsubscribe functions stored as module-level variables (not state)
- 16-02: initTrialSubscriptions() exported as named function for consumer-controlled lifecycle
- 16-03: TrialView sidebar uses sub-components per phase to isolate hooks and minimize re-renders
- 16-03: Routing conditional after hooks in TaskRecordingView to satisfy React rules of hooks
- 16-03: Scoring phase placeholder for Plan 04 to replace with ScoringPage
- 16-04: ScoringPage replaces entire TrialView layout (not sidebar overlay) for distraction-free scoring
- 16-04: Scoring form state in local useState (not trialStore) -- transient form data, not lifecycle state
- 16-04: Video playback via convertFileSrc from @tauri-apps/api/core for local file access
- 16-04: Badge variant=chip for termination context (consistent with design system)
- 02-01: Import models from core.models.X (not api.models.X) in repositories -- core/ package consistency
- 02-01: Complex query stubs (get_stats, list_for_station, get_health_summary) raise NotImplementedError until router migration
- 02-02: Complex dashboard aggregation queries moved verbatim into repository methods (not decomposed into simpler calls)
- 02-02: Activity feed uses purpose-built list_recent methods to avoid loading entire tables
- 02-02: CollectionOperatorRepo.is_assigned replaces inline junction table queries for operator-collection verification
- 02-03: Complex multi-join aggregation queries kept as single repo methods to preserve single-query performance
- 02-03: Savepoint pattern preserved in sync.py -- repo calls inside db.begin_nested() blocks
- 02-03: Service layer delegates DB queries to repos, keeps domain logic (z-score math, QC analysis) local
- 02-03: EpisodeRepo.list_completed_with_uploads accepts qc_filter for dataset aggregation query
- 02-04: Multi-entity queue joins (4-way) kept as single repo methods to preserve join performance
- 02-04: Annotator stats queries as individual repo methods per annotator matching original N+1 pattern
- 02-04: WebSocket station polling uses generic StationRepo.list -- simple full-table scan matches original
- 02-04: Invitation pending-unexpired check combines expiry + accepted_at in single query

### Pending Todos

2 pending todo(s) — see .planning/todos/pending/

### Blockers/Concerns

- Control mux modifies 60Hz hot path — test thoroughly with DummyVla before real models
- E-stop must propagate to VLA inference node, not just teleop_controller
- PI0/PI0.5 are native LeRobot policies (no separate server needed) — but large VRAM requirements may limit station compatibility

## Session Continuity

Last session: 2026-02-27
Stopped at: Ported Station (Phases 8+9) from monolith to verlet-server. All 10 steps complete. cargo check passes, bun build passes (7 pre-existing Badge variant warnings only).
Resume file: None
