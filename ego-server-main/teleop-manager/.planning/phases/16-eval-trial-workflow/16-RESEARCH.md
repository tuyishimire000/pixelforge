# Phase 16: Eval Trial Workflow - Research

**Researched:** 2026-02-18
**Domain:** Station-side eval trial lifecycle, rubric scoring UX, video capture integration
**Confidence:** HIGH

## Summary

Phase 16 builds on top of a well-established infrastructure. The codebase already has: (1) a `Trial` model with full CRUD API endpoints, (2) a `Task.task_type = "model_eval"` enum value, (3) `Task.eval_criteria` JSONB field for custom rubric dimensions, (4) `TaskCollection.target_trials` / `completed_trials` columns, (5) complete control mode switching (`teleop` / `policy`) via IPC, (6) model load/unload via the inference node, (7) streaming video recording via the Rust recorder, (8) S3 upload and presigned URL generation for video playback, and (9) a full task selection and recording lifecycle in the station UI.

The trial workflow is essentially a **higher-level orchestration** of existing primitives. "Start Trial" wraps: create Trial record via API, start recording, switch to policy mode. "End Trial" wraps: stop recording, switch back to teleop, prompt for judgment. The primary new code is the trial state machine in the station (React + Zustand + Rust), the scoring form UI, the countdown timer, and the visual treatment of "trial active" mode.

**Primary recommendation:** Build a `trialStore.ts` Zustand store that orchestrates the trial lifecycle by composing existing `doraStore` and `taskStore` actions. The trial state machine lives primarily in the frontend -- the Rust backend needs minimal changes (new Tauri commands for trial API CRUD, TaskContext extension). The scoring form is a new full-page React component.

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- One-click start: "Start Trial" immediately begins recording and switches to policy mode. No confirmation dialog.
- "Start Trial" replaces "Start Recording" when a model_eval task is active. Same button position, different label and behavior.
- Trials are numbered within a task. Operator sees "Trial 3 of 10" (if target count set) or "Trial 3".
- Auto-switch to policy mode on start. Operator positions the robot before hitting start, not after.
- Camera feeds remain visible with inference metrics overlay (latency ms, actions/sec from Phase 15 panel) plus prominent countdown timer.
- Countdown timer is large and prominent, visible at a glance. Color-coded: green -> yellow -> red as time runs low.
- E-stop only during trials. No mid-trial intervention (no teleop nudge and re-engage). Clean separation between policy and human control.
- Colored border or background tint distinguishes trial mode from normal teleop. Operator should never forget they're in autonomous eval mode.
- "End Trial" button stops the robot and recording. Then a judgment prompt appears (Success / Partial / Failure) before moving to scoring.
- E-stop during trial: robot stops, recording stops, but judgment prompt still appears. E-stop may be precautionary, not necessarily a failure.
- Timeout expiry: auto-marked as failure. Robot stops, recording stops, operator goes to scoring form to gauge the attempt.
- Policy error (model crash, inference failure): auto-fail with clear error message shown to operator, then scoring form.
- 1-5 Likert scale for all rubric dimensions (completion, progress, smoothness, speed, safety + custom dimensions).
- Full-page scoring view after trial ends. Clean focus on evaluation, no distractions.
- Scoring is mandatory before starting the next trial. Ensures every trial has evaluation data.
- Embedded video replay on the scoring page. Operator can scrub through the trial recording before scoring.
- Free-text notes field for operator observations.

### Claude's Discretion
- Exact visual treatment of the trial-active border/tint (color, opacity, animation)
- Countdown timer placement and typography
- Scoring form layout and component choices
- Video player implementation on scoring page (reuse existing video infrastructure)
- Judgment prompt design (modal, inline, etc.)
- Trial state machine implementation details

### Deferred Ideas (OUT OF SCOPE)
None -- discussion stayed within phase scope
</user_constraints>

## Existing Infrastructure

### 1. Trial Model & API (Complete CRUD Exists)

**Database model** (`api/models/trial.py`):
```python
class Trial(Base):
    __tablename__ = "trials"
    id: str (PK, UUID)
    collection_id: str (FK task_collections.id)
    episode_id: str (FK episodes.id)       # Links trial to its recorded episode
    station_id: str (FK stations.id)
    operator_id: str (FK users.id)
    model_id: str (FK models.id)
    trial_index: int                        # Trial number within collection
    result: enum("success", "failure", "partial", "error")
    duration_secs: float
    metrics: JSONB                          # Rubric scores (RBR-04)
    intervention_count: int
    intervention_events: JSONB              # Timestamped events (EVAL-04)
    notes: text                             # Free-text notes (RBR-05)
    created_at, updated_at
```

