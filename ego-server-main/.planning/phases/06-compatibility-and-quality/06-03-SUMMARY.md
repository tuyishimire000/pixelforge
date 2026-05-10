---
phase: 06-compatibility-and-quality
plan: 03
subsystem: ci
tags: [github-actions, ci, postgresql, pytest, alembic, schema-drift, import-linter, quality-gates]

# Dependency graph
requires:
  - phase: 06-compatibility-and-quality
    provides: import-linter contracts and alembic drift script (06-02)
  - phase: 06-compatibility-and-quality
    provides: test suite migrated to service-mirrored structure (06-01)
  - phase: 05-gateway-composition
    provides: gateway.main:app with all 17 service routers mounted
provides:
  - GitHub Actions CI workflow running lint-imports, pytest, and schema drift check on every push/PR
  - Runtime-verified test suite (178/178 passing against live PostgreSQL)
  - Runtime-verified schema stability (alembic empty-diff confirmed against live PostgreSQL)
  - Alignment migration fixing NOT NULL constraints, enum type, and unique constraints
affects: []

# Tech tracking
tech-stack:
  added: [github-actions, postgresql-16-service-container]
  patterns: [CI quality gates workflow with three sequential steps, follow_redirects=True for FastAPI test clients, alembic constraint alignment migration]

key-files:
  created:
    - .github/workflows/quality.yml
    - teleop-manager/backend/core/migrations/versions/2fe5273c4ecb_align_constraints_with_models.py
  modified:
    - teleop-manager/backend/tests/conftest.py
    - teleop-manager/backend/scripts/check-schema-drift.sh

key-decisions:
  - "CI workflow at repository root (.github/workflows/quality.yml) with working directory set to teleop-manager/backend"
  - "PostgreSQL 16 service container with test:test credentials and teleop_test database"
  - "Synchronous driver (postgresql://) for alembic migrations, async driver (postgresql+asyncpg://) for pytest"
  - "follow_redirects=True added to httpx AsyncClient in conftest.py to fix 307 redirect failures"
  - "Constraint alignment migration created to match NOT NULL, enum, and unique constraints between models and database"

patterns-established:
  - "CI quality gates: three-step pipeline (lint-imports, pytest, schema drift) running on every push and PR"
  - "Test client pattern: follow_redirects=True prevents 307 trailing-slash redirect failures"

requirements-completed: [COMPAT-01, COMPAT-02, QUAL-01]

# Metrics
duration: 12min
completed: 2026-02-22
---

# Phase 6 Plan 03: CI Workflow and Runtime Verification Summary

**GitHub Actions CI workflow with three quality gates (lint-imports, pytest 178/178, schema drift empty-diff) verified against live PostgreSQL 16, plus constraint alignment migration and test redirect fix**

## Performance

- **Duration:** 12 min (includes checkpoint wait for CI verification)
- **Started:** 2026-02-22T20:25:00Z
- **Completed:** 2026-02-22T21:05:00Z
- **Tasks:** 2
- **Files modified:** 4

