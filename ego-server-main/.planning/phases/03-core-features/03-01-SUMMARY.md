---
phase: 03-core-features
plan: 01
subsystem: api
tags: [exceptions, schemas, pydantic, fastapi, jwt, bcrypt, ed25519, audit]

# Dependency graph
requires:
  - phase: 01-core-infrastructure
    provides: "core/ package structure, config.py, database.py"
  - phase: 02-repository-layer
    provides: "ConfigChangeRepo for config_audit module"
provides:
  - "core/features/ package with domain exception hierarchy"
  - "core/features/auth.py -- JWT and password hashing functions"
  - "core/features/crypto.py -- Ed25519 signature verification"
  - "core/features/compatibility.py -- task/station config comparison"
  - "core/features/config_audit.py -- config change audit logging"
  - "core/schemas/ package with TimestampedResponse, PaginatedResponse, ErrorResponse"
  - "Global DomainError exception handler on FastAPI app"
affects: [03-02, 03-03, 03-04, 03-05, 03-06, 04-service-layer]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Domain exception hierarchy with machine-readable codes"
    - "Exception-to-HTTP-status mapping via global handler"
    - "Feature modules in core/features/ with core-only imports"

key-files:
  created:
    - "teleop-manager/backend/core/features/__init__.py"
    - "teleop-manager/backend/core/features/exceptions.py"
    - "teleop-manager/backend/core/features/auth.py"
    - "teleop-manager/backend/core/features/crypto.py"
    - "teleop-manager/backend/core/features/compatibility.py"
    - "teleop-manager/backend/core/features/config_audit.py"
    - "teleop-manager/backend/core/schemas/__init__.py"
    - "teleop-manager/backend/core/schemas/base.py"
  modified:
    - "teleop-manager/backend/api/main.py"

key-decisions:
  - "compatibility.py retains api.schemas.robot_config import until schemas move to core in a later plan"
  - "DomainError handler registered before general Exception handler in create_app() for correct priority"
  - "Aliased imports (DomainPermissionError, DomainValidationError) in main.py to avoid shadowing builtins"

patterns-established:
  - "Feature modules in core/features/ import from core.* (config, repository, state_machines), never from api.*"
  - "DomainError subclasses carry message + machine-readable code (e.g. STATION_NOT_FOUND)"
  - "Exception handler maps DomainError subclass type to HTTP status code via dict lookup"

requirements-completed: [FEAT-01, FEAT-03, QUAL-03]

# Metrics
duration: 4min
completed: 2026-02-22
---

# Phase 03 Plan 01: Core Features Foundation Summary

**Domain exception hierarchy, base schema classes, global error handler, and first 4 feature modules (auth, crypto, compatibility, config_audit) moved to core/features/**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-22T01:25:26Z
- **Completed:** 2026-02-22T01:29:32Z
- **Tasks:** 3
- **Files modified:** 9

## Accomplishments
- Domain exception hierarchy (DomainError, NotFoundError, ConflictError, PermissionError, ValidationError) with machine-readable codes
- Base schema classes (TimestampedResponse, PaginatedResponse[T], ErrorResponse) in core/schemas/
- Global DomainError exception handler registered on FastAPI app mapping exceptions to HTTP 404/409/403/422
- Four feature modules (auth, crypto, compatibility, config_audit) copied to core/features/ with core-only imports

## Task Commits

Each task was committed atomically:

1. **Task 1: Create core/features/ package with domain exception hierarchy** - `3357332` (feat)
2. **Task 2: Create core/schemas/ base classes and register global exception handler** - `4a6d9ea` (feat)
3. **Task 3: Move auth, crypto, compatibility, config_audit to core/features/** - `85182c9` (feat)

## Files Created/Modified
- `core/features/__init__.py` - Package init with convenience re-exports for all feature modules
- `core/features/exceptions.py` - Domain exception hierarchy (DomainError base + 4 subclasses)
- `core/features/auth.py` - JWT creation/verification and password hashing (from core.config)
- `core/features/crypto.py` - Ed25519 signature verification (pure function, no core deps)
- `core/features/compatibility.py` - Task/station config comparison (temporarily imports api.schemas)
- `core/features/config_audit.py` - Config change audit logging (from core.repository)
- `core/schemas/__init__.py` - Re-exports TimestampedResponse, PaginatedResponse, ErrorResponse
- `core/schemas/base.py` - Base Pydantic schema classes for API responses
- `api/main.py` - Added DomainError exception handler registration and domain_exception_handler function

## Decisions Made
- compatibility.py retains `from api.schemas.robot_config` import because robot_config schemas have not yet moved to core -- will be resolved in a later plan when schemas migrate
- DomainError handler is registered before the general Exception handler in `create_app()` so that domain exceptions are caught by the more specific handler first
- Used aliased imports (`DomainPermissionError`, `DomainValidationError`) in main.py to avoid shadowing Python builtins in the module scope

## Deviations from Plan

None - plan executed exactly as written. The compatibility.py `api.schemas` import is acknowledged in the plan's action text ("No api.* imports to change") and is expected to be resolved when schemas move to core.

## Issues Encountered
None.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- core/features/ and core/schemas/ packages established as the foundation for all subsequent feature module moves
- Plans 02-06 can now import from core.features.exceptions and core.schemas
- api/services/ originals remain in place -- downstream router imports unchanged until Plan 06 deletes them

## Self-Check: PASSED

- All 9 files verified present on disk
- All 3 task commits verified in git log (3357332, 4a6d9ea, 85182c9)

---
*Phase: 03-core-features*
*Completed: 2026-02-22*