**API schemas** (`api/schemas/trial.py`):
- `TrialCreate`: collection_id, episode_id, station_id, model_id, trial_index, result, duration_secs, metrics, notes
- `TrialUpdate`: result, duration_secs, metrics, intervention_count, intervention_events, notes
- `TrialResponse`: all fields including operator_id (auto-set from auth)

**API endpoints** (`api/routers/trials.py`):
- `GET /api/v1/trials?collection_id=X` -- list trials with optional collection filter
- `POST /api/v1/trials` -- create trial (auto-sets `operator_id` from authenticated user)
- `GET /api/v1/trials/{trial_id}` -- get single trial
- `PATCH /api/v1/trials/{trial_id}` -- update trial (metrics, result, notes, interventions)

**What's missing in Tauri**: No trial types or methods in `station/src-tauri/src/api_client/`. Need to add:
- `TrialCreate`, `TrialUpdate`, `TrialResponse` structs in `api_client/models.rs`
- `create_trial()`, `update_trial()`, `list_trials()` methods in `api_client/client.rs`
- `create_trial`, `update_trial`, `list_trials` Tauri commands in `commands.rs`

### 2. Task Model (model_eval Support Exists)

**Task.task_type** includes `"model_eval"` in the enum (both DB migration and SQLAlchemy model, line 20 of `task.py`).

**Task.eval_criteria** is a JSONB field (line 30 of `task.py`) -- designed for storing custom rubric dimensions. Currently unused but available in the DB.

**Task.model_id** is a FK to `models.id` (line 28 of `task.py`) -- associates a task with a specific model for evaluation.

**TaskCollection** columns (verified in `collection.py` lines 32-33):
- `target_trials: Mapped[int | None]` -- how many trials to run
- `completed_trials: Mapped[int | None]` -- how many completed

**What's missing**:
- `eval_criteria` not exposed in `TaskCreate` / `TaskUpdate` / `TaskResponse` schemas (`api/schemas/task.py`) -- needs adding
- Rust `TaskResponse` in `api_client/models.rs` lacks `task_type`, `eval_criteria`, `model_id` -- needs extension
- TypeScript `TaskResponse` in `lib/tauri.ts` already has `task_type` but lacks `eval_criteria` and `model_id`
- `TaskContext` struct in `task_context.rs` lacks `task_type` entirely

### 3. Control Mode Switching (Complete)

**Control node** (`dora/operators/python/control_node.py`):
- `set_control_mode` command handler (lines 569-590): validates mode, forwards to teleop_controller, broadcasts `control_mode_changed`
- E-stop handler (lines 555-567): sends emergency_stop to teleop_controller, resets `control_mode` to "teleop", broadcasts `control_mode_changed` with `reason: "estop"`
- Status broadcasts include `control_mode` and `model_loaded` fields (lines 801-812)

**Tauri commands** (`commands.rs`):
- `set_control_mode(mode)` (lines 920-945): sends IPC, waits for ack with timeout
- `emergency_stop()` (lines 1014-1037): never fails, immediately updates local teleop state

**Frontend** (`doraStore.ts`):
- `setControlMode(mode)` (lines 370-379): optimistic update + IPC
- `emergencyStop()` (lines 360-368): direct command path, swallows errors
- `controlMode` and `modelLoaded` tracked from status broadcasts (lines 258-259)

### 4. Inference Node (Complete)

**lerobot_inference_node.py**:
- Three modes: dummy, custom, lerobot
- `load_model` / `unload_model` / `reset_policy` commands via `vla_control` input
- Sends `inference_status` with: `inference_ms`, `chunk_size`, `actions_per_sec`, `loading_stage`, `model_loaded`, `error_message`, GPU metrics
- **On inference failure**: sends `emergency_stop` to `teleop_control` output AND sets `loading_stage: "error"` with `error_message` (lines 843-858 for lerobot mode, 763-779 for custom mode)
- `loading_stage` progression: `unloaded` -> `loading_weights` -> `loading_model` -> `moving_to_gpu` -> `warming_up` -> `ready`

