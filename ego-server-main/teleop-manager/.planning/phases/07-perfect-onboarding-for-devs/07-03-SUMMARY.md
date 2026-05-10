---
phase: 07-perfect-onboarding-for-devs
plan: 03
subsystem: api
tags: [bash, set-e, idempotent, seed, sqlalchemy, get-or-create]

# Dependency graph
requires:
  - phase: 07-perfect-onboarding-for-devs
    provides: "Research doc identifying 4 bugs in api/dev.sh and seed script"
provides:
  - "Hardened api/dev.sh with safe arithmetic, proper error detection, and regex validation"
  - "Idempotent seed script using get_or_create pattern"
affects: [07-04, 07-05]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "get_or_create async helper for idempotent database seeding"
    - "ERRORS=$((ERRORS + 1)) pattern for safe arithmetic in set -e scripts"
    - "|| VARIABLE=FALLBACK pattern instead of || true for capturing failures"

key-files:
  created: []
  modified:
    - "api/dev.sh"
    - "api/scripts/seed_test_data.py"

key-decisions:
  - "DATABASE_URL parse failure uses warn (not error) because defaults may be correct"
  - "Stations seeded with approval_status=approved so they are immediately usable"
  - "Users seeded with is_active=True and approval_status=approved for immediate login"

patterns-established:
  - "get_or_create: async helper using select-before-insert for idempotent seeding"
  - "Safe arithmetic: ERRORS=$((ERRORS + 1)) instead of ((ERRORS++)) with set -e"

# Metrics
duration: 2min
completed: 2026-02-11
---

# Phase 7 Plan 3: Harden api/dev.sh and Idempotent Seed Summary

**Fixed 3 bash silent-failure bugs in api/dev.sh (set -e crash, swallowed import errors, unparsed DATABASE_URL) and rewrote seed_test_data.py with get_or_create for safe repeat runs**

## Performance

- **Duration:** 2 min
- **Started:** 2026-02-11T01:02:48Z
- **Completed:** 2026-02-11T01:04:53Z
- **Tasks:** 2
- **Files modified:** 2

## Accomplishments
- Fixed `((ERRORS++))` post-increment that caused set -e to exit on first error call
- Replaced `|| true` with `|| IMPORT_CHECK="FAILED"` so import check failures are detected and reported
- Added else branch for DATABASE_URL regex to warn with fallback defaults instead of silently using stale values
- Rewrote seed script with `get_or_create` pattern -- running `--seed` twice is now safe (no duplicate key errors)
- Seeded users and stations explicitly set as active/approved for immediate usability

## Task Commits

Each task was committed atomically:

1. **Task 1: Fix api/dev.sh silent failures** - `0641b3f` (fix)
2. **Task 2: Make seed script idempotent** - `d5b5976` (fix)

## Files Created/Modified
- `api/dev.sh` - Fixed 3 bugs: safe arithmetic, import error detection, DATABASE_URL parse warning
- `api/scripts/seed_test_data.py` - Rewritten with get_or_create pattern for idempotent seeding

## Decisions Made
- DATABASE_URL regex failure uses `warn` not `error` because the default values (postgres@localhost:5432/teleop) are likely correct for dev environments
- Seeded stations set to `approval_status="approved"` so they appear as usable in the dashboard immediately
- All seeded users get `is_active=True` and `approval_status="approved"` so they can log in without manual approval

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- `api/dev.sh` now reliable as standalone API bootstrap
- `--seed` flag safe for repeated use (documentation can recommend it without caveats)
- Ready for plans 04-05 (progress feedback and documentation improvements)

## Self-Check: PASSED

---
*Phase: 07-perfect-onboarding-for-devs*
*Completed: 2026-02-11*
