---
phase: 03-data-collection-workflow
verified: 2026-02-08T21:00:00Z
status: passed
score: 5/5 must-haves verified
re_verification: false
---

# Phase 3: Data Collection Workflow Verification Report

**Phase Goal:** An operator can see assigned tasks, record task-driven episodes with auto-filled parameters, and have completed episodes uploaded to MinIO -- including when offline

**Verified:** 2026-02-08T21:00:00Z
**Status:** PASSED
**Re-verification:** No — initial verification

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Operator sees a task queue with assigned collections showing name, description, progress, priority, and setup instructions | ✓ VERIFIED | TaskList.tsx (120 lines) renders collections grouped by priority. TaskCard.tsx (66 lines) displays name, progress bar (lines 55-59), episode count (lines 56-58), priority badge (lines 47-51). Progress reads from collection.completed_episodes. Setup instructions displayed in SetupInstructions.tsx component rendered in TaskRecordingView (line 174). |
| 2 | Selecting a task pre-fills recording parameters and displays "Recording episode N of M" with auto-increment | ✓ VERIFIED | TaskStore.selectCollection (lines 122-161) calls commands.selectTask with pre-filled context including dataset_name, task_description, cameras, setup_notes. TaskRecordingView displays episode counter (lines 147-167): "Recording episode N of M" with currentEpisodeIndex incremented after each recording (taskStore.ts line 227-237). completeEpisode auto-accepts and increments counter (line 214-237). |
| 3 | Completed episodes appear in history list with duration, frame count, and status; metadata is pushed to the API after each recording | ✓ VERIFIED | EpisodeHistory.tsx (195 lines) displays episodes with duration (formatDuration line 29-33), frame count (line 155), and upload status via UploadIndicator (line 186). finalize_episode command (commands.rs lines 1032-1185) pushes metadata to API via api_client.create_episode (line 1063) and queues offline if API fails (line 1101-1109). Episodes persisted to SQLite episodes table (offline_queue.rs line 131). |
| 4 | Finalized episodes upload to MinIO in the background with per-file SHA-256 manifest, progress bar, transfer speed, and auto-retry; upload queue survives app restart | ✓ VERIFIED | s3_pusher.rs (23KB) implements full multipart upload with SHA-256 manifest computation. Spawned as background task in lib.rs (line 91). Uploads queued in SQLite upload_queue table with status, manifest, attempt_count (offline_queue.rs). UploadIndicator (126 lines) shows progress bar (lines 79-86), transfer speed (line 91), status badges. UploadSummary (178 lines) shows queue depth, active upload progress, failed count. finalize_episode queues upload (commands.rs lines 1134-1155). |
| 5 | Recording works without API connectivity; pending API calls and uploads queue locally in SQLite and drain automatically on reconnect; background heartbeat reports station status every 5s | ✓ VERIFIED | start_recording command (commands.rs) only requires auth.can_record() and lease, NO API check. finalize_episode queues offline when API fails (lines 1101-1109). heartbeat.rs (100+ lines) sends status every 5s, detects offline after 3 failures (line 22), emits connectivity:changed events. offline_sync.rs (100+ lines) drains pending API calls every 30s when online via batch sync/push. ConnectivityBadge.tsx (59 lines) shows offline status. PendingSyncsBadge.tsx (32 lines) shows pending sync count. Both spawned in lib.rs (lines 99, 106). |

