---
phase: 03-data-collection-workflow
plan: 02
subsystem: api-client
tags: [rust, reqwest, serde, api-client, collections, episodes, uploads, heartbeat, sync]

# Dependency graph
requires:
  - phase: 02b-station-identity-auth
    provides: "ApiClient with Ed25519 signing middleware, Bearer token auth, login/refresh"
provides:
  - "Rust API types: CollectionResponse, TaskResponse, Episode/Upload CRUD types"
  - "Rust API types: HeartbeatPayload, SyncOperation, SyncPushRequest/Response"
  - "ApiClient methods: get_my_collections, get_task, episode CRUD, upload CRUD"
  - "ApiClient methods: send_heartbeat (station-sig), sync_push (station-sig)"
  - "authed_post/authed_patch private helpers with 401 auto-refresh retry"
affects:
  - 03-03-offline-queue
  - 03-04-task-queue
  - 03-05-recording
  - 03-06-upload
  - 03-07-heartbeat

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "authed_post/authed_patch follow same retry-on-401 pattern as authed_get"
    - "require_access_token() extracts token-or-error to reduce duplication"
    - "Station-sig-only endpoints (heartbeat, sync) use self.client directly, no Bearer"
    - "All response types use serde(default) for forward-compat with API changes"
    - "All optional request fields use skip_serializing_if for clean JSON payloads"

key-files:
  created: []
  modified:
    - "station/src-tauri/src/api_client/models.rs"
    - "station/src-tauri/src/api_client/client.rs"

key-decisions:
  - "Types match actual Python schemas exactly (field names, optionality) not plan's approximate spec"
  - "HeartbeatPayload uses dict-like serde_json::Value fields matching station.py schema"
  - "SyncPushRequest includes station_id field as required by sync/push endpoint"
  - "SyncPushResponse.errors typed as Vec<serde_json::Value> for flexibility (API returns dicts)"
  - "authed_post and authed_patch are separate methods (not generic) for clarity"

patterns-established:
  - "401 retry pattern: raw_ method + wrapper with refresh_token + retry"
  - "Station-sig endpoints bypass Bearer auth, rely on middleware signing only"

# Metrics
duration: 6min
completed: 2026-02-08
---

# Phase 3 Plan 02: Rust API Client Extension Summary

**Extended ApiClient with 12 new types and 9 new methods covering collections, episodes, uploads, heartbeat, and offline sync push -- all downstream plans can call the API without adding HTTP logic.**

## Performance

- **Duration:** 6 min
- **Started:** 2026-02-08T01:36:23Z
- **Completed:** 2026-02-08T01:42:44Z
- **Tasks:** 2
- **Files modified:** 2

## Accomplishments
- Added 12 request/response types to models.rs matching Python API schemas exactly
- Added 9 public API methods to client.rs (collections, episodes, uploads, heartbeat, sync)
- Added authed_post/authed_patch private helpers with automatic 401 token refresh retry
- Refactored raw_authed_get into shared require_access_token pattern

## Task Commits

Each task was committed atomically:

1. **Task 1: Add API request/response types to models.rs** - `6f5d855` (feat)
2. **Task 2: Add API client methods for Phase 3 endpoints** - `be06ea4` (feat)

## Files Created/Modified
- `station/src-tauri/src/api_client/models.rs` - Added CollectionResponse, TaskResponse, EpisodeCreate/Update/Response, UploadCreate/Update/Response, HeartbeatPayload, SyncOperation, SyncPushRequest, SyncPushResponse
- `station/src-tauri/src/api_client/client.rs` - Added get_my_collections, get_task, create_episode, update_episode, list_episodes, create_upload, update_upload, send_heartbeat, sync_push; added authed_post, authed_patch, raw_authed_post, raw_authed_patch, require_access_token helpers

## Decisions Made
- Types match actual Python API schemas exactly rather than plan's approximate spec (e.g., HeartbeatPayload uses dict-like serde_json::Value fields for teleop_status/recording_status/disk_usage/upload_queue/gpu_status matching station.py, not the plan's simpler scalar fields)
- SyncPushRequest includes station_id field as required by the actual sync/push endpoint (plan omitted it)
- SyncPushResponse includes skipped count field matching actual API response
- SyncOperation includes queued_at timestamp field matching actual API schema
- UploadCreate/Update fields expanded to match actual API (local_directory, transfer_speed_bps, attempt_count, etc.)

## Deviations from Plan

None - plan executed as written. Type fields were adjusted to match actual API schemas (which is the plan's intent -- "matching the Python API schemas").

## Issues Encountered

- Pre-existing untracked `offline_queue.rs` file was temporarily causing compilation errors during git stash/unstash operations. The file was from a prior session's work-in-progress and is not part of this plan. Compilation ultimately passed with only warnings.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- All API types and methods needed by downstream plans (task queue, recording, upload, offline sync) are available
- Downstream plans can import from api_client::models and call ApiClient methods directly
- No blockers for Phase 3 plans 03-09

## Self-Check: PASSED

---
*Phase: 03-data-collection-workflow*
*Completed: 2026-02-08*
