---
phase: 16-eval-trial-workflow
verified: 2026-02-18T00:00:00Z
status: gaps_found
score: 4/5 success criteria verified
re_verification: false
gaps:
  - truth: "Trial video (all cameras) is recorded via existing streaming encoder, uploaded to MinIO, and viewable in the dashboard proxy video viewer"
    status: partial
    reason: "Trial videos ARE recorded and uploaded to MinIO via the existing finalizeEpisode -> S3 queue path. However, there is no trial-specific page in the webapp dashboard that renders trial videos via presigned URLs. The uploads presign endpoint (/api/v1/uploads/{upload_id}/presign) and SyncVideoPlayer component exist but are only wired for QC review -- no dashboard page links trial.episode_id -> upload -> presigned video URL."
    artifacts:
      - path: "webapp/src/pages/"
        issue: "No trials.tsx or trial-detail.tsx page exists; trials are not navigable in the dashboard"
      - path: "api/routers/trials.py"
        issue: "Trials router has no /video-url or presign endpoint specific to trials"
    missing:
      - "A webapp page that shows trial details and renders the episode video via presigned URL, OR an API endpoint that given a trial_id resolves trial.episode_id -> upload -> presigned video URL"
      - "Alternatively: explicit documentation/scoping that 'dashboard proxy video viewer' means the QC/uploads page (which already works for episodes) and that no trial-specific UI is required in Phase 16"
human_verification:
  - test: "Select a model_eval collection and verify 'Start Trial' button appears (not 'Start Recording')"
    expected: "TrialView renders with Start Trial button in idle phase; InferenceMetricsPanel and model status visible"
    why_human: "Requires active Dora connection, lease, and model_eval task configured in the DB"
  - test: "Start a trial, let it run, then click End Trial -- verify amber ring disappears and judgment prompt appears"
    expected: "Amber ring + animated bar visible during active phase; judgment prompt (Success/Partial/Failure) appears inline in sidebar after ending"
    why_human: "Requires live robot and active policy mode; can't verify autonomous robot movement programmatically"
  - test: "Let timer count to zero without ending the trial manually"
    expected: "Countdown turns red when <20%, then trial auto-terminates as failure and moves directly to scoring page (skipping judgment prompt)"
    why_human: "Requires a task with trial_timeout_secs configured in eval_criteria JSON"
  - test: "Submit scores on scoring page and verify API trial record contains correct metrics"
    expected: "Trial.metrics JSONB has {rubric_version: 1, standard: {...}, custom: {...}} shape; trial.result set to judgment"
    why_human: "Requires end-to-end trial run including recording finalization and API persistence verification"
---

# Phase 16: Eval Trial Workflow Verification Report

**Phase Goal:** Operator can run a complete eval trial -- policy drives the robot, operator monitors and judges the outcome with rubric scoring, and the trial is recorded with video evidence
**Verified:** 2026-02-18
**Status:** gaps_found
**Re-verification:** No -- initial verification

## Goal Achievement

### Observable Truths (Success Criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Operator selects a model_eval task, confirms the loaded model, and starts a trial -- system begins recording, switches to policy mode, and the robot moves autonomously | ? NEEDS HUMAN | TrialView, trialStore.startTrial, setControlMode("policy") all exist and are wired correctly; autonomous robot movement requires live test |
| 2 | Trial ends when operator judges success/failure/partial, hits e-stop, trial times out, or policy errors -- each path correctly terminates recording and returns to teleop mode | ✓ VERIFIED | trialStore.ts implements all 4 termination handlers (endTrial, handleEstop, handleTimeout, handlePolicyError) with first-termination-wins guard; cross-store subscriptions detect e-stop via controlMode change, policy error via loadingStage change |
| 3 | After trial ends, operator sees a scoring form with standard rubric dimensions (completion, progress, smoothness, speed, safety) plus any custom dimensions defined by the manager, and can add free-text notes | ✓ VERIFIED | ScoringPage renders 5 standard LikertRow dimensions, custom_dimensions from rubricConfig, free-text notes textarea; submit disabled until all dimensions scored |
| 4 | Trial video (all cameras) is recorded via existing streaming encoder, uploaded to MinIO, and viewable in the dashboard proxy video viewer | ✗ PARTIAL | Recording uses existing startTaskRecording (streaming encoder). finalizeEpisode enqueues S3 upload (confirmed in commands.rs lines 1742-1763). MinIO upload works. However, no trial-specific dashboard page exists to view trial videos; uploads presign endpoint exists but no trial->episode->upload->video UI path in webapp |
| 5 | Configurable per-task trial timeout displays a countdown in the station UI and auto-terminates the trial as failure on expiry | ✓ VERIFIED | CountdownTimer component with green/yellow/red color progression; trialStore.tickTimer uses absolute timestamps; handleTimeout sets phase="scoring" + judgment="failure" directly (correct per spec); timeout parsed from rubricConfig.trial_timeout_secs |

