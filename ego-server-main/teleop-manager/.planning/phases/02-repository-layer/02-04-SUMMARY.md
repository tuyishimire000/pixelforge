---
phase: 02-repository-layer
plan: 04
subsystem: database
tags: [sqlalchemy, asyncio, repository-pattern, router-migration, annotation, ensemble, invitations, websocket]

# Dependency graph
requires:
  - phase: 02-01
    provides: "25 repository classes with BaseRepository CRUD + domain query methods"
  - phase: 02-02
    provides: "Zero db.execute calls in user/auth/dashboard domain files"
  - phase: 02-03
    provides: "Zero db.execute calls in data domain routers/services"
provides:
  - "Zero db.execute calls across ALL routers/, services/, and middleware files (REPO-03 fully satisfied)"
  - "15+ new repository methods for annotation assignments, annotations, vocabularies, ensemble runs"
  - "Purpose-built query methods: annotator queue, review queue, stats aggregation, filtered listing"
  - "Global verification: grep for db.execute across entire router/service layer returns zero"
affects: [api-routers, annotation-pipeline, ensemble-pipeline]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Multi-entity queue queries (4-way join) encapsulated as single repo methods (get_queue_for_annotator)"
    - "Stats aggregation queries (status counts, turnaround averages) as dedicated repo classmethods"
    - "WebSocket polling uses StationRepo.list instead of inline select(Station)"
    - "Invitation lifecycle queries (pending+unexpired check) in InvitationRepo methods"

key-files:
  created: []
  modified:
    - backend/api/routers/annotation_assignments.py
    - backend/api/routers/annotations.py
    - backend/api/routers/vocabularies.py
    - backend/api/routers/ensemble_runs.py
    - backend/api/routers/camera_modules.py
    - backend/api/routers/saved_robot_configs.py
    - backend/api/routers/invitations.py
    - backend/api/routers/ws.py
    - backend/core/repository/annotation.py
    - backend/core/repository/vocabulary.py
    - backend/core/repository/ensemble_run.py
    - backend/core/repository/camera_module.py
    - backend/core/repository/saved_robot_config.py
    - backend/core/repository/invitation.py

key-decisions:
  - "Multi-entity queue joins (Assignment+Episode+Task+Collection) kept as single repo methods to preserve join performance"
  - "Annotator stats queries (status counts, avg turnaround) as individual repo methods per annotator to match original N+1 pattern"
  - "WebSocket station polling uses StationRepo.list (BaseRepository) instead of custom method -- simple full-table scan matches original"
  - "Invitation pending-unexpired check combines expiry + accepted_at in single query (InvitationRepo.get_pending_unexpired_for_email)"

patterns-established:
  - "All routers import from core.repository -- no sqlalchemy select/func/delete in any router file"
  - "Complex multi-entity queries (review queue, annotator queue) belong on the primary entity's repository"
  - "Repository methods accept keyword-only filter parameters for paginated/filtered listing endpoints"

requirements-completed: [REPO-03]

# Metrics
duration: 10min
completed: 2026-02-21
---

# Phase 02 Plan 04: Migrate Annotation Domain and Final Verification Summary

**Migrated 67 inline db.execute calls across 8 remaining files to repository pattern, achieving zero db.execute calls across the entire router/service/middleware layer (REPO-03 complete)**

## Performance

- **Duration:** 10 min
- **Started:** 2026-02-21T23:31:44Z
- **Completed:** 2026-02-21T23:41:30Z
- **Tasks:** 2
- **Files modified:** 14

## Accomplishments
- Eliminated all 23 db.execute calls in annotation_assignments.py (round-robin distribution, annotator queue, review queue, stats, reassignment)
- Eliminated all 12 db.execute calls in annotations.py (versioned CRUD, optimistic locking, segment validation, VLM regeneration)
- Eliminated all 9 db.execute calls in vocabularies.py (vocabulary CRUD, task-vocabulary linking, merged label sets)
- Eliminated all 7 db.execute calls in ensemble_runs.py (batch trigger, retry, filtered listing, cost/status summaries)
- Eliminated all 4 db.execute calls in camera_modules.py (CRUD with slug uniqueness check)
- Eliminated all 3 db.execute calls in saved_robot_configs.py (CRUD with soft-delete)
- Eliminated all 8 db.execute calls in invitations.py (create, bulk, list, resend, delete, validate)
- Eliminated 1 db.execute call in ws.py (WebSocket station polling)
- Global verification: `grep -rn "db.execute(" backend/api/routers/ backend/api/services/` returns ZERO results