## Accomplishments
- Created GitHub Actions CI workflow (`quality.yml`) that runs all three quality gates on every push and PR with PostgreSQL 16 service container
- Verified full test suite passes against live PostgreSQL: 178/178 tests passing (CI run #22285217357)
- Verified schema stability: alembic autogenerate produces empty migration against live database
- Fixed test suite 307 redirect failures by adding `follow_redirects=True` to httpx AsyncClient in conftest.py
- Created alignment migration to sync NOT NULL constraints, enum types, and unique constraints between SQLAlchemy models and database schema

## Task Commits

Each task was committed atomically:

1. **Task 1: Create GitHub Actions CI workflow for quality gates** - `46d185f` (feat)
2. **Task 2: Verify test suite and schema stability against live PostgreSQL** - `fbbc527`, `8a99938` (fix)

## Files Created/Modified
- `.github/workflows/quality.yml` - CI workflow with PostgreSQL 16 service, lint-imports, pytest, and schema drift steps
- `teleop-manager/backend/core/migrations/versions/2fe5273c4ecb_align_constraints_with_models.py` - Alignment migration for NOT NULL, enum, unique constraints
- `teleop-manager/backend/tests/conftest.py` - Added `follow_redirects=True` to test client to fix 307 redirect failures
- `teleop-manager/backend/scripts/check-schema-drift.sh` - Fixed alembic path resolution for CI environment

## Decisions Made
- **CI workflow location**: `.github/workflows/quality.yml` at repository root (not inside teleop-manager/) per GitHub Actions convention. Working directory set to `teleop-manager/backend` for all run steps.
- **PostgreSQL service container**: Uses PostgreSQL 16 with `test:test` credentials and `teleop_test` database. Synchronous driver for alembic (`postgresql://`), async driver for pytest (`postgresql+asyncpg://`).
- **Test redirect fix**: 75/178 tests initially failed with 307 trailing-slash redirects. Root cause: httpx AsyncClient does not follow redirects by default, but FastAPI's redirect_slashes behavior sends 307 for mismatched trailing slashes. Fix: `follow_redirects=True` in conftest.py fixture.
- **Constraint alignment migration**: Schema drift detected differences between SQLAlchemy model declarations and actual database schema (NOT NULL constraints, enum type, unique constraints). Created migration `2fe5273c4ecb` to align the database with model definitions. This is not a schema change -- it's correcting drift that accumulated during the monolith era.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Fixed 307 trailing-slash redirect test failures**
- **Found during:** Task 2 (runtime verification)
- **Issue:** 75/178 tests failed with 307 Temporary Redirect because httpx AsyncClient does not follow redirects by default, and FastAPI's `redirect_slashes=True` sends 307 for URLs missing trailing slashes
- **Fix:** Added `follow_redirects=True` to the httpx AsyncClient constructor in `tests/conftest.py`
- **Files modified:** `teleop-manager/backend/tests/conftest.py`
- **Verification:** All 178 tests pass after fix
- **Committed in:** `fbbc527`

**2. [Rule 1 - Bug] Fixed schema drift between models and database**
- **Found during:** Task 2 (runtime verification)
- **Issue:** Alembic autogenerate detected drift: NOT NULL constraints, enum type, and unique constraints differed between SQLAlchemy model declarations and the actual database schema
- **Fix:** Created alignment migration `2fe5273c4ecb_align_constraints_with_models.py` to bring the database in line with model definitions
- **Files modified:** `teleop-manager/backend/core/migrations/versions/2fe5273c4ecb_align_constraints_with_models.py`
- **Verification:** Subsequent alembic autogenerate produces empty migration (PASS)
- **Committed in:** `fbbc527`

**3. [Rule 3 - Blocking] Fixed alembic path resolution in CI and drift script**
- **Found during:** Task 2 (CI verification)
- **Issue:** `check-schema-drift.sh` and CI workflow had incorrect path resolution for alembic config file
- **Fix:** Updated path resolution in both `check-schema-drift.sh` and `.github/workflows/quality.yml`
- **Files modified:** `teleop-manager/backend/scripts/check-schema-drift.sh`, `.github/workflows/quality.yml`
- **Verification:** CI run #22285217357 passes all steps
- **Committed in:** `8a99938`

---

**Total deviations:** 3 auto-fixed (2 bugs, 1 blocking)
**Impact on plan:** All auto-fixes were necessary for runtime correctness. The test redirect fix and schema alignment were only discoverable at runtime against a live PostgreSQL database, which is exactly what this plan was designed to verify. No scope creep.

## Issues Encountered
- **75/178 test failures**: Root cause was httpx's default `follow_redirects=False` interacting with FastAPI's `redirect_slashes=True`. Not a test or application bug -- a test client configuration issue. Fixed by enabling redirect following.
- **Schema drift detected**: NOT NULL constraints, enum types, and unique constraints had drifted. This was pre-existing drift from the monolith era, not introduced by the refactor. Fixed with alignment migration.
- **Alembic path resolution**: CI environment paths differed from local development paths. Fixed in both the drift script and workflow.

## User Setup Required
None - the CI workflow runs automatically on push and PR. No manual configuration needed.

## Compatibility Change Log (Phase 6 Plan 03)

### CI Verification Results (Run #22285217357)
| Gate | Command | Result |
|------|---------|--------|
| Architectural boundaries | `lint-imports --config api/pyproject.toml` | PASS: 2 contracts kept, 0 broken |
| Test suite | `pytest tests/ -v --tb=short` | PASS: 178/178 tests passed |
| Migrations | `alembic upgrade head` | PASS: all migrations applied |
| Schema drift | `scripts/check-schema-drift.sh` | PASS: empty migration (no drift) |

### Runtime Fixes Applied
| Fix | Category | Tests Affected | Commit |
|-----|----------|----------------|--------|
| `follow_redirects=True` in conftest.py | Test client config | 75 tests unblocked | fbbc527 |
| Constraint alignment migration | Schema drift | Schema drift gate | fbbc527 |
| Alembic path resolution | CI config | Schema drift gate | 8a99938 |

## Next Phase Readiness
- All 6 phases of the modular implementation unification are now complete
- CI pipeline is live and enforcing quality gates on every push and PR
- The full test suite (178 tests) passes against live PostgreSQL
- Schema stability is verified: alembic autogenerate produces empty migration
- Architectural boundaries are enforced: no cross-service imports, correct layering

## Self-Check: PASSED

- `.github/workflows/quality.yml` -- FOUND
- `teleop-manager/backend/core/migrations/versions/2fe5273c4ecb_align_constraints_with_models.py` -- FOUND
- `teleop-manager/backend/tests/conftest.py` -- FOUND
- `teleop-manager/backend/scripts/check-schema-drift.sh` -- FOUND
- Commit 46d185f -- verified in git log
- Commit fbbc527 -- verified in git log
- Commit 8a99938 -- verified in git log

---
*Phase: 06-compatibility-and-quality*
*Completed: 2026-02-22*
