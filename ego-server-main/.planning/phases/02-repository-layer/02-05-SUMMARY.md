---
phase: 02-repository-layer
plan: 05
subsystem: database
tags: [repository-pattern, sqlalchemy, orm, crud, db-add, create-classmethod]

# Dependency graph
requires:
  - phase: 01-core-infrastructure
    provides: "core/ package with models and Base, repository base class with create() classmethod"
provides:
  - "Zero db.add() calls in all router and service files"
  - "All object creation routed through Repo.create(db, ...) classmethods"
  - "Complete repository layer coverage -- no raw ORM session manipulation in routers/services"
affects: [03-service-layer, 04-feature-services, 05-sync-service]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Repo.create(db, **kwargs) for all object creation -- returns refreshed instance"
    - "Repo.create inside db.begin_nested() for savepoint-safe idempotent inserts"
    - "qc_kwargs dict pattern for conditional QcResult creation with shared savepoint"

key-files:
  created: []
  modified:
    - "backend/api/routers/auth.py"
    - "backend/api/routers/sync.py"
    - "backend/api/routers/annotations.py"
    - "backend/api/routers/vocabularies.py"
    - "backend/api/routers/collections.py"
    - "backend/api/routers/episodes.py"
    - "backend/api/routers/me.py"
    - "backend/api/routers/users.py"
    - "backend/api/routers/tasks.py"
    - "backend/api/routers/stations.py"
    - "backend/api/routers/invitations.py"
    - "backend/api/routers/saved_robot_configs.py"
    - "backend/api/routers/camera_modules.py"
    - "backend/api/routers/annotation_assignments.py"
    - "backend/api/routers/ensemble_runs.py"
    - "backend/api/services/config_audit.py"
    - "backend/api/services/station_service.py"
    - "backend/api/services/episode_lifecycle.py"

key-decisions:
  - "Removed unused model imports when model class no longer directly referenced (type hints kept)"
  - "Services included in scope -- config_audit, station_service, episode_lifecycle had 3 db.add() calls that also needed migration"
  - "episode_lifecycle QcResult creation refactored to collect kwargs in dict then pass to Repo.create inside savepoint"
  - "QcAssignmentRepo lazy import in tasks.py promoted to top-level import for consistency"

patterns-established:
  - "All object creation goes through Repo.create(db, **kwargs) -- no direct Model() + db.add() anywhere in routers or services"
  - "Savepoint pattern: Repo.create() inside db.begin_nested() try/except IntegrityError for idempotent inserts"
  - "Routers own commits (db.commit()) -- repos only flush"

requirements-completed: [REPO-01, REPO-02, REPO-03]

# Metrics
duration: 7min
completed: 2026-02-22
---

# Phase 02 Plan 05: db.add() Elimination Summary

**Replaced all 29 db.add() calls across 15 routers and 3 services with Repo.create(db, ...) classmethods, completing repository layer coverage**

## Performance

- **Duration:** 7 min
- **Started:** 2026-02-22T00:25:43Z
- **Completed:** 2026-02-22T00:33:04Z
- **Tasks:** 2
- **Files modified:** 18

## Accomplishments
- Zero db.add() calls remain in any router or service file
- All 26 router db.add() calls replaced with corresponding Repo.create() classmethods
- 3 additional service-level db.add() calls discovered and migrated (config_audit, station_service, episode_lifecycle)
- sync.py savepoint pattern preserved with Repo.create() inside db.begin_nested()
- auth.py session rotation uses SessionRepo.create()
- Batch creation loops (collections, tasks, ensemble_runs, annotation_assignments, invitations) use Repo.create() per iteration
- annotations.py metadata_ attribute handled via kwarg to AnnotationRepo.create()

## Task Commits

Each task was committed atomically:

1. **Task 1: Replace db.add() in auth.py, sync.py, annotations.py, vocabularies.py** - `2d07a37` (feat)
2. **Task 2: Replace db.add() in remaining 11 routers + 3 services, verify zero globally** - `23f21f4` (feat)

