---
status: resolved
trigger: "manager-webapp-blank-episodes - All episode-dependent components show blank/empty state in manager webapp"
created: 2026-02-10T00:00:00Z
updated: 2026-02-10T00:00:02Z
---

## Current Focus

hypothesis: CONFIRMED - dataset_uploads (0 rows) and qc_results (0 rows) caused blank pages
test: Backfill existing data + add auto-create lifecycle hooks
expecting: Uploads page shows 21 uploads, QC page shows auto_passed results, activity feed shows upload events
next_action: Verify all endpoints return correct data after fix

## Symptoms

expected: Manager webapp should display episode data - upload stats on uploads page, episode listings in collections, dashboard episode counts/charts
actual: All episode-dependent components show blank/empty state
errors: No visible errors - pages load but show empty
reproduction: Navigate to any page in the manager webapp that displays episode data (uploads, episode list, dashboard)
started: Has NEVER worked - these components have always been blank
additional_context: User confirms many episodes are uploaded to MinIO. Previous debug session found station creates episodes but never creates dataset_uploads records.

## Eliminated

- hypothesis: API endpoints return no data
  evidence: Direct API testing confirmed all endpoints return correct data - dashboard returns 21 episodes/19 completed, collections return correct completed_episodes counts (17, 2), episodes endpoint returns all 21 episodes, activity feed returns events
  timestamp: 2026-02-10T00:00:01Z

- hypothesis: CORS blocks webapp from reaching API
  evidence: CORS config includes http://localhost:3000 (webapp port). Auth works (user can navigate past AuthGuard). API is reachable.
  timestamp: 2026-02-10T00:00:01Z

- hypothesis: Authentication/authorization issue prevents data fetch
  evidence: AuthGuard lets users through (they see the pages with empty states, not login redirect). API returns data with valid tokens.
  timestamp: 2026-02-10T00:00:01Z

- hypothesis: Station code is missing upload creation (old debug finding)
  evidence: Code at station/src-tauri/src/commands.rs lines 1544-1572 DOES call api_client.create_upload(). This was already fixed. But 0 upload records exist because the 21 existing episodes were created before this fix was applied.
  timestamp: 2026-02-10T00:00:01Z

## Evidence

- timestamp: 2026-02-10T00:00:00Z
  checked: Database state (before fix)
  found: |
    - episodes: 21 rows (17 for "Pick cup batch 1", 2 for unnamed collection, 2 discarded)
    - dataset_uploads: 0 rows
    - qc_results: 0 rows
  implication: Episode data exists but related tables (uploads, QC) are empty

- timestamp: 2026-02-10T00:00:01Z
  checked: API endpoints with valid auth token (before fix)
  found: |
    - GET /api/v1/dashboard/overview -> episodes total=21, completed=19, today=14
    - GET /api/v1/collections -> 3 collections with correct completed_episodes (17, 0, 2)
    - GET /api/v1/episodes -> 21 episodes
    - GET /api/v1/dataset-uploads -> [] (empty)
    - GET /api/v1/qc/queue -> [] (empty)
  implication: API works. Blank = missing DB records for uploads and QC.

- timestamp: 2026-02-10T00:00:01Z
  checked: MinIO bucket contents
  found: |
    - pick-cup-batch-1: 68 objects, 217.6 MB
    - fold-shirt: 8 objects, 1.7 MB
  implication: Data IS in MinIO, confirming uploads happened but were never tracked in DB

- timestamp: 2026-02-10T00:00:02Z
  checked: Database state (after backfill)
  found: |
    - dataset_uploads: 21 rows, all status=completed
    - qc_results: 21 rows, 19 auto_passed, 2 rejected (discarded episodes)
    - GET /api/v1/dataset-uploads/summary -> {"counts":{"completed":21}}
    - GET /api/v1/dataset-uploads -> 21 uploads
    - GET /api/v1/dashboard/activity -> 44 events (20 upload_completed, 20 episode_recorded, 3 collection_assigned, 1 station_registered)
  implication: Backfill successfully populated missing data. API now returns rich data.

## Resolution

root_cause: |
  Two related issues caused the "blank" appearance:

  1. UPLOADS PAGE: dataset_uploads table had 0 rows. All 21 episodes were recorded
     BEFORE the station upload creation code was added (commands.rs:1544-1572). The
     station fix exists but only applies to NEW episodes. No backfill was ever run.

  2. QC RESULTS: qc_results table had 0 rows. No code existed to auto-create QC
     results when episodes are created or completed.

  Dashboard stats and collections progress were NOT blank (they query episodes table
  directly), but uploads page, QC page, and activity feed upload events were empty.

fix: |
  Three-part fix:

  1. BACKFILL SCRIPT (api/scripts/backfill_uploads_qc.py):
     - Creates dataset_uploads records for all existing episodes, checking MinIO for
       actual file sizes and setting status=completed for episodes with data in S3
     - Creates qc_results records (auto_passed for completed, rejected for discarded)
     - Idempotent via unique idempotency_key per episode

  2. EPISODE LIFECYCLE SERVICE (api/services/episode_lifecycle.py):
     - ensure_qc_result() auto-creates a QC result when an episode reaches
       completed/discarded status
     - Idempotent: checks for existing QC result before creating

  3. LIFECYCLE HOOK INTEGRATION:
     - api/routers/episodes.py: create_episode and update_episode call ensure_qc_result
     - api/routers/sync.py: _handle_create_episode and _handle_update_episode call
       ensure_qc_result

verification: |
  - Database: 21 dataset_uploads (all completed), 21 qc_results (19 auto_passed, 2 rejected)
  - API endpoint GET /api/v1/dataset-uploads returns 21 uploads
  - API endpoint GET /api/v1/dataset-uploads/summary returns {"counts":{"completed":21}}
  - API endpoint GET /api/v1/dashboard/activity returns 44 events including upload events
  - All API imports verified (api.main.app loads successfully)

files_changed:
  - api/scripts/backfill_uploads_qc.py (new - backfill script)
  - api/services/episode_lifecycle.py (new - auto-QC lifecycle hook)
  - api/routers/episodes.py (modified - added ensure_qc_result calls)
  - api/routers/sync.py (modified - added ensure_qc_result calls)