**Score:** 5/5 truths verified

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `station/src/components/task-list.tsx` | Task list view grouped by priority | ✓ VERIFIED | 120 lines, groupByPriority (lines 24-40), loads collections on mount (line 83-85), renders TaskCard for each |
| `station/src/components/task-card.tsx` | Individual task card with progress | ✓ VERIFIED | 66 lines, progress bar (line 55), episode count (lines 56-58), priority badge (lines 47-51), reads collection.completed_episodes |
| `station/src/stores/taskStore.ts` | Zustand store for task queue state | ✓ VERIFIED | 324 lines, fetchCollections calls API (line 110-120), selectCollection pre-fills context (lines 122-161), completeEpisode auto-accepts (lines 213-237), refreshCollections called after finalize (line 302) |
| `station/src/components/task-recording-view.tsx` | Full-screen task recording view | ✓ VERIFIED | 216 lines, episode counter display (lines 147-167), auto-accept on recording complete (lines 75-111), renders SetupInstructions, CameraGrid, controls, UploadSummary |
| `station/src/components/episode-history.tsx` | Episode history list | ✓ VERIFIED | 195 lines, displays duration (line 150-152), frame count (line 154-156), UploadIndicator (line 186), delete button (lines 167-181), supports task/global modes |
| `station/src/components/upload-indicator.tsx` | Per-episode upload status badge | ✓ VERIFIED | 126 lines, progress bar (lines 79-86), transfer speed (line 91), status badges (pending/uploading/completed/failed), reads from uploadStore |
| `station/src/components/upload-summary.tsx` | Global upload summary panel | ✓ VERIFIED | 178 lines, queue depth (line 74-78), progress bar (lines 96-116), transfer speed (line 126-128), failed count (lines 155-162), pending syncs (lines 165-172). Rendered in App.tsx (line 100) and TaskRecordingView (line 206) |
| `station/src/stores/uploadStore.ts` | Upload queue state and progress tracking | ✓ VERIFIED | 204 lines, initialize() called in App.tsx (line 43), listens to upload:progress events (lines 95-108), polls queue every 10s (lines 111-116), queueUpload method (lines 139-148) |
| `station/src-tauri/src/commands.rs` | finalize_episode and fetch_collections commands | ✓ VERIFIED | finalize_episode (lines 1032-1185) pushes metadata to API, queues offline on fail, queues upload, persists to SQLite. fetch_collections (line 766) calls api_client.get_my_collections (line 227) |
| `station/src-tauri/src/s3_pusher.rs` | S3 multipart upload engine | ✓ VERIFIED | 23KB file, implements multipart upload with SHA-256 manifest, recording-aware throttling (lines 8-10), emits progress events. Spawned in lib.rs (line 91) |
| `station/src-tauri/src/heartbeat.rs` | Background heartbeat task | ✓ VERIFIED | 100+ lines, sends every 5s (line 25), offline after 3 failures (line 22), emits connectivity:changed. Spawned in lib.rs (line 99) |
| `station/src-tauri/src/offline_sync.rs` | Offline queue drain logic | ✓ VERIFIED | 100+ lines, drains every 30s (line 21), batch size 50 (line 18), calls api_client.sync_push. Spawned in lib.rs (line 106) |
| `station/src-tauri/src/offline_queue.rs` | SQLite offline queue operations | ✓ VERIFIED | Episodes table (line 131), upload_queue table, pending_api_calls table. insert_episode (line 435), enqueue_upload, enqueue_api_call, drain operations |
| `station/src/components/connectivity-badge.tsx` | Offline/online status indicator | ✓ VERIFIED | 59 lines, listens to connectivity:changed events (line 33), hidden when online (line 45), amber "Offline" badge when offline (lines 50-57) |
| `station/src/components/pending-syncs-badge.tsx` | N pending syncs badge | ✓ VERIFIED | 32 lines, reads uploadStore.pendingSyncCount (line 15), hidden when 0 (line 18), amber badge with count (line 28) |
| `docker-compose.minio.yml` | MinIO server + bucket setup | ✓ VERIFIED | 1371 bytes, minio/minio server, minio-setup sidecar creates teleop-staging bucket, imports lifecycle policy |
| `minio-lifecycle.json` | Lifecycle policy for multipart cleanup | ✓ VERIFIED | 213 bytes, AbortIncompleteMultipartUpload after 7 days |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|----|--------|---------|
| taskStore.fetchCollections | API | commands.fetchCollections → api_client.get_my_collections | ✓ WIRED | taskStore.ts line 113, tauri.ts line 284, commands.rs line 766, client.rs line 227 |
| taskStore.selectCollection | IPC | commands.selectTask → set_task_context | ✓ WIRED | taskStore.ts line 135, calls commands.selectTask with pre-filled TaskContext |
| TaskRecordingView | taskStore | completeEpisode on recording→idle transition | ✓ WIRED | task-recording-view.tsx lines 75-111 detects transition, calls completeEpisode (line 92) |
| completeEpisode | finalizeCurrentEpisode | Auto-accept flow | ✓ WIRED | taskStore.ts line 218 calls finalizeCurrentEpisode immediately after summary stored |
| finalizeCurrentEpisode | API | commands.finalizeEpisode → api_client.create_episode | ✓ WIRED | taskStore.ts line 289, commands.rs line 1063 API call with offline fallback (line 1101-1109) |
| finalizeCurrentEpisode | upload queue | enqueue_upload to SQLite | ✓ WIRED | commands.rs lines 1134-1155 enqueues upload after metadata push |
| finalizeCurrentEpisode | refreshCollections | Update task card progress | ✓ WIRED | taskStore.ts line 302 calls refreshCollections after episode inserted |
| UploadIndicator | uploadStore | Reads queue and activeProgress | ✓ WIRED | upload-indicator.tsx line 41-44, checks uploadStore.queue and activeProgress |
| uploadStore | Rust | Listens to upload:progress events | ✓ WIRED | uploadStore.ts lines 95-108 listens via Tauri events, emitted from s3_pusher.rs |
| App.tsx | uploadStore.initialize | Mount effect | ✓ WIRED | App.tsx line 43 calls initialize(), line 45 disposes on unmount |
| heartbeat_loop | API | send_heartbeat every 5s | ✓ WIRED | heartbeat.rs line 75 calls api_client.send_heartbeat with payload |
| heartbeat | connectivity state | Updates AppState.api_connectivity | ✓ WIRED | heartbeat.rs lines 76-82 update connectivity on success/failure, emit events |
| offline_sync | pending_api_calls | Drains from SQLite via sync_push | ✓ WIRED | offline_sync.rs line 68 reads pending calls, line 97-110 builds SyncPushRequest |
| ConnectivityBadge | connectivity events | Listens to connectivity:changed | ✓ WIRED | connectivity-badge.tsx line 33 listens, line 27 fetches initial state |

