---
phase: 01-core-infrastructure
plan: "03"
subsystem: infra
tags: [pydantic-settings, sqlalchemy-async, boto3, jwt, ed25519, state-machine, fastapi-depends]

# Dependency graph
requires:
  - phase: 01-core-infrastructure/01
    provides: "core/ package skeleton with __init__.py and pyproject.toml discovery"
  - phase: 01-core-infrastructure/02
    provides: "20 model files in core/models/ with FK-ordered __init__.py registry"
provides:
  - "core/config.py -- Settings class, get_s3_config, get_s3_presign_config, MINIO_BUCKET"
  - "core/database.py -- async engine (pool_size=10), session factory, get_db dependency"
  - "core/s3.py -- S3 client factory functions (no module-level instantiation)"
  - "core/state_machines.py -- 6 transition dicts, validate_transition, EpisodeState and StationState enums"
  - "core/auth_middleware.py -- get_current_user, require_role, require_worker_secret, decode_access_token"
  - "core/station_auth.py -- verify_station_signature, require_approved_station"
affects: [01-04-PLAN, 02-repos, 03-features]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Inlined decode_access_token in auth_middleware.py to avoid cross-package dependency on api.services"
    - "S3 client factory pattern: no module-level boto3 clients -- get_s3_client() creates fresh client per call"
    - "Enum + dict coexistence: EpisodeState/StationState enums alongside transition dicts in same module"

key-files:
  created:
    - teleop-manager/backend/core/config.py
    - teleop-manager/backend/core/database.py
    - teleop-manager/backend/core/s3.py
    - teleop-manager/backend/core/state_machines.py
    - teleop-manager/backend/core/auth_middleware.py
    - teleop-manager/backend/core/station_auth.py
  modified:
    - teleop-manager/backend/core/models/invitation.py
    - teleop-manager/backend/core/models/password_reset.py

key-decisions:
  - "config.py copied verbatim from api/config.py -- no import changes needed (no api.* imports in source)"
  - "decode_access_token inlined in auth_middleware.py (6 lines) to avoid importing from api.services.auth_service"
  - "station_auth.py retains api.services.crypto import -- crypto.py is a pure utility with no api.* deps, will move to core/ in later phase"
  - "invitation.py and password_reset.py updated from api.config to core.config (deferred from Plan 02)"
  - "EpisodeState and StationState enums added alongside existing transition dicts -- additive, not replacing"

patterns-established:
  - "Core infrastructure import pattern: from core.config/database/auth_middleware import <dep>"
  - "require_role returns a callable FastAPI dependency that raises HTTPException(403)"
  - "verify_station_signature is a plain async function (not Depends) -- callers pass db session explicitly"

requirements-completed: [CORE-02, CORE-03, CORE-04, CORE-05, CORE-06]

# Metrics
duration: 4min
completed: 2026-02-21
---

# Phase 1 Plan 03: Core Infrastructure Files Summary

**Six shared infrastructure files (config, database, S3, state machines, auth middleware, station auth) in core/ with all imports resolving via core.* paths**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-21T21:39:46Z
- **Completed:** 2026-02-21T21:44:28Z
- **Tasks:** 2
- **Files modified:** 8

## Accomplishments

- Created all six core infrastructure files: config.py, database.py, s3.py, state_machines.py, auth_middleware.py, station_auth.py
- Every shared dependency (get_db, settings, get_s3_client, get_current_user, require_role, state machine dicts, verify_station_signature) is now importable from core.*
- Added EpisodeState and StationState enum classes to state_machines.py for typed state references
- Inlined decode_access_token in auth_middleware.py to eliminate cross-package dependency on api.services
- Updated invitation.py and password_reset.py to import from core.config (was deferred from Plan 02)

## Task Commits

Each task was committed atomically:

1. **Task 1: Create core/config.py, core/database.py, and core/s3.py** - `8adcf21` (feat)
2. **Task 2: Create core/state_machines.py, core/auth_middleware.py, and core/station_auth.py** - `84e4d68` (feat)

## Files Created/Modified

- `teleop-manager/backend/core/config.py` - Settings class (pydantic-settings), get_s3_config, get_s3_presign_config, MINIO_BUCKET
- `teleop-manager/backend/core/database.py` - Async engine (pool_size=10, max_overflow=20), session factory, get_db async generator
- `teleop-manager/backend/core/s3.py` - S3 client factory functions (get_s3_client, get_s3_presign_client) with no module-level instantiation
- `teleop-manager/backend/core/state_machines.py` - 6 transition dicts, validate_transition, EpisodeState enum, StationState enum
- `teleop-manager/backend/core/auth_middleware.py` - get_current_user, require_role (returns callable), require_worker_secret, inlined decode_access_token
- `teleop-manager/backend/core/station_auth.py` - verify_station_signature, require_approved_station (both plain async functions)
- `teleop-manager/backend/core/models/invitation.py` - Updated import from api.config to core.config
- `teleop-manager/backend/core/models/password_reset.py` - Updated import from api.config to core.config

## Decisions Made

- **config.py verbatim copy:** No import changes needed since the source file has no api.* imports -- only stdlib and pydantic_settings.
- **decode_access_token inlined:** Rather than importing from api.services.auth_service (which would create a reverse dependency core -> api.services), the 6-line function was inlined in auth_middleware.py. Will be extracted to core/features/auth.py in Phase 3.
- **station_auth retains api.services.crypto import:** crypto.py is a pure utility (PyNaCl only, no api.* deps). Moving it to core/ is deferred since it doesn't create a problematic dependency cycle.
- **Model files updated:** invitation.py and password_reset.py were updated from `from api.config import settings` to `from core.config import settings` since config.py is now in core/. This was explicitly deferred from Plan 02.
- **Enums are additive:** EpisodeState and StationState enums coexist with the transition dicts in the same file. They don't replace dicts -- both are exported for use in different contexts.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Updated core model files to use core.config import**
- **Found during:** Task 1 (config.py creation)
- **Issue:** invitation.py and password_reset.py in core/models/ still imported `from api.config import settings` -- this was explicitly deferred from Plan 02 pending config.py moving to core/
- **Fix:** Updated both files to `from core.config import settings`
- **Files modified:** core/models/invitation.py, core/models/password_reset.py
- **Verification:** All core.models imports resolve without error
- **Committed in:** 8adcf21 (Task 1 commit)

---

**Total deviations:** 1 auto-fixed (1 blocking)
**Impact on plan:** Essential for internal consistency of core/ package. No scope creep.

## Issues Encountered

None.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

- All six core infrastructure files importable from core.* -- services in later phases can import exclusively from core.*
- Plan 04 (test suite) can verify require_role, get_db, and other dependencies in isolation
- api/ directory completely untouched -- existing application runs unchanged from api.* imports
- station_auth.py retains one api.services.crypto import -- will be resolved when crypto utilities move to core/
- Two model files (invitation.py, password_reset.py) now fully self-contained within core/ package

## Self-Check: PASSED

---
*Phase: 01-core-infrastructure*
*Completed: 2026-02-21*