**Error detection chain**: Inference fails -> node sends e-stop to teleop_controller -> control_node receives it and resets control_mode to "teleop" -> broadcasts `control_mode_changed(reason="estop")` AND `inference_status(loading_stage="error", error_message="...")`. The station receives both signals.

### 5. Video Recording Infrastructure (Complete)

**Recording flow**:
1. `start_recording` IPC command -> control_node forwards to recorder_node -> ffmpeg spawned per camera
2. During recording: JPEG frames piped to ffmpeg, produces fMP4 with `-movflags frag_keyframe+empty_moov`
3. `stop_recording` IPC command -> finalize (<2s), video files saved to `{dataset}/videos/chunk-000/observation.images.{cam}/episode_{index:06d}.mp4`
4. `finalize_episode` Tauri command -> creates Episode record in API, queues S3 upload

**Video file locations** (from MEMORY.md): `observation.images.{cam}/` directories (dot-separated, not nested).

**Video upload**: Handled by `s3_pusher.rs` background task via offline upload queue in SQLite.

**Video playback infrastructure**:
- `GET /api/v1/dataset-uploads/{upload_id}/presign?path=...` generates presigned S3 URLs (line 182 of `uploads.py`)
- `GET /api/v1/qc/{qc_id}/proxy-video-url` proxy video URL pattern (line 313 of `qc.py`)
- For LOCAL files: Tauri's `convertFileSrc()` from `@tauri-apps/api/core` converts local paths to `tauri://localhost/` URLs loadable in `<video>` elements

### 6. Station UI Patterns (Established)

**State management**: Zustand stores with primitive selectors for optimal re-renders.
- `doraStore.ts`: connection, lease, recording, teleop, inference state + actions
- `taskStore.ts`: collections, task context, episode tracking + lifecycle actions
- `cameraStore.ts`: camera frame buffer (separate store for 30fps performance)
- `authStore.ts`: auth state machine
- `uploadStore.ts`: upload queue monitoring

**Component patterns**:
- Cards with `CardHeader` / `CardContent` from shadcn/ui
- Badges with variant system (`inline`, `outline`, `highlight`)
- Full-page views: `TaskRecordingView` is the direct precedent for trial-active view (replaces home dashboard)
- `EStopButton`: fixed bottom-right, z-50, always visible overlay
- `InferenceMetricsPanel`: state-dependent rendering (loading/error/active/unloaded stages)
- `RecordingControls`: state machine driven (idle/recording/finalizing), conditional buttons

**Navigation** (from `App.tsx` lines 56-61): Single-page app with conditional rendering. When `taskContext !== null`, renders `TaskRecordingView` instead of home dashboard. This pattern extends naturally to trial mode:
```
if taskContext && task_type === "model_eval" -> TrialRecordingView
if taskContext && task_type !== "model_eval" -> TaskRecordingView (existing)
if !taskContext -> Home dashboard (existing)
```

**Keyboard shortcuts** (`useKeyboardShortcuts.ts`):
- Space: toggle recording (start/stop)
- Escape: discard recording
- Ctrl+E: toggle teleop
- Ctrl+M: toggle control mode (requires model loaded)
- F1: emergency stop (direct command path)

## Integration Points

### 1. Task Selection -> Trial Mode Detection

**Where**: `App.tsx` (OperatorDashboard component) and `taskStore.ts`

**How**: When `selectCollection` is called and the task's `task_type === "model_eval"`, the UI should route to the trial view. The `taskStore` already fetches `TaskResponse` per task_id into its `taskDetails` cache (lines 137-143 of `taskStore.ts`). The `task_type` field IS present on the API `TaskResponse` and in TypeScript (`lib/tauri.ts` line 264: `task_type: string`). However, the Rust `TaskResponse` struct in `api_client/models.rs` already has `task_type` (line 126), so this flows through.

**Current gap**: `TaskContext` in Rust (`task_context.rs`) does NOT include `task_type`. So the frontend must look up `task_type` from the `taskDetails` cache rather than from `taskContext`. Either: (a) extend `TaskContext` to include `task_type` (recommended), or (b) always use `taskDetails[taskContext.task_id].task_type` (works but fragile).

### 2. Trial Start -> Recording + Policy Mode

**Compound action sequence**:
1. Create Trial record via new Tauri command -> `POST /api/v1/trials`
2. Start recording via existing `doraStore.startRecording()` with episode_index
3. Switch to policy mode via existing `doraStore.setControlMode("policy")`
4. Start countdown timer (pure frontend)

