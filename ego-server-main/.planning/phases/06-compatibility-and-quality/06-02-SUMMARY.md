---
phase: 06-compatibility-and-quality
plan: 02
subsystem: quality
tags: [import-linter, alembic, ci, architectural-boundaries, schema-drift]

# Dependency graph
requires:
  - phase: 06-compatibility-and-quality
    provides: test suite migrated to service-mirrored structure (06-01)
  - phase: 05-gateway-composition
    provides: gateway.main:app with all 17 service routers mounted
provides:
  - import-linter independence contract for all 17 services (zero cross-service imports)
  - import-linter layers contract enforcing gateway > services > core
  - Alembic empty-diff CI script for schema drift detection
  - CI quality gate commands documented in pyproject.toml
affects: []

# Tech tracking
tech-stack:
  added: [import-linter 2.10, grimp 3.14]
  patterns: [independence contract for service isolation, layers contract for architectural enforcement, alembic autogenerate empty-diff CI gate]

key-files:
  created:
    - teleop-manager/backend/scripts/check-schema-drift.sh
  modified:
    - teleop-manager/backend/api/pyproject.toml

key-decisions:
  - "import-linter config in api/pyproject.toml with --config flag (run from backend/, config lives with project metadata)"
  - "root_packages excludes api -- contracts focus on core/services/gateway triangle, api.schemas dependency is out of scope"
  - "No ignore_imports needed -- zero violations found across 162 files and 353 dependencies"
  - "Schema drift script requires PostgreSQL -- documented but not executable in current environment"

patterns-established:
  - "CI quality gates: lint-imports --config api/pyproject.toml, scripts/check-schema-drift.sh, pytest tests/"
  - "Independence contract modules list matches SERVICE_NAMES in gateway/main.py"

requirements-completed: [QUAL-01]

# Metrics
duration: 3min
completed: 2026-02-22
---

# Phase 6 Plan 02: Architectural Guardrails and Schema Stability Summary

**import-linter with independence and layers contracts enforcing 17-service isolation (162 files, 353 deps, zero violations) plus alembic empty-diff CI script for schema drift detection**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-22T20:17:18Z
- **Completed:** 2026-02-22T20:20:32Z
- **Tasks:** 2
- **Files modified:** 2 (pyproject.toml, check-schema-drift.sh)

## Accomplishments
- Configured import-linter 2.10 with two contracts: "Services are independent" (17 modules) and "Gateway > Services > Core layering" -- both pass with zero violations
- Created executable `scripts/check-schema-drift.sh` that runs alembic autogenerate, checks for empty upgrade() body, and cleans up the generated file
- Documented three CI quality gate commands in pyproject.toml: lint-imports, schema drift check, pytest
- Added import-linter>=2.10 to dev dependencies

## Task Commits

Each task was committed atomically:

1. **Task 1: Install import-linter and configure contracts in pyproject.toml** - `c57f938` (feat)
2. **Task 2: Create alembic empty-diff CI script and produce compatibility report** - `5c8ae96` (feat)

## Files Created/Modified
- `backend/api/pyproject.toml` - Added import-linter to dev deps, CI quality gate comments, [tool.importlinter] section with independence and layers contracts
- `backend/scripts/check-schema-drift.sh` - Alembic autogenerate empty-diff verification script (executable, bash syntax valid)

## Decisions Made
- **Config location**: import-linter configuration placed in `api/pyproject.toml` (alongside project metadata) rather than `backend/pyproject.toml`. Requires `--config api/pyproject.toml` flag when running from `backend/`. This keeps all project tooling config in one file.
- **root_packages scope**: Set to `["core", "services", "gateway"]` -- excluding `api` intentionally. Services import from `api.schemas.*` which is a known tech debt (schemas not yet migrated to `core/schemas/`). Excluding `api` from root_packages means import-linter does not analyze these as violations, which is the correct behavior per the plan and RESEARCH.md Pitfall 4.
- **No ignore_imports needed**: The codebase has zero cross-service imports and zero layering violations. The Phase 1-5 refactoring maintained clean architectural boundaries throughout.
- **Schema drift script**: Created and syntax-validated but not executed -- requires a PostgreSQL connection via DATABASE_URL env var. Documented in the script header.

