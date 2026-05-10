---
phase: 07-perfect-onboarding-for-devs
plan: 01
subsystem: infra
tags: [bash, setup, onboarding, ffmpeg, alembic, minio, jwt]

# Dependency graph
requires:
  - phase: none
    provides: existing setup.sh with known bugs
provides:
  - Hardened setup.sh with no silent failures on import checks
  - FFmpeg binary validation in system dependency step
  - RECORDER_DATASET_ROOT auto-replacement from placeholder
  - Progress spinner on MinIO wait loop
  - Robust Alembic migration check (no brittle hex parsing)
  - Safe JWT secret replacement (no sed delimiter conflicts)
affects: [07-05-perfect-onboarding-for-devs]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Temp-file replacement instead of sed -i for portable .env editing"
    - "|| VARIABLE='FAILED' pattern for capturing command failures without || true"
    - "Spinner with frame counter for long-wait loops"

key-files:
  created: []
  modified:
    - setup.sh

key-decisions:
  - "FFmpeg check uses warning (not error) since it's only needed for Dora recording, not core setup"
  - "RECORDER_DATASET_ROOT defaults to $ROOT/recordings when placeholder or empty"
  - "Alembic upgrade head runs unconditionally (idempotent) instead of parsing hex hashes"
  - "Import check failures captured as FAILED string instead of swallowed by || true"

patterns-established:
  - "Temp-file pattern: read line-by-line, write to mktemp, mv over original (safe for any character content)"
  - "Progress spinner: spin_frames array with modulo indexing and \\r overwrite"

# Metrics
duration: 3min
completed: 2026-02-11
---

# Phase 7 Plan 01: Setup Script Hardening Summary

**Eliminated 8 silent failure modes in setup.sh: import check || true removal, PATH re-export after Rust install, safe JWT replacement, FFmpeg check, RECORDER_DATASET_ROOT auto-fill, MinIO spinner, and robust Alembic migration logic**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-11T01:01:22Z
- **Completed:** 2026-02-11T01:04:07Z
- **Tasks:** 2
- **Files modified:** 1

## Accomplishments
- Import check failures now detected and reported instead of silently swallowed by `|| true`
- JWT secret replacement uses safe temp-file approach (no sed delimiter conflicts, portable to macOS)
- FFmpeg binary check added to system dependency validation step
- RECORDER_DATASET_ROOT placeholder auto-replaced with `$ROOT/recordings`
- MinIO wait loop shows spinner with countdown (`[/] Waiting for MinIO (5/30s)`)
- Alembic migration check simplified from brittle hex parsing to robust `(head)` string check
- PATH re-exported after Rust installation so cargo/maturin/dora are findable in the same script run

## Task Commits

Each task was committed atomically:

1. **Task 1: Fix silent failures and safety issues in setup.sh** - `9eb122f` (fix)
2. **Task 2: Add progress feedback and fix Alembic parsing in setup.sh** - `a9f71aa` (fix)

## Files Created/Modified
- `setup.sh` - Hardened onboarding script with 8 bug fixes (no silent failures, progress feedback, safe .env editing)

## Decisions Made
- FFmpeg check uses `warning` not `error` since it's only needed for Dora recording, not core API setup
- RECORDER_DATASET_ROOT defaults to `$ROOT/recordings` (project root + recordings dir)
- Alembic `upgrade head` runs unconditionally in non-check mode (idempotent, no-op when at head)
- Summary section migration display uses `(head)` string check instead of hex hash comparison

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- setup.sh is hardened and ready for fresh-clone testing
- All 8 known bugs fixed
- No new dependencies or configuration needed

## Self-Check: PASSED

---
*Phase: 07-perfect-onboarding-for-devs*
*Completed: 2026-02-11*