**All IPC primitives exist**: `start_recording`, `set_control_mode`, `emergency_stop` are already available as Tauri commands.

### 3. Trial End -> Multiple Termination Paths

**Operator clicks "End Trial"**: Manual stop. Call `doraStore.stopRecording()` then `doraStore.setControlMode("teleop")`. Show judgment prompt.

**E-stop during trial**: Detected by watching `doraStore.controlMode`. When it changes from `"policy"` to `"teleop"` while trial is active, AND reason is "estop" (from `ControlModeChangedBroadcast`), the trial should transition to judging. Note: control_node already handles the mode switch (line 562-567) -- the station just needs to detect the transition.

**Timeout expiry**: Frontend timer fires. Call `doraStore.stopRecording()` then `doraStore.setControlMode("teleop")`. Auto-mark failure, skip judgment, go to scoring.

**Policy error**: Detected by watching `doraStore.loadingStage` and `doraStore.inferenceError`. If `loadingStage` transitions to `"error"` during active trial, auto-stop recording (may already be stopped by inference node's e-stop), auto-mark error, go to scoring with error message displayed.

### 4. Recording -> Episode -> Trial Association

**Episode creation**: The existing `finalize_episode` Tauri command creates an Episode record via API and returns an `EpisodeRecord` with `id`. This ID should be PATCHed onto the Trial as `episode_id`.

**Timing**: Trial is created at START (with `episode_id: null`). After recording stops and `finalize_episode` completes, PATCH the trial with `episode_id`. This matches the async nature of recording finalization.

### 5. Video Playback on Scoring Page

**Local files**: After recording finalization, video files exist at:
`{recording_path}/{dataset_name}/videos/chunk-000/observation.images.{cam}/episode_{index:06d}.mp4`

**Conversion**: `convertFileSrc(path)` from `@tauri-apps/api/core` produces a URL loadable in `<video>` elements.

**Cameras**: Available from `doraStore.availableCameras` or from the TaskContext cameras list.

### 6. Presigned URLs for Dashboard Video (Phase 17 concern but good to know)

The upload router already supports presigned URLs (`GET /api/v1/dataset-uploads/{upload_id}/presign?path=...`). The QC router has `proxy-video-url` pattern. Trial video viewing in the dashboard (Phase 17) will use these.

## Architecture Patterns

### Recommended: New Zustand Store + Conditional View

**New files**:
```
station/src/
  stores/
    trialStore.ts              # NEW: trial state machine + lifecycle
  components/
    trial-recording-view.tsx   # NEW: full-screen view for model_eval tasks
    trial-countdown-timer.tsx  # NEW: prominent countdown overlay
    trial-judgment-prompt.tsx  # NEW: Success/Partial/Failure selection
    trial-scoring-page.tsx     # NEW: full-page scoring with video
    trial-video-player.tsx     # NEW: local file multi-camera player
    rubric-dimension-input.tsx # NEW: 1-5 Likert button group
```

### Navigation Flow

```
App.tsx -> OperatorDashboard
  -> if taskContext && isModelEval -> TrialRecordingView
    -> trialState === "scoring" -> TrialScoringPage
  -> if taskContext && !isModelEval -> TaskRecordingView (existing)
  -> if !taskContext -> Home dashboard (existing)
```

### Trial State Machine

```
States:
  idle       -> startTrial()       -> starting
  starting   -> (all commands sent) -> running
  running    -> endTrial()          -> ending
  running    -> timeout()           -> ending (auto-judgment: failure)
  running    -> estop()             -> ending
  running    -> policyError()       -> ending (auto-judgment: error)
  ending     -> (recording idle)    -> judging   (manual end / estop)
  ending     -> (recording idle)    -> scoring   (timeout / policy error: auto-judged)
  judging    -> selectJudgment()    -> scoring
  scoring    -> submitScores()      -> idle

Store shape:
  trialState: "idle" | "starting" | "running" | "ending" | "judging" | "scoring"
  currentTrialId: string | null
  currentTrialIndex: number
  judgment: "success" | "partial" | "failure" | "error" | null
  terminationReason: "manual" | "timeout" | "estop" | "policy_error" | null
  trialStartTime: number | null  (Date.now())
  timeoutSecs: number | null     (from eval_criteria)
  remainingSecs: number | null   (computed from start + timeout)
  interventionEvents: array
  policyErrorMessage: string | null
  completedTrials: number
  episodeDatasetPath: string | null  (for video replay)
  episodeIndex: number | null        (for video file path construction)
```

### Rubric Metrics JSONB Schema

```json
{
  "rubric_version": 1,
  "standard": {
    "completion": 4,
    "progress": 3,
    "smoothness": 5,
    "speed": 2,
    "safety": 5
  },
  "custom": {
    "grasp_quality": 3,
    "orientation_accuracy": 4
  }
}
```

Note: CONTEXT overrides RBR-01's "binary/0-100" to "1-5 Likert for all dimensions."

### eval_criteria JSONB Schema

```json
{
  "schema_version": 1,
  "trial_timeout_secs": 60,
  "custom_dimensions": [
    {
      "key": "grasp_quality",
      "name": "Grasp Quality",
      "description": "How well did the robot grasp the object?"
    }
  ]
}
```

All dimensions use 1-5 Likert (per locked decision). The `type` field from RBR-02 is unnecessary since the decision locks all to Likert.

### Backend Changes Summary

**Rust (Tauri side)**:
- `api_client/models.rs`: Add `TrialCreate`, `TrialUpdate`, `TrialResponse` structs
- `api_client/client.rs`: Add `create_trial()`, `update_trial()`, `list_trials()` methods
- `commands.rs`: Add `create_trial`, `update_trial`, `list_trials` Tauri commands
- `task_context.rs`: Add `task_type`, `model_id`, `eval_criteria`, `target_trials` fields to `TaskContext`
- `api_client/models.rs`: Extend `TaskResponse` with `eval_criteria`, `model_id` fields
- `commands.rs`: Extend `select_task` command to accept and store new TaskContext fields

**Python (API side)**:
- `schemas/task.py`: Add `eval_criteria` to `TaskCreate`, `TaskUpdate`, and `TaskResponse`
- `schemas/trial.py`: Add `episode_id` to `TrialUpdate` (currently only in TrialCreate)

**Frontend (React)**:
- `lib/tauri.ts`: Add `TrialResponse` type, `createTrial`, `updateTrial`, `listTrials` commands
- `stores/trialStore.ts`: New Zustand store
- 6 new components (listed above)
- Modify `App.tsx` routing to detect model_eval and render TrialRecordingView
- Modify `useKeyboardShortcuts.ts` to handle trial-specific shortcuts (Space for start/end trial)

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Trial API CRUD | Custom fetch from React | Tauri commands through Rust API client | All API calls must go through Rust (signed requests with station keypair) |
| Video player scrub | Custom `<video>` wrapper | Native `<video>` with basic controls, or adapt webapp SyncVideoPlayer | Native `<video>` handles seek, speed, fullscreen; SyncVideoPlayer adds multi-camera sync |
| State machine transitions | Ad-hoc if/else in handlers | Explicit state + transition map in trialStore | Prevents invalid states; self-documenting; matches existing patterns |
| Countdown timer ticking | Manual `setInterval` with duration tracking | Compute from `Date.now() - startTime` on each tick | Avoids cumulative drift; accurate regardless of event loop delays |
| Form validation | Custom validation logic | Simple `allFieldsFilled` check before submit | Rubric is simple (all 1-5, all required). API-side Pydantic validates on PATCH |

## Common Pitfalls

### Pitfall 1: Race Between Recording Stop and Status Broadcast

**What goes wrong:** Operator hits "End Trial", we send `stop_recording`, but the doraStore still shows `recordingState: "recording"` for a few hundred ms. If episode finalization is triggered before recording actually stops, it fails.
**Why it happens:** Status broadcasts are periodic (200ms interval, line 459 of control_node.py). Recording state transitions `recording -> finalizing -> idle` take time.
**How to avoid:** The judgment/scoring flow can start immediately (UI only), but don't trigger `finalize_episode` until `doraStore.recordingState` transitions to `"idle"`. Use the same `prevRecordingState` ref pattern from `TaskRecordingView` (lines 56-115).
**Warning signs:** Episode finalization fails; trial has no episode linked; video files incomplete.

### Pitfall 2: E-Stop Already Handled by control_node

**What goes wrong:** Trial code sends `emergency_stop` AND `set_control_mode("teleop")` redundantly, or the trial UI doesn't detect the control_node's automatic mode reset.
**Why it happens:** control_node lines 555-567 already reset control_mode to "teleop" on e-stop and broadcast `control_mode_changed(reason="estop")`. The trial store needs to DETECT this, not duplicate it.
**How to avoid:** Watch `doraStore.controlMode` for transitions from "policy" to "teleop" while trial is running. When detected, trigger the trial's e-stop termination path. Don't explicitly call `setControlMode("teleop")` after e-stop -- it's already done.
**Warning signs:** Double mode-change messages; UI flicker; inconsistent state.

### Pitfall 3: Policy Error and E-Stop Arrive Out of Order

**What goes wrong:** Inference failure triggers BOTH an e-stop (via inference node) AND an error status update. These arrive as separate status broadcasts. The trial store might process them as two separate termination events.
**Why it happens:** Inference node sends e-stop to teleop_control AND sends inference_status with error. control_node receives e-stop, resets mode, broadcasts control_mode_changed. Both events propagate to the frontend independently.
**How to avoid:** In the trial store, use a guard: once `trialState` transitions out of `"running"`, ignore further termination signals. First signal wins. Capture both the error message (from `inferenceError`) and the termination reason.
**Warning signs:** Trial terminates twice; confusing UI flashes; duplicate API calls.

### Pitfall 4: Timer Drift in Countdown

**What goes wrong:** `setInterval(fn, 1000)` causes cumulative drift. After 60s, displayed time is off by seconds.
**Why it happens:** JavaScript timers are not precise. Event loop saturation from inference + recording + camera streaming adds jitter.
**How to avoid:** Store `trialStartTime = Date.now()`. On each tick (100ms interval for smooth updates), compute `remainingSecs = timeoutSecs - (Date.now() - trialStartTime) / 1000`. Check `remainingSecs <= 0` for timeout trigger.
**Warning signs:** Timer shows 5s remaining but timeout triggers 3s later; operator confusion.

### Pitfall 5: TaskContext Missing task_type

**What goes wrong:** The frontend can't determine if a selected task is `model_eval` because `TaskContext` doesn't include `task_type`.
**Why it happens:** The Rust `TaskContext` struct (in `task_context.rs`) was designed for data collection only. It has `collection_id`, `task_id`, `dataset_name`, etc., but no `task_type`.
**How to avoid:** Extend `TaskContext` in Rust to include `task_type`. Also extend the `select_task` Tauri command to accept `task_type` as a parameter. The `taskStore.selectCollection()` already fetches task details including `task_type` -- just pass it through.
**Warning signs:** Task selected but trial UI doesn't render; falls through to normal recording view.

### Pitfall 6: Video Files Not Ready for Playback

**What goes wrong:** Scoring page renders immediately after trial ends, tries to load video, but ffmpeg is still writing the final atoms.
**Why it happens:** Recording finalization takes <2s but the scoring page might render before files are complete.
**How to avoid:** Wait for `doraStore.recordingState === "idle"` before constructing video URLs. Show a "Processing video..." spinner during `"finalizing"` state. The transition detection already exists in the codebase pattern.
**Warning signs:** Video player shows error; partial/corrupt video playback; black screen.

### Pitfall 7: Keyboard Shortcut Conflicts During Scoring

**What goes wrong:** Space bar (global shortcut for start/stop recording) interferes with video playback or form interaction on the scoring page.
**Why it happens:** `useKeyboardShortcuts` registers Space globally. The scoring page video player and textarea also respond to Space.
**How to avoid:** The existing shortcut handler already skips INPUT/TEXTAREA elements (lines 26-32 of `useKeyboardShortcuts.ts`). For video player, ensure it's in a focusable container. Consider suppressing recording shortcuts entirely when `trialStore.trialState === "scoring"`.
**Warning signs:** Space during scoring starts a recording; unexpected behavior.

### Pitfall 8: Trial Index Gaps After Errors

**What goes wrong:** A trial is created in the API (gets index N) but start_recording fails. The trial record exists with no data. Next trial creation tries index N+1, leaving a gap or orphan.
**Why it happens:** Trial creation and recording start are not atomic. If recording fails after trial creation, the trial record is orphaned.
**How to avoid:** Implement rollback: if `start_recording` or `set_control_mode` fails after trial creation, PATCH the trial with `result: "error"` and `notes: "Failed to start"`. For next trial index, query existing trials and find max index + 1 (include errored ones).
**Warning signs:** Orphaned trial records with no episode; confusing trial numbering.

## Code Examples

### Verified: Existing Start Recording Flow (Pattern to Extend)

```typescript
// From taskStore.ts lines 239-263 -- existing task recording start
startTaskRecording: async () => {
    const { taskContext, currentEpisodeIndex } = get();
    if (!taskContext) return;
    const cameras = taskContext.cameras.length > 0
        ? taskContext.cameras
        : useDoraStore.getState().availableCameras;
    const datasetName = sanitizeDatasetName(
        taskContext.dataset_name || taskContext.task_description || "unnamed-task"
    );
    await commands.startRecording({
        datasetPath: datasetName,
        task: taskContext.task_description,
        cameras,
        episodeIndex: currentEpisodeIndex,
    });
},
```

### Verified: E-Stop Control Mode Reset in control_node

```python
# From control_node.py lines 555-567
elif cmd_type == "emergency_stop":
    teleop_cmd = {"type": "emergency_stop"}
    node.send_output("teleop_control", pa.array([teleop_cmd]), {})
    server.send_to_client(client_sock, make_envelope(
        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
    ))
    # Reset control mode to teleop on E-stop
    if control_mode != "teleop":
        control_mode = "teleop"
        server.send_to_all(make_envelope(
            "control_mode_changed", mode="teleop", reason="estop",
        ))
```

### Verified: Inference Error -> E-Stop Chain

```python
# From lerobot_inference_node.py lines 843-858 (lerobot mode failure)
except Exception as e:
    node.send_output(
        "teleop_control",
        pa.array([{"type": "emergency_stop"}]),
        {},
    )
    send_inference_status(
        node,
        loading_stage="error",
        inference_mode="lerobot",
        policy_name=effective_policy_path,
        model_loaded=False,
        error_message=str(e),
    )
```

### Verified: Recording State Transition Detection (Pattern to Reuse)

```typescript
// From task-recording-view.tsx lines 56-115 -- detect recording->idle transition
const prevRecordingState = useRef(recordingState);

useEffect(() => {
    const prev = prevRecordingState.current;
    prevRecordingState.current = recordingState;

    if ((prev === "recording" || prev === "finalizing")
         && recordingState === "idle" && taskContext) {
        // Recording just finished -- finalize episode
        completeEpisode({ /* captured values */ });
    }
}, [recordingState, /* deps */]);
```

### Verified: Episode Finalization (Rust Tauri Command)

```rust
// From commands.rs lines 1575-1784 (finalize_episode)
// Key steps:
// 1. Get station_id and operator_id from auth state
// 2. Build EpisodeCreate payload
// 3. POST to API (or queue offline)
// 4. Register upload in PostgreSQL
// 5. Queue S3 upload in local SQLite
// 6. Return EpisodeRecord with id
```

## Discretion Recommendations

### Visual Treatment: Amber Ring + Subtle Tint

Recommendation: 2px amber ring (inset) + 3% amber background tint + thin animated top bar. Amber is distinct from red (destructive/recording) and green (success). Visible from peripheral vision without obscuring camera feeds.

### Countdown Timer: Top-Center Overlay

Recommendation: Floating glass-morphism card, centered above camera grid, `font-mono text-4xl` with `tabular-nums`. Color: green >50%, yellow 25-50%, red <25%. Pulse animation at <20%.

### Judgment Prompt: Inline Panel (Not Modal)

Recommendation: Inline card in the controls sidebar area. Keeps camera feeds visible so operator can reference the robot's final state. Three color-coded buttons (Success=green, Partial=yellow, Failure=red) with brief descriptions.

### Scoring Form: Two-Column Full Page

Recommendation: Video replay on left (60%), scoring form on right (40%, scrollable). 1-5 Likert as five button row per dimension (not sliders -- discrete values are clearer). Notes textarea below rubric. Submit button at bottom.

### Video Player: Local File via convertFileSrc

Recommendation: Use native `<video>` element with `convertFileSrc()` for local file playback. Multi-camera: show one camera large with thumbnails for others, or side-by-side if 2 cameras. Add basic controls (play/pause, scrub, speed). Don't build a full SyncVideoPlayer -- native HTML5 video is sufficient for scoring review.

## Open Questions

1. **Trial creation timing: before or during recording?**
   - What we know: API exists for creating trials. Episode is created after recording finalization.
   - What's unclear: Should Trial record be created at start (with null episode_id) or after finalization?
   - Recommendation: Create at start for accurate `created_at` timestamp and to reserve the trial_index. PATCH with `episode_id` after finalization. If trial start fails after API creation, PATCH with `result: "error"`.

2. **eval_criteria validation level**
   - What we know: `eval_criteria` is unvalidated JSONB. We need a schema.
   - What's unclear: Should validation be strict (Pydantic model) or loose (frontend-only)?
   - Recommendation: Add a Pydantic model for eval_criteria in the Task schemas. The manager dashboard (not this phase) creates tasks, but validation at the API level prevents bad data. Frontend also validates on render.

3. **Offline trial support**
   - What we know: Episode creation supports offline queueing. Trial CRUD does not.
   - What's unclear: Should trials work offline?
   - Recommendation: For v1, require API connectivity for trial creation. Show clear error if API is unreachable. Eval tasks are less latency-sensitive than data collection.

4. **Video file path discovery**
   - What we know: Videos at `{recording_path}/{dataset}/videos/chunk-000/observation.images.{cam}/episode_{index:06d}.mp4`.
   - What's unclear: Exact chunk directory name; whether `video_paths` field on Episode is populated.
   - Recommendation: Construct paths from convention (chunk-000, camera names from doraStore). If files don't exist at expected path, show "Video processing..." placeholder.

## Sources

### Primary (HIGH confidence)
- `api/models/trial.py` -- Trial SQLAlchemy model, all fields verified
- `api/routers/trials.py` -- Trial CRUD endpoints verified (create, list, get, update)
- `api/schemas/trial.py` -- TrialCreate/Update/Response schemas verified
- `api/models/task.py` -- task_type enum, eval_criteria JSONB, model_id FK verified
- `api/models/collection.py` -- target_trials, completed_trials columns verified
- `api/schemas/task.py` -- TaskCreate/Update/Response schemas (eval_criteria missing, confirmed)
- `dora/operators/python/control_node.py` -- IPC protocol, control mode switching, e-stop reset, status broadcasts
- `dora/operators/python/lerobot_inference_node.py` -- Error handling, e-stop chain, loading stages
- `station/src-tauri/src/commands.rs` -- All Tauri commands verified
- `station/src-tauri/src/state.rs` -- AppState, StatusState structures
- `station/src-tauri/src/ipc_protocol.rs` -- All IPC message types verified
- `station/src-tauri/src/task_context.rs` -- TaskContext struct (lacks task_type, confirmed)
- `station/src-tauri/src/api_client/models.rs` -- All Rust API types (no trial types, confirmed)
- `station/src/stores/doraStore.ts` -- State management, control mode, inference metrics
- `station/src/stores/taskStore.ts` -- Task selection, episode lifecycle
- `station/src/components/task-recording-view.tsx` -- Full-screen view pattern, recording state detection
- `station/src/components/recording-controls.tsx` -- Recording UI state machine
- `station/src/components/inference-metrics-panel.tsx` -- Inference display, error/loading states
- `station/src/components/e-stop-button.tsx` -- E-stop pattern
- `station/src/hooks/useKeyboardShortcuts.ts` -- Keyboard shortcut patterns
- `station/src/lib/tauri.ts` -- Type-safe invoke wrappers, all types
- `station/src/App.tsx` -- Navigation/routing pattern

### Secondary (MEDIUM confidence)
- `api/routers/uploads.py` -- Presigned URL generation (endpoint verified, not tested end-to-end)
- `api/routers/qc.py` -- Proxy video URL pattern (applicable to trials)

### Tertiary (LOW confidence)
- `convertFileSrc` behavior for large .mp4 files in Tauri WebKit WebView -- needs testing for seek performance
- Exact video file paths after streaming encoder finalization -- convention-based, may vary

## Metadata

**Confidence breakdown:**
- Existing infrastructure: HIGH -- all source files read and verified
- Trial state machine design: HIGH -- follows established patterns (taskStore, doraStore)
- Backend API changes: HIGH -- minimal extension of existing patterns
- Video playback on scoring page: MEDIUM -- local file serving via Tauri needs verification
- Scoring form UX: HIGH -- standard React form patterns, well-understood domain

**Research date:** 2026-02-18
**Valid until:** 2026-03-18 (stable codebase, no external dependency volatility)