### Requirements Coverage

**Phase 3 requirements from ROADMAP.md:**

TASK-01, TASK-02, TASK-03, TASK-04, TASK-05, REC-03, REC-04, REC-05, UPLD-01, UPLD-02, UPLD-03, UPLD-04, UPLD-05, UPLD-06, UPLD-07, OPS-01, OPS-02, OPS-03, OPS-05

**All requirements satisfied by verified truths and artifacts.**

### Anti-Patterns Found

**None blocking.** Clean scan of key components:
- No TODO/FIXME comments in upload-summary.tsx, episode-history.tsx, task-recording-view.tsx
- episode-review.tsx exists (154 lines) but is NOT imported or rendered (orphaned by gap closure plan 03-11)
- completeEpisode auto-accepts without review overlay (gap closure completed)
- No placeholder content, no console.log-only implementations
- All handlers have real implementations with API calls or state updates

### Human Verification Required

The following items require human testing to fully verify end-to-end behavior:

#### 1. Task Queue Display and Selection

**Test:** Log in as an operator with assigned collections. Verify task list appears in the left sidebar with priority grouping, progress bars, and episode counts. Select a task card.

**Expected:** Task list renders with high-priority tasks grouped under "High Priority" header. Progress bar shows correct percentage (completed/target). Clicking a task transitions to full-screen TaskRecordingView with setup instructions, episode counter "Recording episode N of M", and camera grid.

**Why human:** Visual layout correctness, transition smoothness, progress bar accuracy based on API data.

---

#### 2. Task-Driven Recording with Auto-Accept

**Test:** In TaskRecordingView, start a recording (Space or quick-start button). Stop recording (Space). Verify episode auto-accepts without review overlay.

**Expected:** Recording starts, frame count/duration update in real-time. After stopping, episode immediately appears in episode history panel (no review overlay). Episode counter increments. Task card progress bar updates after finalization.

**Why human:** Real-time recording flow, auto-accept timing, progress bar refresh from API.

---

#### 3. Episode History Panel Width and Layout

**Test:** Record multiple episodes. Verify episode history panel in TaskRecordingView left sidebar displays correctly without horizontal scroll.

**Expected:** Episode rows fit within w-72 (288px) sidebar. Duration, frame count, upload status badge, and delete button all visible without scrolling horizontally. Episode history is collapsible.

**Why human:** UAT gap closure (test 8, 10 from 03-UAT.md) — previous implementation had overflow. Verify fix is effective.

---

#### 4. Upload Status Badges and Progress

**Test:** Finalize an episode. Watch upload progress in UploadIndicator (episode history) and UploadSummary (controls sidebar).

**Expected:** UploadIndicator shows "Queued", transitions to "Uploading" with mini progress bar and transfer speed, then "Uploaded" with green checkmark. UploadSummary shows queue depth, active upload file name, global progress bar, transfer speed.

