---
phase: 02-repository-layer
plan: 01
subsystem: database
tags: [sqlalchemy, asyncio, repository-pattern, crud, generic-class]

# Dependency graph
requires: []
provides:
  - "25 repository classes covering all SQLAlchemy models with BaseRepository CRUD + domain query methods"
  - "Single import point: from core.repository import XRepo"
  - "Flush-only transaction pattern (no commit in repositories)"
affects: [02-02, 02-03, 02-04]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "BaseRepository[T] generic class with @classmethod CRUD (get, list, create, update, delete)"
    - "Repository accepts AsyncSession as first parameter, never creates its own session"
    - "Repositories flush only, never commit -- caller owns transaction boundary"
    - "Model imports from core.models.X (not api.models.X) for core-package consistency"

key-files:
  created:
    - backend/core/repository/base.py
    - backend/core/repository/__init__.py
    - backend/core/repository/user.py
    - backend/core/repository/station.py
    - backend/core/repository/collection.py
    - backend/core/repository/task.py
    - backend/core/repository/episode.py
    - backend/core/repository/trial.py
    - backend/core/repository/upload.py
    - backend/core/repository/invitation.py
    - backend/core/repository/password_reset.py
    - backend/core/repository/qc_assignment.py
    - backend/core/repository/annotation.py
    - backend/core/repository/vocabulary.py
    - backend/core/repository/ensemble_run.py
    - backend/core/repository/task_dataset.py
    - backend/core/repository/camera_module.py
    - backend/core/repository/saved_robot_config.py
    - backend/core/repository/config_change.py
    - backend/core/repository/shift.py
  modified: []

key-decisions:
  - "Import models from core.models.X (not api.models.X) since repositories live in core/ package"
  - "Complex query stubs (TaskRepo.get_stats, ModelRepo.list_for_station, StationRepo.get_health_summary) raise NotImplementedError -- to be implemented during router migration plans"

patterns-established:
  - "BaseRepository[T] pattern: subclass sets model class attribute, inherits 5 CRUD classmethods"
  - "Every repo method: @classmethod + db: AsyncSession first param + flush-only"
  - "Single import point: from core.repository import XRepo for all 25 repos"

requirements-completed: [REPO-01, REPO-02]

# Metrics
duration: 11min
completed: 2026-02-21
---

# Phase 02 Plan 01: Repository Layer Summary

**Generic BaseRepository[T] with 5 CRUD classmethods plus 25 model-specific repositories with domain query methods, all importable from core.repository**

## Performance

- **Duration:** 11 min
- **Started:** 2026-02-21T22:40:46Z
- **Completed:** 2026-02-21T22:51:18Z
- **Tasks:** 2
- **Files created:** 20

## Accomplishments
- BaseRepository[T] generic class providing get, list, create, update, delete as classmethods with AsyncSession parameter and flush-only pattern
- 25 repository classes across 19 module files covering all SQLAlchemy models
- Domain-specific custom query methods: EpisodeRepo (5 methods), QcResultRepo (6 methods), CollectionRepo (3 methods), and more
- Single import point via __init__.py with __all__ listing all 25 classes

## Task Commits

Each task was committed atomically:

1. **Task 1: Create BaseRepository and Tier 1 simple CRUD repositories** - `54b0c72` (feat)
2. **Task 2: Create Tier 2 and Tier 3 repositories with custom query methods** - `3a1571c` (feat)