**Score:** 4/5 criteria fully verified (1 partial, gaps noted; 4 need live human testing)

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `api/schemas/task.py` | TaskResponse with eval_criteria and model_id | ✓ VERIFIED | eval_criteria and model_id present in TaskCreate, TaskUpdate, TaskResponse |
| `api/schemas/collection.py` | CollectionResponse with target_trials and completed_trials | ✓ VERIFIED | Both fields present in CollectionCreate, CollectionUpdate, CollectionResponse |
| `api/schemas/trial.py` | TrialUpdate with episode_id | ✓ VERIFIED | episode_id: str | None = None present in TrialUpdate |
| `station/src-tauri/src/task_context.rs` | TaskContext with eval fields | ✓ VERIFIED | task_type (serde default), model_id, eval_criteria, target_trials, completed_trials all present |
| `station/src-tauri/src/api_client/models.rs` | Rust Trial CRUD types | ✓ VERIFIED | TrialCreate, TrialUpdate, TrialResponse structs defined; eval fields on TaskResponse and CollectionResponse |
| `station/src-tauri/src/commands.rs` | create_trial and update_trial commands | ✓ VERIFIED | Both commands implemented at lines 2083 and 2122 |
| `station/src-tauri/src/lib.rs` | Commands registered in generate_handler! | ✓ VERIFIED | lines 256-257: commands::create_trial, commands::update_trial |
| `station/src/lib/tauri.ts` | TrialResponse type and command wrappers | ✓ VERIFIED | TrialResponse interface at line 332; createTrial at line 444, updateTrial at line 449 |
| `station/src/stores/taskStore.ts` | selectCollection passes eval fields | ✓ VERIFIED | lines 156-160: taskType, modelId, evalCriteria, targetTrials, completedTrials all passed |
| `station/src/stores/trialStore.ts` | Trial state machine | ✓ VERIFIED | Complete implementation: idle->active->judging->scoring->idle; all 4 termination handlers; cross-store subscriptions; initTrialSubscriptions() exported |
| `station/src/components/countdown-timer.tsx` | Countdown with color progression | ✓ VERIFIED | M:SS format, green/yellow/red at 50%/20% thresholds, animate-pulse when urgent |
| `station/src/components/trial-view.tsx` | Full-screen trial view | ✓ VERIFIED | All 4 phases rendered; amber ring + animated bar in active; ScoringPage full-page replacement in scoring; back button gated to idle only |
| `station/src/components/judgment-prompt.tsx` | Success/Partial/Failure buttons | ✓ VERIFIED | 3 color-coded outline buttons with context-aware headers (e-stop vs operator) |
| `station/src/components/likert-row.tsx` | 1-5 Likert scale | ✓ VERIFIED | 5 discrete buttons, selected=primary, Poor/Excellent anchors |
| `station/src/components/trial-video-player.tsx` | Multi-camera local video player | ✓ VERIFIED | convertFileSrc, finalization gate (spinner during "finalizing"), seek sync, speed controls |
| `station/src/components/scoring-page.tsx` | Full-page scoring form | ✓ VERIFIED | Two-column layout, standard + custom rubric, notes, mandatory validation, submit calls trialStore.submitScores |
| `station/src/hooks/useKeyboardShortcuts.ts` | Trial-aware keyboard gating | ✓ VERIFIED | Space/Escape/Ctrl+M gated when trialPhase !== "idle"; F1 always works |
| `station/src/components/task-recording-view.tsx` | Conditional routing to TrialView | ✓ VERIFIED | lines 121-122: task_type === "model_eval" routes to TrialView |
| `api/routers/trials.py` | Trial CRUD API endpoints | ✓ VERIFIED | GET, POST, GET/:id, PATCH/:id all implemented |

### Key Link Verification

| From | To | Via | Status | Details |
|------|-----|-----|--------|---------|
| `station/src/lib/tauri.ts` | `station/src-tauri/src/commands.rs` | invoke("create_trial") | ✓ WIRED | createTrial wrapper invokes "create_trial"; command registered in lib.rs |
| `station/src/stores/taskStore.ts` | `station/src-tauri/src/task_context.rs` | selectTask with eval fields | ✓ WIRED | task_type, modelId, evalCriteria, targetTrials, completedTrials passed |
| `station/src-tauri/src/api_client/models.rs` | `api/schemas/task.py` | TaskResponse deserialization | ✓ WIRED | eval_criteria field present in both Rust and Python schemas |
| `station/src/stores/trialStore.ts` | `station/src/lib/tauri.ts` | commands.createTrial | ✓ WIRED | startTrial() calls commands.createTrial({collectionId, modelId, trialIndex}) |
| `station/src/stores/trialStore.ts` | `station/src/stores/doraStore.ts` | subscribeWithSelector cross-store | ✓ WIRED | controlMode subscription for e-stop; loadingStage subscription for policy error; subscribeWithSelector middleware confirmed in doraStore |
| `station/src/components/trial-view.tsx` | `station/src/stores/trialStore.ts` | useTrialStore phase, startTrial, endTrial | ✓ WIRED | Individual primitive selectors used; initTrialSubscriptions() called on mount |
| `station/src/components/task-recording-view.tsx` | `station/src/components/trial-view.tsx` | task_type === "model_eval" | ✓ WIRED | Conditional at line 121-122 confirmed |
| `station/src/components/scoring-page.tsx` | `station/src/stores/trialStore.ts` | submitScores action | ✓ WIRED | useTrialStore.getState().submitScores() called in handleSubmit |
| `station/src/components/trial-video-player.tsx` | `@tauri-apps/api/core` | convertFileSrc | ✓ WIRED | Direct import at line 13; used to build video URLs from local paths |
| `station/src/stores/trialStore.ts` → `submitScores` | `station/src-tauri/src/commands.rs` → `finalize_episode` | commands.finalizeEpisode | ✓ WIRED | submitScores polls recordingState then calls finalizeEpisode; finalize_episode enqueues S3 upload |
| Trial video (episode) | MinIO via S3 upload queue | finalizeEpisode -> enqueue_upload | ✓ WIRED | commands.rs lines 1742-1763 enqueue episode directory for background S3 push |
| Trial video (episode) | Dashboard video viewer | episode -> upload -> presign -> webapp | ✗ NOT WIRED | No trial-specific dashboard page; uploads presign endpoint exists but no UI connects trial to it |

