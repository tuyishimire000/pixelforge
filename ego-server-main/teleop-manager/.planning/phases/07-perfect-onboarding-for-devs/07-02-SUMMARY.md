---
phase: 07-perfect-onboarding-for-devs
plan: 02
subsystem: infra
tags: [bash, dev-tooling, error-handling, spinner, service-orchestration]

# Dependency graph
requires:
  - phase: none
    provides: existing dev.sh service orchestrator
provides:
  - Hardened dev.sh with proper error detection and progress feedback
  - kill_service() with correct boolean return semantics
  - wait_for_port spinner with elapsed/total time display
  - Dora dataflow gated on coordinator readiness
affects: [07-perfect-onboarding-for-devs]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "wait_for_port spinner pattern: printf carriage return with frame animation"
    - "Coordinator gating: boolean flag checked before dependent service start"
    - "Subshell error propagation: if ! (...) pattern for error checking"

key-files:
  created: []
  modified:
    - dev.sh

key-decisions:
  - "Migration failure halts script (exit 1) since downstream services depend on schema"
  - "Seed failure is non-fatal (err message only) since test data is optional"
  - "dora up gets || true to prevent set -e exit on non-zero (dora up returns non-zero even on partial success)"

patterns-established:
  - "if ! wait_for_port: always check return code, only print ok on success"
  - "if ! (subshell): wrap subshell commands to catch failures through set -e boundary"
  - "dora_ready flag: gate dependent operations on explicit readiness check"

# Metrics
duration: 3min
completed: 2026-02-11
---

# Phase 7 Plan 02: Harden dev.sh Summary

**Fixed 7 categories of bugs in dev.sh: kill_service boolean execution, wait_for_port return code ignoring, subshell error swallowing, dora coordinator gating, and added progress spinners for long waits**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-11T01:02:12Z
- **Completed:** 2026-02-11T01:05:03Z
- **Tasks:** 2
- **Files modified:** 1

## Accomplishments
- Fixed kill_service() bare `$killed` execution bug that would try to run "true"/"false" as commands
- All 5 wait_for_port call sites now check return codes and only print "ok" on success
- 4 subshell commands (migrations, seed, 2x dataflow) now propagate errors correctly
- Dora dataflow start is gated on coordinator readiness (won't attempt if coordinator failed)
- wait_for_port displays animated spinner with elapsed/total time during waits
- Station section warns developers about 2-5 minute first-build compile time

## Task Commits

Each task was committed atomically:

1. **Task 1: Fix kill_service boolean, wait_for_port checking, and subshell errors** - `ddca477` (fix)
2. **Task 2: Add progress spinners and gate dora dataflow on coordinator** - `90dfeda` (feat)

## Files Created/Modified
- `dev.sh` - Hardened service orchestrator with proper error detection and progress feedback

## Decisions Made
- Migration failure is fatal (exit 1) because API, Station, and Webapp all depend on correct schema
- Seed failure is non-fatal (error message only) because test data is optional for development
- Added `|| true` to `dora up` call to prevent `set -e` from killing the script when dora returns non-zero on partial success
- Station first-build warning placed before the backgrounded process, not after

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- dev.sh now reports failures accurately instead of showing false "ok" messages
- Developers will see spinners during long waits (MinIO 30s, Station 120s) instead of silent hangs
- All service start failures are clearly reported with log file locations for debugging

## Self-Check: PASSED

---
*Phase: 07-perfect-onboarding-for-devs*
*Completed: 2026-02-11*
