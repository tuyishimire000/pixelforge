---
phase: 06-manager-dashboard
plan: 01
subsystem: api
tags: [fastapi, user-management, approval-workflow, dashboard, activity-feed, upload-retry]

# Dependency graph
requires:
  - phase: 06-13
    provides: "User model with approval_status column, self-registration endpoint, auth service with hash_password"
provides:
  - "User CRUD endpoints (list, create, get, update) with approval workflow"
  - "Enhanced dashboard overview with episodes_today, uploads_pending/failed, users_pending"
  - "Cross-entity activity feed endpoint"
  - "Station events listing endpoint (user auth)"
  - "Upload retry endpoint for failed uploads"
affects: [06-03, 06-04, 06-05, 06-06, 06-07, 06-08]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Approval workflow: approved->is_active=True, rejected->is_active=False"
    - "Activity feed: per-table query merge pattern (query each, merge in Python, sort)"
    - "Upload retry via state machine validation + field reset"

key-files:
  created:
    - api/routers/users.py
  modified:
    - api/schemas/user.py
    - api/schemas/station.py
    - api/routers/dashboard.py
    - api/routers/stations.py
    - api/routers/uploads.py
    - api/main.py

key-decisions:
  - "Activity feed uses per-table queries (limit 20 each) merged in Python rather than SQL UNION across different models"
  - "Upload retry requires manager/admin role (not any authenticated user)"
  - "Station events GET endpoint uses user auth (Bearer token) not station signature auth"
  - "Approval workflow auto-sets is_active based on approval_status (approved->True, rejected->False)"

patterns-established:
  - "User management: require_role('manager', 'admin') for all CRUD operations"
  - "Activity feed: multi-table merge pattern with entity_type/event_type classification"

# Metrics
duration: 4min
completed: 2026-02-09
---

# Phase 6 Plan 01: Dashboard API Endpoints Summary

**User CRUD with approval workflow, dashboard activity feed, station events listing, upload retry, and enhanced overview with today's episodes and pending counts**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-09T02:01:40Z
- **Completed:** 2026-02-09T02:06:13Z
- **Tasks:** 2
- **Files modified:** 7

## Accomplishments
- User management endpoints with role-based access and approval workflow (approved->active, rejected->inactive)
- Enhanced dashboard overview with episodes_today, uploads_pending, uploads_failed, users_pending
- Cross-entity activity feed aggregating episodes, collections, uploads, stations, and user registrations
- Station events GET endpoint with pagination and event_type filtering
- Upload retry endpoint that validates state machine transition and resets failed uploads

## Task Commits

Each task was committed atomically:

1. **Task 1: User management endpoints with approval workflow** - `89ce233` (feat)
2. **Task 2: Dashboard overview enhancements, activity feed, station events, upload retry** - `33d924a` (feat)

## Files Created/Modified
- `api/routers/users.py` - User CRUD endpoints (GET list, POST create, GET by id, PATCH update) with approval workflow
- `api/schemas/user.py` - Updated UserCreate, UserUpdate (with approval_status), UserListResponse (with created_at)
- `api/schemas/station.py` - Added StationEventResponse schema
- `api/routers/dashboard.py` - Enhanced overview + new activity feed endpoint
- `api/routers/stations.py` - Added GET /{station_id}/events with pagination
- `api/routers/uploads.py` - Added POST /{upload_id}/retry for failed uploads
- `api/main.py` - Registered users router

## Decisions Made
- Activity feed uses per-table queries (limit 20 each) merged in Python rather than SQL UNION -- simpler, avoids complex cross-model UNION mapping, adequate performance for dashboard use
- Upload retry requires manager/admin role to prevent operators from retrying their own failed uploads without review
- Station events listing uses Bearer token auth (for dashboard users), separate from the existing POST events endpoint which uses station signature auth
- Approval workflow automatically toggles is_active when approval_status changes, matching the station approval pattern from Phase 2b

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- All 8 new/enhanced API endpoints are available for the dashboard frontend to consume
- User management CRUD complete -- ready for user management page (06-05)
- Activity feed ready for dashboard overview page (06-03)
- Station events ready for station detail page (06-04)
- Upload retry ready for upload monitoring page (06-06)

## Self-Check: PASSED

---
*Phase: 06-manager-dashboard*
*Completed: 2026-02-09*