## Files Created/Modified
- `backend/core/repository/base.py` - Generic BaseRepository[T] with 5 CRUD classmethods
- `backend/core/repository/__init__.py` - Re-exports all 25 repository classes with __all__
- `backend/core/repository/user.py` - UserRepo (get_by_email, get_operators_pending) + SessionRepo
- `backend/core/repository/station.py` - StationRepo (get_by_public_key, get_health_summary stub) + StationEventRepo
- `backend/core/repository/collection.py` - CollectionRepo (list_active, list_for_operator, get_top_in_progress) + CollectionOperatorRepo
- `backend/core/repository/task.py` - TaskRepo (list_active, get_stats stub) + ModelRepo (list_for_station stub, list_active)
- `backend/core/repository/episode.py` - EpisodeRepo (list_by_collection, count_completed, count_by_status, get_weekly_count, check_natural_key_exists)
- `backend/core/repository/trial.py` - TrialRepo (list_by_collection, count_by_collection)
- `backend/core/repository/upload.py` - DatasetUploadRepo (get_completed_for_episode, get_summary_counts) + QcResultRepo (6 custom methods)
- `backend/core/repository/invitation.py` - InvitationRepo (get_by_token, get_pending_for_email)
- `backend/core/repository/password_reset.py` - PasswordResetRepo (CRUD only)
- `backend/core/repository/qc_assignment.py` - QcAssignmentRepo (list_for_collection, list_for_user)
- `backend/core/repository/annotation.py` - AnnotationRepo (list_by_episode, list_by_vocabulary) + AnnotationAssignmentRepo (list_by_task, list_by_user, get_with_episode)
- `backend/core/repository/vocabulary.py` - VocabularyRepo (list_active) + TaskVocabularyRepo (list_by_task)
- `backend/core/repository/ensemble_run.py` - EnsembleRunRepo (list_by_episode, list_pending)
- `backend/core/repository/task_dataset.py` - TaskDatasetRepo (list_by_task)
- `backend/core/repository/camera_module.py` - CameraModuleRepo (CRUD only)
- `backend/core/repository/saved_robot_config.py` - SavedRobotConfigRepo (CRUD only)
- `backend/core/repository/config_change.py` - ConfigChangeRepo (CRUD only)
- `backend/core/repository/shift.py` - OperatorShiftRepo (CRUD only)

## Decisions Made
- **Import from core.models.X (not api.models.X):** The plan specified `api.models.X` imports, but since repositories live in `core/repository/`, importing from `core.models.X` avoids a cross-package dependency from `core/` to `api/`. The `core/models/__init__.py` explicitly states models should be imported from `core.models`. [Rule 1 - Bug: incorrect import path]
- **Complex query stubs raise NotImplementedError:** TaskRepo.get_stats (90+ line multi-join aggregation), ModelRepo.list_for_station (requires station GPU info join), and StationRepo.get_health_summary (dashboard aggregation) are left as stubs. These will be implemented during router migration plans (02-03, 02-02) when the actual query logic is being moved from routers.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Corrected model import paths from api.models to core.models**
- **Found during:** Task 1 (BaseRepository and Tier 1 repos)
- **Issue:** Plan specified `from api.models.X import Y` but repositories live in `core/` package. Importing from `api.models` would create an incorrect cross-package dependency. The `core/models/__init__.py` explicitly says to import from `core.models`.
- **Fix:** Used `from core.models.X import Y` in all repository files
- **Files modified:** All 19 repository module files
- **Verification:** All files parse correctly; import paths match package structure
- **Committed in:** 54b0c72 and 3a1571c

---

**Total deviations:** 1 auto-fixed (1 bug)
**Impact on plan:** Essential correctness fix for package structure. No scope creep.

## Issues Encountered
- SQLAlchemy not installed on system Python (project runs in Docker/deploy environment), so verification was done via AST syntax parsing rather than runtime import. All 20 .py files parse correctly. 25 classes confirmed in __all__. Zero occurrences of forbidden patterns (create_async_engine, async_session_factory, get_db, db.commit).

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- All 25 repository classes ready for Plans 02-04 to migrate db.execute calls from routers and services
- 3 complex query stubs (get_stats, list_for_station, get_health_summary) will be implemented during the migration plans when the actual router queries are visible
- Import pattern established: `from core.repository import XRepo`

## Self-Check: PASSED

- 20/20 repository files found on disk
- Commit 54b0c72 verified in git log
- Commit 3a1571c verified in git log

---
*Phase: 02-repository-layer*
*Completed: 2026-02-21*
