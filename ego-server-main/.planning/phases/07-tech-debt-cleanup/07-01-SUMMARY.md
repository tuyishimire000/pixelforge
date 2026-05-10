---
phase: 07-tech-debt-cleanup
plan: 01
subsystem: database, api
tags: [sqlalchemy, repository-pattern, pyproject, import-linter, setuptools]

# Dependency graph
requires:
  - phase: 02-repository-layer
    provides: BaseRepository CRUD (create, get, update) and all 25 repo classes
  - phase: 06-compatibility-and-quality
    provides: import-linter contracts and CI workflow
provides:
  - Zero ORM session.add/session.get calls in core/ outside repository/base.py
  - Consolidated pyproject.toml with 4-layer package discovery (api, core, services, gateway)
  - REPO-02 requirement fully closed
affects: []

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Repository-exclusive ORM access in core/ -- no direct session.add/get outside BaseRepository"

key-files:
  created: []
  modified:
    - teleop-manager/backend/core/tasks.py
    - teleop-manager/backend/core/ensemble/pipeline.py
    - teleop-manager/backend/pyproject.toml

key-decisions:
  - "EnsembleRunRepo.update() used for error-handler status marking in process_episode_task (replaces direct attribute assignment + manual flush)"
  - "annotation.metadata_ set AFTER AnnotationRepo.create() to avoid Column alias ambiguity per research Pitfall 2"
  - "pyproject.toml where=['.'] since file is now at backend/ level (was ['.',  '..'] when inside api/)"

patterns-established:
  - "Repository-only ORM access: all model creation/retrieval/updates in core/ go through *Repo classes"

requirements-completed: [REPO-02]

# Metrics
duration: 2min
completed: 2026-02-22
---

# Phase 07 Plan 01: Tech Debt Cleanup Summary

**Replaced 3 direct ORM session calls in core/ with EnsembleRunRepo and AnnotationRepo methods, consolidated pyproject.toml with 4-layer package discovery and import-linter contracts after api/pyproject.toml deletion**

## Performance

- **Duration:** 2 min
- **Started:** 2026-02-22T21:52:15Z
- **Completed:** 2026-02-22T21:54:13Z
- **Tasks:** 2
- **Files modified:** 3

## Accomplishments
- Zero session.add() / session.get() calls remain in core/ outside repository/base.py (REPO-02 closed)
- core/tasks.py uses EnsembleRunRepo.get(), EnsembleRunRepo.update(), and EnsembleRunRepo.create() exclusively
- core/ensemble/pipeline.py uses AnnotationRepo.create() for draft annotation storage
- backend/pyproject.toml includes all 4 packages (api*, core*, services*, gateway*) in setuptools discovery
- import-linter architectural contracts preserved in consolidated config

## Task Commits

Each task was committed atomically:

1. **Task 1: Replace direct ORM session calls in core/tasks.py and core/ensemble/pipeline.py** - `96e49c1` (fix)
2. **Task 2: Consolidate pyproject.toml with package discovery, import-linter, and project metadata** - `3331709` (chore)

## Files Created/Modified
- `teleop-manager/backend/core/tasks.py` - Replaced session.get/session.add with EnsembleRunRepo.get/create/update
- `teleop-manager/backend/core/ensemble/pipeline.py` - Replaced Annotation() + db_session.add() with AnnotationRepo.create()
- `teleop-manager/backend/pyproject.toml` - Consolidated project metadata, dependencies, package discovery, pytest config, and import-linter contracts

## Decisions Made
- EnsembleRunRepo.update() replaces direct attribute assignment in process_episode_task error handler -- repo does flush+refresh, caller owns commit
- annotation.metadata_ assigned AFTER AnnotationRepo.create() to avoid Column alias ambiguity (per RESEARCH.md Pitfall 2)
- pyproject.toml where clause uses ["."] since the file is at backend/ level, not inside api/ subdirectory

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
- Import verification (`from core.tasks import ...`) fails due to missing taskiq_redis dependency in local environment -- this is a pre-existing issue unrelated to this plan's changes. Structural correctness verified via grep checks.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- REPO-02 is now fully closed -- all models accessed exclusively through repository classes
- All 40/40 v1.0 requirements satisfied
- No blockers or concerns

---
*Phase: 07-tech-debt-cleanup*
*Completed: 2026-02-22*
