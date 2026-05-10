---
phase: 14-gpu-detection-model-delivery
plan: 01
subsystem: api
tags: [sqlalchemy, alembic, fastapi, vram-gating, gpu, model-registry]

# Dependency graph
requires:
  - phase: existing-model-table
    provides: Base Model schema with id, name, version, checkpoint_path, model_type, config, min_vram_mb
provides:
  - Extended Model table with rich metadata (checkpoint_source, hf_repo_id, tags, input/output shape, is_active)
  - Full CRUD API for models (list, create, get, update, soft-delete)
  - VRAM-filtered model listing endpoint (GET /for-station/{station_id})
  - validate_station_gpu_for_model helper for VRAM gating at task assignment
  - Heartbeat GPU static info persistence into station.gpu_info
affects:
  - 14-02 (webapp Models page uses these API endpoints)
  - 14-03 (station GPU detection feeds heartbeat GPU data)
  - 14-04 (model download uses checkpoint_source, hf_repo_id fields)
  - 14-05 (VRAM gating uses validate_station_gpu_for_model at task assignment)

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "VRAM gating via validate_station_gpu_for_model (reusable in task assignment)"
    - "Soft-delete pattern with is_active + include_inactive query param"
    - "Heartbeat GPU persistence: gpu_status.static -> station.gpu_info"

key-files:
  created:
    - api/migrations/versions/01820830b417_extend_model_schema_phase14.py
  modified:
    - api/models/task.py
    - api/schemas/model.py
    - api/routers/models.py
    - api/services/station_service.py

key-decisions:
  - "Soft-delete for models (is_active=False) instead of hard delete"
  - "VRAM gating returns 422 with specific station/model names and VRAM amounts in error message"
  - "for-station endpoint excludes all VRAM-requiring models when station has no GPU (not just insufficient VRAM)"
  - "Heartbeat GPU persistence is additive -- only updates station.gpu_info when gpu_status.static is present"

patterns-established:
  - "VRAM-filtered listing: filter in Python after query (simple, correct for small model counts)"
  - "Role-gated endpoints: require_role('manager', 'admin') for model mutation"

# Metrics
duration: 4min
completed: 2026-02-15
---

# Phase 14 Plan 01: Model Schema & API Foundation Summary

**Extended Model table with 10 metadata columns, full CRUD + VRAM-filtered listing, heartbeat GPU persistence, and VRAM gating validation**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-14T23:49:50Z
- **Completed:** 2026-02-14T23:53:29Z
- **Tasks:** 2
- **Files modified:** 4

## Accomplishments
- Model table extended with 10 new columns (description, checkpoint_source, hf_repo_id, hf_revision, checkpoint_sha256, checkpoint_size_bytes, tags, input_shape, output_shape, is_active)
- Full CRUD API: list (active-only by default), create, get, update (PATCH), soft-delete (DELETE)
- VRAM-filtered model listing at GET /api/v1/models/for-station/{station_id}
- validate_station_gpu_for_model produces exact error messages matching CONTEXT.md format
- Heartbeat handler persists GPU static info into station.gpu_info column

## Task Commits

Each task was committed atomically:

1. **Task 1: Extend Model schema and create Alembic migration** - `90a9996` (feat)
2. **Task 2: Enhanced models router + heartbeat GPU persistence + VRAM gating** - `f1733b5` (feat)

## Files Created/Modified
- `api/models/task.py` - Extended Model class with 10 new columns
- `api/schemas/model.py` - ModelCreate, ModelUpdate, ModelResponse with all new fields
- `api/routers/models.py` - Full CRUD + VRAM-filtered listing + validate_station_gpu_for_model
- `api/services/station_service.py` - GPU static info persistence in process_heartbeat
- `api/migrations/versions/01820830b417_extend_model_schema_phase14.py` - Alembic migration adding columns

## Decisions Made
- Soft-delete for models (is_active=False) instead of hard delete -- preserves referential integrity with tasks that reference models
- VRAM gating error messages include station name, station VRAM, model name, and required VRAM for clear user feedback
- for-station endpoint excludes all VRAM-requiring models when station has no GPU available (not just when VRAM is insufficient)
- GPU static info persistence is additive and idempotent -- only updates when gpu_status.static key is present in heartbeat payload

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
- Alembic autogenerate detected spurious drift (nullable changes, constraint differences) from other tables. Manually trimmed migration to only include Model schema changes.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Model API endpoints ready for webapp Models page (plan 14-02)
- validate_station_gpu_for_model ready for task assignment gating (plan 14-05)
- station.gpu_info column ready to receive GPU data from station heartbeat (plan 14-03)
- All new columns have sensible defaults (checkpoint_source="minio", is_active=true) so existing models continue to work

## Self-Check: PASSED

---
*Phase: 14-gpu-detection-model-delivery*
*Completed: 2026-02-15*