## Deviations from Plan

None - plan executed exactly as written. Both contracts passed on the first run without any violations to fix.

## Compatibility Change Log (Phase 6)

This section fulfills the user constraint for "a detailed report documenting every test fix, import change, and compatibility adjustment made during the pass."

### Phase 6 Plan 01: Test Suite Migration
- **19 test files** relocated from `api/tests/` to service-mirrored `tests/` directory
- **6 import rewrites**: 4 in conftest.py (`api.database` -> `core.database`, `api.main` -> `gateway.main`, `api.models` -> `core.models`, `api.models.user` -> `core.models.user`), 2 in test_models_for_station.py (`api.tests.conftest` -> `tests.conftest`, `api.models.station` -> `core.models.station`)
- **1 path update**: test_trials.py TEMPLATES_PATH recalculated for new directory depth
- **1 file deleted**: run_agg_tests.py (stale standalone runner with hardcoded sys.path)
- **1 file created**: backend/pyproject.toml with pytest testpaths config
- **Zero test skips**: All 19 files migrated with correct imports (verified via AST analysis)

### Phase 6 Plan 02: Architectural Guardrails
- **import-linter**: 2 contracts configured, 162 files analyzed, 353 dependencies checked, 0 violations
- **Independence contract**: All 17 service modules verified independent (no cross-service imports)
- **Layers contract**: gateway > services > core layering verified (no upward violations)
- **Schema drift**: CI script created for alembic empty-diff verification
- **CI gates**: Three quality gate commands documented for future CI integration

### Summary of All Changes
| Category | Count | Details |
|----------|-------|---------|
| Test files relocated | 19 | api/tests/ -> tests/services/*, tests/unit/*, tests/integration/* |
| Import rewrites | 6 | api.* -> core.*/gateway.*/tests.* |
| Config files created | 2 | backend/pyproject.toml, scripts/check-schema-drift.sh |
| Config files modified | 1 | api/pyproject.toml (import-linter, CI docs) |
| Files deleted | 1 | run_agg_tests.py |
| Architectural contracts | 2 | Independence (17 services), Layers (3 tiers) |
| Violations found | 0 | Clean architecture maintained through Phases 1-5 |

## Issues Encountered
- **Externally-managed Python environment**: System Python 3.14 (Homebrew) refused `pip install` due to PEP 668. Resolved by creating a temporary venv at `/tmp/import-linter-venv/` for import-linter installation and execution. This does not affect the project -- import-linter is configured as a dev dependency for the project's own venv.
- **No PostgreSQL available**: Schema drift script could not be executed at runtime. Verified syntactically correct via `bash -n` and `file` command.

## User Setup Required
None - no external service configuration required. The import-linter and schema drift checks will work automatically once the development environment (Python venv with all deps, PostgreSQL connection) is available.

## Next Phase Readiness
- Phase 6 is complete: test suite migrated, architectural guardrails configured, CI quality gates documented
- All 6 phases of the modular implementation unification are now complete
- Three CI quality gates ready for integration: `lint-imports`, `check-schema-drift.sh`, `pytest`
- Full test execution against gateway app should be verified when development environment is set up

## Self-Check: PASSED

- `backend/api/pyproject.toml` -- FOUND, contains [tool.importlinter] with 2 contracts
- `backend/scripts/check-schema-drift.sh` -- FOUND, executable, valid bash syntax
- Commit c57f938 -- verified in git log
- Commit 5c8ae96 -- verified in git log
- lint-imports exit code 0 -- verified
- Independence contract KEPT -- verified
- Layers contract KEPT -- verified

---
*Phase: 06-compatibility-and-quality*
*Completed: 2026-02-22*
