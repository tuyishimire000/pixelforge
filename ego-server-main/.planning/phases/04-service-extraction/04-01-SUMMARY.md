---
phase: 04-service-extraction
plan: 01
subsystem: api
tags: [fastapi, service-extraction, sub-application, rate-limit, exception-handlers]

# Dependency graph
requires:
  - phase: 03-core-features
    provides: "core.features.*, core.repository.*, core.auth_middleware, core.database, core.models, core.config"
provides:
  - "core/rate_limit.py with shared limiter instances (limiter, station_limiter, sync_limiter)"
  - "core/exception_handlers.py with register_domain_handlers factory"
  - "services/auth/ -- standalone auth sub-application"
  - "services/users/ -- standalone users sub-application (user CRUD + me/shifts/assignments/QC)"
  - "services/invitations/ -- standalone invitations sub-application"
  - "services/hardware/ -- standalone hardware sub-application (camera modules, robot configs, models)"
  - "services/vocabularies/ -- standalone vocabularies sub-application (CRUD + task linking)"
affects: [04-02, 04-03, 04-04, 05-gateway-composition]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Service sub-app template: app.py with FastAPI() + register_domain_handlers + health + include_router"
    - "Import rewiring: api.database -> core.database, api.middleware.auth -> core.auth_middleware, api.models -> core.models, api.utils.rate_limit -> core.rate_limit"
    - "api.schemas.* imports kept as-is during Phase 4 (deferred relocation)"
    - "Route paths are relative (no /api/v1/ prefix) -- gateway will mount at original prefix"

key-files:
  created:
    - teleop-manager/backend/core/rate_limit.py
    - teleop-manager/backend/core/exception_handlers.py
    - teleop-manager/backend/services/__init__.py
    - teleop-manager/backend/services/auth/app.py
    - teleop-manager/backend/services/auth/routes.py
    - teleop-manager/backend/services/users/app.py
    - teleop-manager/backend/services/users/routes.py
    - teleop-manager/backend/services/invitations/app.py
    - teleop-manager/backend/services/invitations/routes.py
    - teleop-manager/backend/services/hardware/app.py
    - teleop-manager/backend/services/hardware/routes.py
    - teleop-manager/backend/services/vocabularies/app.py
    - teleop-manager/backend/services/vocabularies/routes.py
  modified: []

key-decisions:
  - "Empty path routes ('') changed to '/' to avoid FastAPI 'Prefix and path cannot be both empty' error"
  - "Invitations resend_invitation uses core.config.settings instead of api.config.settings for invite_token_expire_hours"
  - "Users service combines users.py + me.py into single routes.py with /me/ prefix for operator self-service endpoints"
  - "Hardware service combines camera_modules, saved_robot_configs, and models routers with /camera-modules, /saved-robot-configs, /models prefixed paths"

patterns-established:
  - "Service app.py template: FastAPI() + register_domain_handlers(app) + @app.get('/health') + app.include_router(router)"
  - "register_domain_handlers registers both DomainError and general Exception handlers"
  - "Route paths relative to service root -- gateway mount provides /api/v1/{service} prefix"

requirements-completed: [SRVC-01, SRVC-02, SRVC-03, SRVC-05, SRVC-15, SRVC-18, QUAL-02]

# Metrics
duration: 6min
completed: 2026-02-22
---

# Phase 4 Plan 01: Foundation Services Summary

**Shared service infrastructure (rate_limit, exception_handlers) and 5 foundation FastAPI sub-apps (auth, users, invitations, hardware, vocabularies) extracted with import rewiring**

## Performance

- **Duration:** 6 min
- **Started:** 2026-02-22T03:30:51Z
- **Completed:** 2026-02-22T03:36:59Z
- **Tasks:** 2
- **Files modified:** 18

## Accomplishments
- Created shared service infrastructure: `core/rate_limit.py` with 3 limiter instances and `core/exception_handlers.py` with `register_domain_handlers` factory
- Extracted 5 foundation services as independently-importable FastAPI sub-applications under `services/`
- All imports rewired from `api.*` to `core.*` (database, auth_middleware, models, rate_limit) with `api.schemas.*` kept as-is per research
- Each service has `GET /health` endpoint, domain exception handlers, and no cross-service imports

## Task Commits

Each task was committed atomically:

1. **Task 1: Create shared service infrastructure** - `dbe1354` (feat)
2. **Task 2: Extract 5 foundation services** - `a1e6700` (feat)

## Files Created/Modified
- `teleop-manager/backend/core/rate_limit.py` - Shared limiter, station_limiter, sync_limiter instances (from core.config)
- `teleop-manager/backend/core/exception_handlers.py` - register_domain_handlers factory for sub-app exception registration
- `teleop-manager/backend/services/__init__.py` - Empty package marker
- `teleop-manager/backend/services/auth/{__init__,app,routes}.py` - Auth service: login, refresh, register, me, password reset, accept invite
- `teleop-manager/backend/services/users/{__init__,app,routes}.py` - Users service: user CRUD + operator self-service (stats, assignments, episodes, shifts, QC)
- `teleop-manager/backend/services/invitations/{__init__,app,routes}.py` - Invitations service: create, bulk, list, resend, validate, delete
- `teleop-manager/backend/services/hardware/{__init__,app,routes}.py` - Hardware service: camera modules, saved robot configs, ML models (3 routers combined)
- `teleop-manager/backend/services/vocabularies/{__init__,app,routes}.py` - Vocabularies service: CRUD, task-vocabulary linking, merged labels

## Decisions Made
- Empty path routes (`""`) changed to `"/"` to avoid FastAPI validation error when router has no prefix
- Invitations `resend_invitation` rewired from `api.config.settings` to `core.config.settings` (both have `invite_token_expire_hours`)
- Users service combines `users.py` (CRUD) + `me.py` (operator self-service) into single `routes.py` with `/me/` prefix for self-service endpoints
- Hardware service combines 3 source routers into single `routes.py` with `/camera-modules`, `/saved-robot-configs`, `/models` path prefixes

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Fixed empty path route validation error**
- **Found during:** Task 2 (service import verification)
- **Issue:** FastAPI 0.128.5 raises `FastAPIError: Prefix and path cannot be both empty` when APIRouter has no prefix and route path is `""` (users, invitations, vocabularies services affected)
- **Fix:** Changed empty path routes from `""` to `"/"` in users, invitations, and vocabularies routes
- **Files modified:** services/users/routes.py, services/invitations/routes.py, services/vocabularies/routes.py
- **Verification:** All 5 services import without error
- **Committed in:** a1e6700 (Task 2 commit)

---

**Total deviations:** 1 auto-fixed (1 bug)
**Impact on plan:** Minor path syntax fix required for FastAPI compatibility. No scope creep.

## Issues Encountered
None beyond the auto-fixed empty path issue.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- Service extraction pattern validated with 5 foundation services
- `register_domain_handlers` factory ready for use by remaining 12 services
- `core/rate_limit.py` available for all services needing rate limiting
- Ready for 04-02: Extract 6 data pipeline services (stations, tasks, trials, episodes, sync, uploads)

## Self-Check: PASSED

All 18 created files verified present. Both task commits (dbe1354, a1e6700) verified in git history.

---
*Phase: 04-service-extraction*
*Completed: 2026-02-22*
