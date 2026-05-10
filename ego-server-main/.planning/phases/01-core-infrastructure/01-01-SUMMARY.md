---
phase: 01-core-infrastructure
plan: "01"
subsystem: database
tags: [sqlalchemy, alembic, declarative-base, package-discovery]

# Dependency graph
requires:
  - phase: none
    provides: "First plan in first phase -- no prior dependencies"
provides:
  - "core/ package root at backend/core/"
  - "core.models.Base (DeclarativeBase stub) importable via pyproject.toml package discovery"
  - "Alembic env.py pointing at core.models.Base for migration metadata"
affects: [01-02-PLAN, 01-03-PLAN, 01-04-PLAN]

# Tech tracking
tech-stack:
  added: []
  patterns: ["setuptools where=['.', '..'] for sibling package discovery across backend/api/ and backend/core/"]

key-files:
  created:
    - "teleop-manager/backend/core/__init__.py"
    - "teleop-manager/backend/core/models/__init__.py"
  modified:
    - "teleop-manager/backend/api/pyproject.toml"
    - "teleop-manager/backend/api/migrations/env.py"

key-decisions:
  - "core/ placed at backend/core/ as sibling to backend/api/, not nested inside api/ -- enables bare 'from core.models import Base' import path matching success criteria"
  - "pyproject.toml uses where=['.', '..'] to discover both api* and core* packages from their respective locations"
  - "Only Base import in env.py updated; api.config import stays until Plan 03 moves config.py"

patterns-established:
  - "Sibling package layout: backend/api/ and backend/core/ as peer packages under backend/"
  - "Base-only stub pattern: core/models/__init__.py contains only DeclarativeBase definition until model imports added in Plan 02"

requirements-completed: [CORE-01]

# Metrics
duration: 2min
completed: 2026-02-21
---

# Phase 1 Plan 01: Core Package Skeleton and Alembic env.py Update Summary

**core/ package skeleton with DeclarativeBase stub at backend/core/models/, pyproject.toml sibling-package discovery, and Alembic env.py updated to import Base from core.models**

## Performance

- **Duration:** 2 min
- **Started:** 2026-02-21T21:21:34Z
- **Completed:** 2026-02-21T21:23:37Z
- **Tasks:** 2
- **Files modified:** 4

## Accomplishments
- Created `core/` package at `backend/core/` as a sibling to `backend/api/`, establishing the shared infrastructure package root
- Created `core/models/__init__.py` with a Base-only DeclarativeBase stub (no model imports yet -- those come in Plan 02)
- Updated `pyproject.toml` package discovery to include `core*` packages using `where = [".", ".."]` for sibling directory resolution
- Updated Alembic `env.py` to import `Base` from `core.models` instead of `api.models`, making the migration system point at the new model registry

## Task Commits

Each task was committed atomically:

1. **Task 1: Create core/ package skeleton and update pyproject.toml** - `3a42926` (feat)
2. **Task 2: Update Alembic env.py to import Base from core.models** - `7ea9ebb` (feat)

## Files Created/Modified
- `teleop-manager/backend/core/__init__.py` - Empty package root for the shared core module
- `teleop-manager/backend/core/models/__init__.py` - DeclarativeBase stub (Base only, no model imports)
- `teleop-manager/backend/api/pyproject.toml` - Added `core*` to package discovery with `where = [".", ".."]`
- `teleop-manager/backend/api/migrations/env.py` - Changed `from api.models import Base` to `from core.models import Base`

## Decisions Made
- **core/ location:** Placed at `backend/core/` as a sibling to `backend/api/`, not nested inside `api/`. This matches the target import path `from core.models import Base` without requiring `from api.core.models import Base`.
- **pyproject.toml `where` directive:** Added `where = [".", ".."]` to `[tool.setuptools.packages.find]` so setuptools scans both the `api/` directory (for `api*` packages) and its parent `backend/` directory (for `core*` packages). This was necessary because `core/` is a sibling directory, not a subdirectory of where `pyproject.toml` lives.
- **Partial env.py update:** Only the `Base` import was changed. The `from api.config import settings` import stays as-is until Plan 03 creates `core/config.py`.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Added `where = [".", ".."]` to pyproject.toml package discovery**
- **Found during:** Task 1 (Create core/ package skeleton)
- **Issue:** The plan specified only adding `"core*"` to the `include` list, but since `core/` is at `backend/core/` (a sibling to `backend/api/` where `pyproject.toml` lives), setuptools could not find the `core` package. `from core.models import Base` failed with `ModuleNotFoundError: No module named 'core'`.
- **Fix:** Added `where = [".", ".."]` to `[tool.setuptools.packages.find]` so setuptools scans both the current directory and the parent directory for package discovery.
- **Files modified:** `teleop-manager/backend/api/pyproject.toml`
- **Verification:** `uv run --project backend/api python -c "from core.models import Base; print('Base OK:', Base)"` succeeds.
- **Committed in:** `3a42926` (Task 1 commit)

---

**Total deviations:** 1 auto-fixed (1 blocking)
**Impact on plan:** The `where` directive was necessary to make the sibling package layout work. No scope creep -- this is a one-line addition to `pyproject.toml` that enables the plan's core design decision.

## Issues Encountered
None beyond the deviation documented above.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- `core/models/__init__.py` exists with Base stub -- ready for Plan 02 to add all 20 model file imports
- `env.py` already points at `core.models.Base` -- safe for model moves in Plan 02
- `alembic.ini` `script_location` unchanged -- migration directory relocation happens in Plan 04
- `from core.models import Base` resolves -- all subsequent plans can import from `core.*`

## Self-Check: PASSED

All files verified present, all commits verified in git log.

---
*Phase: 01-core-infrastructure*
*Completed: 2026-02-21*
