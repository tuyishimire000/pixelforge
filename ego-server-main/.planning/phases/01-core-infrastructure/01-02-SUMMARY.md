---
phase: 01-core-infrastructure
plan: "02"
subsystem: database
tags: [sqlalchemy, declarative-base, model-registry, fk-ordering]

# Dependency graph
requires:
  - phase: 01-core-infrastructure
    provides: "core/ package skeleton with Base-only stub at core/models/__init__.py (Plan 01)"
provides:
  - "20 SQLAlchemy model files in core/models/ with imports updated to core.models"
  - "core/models/__init__.py with FK-ordered imports of all 25 model classes"
  - "from core.models import <any model> resolves without ImportError"
  - "len(Base.metadata.tables) == 25 verified"
affects: [01-03-PLAN, 01-04-PLAN]

# Tech tracking
tech-stack:
  added: []
  patterns: ["FK-dependency-ordered imports in __init__.py to avoid SQLAlchemy mapper race conditions", "from core.models import Base pattern -- Base defined before model imports in __init__.py, safe for circular import"]

key-files:
  created:
    - "teleop-manager/backend/core/models/user.py"
    - "teleop-manager/backend/core/models/invitation.py"
    - "teleop-manager/backend/core/models/password_reset.py"
    - "teleop-manager/backend/core/models/station.py"
    - "teleop-manager/backend/core/models/task.py"
    - "teleop-manager/backend/core/models/collection.py"
    - "teleop-manager/backend/core/models/episode.py"
    - "teleop-manager/backend/core/models/trial.py"
    - "teleop-manager/backend/core/models/upload.py"
    - "teleop-manager/backend/core/models/collection_operator.py"
    - "teleop-manager/backend/core/models/task_dataset.py"
    - "teleop-manager/backend/core/models/camera_module.py"
    - "teleop-manager/backend/core/models/saved_robot_config.py"
    - "teleop-manager/backend/core/models/config_change.py"
    - "teleop-manager/backend/core/models/shift.py"
    - "teleop-manager/backend/core/models/qc_assignment.py"
    - "teleop-manager/backend/core/models/vocabulary.py"
    - "teleop-manager/backend/core/models/annotation.py"
    - "teleop-manager/backend/core/models/annotation_assignment.py"
    - "teleop-manager/backend/core/models/ensemble_run.py"
  modified:
    - "teleop-manager/backend/core/models/__init__.py"

key-decisions:
  - "Model files COPIED (not moved) from api/models/ to core/models/ -- api/models/ left intact for existing app compatibility until full refactor complete"
  - "Each model file uses 'from core.models import Base' -- safe because Base is defined first in __init__.py before model imports"
  - "api.config imports (invitation.py, password_reset.py) left as-is -- config.py moves in Plan 03"
  - "FK-ordered import sequence in __init__.py taken directly from existing api/models/__init__.py (verified FK-correct)"

patterns-established:
  - "Model copy pattern: copy to core/models/, update only api.models -> core.models imports, leave api.config imports for later plan"
  - "FK-ordered registry: __init__.py imports models in FK-dependency order with inline FK graph documentation"

requirements-completed: [CORE-01]

# Metrics
duration: 5min
completed: 2026-02-21
---

# Phase 1 Plan 02: Model Files Copy and FK-Ordered Registry Summary

**20 SQLAlchemy model files copied to core/models/ with FK-ordered __init__.py registry exposing all 25 model classes via single import**

## Performance

- **Duration:** 5 min
- **Started:** 2026-02-21T21:26:58Z
- **Completed:** 2026-02-21T21:32:36Z
- **Tasks:** 3 (2 auto + 1 human-verify checkpoint)
- **Files modified:** 21

## Accomplishments
- Copied all 20 SQLAlchemy model files from `api/models/` to `core/models/` with `from api.models import Base` updated to `from core.models import Base` in every file
- Replaced the Base-only stub in `core/models/__init__.py` with FK-dependency-ordered imports of all 25 model classes, including inline FK graph documentation
- Verified `len(Base.metadata.tables) == 25` -- all 25 tables registered correctly
- Preserved `episode.py` partial unique index `uq_episodes_collection_index_station` verbatim
- Confirmed `api/models/` is untouched -- existing application continues to work from `api.models`

