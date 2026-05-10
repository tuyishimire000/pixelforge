---
phase: 03-core-features
plan: 02
subsystem: api
tags: [email, station-lifecycle, state-machines, crypto, module-migration]

# Dependency graph
requires:
  - phase: 03-01
    provides: core/features/ foundation, crypto module, config_audit module
  - phase: 01-core-infrastructure
    provides: core/state_machines.py with transition dicts
  - phase: 02-repository-layer
    provides: StationRepo, StationEventRepo for station_lifecycle
provides:
  - core/features/email.py -- EmailService with 4 send methods (invite, reset, approval, rejection)
  - core/features/station_lifecycle.py -- 5 station functions (register, approve, heartbeat, log_event, rotate_key)
  - All state_machines imports migrated from api.services to core
  - All crypto imports migrated from api.services to core.features
affects: [03-core-features, 05-service-consolidation]

# Tech tracking
tech-stack:
  added: []
  patterns: [singleton-email-service, core-features-module-pattern]

key-files:
  created:
    - teleop-manager/backend/core/features/email.py
    - teleop-manager/backend/core/features/station_lifecycle.py
  modified:
    - teleop-manager/backend/core/features/__init__.py
    - teleop-manager/backend/api/routers/annotations.py
    - teleop-manager/backend/api/routers/sync.py
    - teleop-manager/backend/api/routers/annotation_assignments.py
    - teleop-manager/backend/api/routers/uploads.py
    - teleop-manager/backend/api/routers/episodes.py
    - teleop-manager/backend/api/routers/qc.py
    - teleop-manager/backend/api/routers/collections.py
    - teleop-manager/backend/api/services/episode_lifecycle.py
    - teleop-manager/backend/api/tests/test_state_machines.py
    - teleop-manager/backend/core/station_auth.py
    - teleop-manager/backend/api/middleware/station_auth.py
    - teleop-manager/backend/api/tests/test_crypto.py

key-decisions:
  - "Kept EmailService singleton pattern per RESEARCH.md Pitfall 5 guidance"
  - "station_lifecycle.py uses core.models.station import instead of api.models.station"

patterns-established:
  - "Service-to-feature migration: copy module, update imports to core.*, add re-exports in __init__.py"

requirements-completed: [FEAT-01, FEAT-03]

# Metrics
duration: 3min
completed: 2026-02-22
---

# Phase 3 Plan 02: Email + Station Lifecycle Migration and State Machine Import Cleanup Summary

**EmailService and station lifecycle moved to core/features/; all 12 state_machines and crypto import sites migrated from api.services to core**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-22T01:32:10Z
- **Completed:** 2026-02-22T01:35:25Z
- **Tasks:** 2
- **Files modified:** 15

## Accomplishments
- Migrated EmailService (4 send methods + HTML helpers) to core/features/email.py with core.config import
- Migrated 5 station functions (register, approve, heartbeat, log_event, rotate_key) to core/features/station_lifecycle.py
- Updated all 9 state_machines import sites from api.services.state_machines to core.state_machines
- Updated all 3 crypto import sites from api.services.crypto to core.features.crypto
- Zero remaining api.services.state_machines or api.services.crypto imports in the codebase

## Task Commits

Each task was committed atomically:

1. **Task 1: Move email_service and station_service to core/features/** - `c541706` (feat)
2. **Task 2: Update all state_machines and crypto imports across the codebase** - `bbf908a` (feat)

## Files Created/Modified
- `core/features/email.py` - EmailService with Resend integration, 4 notification methods, HTML template helpers
- `core/features/station_lifecycle.py` - Station registration, heartbeat, event logging, approval, key rotation
- `core/features/__init__.py` - Added re-exports for email and station_lifecycle
- `api/routers/annotations.py` - state_machines import updated to core
- `api/routers/sync.py` - state_machines import updated to core
- `api/routers/annotation_assignments.py` - state_machines import updated to core
- `api/routers/uploads.py` - state_machines import updated to core
- `api/routers/episodes.py` - state_machines import updated to core
- `api/routers/qc.py` - state_machines import updated to core
- `api/routers/collections.py` - state_machines import updated to core
- `api/services/episode_lifecycle.py` - lazy state_machines import updated to core
- `api/tests/test_state_machines.py` - state_machines import updated to core
- `core/station_auth.py` - crypto import updated to core.features
- `api/middleware/station_auth.py` - crypto import updated to core.features
- `api/tests/test_crypto.py` - crypto import updated to core.features

## Decisions Made
- Kept EmailService singleton pattern (module-level `email_service = EmailService()`) per RESEARCH.md Pitfall 5 -- Resend API key doesn't change at runtime
- Used `core.models.station` import in station_lifecycle.py instead of `api.models.station` to maintain core-only dependency chain

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- email and station_lifecycle modules available via core/features imports
- All state_machines consumers now import from core.state_machines
- All crypto consumers now import from core.features.crypto
- Ready for Plan 03 (episode_lifecycle migration)

## Self-Check: PASSED

- All created files exist on disk
- All commit hashes found in git log
- No api.* imports in core/features/ new modules

---
*Phase: 03-core-features*
*Completed: 2026-02-22*
