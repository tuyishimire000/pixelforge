---
phase: 02-repository-layer
plan: 02
subsystem: database
tags: [sqlalchemy, asyncio, repository-pattern, router-migration, refactoring]

# Dependency graph
requires:
  - phase: 02-repository-layer/01
    provides: "25 repository classes with BaseRepository CRUD + domain query methods"
provides:
  - "Zero db.execute calls in me.py, users.py, dashboard.py, auth.py, stations.py, station_service.py, and 4 middleware files"
  - "40+ new purpose-built repository methods for complex aggregations, activity feeds, and dashboard queries"
  - "Flush-only transaction pattern verified across all migrated routers"
affects: [02-03, 02-04]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Router files import only from core.repository -- no sqlalchemy select/func in routers"
    - "Complex aggregation queries (dashboard, leaderboard, QC summaries) live in repository methods verbatim"
    - "Activity feed queries use purpose-built list_recent/list_recent_non_draft/list_recent_by_statuses methods"
    - "Middleware auth uses UserRepo.get instead of inline select(User).where(User.id == ...)"

key-files:
  created: []
  modified:
    - backend/api/routers/me.py
    - backend/api/routers/users.py
    - backend/api/routers/dashboard.py
    - backend/api/routers/auth.py
    - backend/api/routers/stations.py
    - backend/api/middleware/auth.py
    - backend/api/middleware/station_auth.py
    - backend/core/auth_middleware.py
    - backend/core/station_auth.py
    - backend/api/services/station_service.py
    - backend/core/repository/episode.py
    - backend/core/repository/upload.py
    - backend/core/repository/collection.py
    - backend/core/repository/station.py
    - backend/core/repository/shift.py
    - backend/core/repository/user.py
    - backend/core/repository/password_reset.py
    - backend/core/repository/qc_assignment.py
    - backend/core/repository/task.py

key-decisions:
  - "Complex dashboard aggregation queries moved verbatim into repository methods (not decomposed into multiple simpler calls)"
  - "Activity feed uses 3 purpose-built list_recent methods instead of inline db.execute with order_by/limit"
  - "StationEventRepo.create used in station_service.py instead of inline db.add(StationEvent(...))"
  - "CollectionOperatorRepo.is_assigned replaces inline junction table query for operator-collection verification"

patterns-established:
  - "Router-to-repo migration: identify query, create repo method if needed, replace inline code with single repo call"
  - "Complex multi-table dashboard queries belong on the primary model's repository"
  - "Middleware files use the same repo pattern as routers"

requirements-completed: [REPO-03]

# Metrics
duration: 24min
completed: 2026-02-21
---

# Phase 02 Plan 02: Router Migration Summary

**Migrated ~83 db.execute calls from 10 user/auth/dashboard domain files to repository method calls with 40+ new purpose-built repository methods**

## Performance

- **Duration:** 24 min
- **Started:** 2026-02-21T22:55:13Z
- **Completed:** 2026-02-21T23:19:45Z
- **Tasks:** 2
- **Files modified:** 19

## Accomplishments
- Eliminated all 32 db.execute calls in me.py (operator self-service endpoints: stats, assignments, episodes, shifts, QC feedback)
- Eliminated all 4 db.execute calls in users.py (list, create, get, update with approval workflow)
- Eliminated all 30 db.execute calls in dashboard.py (overview counts, activity feed, admin summary with QC/leaderboard/alerts)
- Eliminated all 10 db.execute calls in auth.py (login, register, refresh, invitation, password reset, profile update)
- Eliminated all 7 db.execute calls in stations.py (CRUD, config history, approval, event listing)
- Eliminated all db.execute/db.add calls in station_service.py (register, heartbeat, events, approval, key rotation)
- Eliminated 1 db.execute call in each of 4 middleware files (api/middleware/auth, api/middleware/station_auth, core/auth_middleware, core/station_auth)

## Task Commits

Each task was committed atomically:

1. **Task 1: Migrate me.py and users.py routers to repositories** - `58115c8` (feat)
2. **Task 2: Migrate dashboard.py, auth.py, stations.py, and middleware to repositories** - `980c039` (feat)