### Requirements Coverage

No explicit REQUIREMENTS.md requirements mapped to Phase 16 found beyond the 5 success criteria above.

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| `station/src/stores/trialStore.ts` | 224 | `taskContext.model_id!` (non-null assertion) | Info | If model_eval task has null model_id and operator somehow bypasses modelLoaded gate (unlikely), createTrial receives null as modelId. Runtime safe because IdleSidebar checks `modelLoaded` which requires a loaded model, but TypeScript safety is bypassed. |

### Human Verification Required

#### 1. Start Trial Flow

**Test:** Select a model_eval collection from the task queue, verify the task selection succeeds (requires Dora connection + lease), observe that TrialView renders with "Start Trial" button instead of "Start Recording". Click "Start Trial".
**Expected:** Amber ring + animated bar appear; InferenceMetricsPanel shows policy mode; recording starts; robot begins autonomous execution.
**Why human:** Requires live Dora connection, lease held, model_eval task in DB, model loaded in inference node, and a physical robot to observe policy execution.

#### 2. Judgment Prompt After Trial End

**Test:** During an active trial, click "End Trial". Observe the sidebar.
**Expected:** Amber visual treatment disappears; three color-coded judgment buttons (Success/Partial/Failure) appear inline in sidebar; camera grid remains visible for reference.
**Why human:** Requires active trial running.

#### 3. Timeout Auto-Termination

**Test:** Configure a model_eval task with `eval_criteria: {"schema_version": 1, "trial_timeout_secs": 30, "custom_dimensions": []}`. Start a trial and do not end it. Observe countdown color transitions and eventual auto-termination.
**Expected:** Green countdown at >50%; yellow at 20-50%; red+pulsing at <20%; at 0, trial transitions directly to scoring page (no judgment prompt) with judgment pre-set to "failure".
**Why human:** Requires configuring eval_criteria in the DB and waiting 30+ seconds with a running trial.

#### 4. End-to-End Trial Submission and API Verification

**Test:** Complete a full trial: start -> active (let robot run briefly) -> end trial -> select judgment -> score all 5 rubric dimensions -> click "Submit Scores & Continue". Then check the API.
**Expected:** Trial record in DB has `result`, `duration_secs`, `metrics: {rubric_version: 1, standard: {...}, custom: {}}`, and `episode_id` populated. Episode record exists linked to trial. Upload queued in SQLite for S3 push.
**Why human:** Requires verifying DB state via SQL query or dashboard after a complete flow.

## Gaps Summary

**One gap blocks full goal achievement:**

Success Criterion 4 requires that trial video is "viewable in the dashboard proxy video viewer." The recording and MinIO upload paths are fully wired -- the existing `finalizeEpisode` -> S3 queue pipeline handles this correctly. However, no webapp dashboard page exists that navigates from a trial record to its linked episode's video via presigned URLs.

The gap is specifically: the webapp has no trials list page, no trial detail page, and no UI that resolves `trial.episode_id -> upload -> /api/v1/uploads/{id}/presign` to render the video. The `SyncVideoPlayer` component and presign endpoint both exist from Phase 6 (QC review) but are not wired to trials.

**Likely scope interpretation:** This may be intentional -- Phase 16 scope was the station-side trial workflow. The dashboard trial results view may be planned for Phase 17. If that's the case, Criterion 4's "viewable in the dashboard proxy video viewer" refers to existing infrastructure (presign endpoint + upload tracking) that already works for any uploaded episode, and the trial-specific dashboard UI is Phase 17 scope. The verifier flags this as a gap to get an explicit decision.

**Recommended resolution options:**
1. Add a minimal trial video view endpoint to the API (`GET /api/v1/trials/{trial_id}/video-urls`) and a webapp page -- if this is Phase 16 scope.
2. Re-scope Criterion 4 to: "video is recorded and uploaded to MinIO" without the "viewable in dashboard" requirement -- if Phase 17 covers the dashboard.

---

_Verified: 2026-02-18_
_Verifier: Claude (gsd-verifier)_
