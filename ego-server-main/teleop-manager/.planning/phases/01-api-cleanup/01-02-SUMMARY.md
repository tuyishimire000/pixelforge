---
phase: 01-api-cleanup
plan: 02
subsystem: api
tags: [fastapi, pydantic, crud, state-machine, uploads, qc, trials]

# Dependency graph
requires:
  - phase: 01-api-cleanup plan 01
    provides: state machine transitions (UPLOAD_TRANSITIONS, QC_TRANSITIONS) and models (DatasetUpload, QcResult, Trial)
provides:
  - Upload CRUD router with state machine enforcement (POST, GET list, GET summary, GET by id, PATCH)
  - QC results CRUD router with state machine enforcement (POST, GET queue, GET by id, PATCH)
  - Trial PATCH endpoint with intervention data support
  - Pydantic schemas for uploads, QC, and trial updates
affects: [02a-station-core-shell, 03-upload-pipeline]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "CRUD router pattern: POST create, GET list with filters, GET by id, PATCH with exclude_unset"
    - "State machine enforcement via validate_transition on PATCH status field"
    - "Route ordering: static paths (/summary, /queue) before parameterized paths (/{id})"

key-files:
  created:
    - api/schemas/upload.py
    - api/schemas/qc.py
    - api/routers/uploads.py
    - api/routers/qc.py
    - api/tests/test_uploads.py
    - api/tests/test_qc.py
    - api/tests/test_trials.py
  modified:
    - api/schemas/trial.py
    - api/routers/trials.py
    - api/main.py

key-decisions:
  - "TrialResponse expanded with station_id, operator_id, intervention_count, intervention_events to match model fields"
  - "Upload list uses status_filter query param name to avoid shadowing Python status import"

patterns-established:
  - "CRUD router with state machine: validate_transition on status PATCH, 409 on invalid"
  - "Summary endpoint: func.count() with group_by, returns dict[str, int]"
  - "Test helpers: _create_*_prereqs() create prerequisite entities, return parent ID"

# Metrics
duration: 4min
completed: 2026-02-06
---

# Phase 1 Plan 2: Upload/QC/Trial CRUD Routers Summary

**Upload and QC CRUD routers with state machine enforcement, trial PATCH with DAgger intervention fields, 15 passing tests**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-06T15:26:46Z
- **Completed:** 2026-02-06T15:30:28Z
- **Tasks:** 3
- **Files modified:** 10

## Accomplishments
- Dataset upload CRUD router with 5 endpoints: create, list with station/status filters, summary counts, get by ID, update with state machine enforcement
- QC results CRUD router with 4 endpoints: create, pending review queue, get by ID, update with state machine enforcement
- Trial PATCH endpoint supporting result, duration, metrics, intervention_count, and intervention_events (DAgger workflow fields)
- 15 integration tests passing against PostgreSQL: 6 upload, 5 QC, 4 trial

## Task Commits

Each task was committed atomically:

1. **Task 1: Create Pydantic schemas for uploads, QC, and trial update** - `348d442` (feat)
2. **Task 2: Create upload and QC routers, add Trial PATCH, register in main.py** - `9c914ae` (feat)
3. **Task 3: Write tests for upload, QC, and trial PATCH endpoints** - `99bc446` (test)

## Files Created/Modified
- `api/schemas/upload.py` - UploadCreate, UploadUpdate, UploadResponse, UploadSummary Pydantic schemas
- `api/schemas/qc.py` - QcCreate, QcUpdate, QcResponse Pydantic schemas
- `api/schemas/trial.py` - Added TrialUpdate schema, expanded TrialResponse with intervention fields
- `api/routers/uploads.py` - Dataset upload CRUD router with state machine enforcement on status
- `api/routers/qc.py` - QC results CRUD router with state machine enforcement on status
- `api/routers/trials.py` - Added PATCH /{trial_id} endpoint
- `api/main.py` - Registered uploads and qc routers
- `api/tests/test_uploads.py` - 6 tests: create, list, valid transition, invalid transition 409, summary, 404
- `api/tests/test_qc.py` - 5 tests: create, auto_passed transition, invalid transition 409, queue, flag-approve flow
- `api/tests/test_trials.py` - 4 tests: patch result, intervention data, 404, partial update

## Decisions Made
- Expanded TrialResponse to include station_id, operator_id, intervention_count, and intervention_events fields that exist on the Trial model but were missing from the response schema. This ensures PATCH updates to these fields are visible in API responses.
- Used `status_filter` as the query parameter name in the uploads list endpoint to avoid shadowing.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing Critical] TrialResponse missing model fields**
- **Found during:** Task 1 (Schema creation)
- **Issue:** TrialResponse was missing station_id, operator_id, intervention_count, and intervention_events fields that exist on the Trial model. PATCH updates to these fields would succeed but the response would not include them.
- **Fix:** Added the four missing fields to TrialResponse
- **Files modified:** api/schemas/trial.py
- **Verification:** Tests for intervention_count/intervention_events pass and assert correct values in response
- **Committed in:** 348d442 (Task 1 commit)

---

**Total deviations:** 1 auto-fixed (1 missing critical)
**Impact on plan:** Essential for API response correctness. No scope creep.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- API-02 (uploads), API-03 (QC), API-04 (trial patch) requirements satisfied
- All endpoints follow established CRUD + state machine pattern
- Ready for Plan 03 (remaining API cleanup tasks)
- Upload router ready for Phase 3 (upload pipeline) integration

---
*Phase: 01-api-cleanup*
*Completed: 2026-02-06*

## Self-Check: PASSED
