---
phase: 06-manager-dashboard
plan: 15
subsystem: station-uploads
tags: [s3, uploads, postgresql, api-client, dashboard, offline-queue]
depends_on:
  requires: [06-01, 06-13]
  provides: [postgresql-upload-tracking, dashboard-upload-visibility]
  affects: [06-16]
tech_stack:
  added: []
  patterns: [best-effort-api-calls, offline-queue-fallback, lifecycle-status-updates]
key_files:
  created: []
  modified:
    - station/src-tauri/src/commands.rs
    - station/src-tauri/src/s3_pusher.rs
    - station/src-tauri/src/api_client/models.rs
decisions:
  - id: "06-15-01"
    title: "API upload ID stored in SQLite upload_queue.upload_id"
    rationale: "Reused existing nullable upload_id column (was unused) to store the PostgreSQL upload record ID, avoiding schema migration"
  - id: "06-15-02"
    title: "Upload registration only when API episode creation succeeds"
    rationale: "Cannot create an upload record referencing a non-existent episode_id; offline episodes queue the create_upload via sync system instead"
  - id: "06-15-03"
    title: "Default derive added to UploadUpdate"
    rationale: "All fields are Option<T>, Default enables ergonomic struct construction with ..Default::default()"
metrics:
  duration: 4min
  completed: 2026-02-10
---

# Phase 6 Plan 15: Wire Upload Pipeline to PostgreSQL API Summary

Station upload pipeline now registers uploads with the PostgreSQL API during finalize_episode and updates status throughout the S3 upload lifecycle, making uploads visible in the manager dashboard.

## What Was Done

### Task 1: Call create_upload in finalize_episode
- Added `UploadCreate` import to commands.rs
- After step 3 (API episode creation), added a new step 4b that calls `api_client.create_upload()` to register the upload in PostgreSQL
- The API upload record ID is stored in the SQLite `upload_queue.upload_id` field for later status updates by the s3_pusher
- If the API is unreachable, the `create_upload` call is queued via `offline_queue::enqueue_api_call()` with idempotency key `upload:{collection_id}:{episode_index}`
- Only attempts registration when the API episode creation succeeded (need valid episode_id)
- Commit: 6ac2949

### Task 2: Update upload status in API during S3 upload lifecycle
- Added `UploadUpdate` import to s3_pusher.rs
- Added `Default` derive to `UploadUpdate` struct in models.rs (all fields are Option)
- Added three API update calls in `run_upload_loop`:
  1. **START**: Updates API status to `in_progress` with `started_at` timestamp before `process_upload`
  2. **COMPLETION**: Updates API status to `completed` with `completed_at` timestamp after successful upload
  3. **FAILURE**: Updates API status to `failed` with `error_message` and `attempt_count` on upload failure
- All API calls are best-effort (wrapped in `let _ =`); local SQLite queue remains the source of truth
- Commit: 2f083e2

## Task Commits

| Task | Name | Commit | Files |
|------|------|--------|-------|
| 1 | Call create_upload in finalize_episode | 6ac2949 | commands.rs |
| 2 | Update upload status in API during S3 upload lifecycle | 2f083e2 | s3_pusher.rs, models.rs |

## Decisions Made

1. **API upload ID stored in SQLite upload_queue.upload_id** -- Reused the existing nullable `upload_id` column (previously unused at the SQLite level) to store the PostgreSQL upload record ID, avoiding any schema migration.

2. **Upload registration only when API episode creation succeeds** -- Cannot create an upload record referencing a non-existent episode_id in PostgreSQL. When offline, both `create_episode` and `create_upload` are queued via the sync system and replayed together on reconnect.

3. **Default derive added to UploadUpdate** -- Since all fields are `Option<T>`, deriving `Default` enables ergonomic partial updates like `UploadUpdate { status: Some("completed".to_string()), ..Default::default() }`.

## Deviations from Plan

None -- plan executed exactly as written.

## Verification

- `cargo check` passes with 0 errors (20 pre-existing warnings)
- `grep -c 'create_upload' commands.rs` returns 2 (API call + offline queue fallback)
- `grep -c 'update_upload' s3_pusher.rs` returns 3 API update_upload calls (start, complete, fail)
- Offline fallback verified: `enqueue_api_call` called with "create_upload" op type

## Next Phase Readiness

This plan completes the data pipeline from station to PostgreSQL for uploads. Plan 06-16 (the remaining gap closure plan) can proceed independently.

## Self-Check: PASSED