## Task Commits

Each task was committed atomically:

1. **Task 1: Migrate annotation domain routers (annotations.py, annotation_assignments.py, vocabularies.py, ensemble_runs.py)** - `a0fb758` (feat)
2. **Task 2: Migrate remaining routers and run final zero-db.execute verification** - `3f992d8` (feat)

## Files Created/Modified

### Routers (0 db.execute remaining in each)
- `backend/api/routers/annotation_assignments.py` - All 23 inline queries replaced with AnnotationAssignmentRepo, AnnotationRepo, EpisodeRepo, CollectionRepo, UserRepo, TaskRepo calls
- `backend/api/routers/annotations.py` - All 12 inline queries replaced with AnnotationRepo, EpisodeRepo, CollectionRepo, TaskVocabularyRepo calls
- `backend/api/routers/vocabularies.py` - All 9 inline queries replaced with VocabularyRepo, TaskVocabularyRepo calls
- `backend/api/routers/ensemble_runs.py` - All 7 inline queries replaced with EnsembleRunRepo, EpisodeRepo calls
- `backend/api/routers/camera_modules.py` - All 4 inline queries replaced with CameraModuleRepo calls
- `backend/api/routers/saved_robot_configs.py` - All 3 inline queries replaced with SavedRobotConfigRepo calls
- `backend/api/routers/invitations.py` - All 8 inline queries replaced with InvitationRepo, UserRepo calls
- `backend/api/routers/ws.py` - 1 inline query replaced with StationRepo.list call

### Repositories (methods added/expanded)
- `backend/core/repository/annotation.py` - Added: list_by_episode_ordered, get_draft_for_episode, get_latest_for_episode, get_max_version, get_by_version; AnnotationAssignmentRepo: count_active_for_annotator, get_active_for_episode, list_filtered, get_queue_for_annotator, count_verified_for_user_task, get_next_for_annotator, get_distinct_annotator_ids, get_status_counts_for_annotator, get_avg_turnaround_for_annotator, get_review_queue, get_users_by_ids
- `backend/core/repository/vocabulary.py` - Added: VocabularyRepo.list_filtered; TaskVocabularyRepo: get_by_task_and_vocabulary, list_with_vocabulary, list_active_with_vocabulary, delete_by_task_and_vocabulary
- `backend/core/repository/ensemble_run.py` - Added: list_filtered, list_by_status, get_status_counts, get_latest_failed_for_episode
- `backend/core/repository/camera_module.py` - Added: list_active_ordered, get_by_slug
- `backend/core/repository/saved_robot_config.py` - Added: list_active_ordered
- `backend/core/repository/invitation.py` - Added: get_pending_unexpired_for_email, list_ordered

## Decisions Made
- Multi-entity queue joins (4-way Assignment+Episode+Task+Collection) kept as single repo methods to preserve join performance
- Annotator stats queries (status counts, avg turnaround) implemented as individual repo methods per annotator, matching the original N+1 pattern for simplicity
- WebSocket station polling uses generic StationRepo.list (BaseRepository method) -- simple full-table scan matches original behavior
- Invitation pending-unexpired check combines expiry and accepted_at checks in single query via InvitationRepo.get_pending_unexpired_for_email

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None - all migrations followed the repository pattern established in plans 02-01 through 02-03.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- REPO-03 requirement fully satisfied: zero db.execute calls in any router, service, or middleware file
- All 25 repository classes have comprehensive query methods covering every use case in the codebase
- Repository layer is complete and ready for future phases to build upon
- Phase 02 (Repository Layer) is now fully complete (4/4 plans done)

## Self-Check: PASSED

- All 14 modified files verified on disk
- Commit a0fb758 verified in git log
- Commit 3f992d8 verified in git log
- Zero db.execute calls confirmed across all routers/, services/, and middleware files

---
*Phase: 02-repository-layer*
*Completed: 2026-02-21*