## Files Created/Modified
- `backend/api/routers/auth.py` - User, Session, PasswordReset creation via repos (6 replacements)
- `backend/api/routers/sync.py` - Episode, DatasetUpload creation via repos inside savepoints (2 replacements)
- `backend/api/routers/annotations.py` - Annotation creation with metadata_ kwarg (2 replacements)
- `backend/api/routers/vocabularies.py` - Vocabulary, TaskVocabulary creation via repos (2 replacements)
- `backend/api/routers/collections.py` - TaskCollection batch + CollectionOperator via repos (2 replacements)
- `backend/api/routers/episodes.py` - Episode creation via EpisodeRepo (1 replacement)
- `backend/api/routers/me.py` - OperatorShift clock-in via OperatorShiftRepo (1 replacement)
- `backend/api/routers/users.py` - Admin user creation via UserRepo (1 replacement)
- `backend/api/routers/tasks.py` - QcAssignment distribution via QcAssignmentRepo (1 replacement)
- `backend/api/routers/stations.py` - Station creation via StationRepo (1 replacement)
- `backend/api/routers/invitations.py` - Single + bulk invitation via InvitationRepo (2 replacements)
- `backend/api/routers/saved_robot_configs.py` - SavedRobotConfig via repo (1 replacement)
- `backend/api/routers/camera_modules.py` - CameraModule via repo (1 replacement)
- `backend/api/routers/annotation_assignments.py` - Distribute + single create via repo (2 replacements)
- `backend/api/routers/ensemble_runs.py` - EnsembleRun batch via repo (1 replacement)
- `backend/api/services/config_audit.py` - ConfigChange creation via ConfigChangeRepo (1 replacement)
- `backend/api/services/station_service.py` - Station registration via StationRepo (1 replacement)
- `backend/api/services/episode_lifecycle.py` - QcResult creation via QcResultRepo inside savepoint (1 replacement)

## Decisions Made
- Services (config_audit, station_service, episode_lifecycle) included in scope because the plan's success criteria requires zero db.add() in services too
- Unused model imports removed when the model class is no longer directly referenced (kept when still used in type hints or __table__.columns access)
- episode_lifecycle.py QcResult creation refactored to collect kwargs in a dict, then pass to QcResultRepo.create() inside the existing savepoint
- QcAssignmentRepo lazy import in tasks.py promoted to top-level import for consistency with other repos

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing Critical] Migrated 3 service-level db.add() calls**
- **Found during:** Task 2 (global verification)
- **Issue:** Plan only specified 15 router files, but success criteria requires zero db.add() in services too. Three service files (config_audit.py, station_service.py, episode_lifecycle.py) still had db.add() calls.
- **Fix:** Replaced all 3 service db.add() calls with corresponding Repo.create() classmethods
- **Files modified:** backend/api/services/config_audit.py, backend/api/services/station_service.py, backend/api/services/episode_lifecycle.py
- **Verification:** `grep -rn "db\.add(" backend/api/routers/ backend/api/services/` returns zero results
- **Committed in:** 23f21f4 (Task 2 commit)

---

**Total deviations:** 1 auto-fixed (1 missing critical)
**Impact on plan:** Essential for meeting the plan's own success criteria. No scope creep -- these were db.add() calls in services that the plan's verification section explicitly checks.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- Repository layer is now complete: zero raw ORM session manipulation in routers or services
- All data access (reads, writes, updates, deletes) routes through the repository layer
- Phase 02 goal "services will have no data access path other than the repos" is fully satisfied
- Ready for Phase 03 (Service Layer) which will build on the repository abstractions

## Self-Check: PASSED

- 02-05-SUMMARY.md exists
- Commit 2d07a37 (Task 1) exists in git log
- Commit 23f21f4 (Task 2) exists in git log
- All 18 modified files exist on disk
- `grep -rn "db\.add(" backend/api/routers/ backend/api/services/` returns zero results

---
*Phase: 02-repository-layer*
*Completed: 2026-02-22*