## Task Commits

Each task was committed atomically:

1. **Task 1: Copy all 20 model files to core/models/ and update internal imports** - `9f125cd` (feat)
2. **Task 2: Replace core/models/__init__.py stub with complete FK-ordered registry** - `f9719ae` (feat)
3. **Task 3: Human-verify checkpoint** - APPROVED (user confirmed `len(Base.metadata.tables) == 25`)

## Files Created/Modified
- `teleop-manager/backend/core/models/user.py` - User and Session models
- `teleop-manager/backend/core/models/invitation.py` - Invitation model (retains api.config import)
- `teleop-manager/backend/core/models/password_reset.py` - PasswordReset model (retains api.config import)
- `teleop-manager/backend/core/models/station.py` - Station and StationEvent models
- `teleop-manager/backend/core/models/task.py` - Task and Model models
- `teleop-manager/backend/core/models/collection.py` - TaskCollection model
- `teleop-manager/backend/core/models/episode.py` - Episode model with partial unique index
- `teleop-manager/backend/core/models/trial.py` - Trial model
- `teleop-manager/backend/core/models/upload.py` - DatasetUpload and QcResult models
- `teleop-manager/backend/core/models/collection_operator.py` - CollectionOperator junction table
- `teleop-manager/backend/core/models/task_dataset.py` - TaskDataset model
- `teleop-manager/backend/core/models/camera_module.py` - CameraModule lookup table
- `teleop-manager/backend/core/models/saved_robot_config.py` - SavedRobotConfig lookup table
- `teleop-manager/backend/core/models/config_change.py` - ConfigChange audit log
- `teleop-manager/backend/core/models/shift.py` - OperatorShift tracking
- `teleop-manager/backend/core/models/qc_assignment.py` - QcAssignment model
- `teleop-manager/backend/core/models/vocabulary.py` - Vocabulary and TaskVocabulary models
- `teleop-manager/backend/core/models/annotation.py` - Annotation model
- `teleop-manager/backend/core/models/annotation_assignment.py` - AnnotationAssignment model
- `teleop-manager/backend/core/models/ensemble_run.py` - EnsembleRun model
- `teleop-manager/backend/core/models/__init__.py` - FK-ordered registry of all 25 model classes

## Decisions Made
- **Copy not move:** Model files are copied from `api/models/` to `core/models/`, not moved. The existing `api/models/` directory is left intact so the running application continues to work from `api.models` imports until the full refactor is complete across all 8 phases.
- **Base import pattern:** Each model file uses `from core.models import Base`. This is safe because `core/models/__init__.py` defines `Base` before any model import lines, so when Python re-enters the partially-initialized module, `Base` is already available.
- **api.config left as-is:** Two model files (`invitation.py`, `password_reset.py`) reference `from api.config import settings` for token expiry defaults. These imports are intentionally left unchanged -- `config.py` moves to `core/` in Plan 03.
- **FK import order:** The import order in `__init__.py` is taken directly from the existing `api/models/__init__.py`, which was already verified FK-correct. No reordering needed.

## Deviations from Plan

None -- plan executed exactly as written.

## Issues Encountered
None.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- `from core.models import <any model>` resolves -- all subsequent plans can import models from the new location
- `len(Base.metadata.tables) == 25` verified by both automation and human -- safe for Alembic operations in Plan 04
- `api/models/` untouched -- no risk of breaking the running application
- Two model files retain `from api.config import settings` -- these will be updated when Plan 03 moves config.py to `core/`
- Ready for Plan 03 (config.py and database.py copy)

## Self-Check: PASSED

All 21 files verified present (20 model files + __init__.py), both commits verified in git log (9f125cd, f9719ae), SUMMARY.md verified present.

---
*Phase: 01-core-infrastructure*
*Completed: 2026-02-21*