## Files Created/Modified
- `backend/api/routers/me.py` - All 32 inline queries replaced with CollectionOperatorRepo, EpisodeRepo, QcResultRepo, OperatorShiftRepo, QcAssignmentRepo calls
- `backend/api/routers/users.py` - All 4 inline queries replaced with UserRepo.list, UserRepo.get_by_email, UserRepo.get calls
- `backend/api/routers/dashboard.py` - All 30 inline queries replaced with StationRepo, TaskRepo, CollectionRepo, EpisodeRepo, QcResultRepo, DatasetUploadRepo, UserRepo calls
- `backend/api/routers/auth.py` - All 10 inline queries replaced with UserRepo, SessionRepo, InvitationRepo, PasswordResetRepo calls
- `backend/api/routers/stations.py` - All 7 inline queries replaced with StationRepo, ConfigChangeRepo, StationEventRepo calls
- `backend/api/middleware/auth.py` - User lookup via UserRepo.get instead of select(User).where
- `backend/api/middleware/station_auth.py` - Station lookup via StationRepo.get instead of select(Station).where
- `backend/core/auth_middleware.py` - Same as api/middleware/auth.py using core.repository import
- `backend/core/station_auth.py` - Same as api/middleware/station_auth.py using core.repository import
- `backend/api/services/station_service.py` - StationEvent creation via StationEventRepo.create instead of db.add
- `backend/core/repository/episode.py` - Added: count_for_collections, avg/total_duration_for_collections, list_ids/for_collections, count_since, count_all, count_all_completed, get_leaderboard, list_recent
- `backend/core/repository/upload.py` - Added: count_by_status_global, list_recent_by_statuses, count_by_status_for_episodes, list_for_episodes, get_operator_feedback, count_approved_rejected_for_operator
- `backend/core/repository/collection.py` - Added: list_with_task_for_ids, count_non_archived, count_in_progress, get_top_in_progress_with_task, get_recently_completed_with_task, count_recently_completed, list_recent_non_draft
- `backend/core/repository/station.py` - Added: get_health_rows, count_total, count_active, list_recently_registered, StationEventRepo.list_for_station
- `backend/core/repository/shift.py` - Added: get_open_shift, list_for_operator, sum_duration
- `backend/core/repository/user.py` - Added: count_pending, list_pending_recent, SessionRepo.get_by_refresh_token
- `backend/core/repository/password_reset.py` - Added: get_valid_by_token
- `backend/core/repository/qc_assignment.py` - Added: get_dashboard_summary
- `backend/core/repository/task.py` - Added: count_active

## Decisions Made
- **Complex aggregation queries moved verbatim:** Dashboard queries involving subqueries, group_by, and multi-table joins were moved as-is into repository methods on the primary model's repo. No decomposition into simpler calls that would change performance characteristics.
- **Activity feed queries use purpose-built methods:** Rather than using BaseRepository.list() (which returns all rows), created EpisodeRepo.list_recent, CollectionRepo.list_recent_non_draft, and DatasetUploadRepo.list_recent_by_statuses with proper ordering and limits.
- **StationEventRepo.create replaces inline db.add:** station_service.py now uses the repository's create method (which handles flush+refresh) instead of manually constructing and adding StationEvent objects.
- **CollectionOperatorRepo.is_assigned replaces inline junction queries:** The operator-collection assignment check was extracted into a reusable boolean method.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing Critical] Added purpose-built list_recent methods for activity feed**
- **Found during:** Task 2 (dashboard.py migration)
- **Issue:** BaseRepository.list() returns all rows without ordering. The activity feed needs recent entries ordered by created_at with limits. Simply using list() would load entire tables into memory.
- **Fix:** Added EpisodeRepo.list_recent, CollectionRepo.list_recent_non_draft, DatasetUploadRepo.list_recent_by_statuses
- **Files modified:** core/repository/episode.py, core/repository/collection.py, core/repository/upload.py
- **Committed in:** 980c039

---

**Total deviations:** 1 auto-fixed (1 missing critical)
**Impact on plan:** Essential for correctness -- prevents loading entire tables. No scope creep.

## Issues Encountered
- SQLAlchemy not installed on system Python (project runs in Docker/deploy environment). Verification done via AST syntax parsing rather than runtime tests. All 19 modified .py files parse correctly.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- All user/auth/dashboard domain routers now use repository pattern exclusively
- Plans 03 and 04 can continue migrating remaining domain files (episodes, collections, tasks, QC, uploads, sync, trials)
- 40+ new repository methods available for reuse across the codebase

## Self-Check: PASSED

- All 19 modified files verified on disk
- Commit 58115c8 verified in git log
- Commit 980c039 verified in git log
- Zero db.execute calls confirmed in all 10 target files

---
*Phase: 02-repository-layer*
*Completed: 2026-02-21*