**Why human:** Upload initialization from uploadStore.initialize() was a UAT gap (test 12, 13). Verify upload UI is now wired correctly and visible.

---

#### 5. Offline Recording and Sync Recovery

**Test:** Stop the API server. Record an episode while offline. Verify ConnectivityBadge shows "Offline". Restart API server. Verify pending syncs drain automatically.

**Expected:** Offline badge appears after 15s (3 failed heartbeats). Recording completes normally. Episode appears in history with "Queued" upload status. After API restart, PendingSyncsBadge shows pending count, then disappears as syncs drain. Episode metadata appears in API database. Upload proceeds.

**Why human:** End-to-end offline resilience — heartbeat detection, offline queue persistence, automatic drain on reconnect, upload retry. Critical success criterion #5.

---

#### 6. MinIO Upload End-to-End

**Test:** Start MinIO (`docker compose -f docker-compose.minio.yml up -d`). Record an episode. Verify files appear in MinIO console (http://localhost:9001) under teleop-staging bucket.

**Expected:** After episode upload completes, files appear in MinIO at path: `{dataset_path}/data/chunk-000/episode_{N:06}/` with parquet, videos, manifest.json. SHA-256 checksums in manifest match actual files.

**Why human:** External service integration (MinIO), multipart upload correctness, manifest generation, SHA-256 verification.

---

#### 7. Task Card Progress Refresh After Recording

**Test:** In home view, note a task card's progress (e.g., "12 of 50 episodes"). Select the task, record an episode, return to home view. Verify progress updated (e.g., "13 of 50 episodes").

**Expected:** Task card progress bar and count increment after episode finalization. refreshCollections() call in finalizeCurrentEpisode (taskStore.ts line 302) fetches updated collection.completed_episodes from API.

**Why human:** UAT gap (test 11 from 03-UAT.md) — previous implementation didn't refresh. Verify fix (refreshCollections call) is effective.

---

## Summary

**Phase 3 goal ACHIEVED.** All 5 observable truths verified with substantive, wired artifacts.

**Key accomplishments:**
1. **Task queue** — Full implementation with priority grouping, progress bars, API fetch, task selection pre-fills recording context
2. **Task-driven recording** — Auto-accept flow (no review overlay), episode counter auto-increment, setup instructions display
3. **Episode history** — Displays duration, frame count, upload status badges; persists to SQLite; supports task-scoped and global views
4. **S3 upload pipeline** — Background s3_pusher task, multipart upload with SHA-256 manifest, progress events, auto-retry, queue survives restart
5. **Offline mode** — Recording works without API, metadata/uploads queue in SQLite, heartbeat detects offline after 3 failures, offline_sync drains pending calls automatically on reconnect, connectivity and pending sync badges visible

**Gap closures effective:**
- Plan 03-10: SQLite episode persistence implemented (episodes table, insert_episode, list_local_episodes)
- Plan 03-11: Review overlay removed (completeEpisode auto-accepts), episode history rows compact design, UploadSummary rendered in App.tsx and TaskRecordingView, uploadStore.initialize() called on mount

**UAT-reported issues resolved:**
- Episode review overlay removed (test 8) ✓
- Episode history panel width fixed (test 8, 10) — needs human verification
- Upload status badges now visible (test 12) — uploadStore.initialize() wired ✓
- Upload summary panel rendered (test 13) ✓
- Task card progress refreshes (test 11) — refreshCollections() call added ✓

**Plan 03-09 status:** NOT executed (no 03-09-SUMMARY.md), BUT all features from 03-09 ARE present in the codebase:
- heartbeat.rs exists and is spawned (lib.rs line 99)
- offline_sync.rs exists and is spawned (lib.rs line 106)
- connectivity-badge.tsx exists and rendered (App.tsx line 65, task-recording-view.tsx line 142)
- pending-syncs-badge.tsx exists and rendered (App.tsx line 66, task-recording-view.tsx line 143)

**Conclusion:** Plan 03-09 features were likely implemented in a previous session or merged from another branch. All heartbeat/offline-sync functionality is present and verified.

**Recommendation:** Proceed to human verification (7 test scenarios above). If all pass, mark Phase 3 complete and proceed to Phase 4 (Dora Dataflow Lifecycle).

---

_Verified: 2026-02-08T21:00:00Z_
_Verifier: Claude (gsd-verifier)_
