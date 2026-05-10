# Phase 6: Compatibility and Quality - Research

**Researched:** 2026-02-22
**Domain:** Test migration, API compatibility verification, architectural guardrails, schema stability
**Confidence:** HIGH

## Summary

Phase 6 is a pure verification phase: no new features, no architectural changes. The work decomposes into four discrete areas: (1) migrating the existing test suite from `api.main:app` to `gateway.main:app`, (2) verifying every existing API endpoint returns an identical response shape, (3) configuring `import-linter` to enforce cross-service boundary and intra-service layering rules, and (4) running a final `alembic revision --autogenerate` to confirm an empty diff.

The existing test suite lives at `backend/api/tests/` with 19 test files (16 HTTP integration tests + 3 unit tests). The conftest.py has exactly 4 lines of `api.*` imports that must change to `core.*`/`gateway.*` equivalents. One test file (`test_models_for_station.py`) directly imports from `api.tests.conftest` and `api.models.station` which requires special attention. All services already import from `core.*` and `api.schemas.*` only -- no cross-service imports exist today, so import-linter configuration is a formalization of existing discipline, not a corrective action.

**Primary recommendation:** Update conftest.py imports first (4-line change), run the full suite against `gateway.main:app`, triage failures case-by-case, then add import-linter and alembic empty-diff as CI steps.

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- Bulk rewrite all import paths in a single pass -- no re-export shims from old locations
- Reorganize test files to mirror the new service structure (tests/services/auth/, tests/services/robots/, etc.)
- Run tests against both the gateway app AND individual service apps for full coverage
- Top-level conftest for shared DB/session fixtures, per-service conftests for service-specific fixtures
- No pytest markers needed -- directory structure is sufficient to distinguish test types
- No coverage thresholds -- goal is zero test regressions, not a coverage number
- "Identical response shape" means same field names, types, and HTTP status codes -- tolerate JSON field ordering differences
- Rely on existing test suite passing as the primary compatibility verification (no separate audit script)
- Error responses: status codes must match the old monolith, but error body format can be improved/standardized
- Alembic empty-diff check added as a CI step that runs on every push -- catches schema drift permanently
- Enforce both cross-service boundaries AND layering within services (router->service->repo, never backwards)
- Explicit shared/ package allowed for models, schemas, and utilities used by multiple services -- import-linter permits imports from shared/
- Gateway allowed to import routers and lifespan/startup hooks from services -- no direct access to service internals
- Violations are a hard CI fail -- no merging until fixed
- Case-by-case judgment on test failures: some are real service bugs, some are test assumptions that changed during refactor
- Manually review each import-related failure (not auto-fixed) to catch hidden dependency issues
- No threshold -- work through every failure to get to green, regardless of count
- Produce a detailed report documenting every test fix, import change, and compatibility adjustment made during the pass

### Claude's Discretion
- How to handle test helper/fixture placement (shared test utils vs per-service duplication)
- Which tests target gateway_app vs individual service apps -- Claude determines the right split per test
- Exact import-linter contract configuration syntax
- Report format and location for the compatibility change log

### Deferred Ideas (OUT OF SCOPE)
None -- discussion stayed within phase scope
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|-----------------|
| COMPAT-01 | All existing API endpoints preserved with identical request/response shapes | Test suite migration to gateway_app validates endpoint preservation; conftest client fixture switch is the mechanism; test_models_for_station.py requires import path updates for direct DB access pattern |
| COMPAT-02 | All existing tests pass against new structure | Conftest.py has 4 api.* imports to rewrite; test directory reorganization to mirror services/; one test file has direct api.models/api.tests imports needing migration |
| QUAL-01 | import-linter configured in CI -- fails on cross-service imports | import-linter 2.10 supports independence + layers contracts in pyproject.toml; 17 service modules for independence contract; core/gateway layering for layers contract |
</phase_requirements>

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| import-linter | 2.10 | Enforce import boundaries between services and layering rules | Only production-grade Python import linter; supports independence + layers + forbidden contracts |
| pytest | 9.0.2 (installed) | Test runner | Already in use |
| pytest-asyncio | 1.3.0 (installed) | Async test support | Already in use |
| httpx | installed | ASGI test client via AsyncClient | Already in use in conftest.py |
| alembic | >=1.14.0 (installed) | Schema diff verification | Already configured in core/migrations/env.py |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| grimp | (dep of import-linter) | Python import graph analysis | Automatically pulled by import-linter; no direct use needed |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| import-linter | Custom AST-based script | Fragile, no transitivity checking, no TOML config -- import-linter is the standard |
| Manual endpoint audit | OpenAPI schema diff tool | User decision: existing tests are the primary compatibility check, no separate audit script |

**Installation:**
```bash
pip install import-linter>=2.10
```

## Architecture Patterns

### Recommended Test Directory Structure
```
backend/
├── tests/                           # Top-level test root
│   ├── conftest.py                  # Shared DB/session/seeded_users fixtures
│   ├── services/
│   │   ├── auth/
│   │   │   └── test_auth.py
│   │   │   └── test_password_reset.py
│   │   ├── users/
│   │   ├── invitations/
│   │   │   └── test_invitations.py
│   │   ├── stations/
│   │   │   ├── test_stations.py
│   │   │   └── test_stations_approval.py
│   │   ├── hardware/
│   │   │   └── test_models_for_station.py
│   │   ├── tasks/
│   │   │   └── test_tasks.py
│   │   ├── collections/
│   │   │   └── test_collections.py
│   │   ├── episodes/
│   │   │   └── test_episodes.py
│   │   ├── trials/
│   │   │   └── test_trials.py
│   │   ├── uploads/
│   │   │   └── test_uploads.py
│   │   ├── sync/
│   │   │   └── test_sync.py
│   │   ├── qc/
│   │   │   ├── test_qc.py
│   │   │   └── test_qc_assignments.py
│   │   ├── ensemble/
│   │   ├── dashboard/
│   │   ├── annotations/
│   │   ├── assignments/
│   │   └── vocabularies/
│   ├── integration/
│   │   └── test_integration_episode_workflow.py
│   └── unit/
│       ├── test_core_infrastructure.py
│       ├── test_state_machines.py
│       ├── test_crypto.py
│       └── test_dataset_aggregation.py
```

### Pattern 1: Conftest Import Rewrite
**What:** The conftest.py at `api/tests/conftest.py` has 4 imports that need updating.
**Current imports:**
```python
from api.database import get_db        # -> from core.database import get_db
from api.main import app               # -> from gateway.main import app
from api.models import Base            # -> from core.models import Base
from api.models.user import User       # -> from core.models.user import User
```
**Key insight:** `api.main` already re-exports `gateway.main:app`, so tests currently work transitively. The user decision is to remove this indirection and import directly from `gateway.main`. The `api.database.get_db` uses `api.config.settings` while `core.database.get_db` uses `core.config.settings` -- same underlying env vars but the dependency override in conftest must target the same `get_db` that gateway's routes use (which is `core.database.get_db`).

### Pattern 2: import-linter Independence Contract
**What:** Prevents any service from importing another service.
**Configuration:**
```toml
[tool.importlinter]
root_packages = ["core", "services", "gateway", "api"]

[[tool.importlinter.contracts]]
name = "Service independence"
type = "independence"
modules = [
    "services.auth",
    "services.users",
    "services.invitations",
    "services.hardware",
    "services.vocabularies",
    "services.stations",
    "services.tasks",
    "services.trials",
    "services.episodes",
    "services.sync",
    "services.uploads",
    "services.collections",
    "services.qc",
    "services.annotations",
    "services.assignments",
    "services.ensemble",
    "services.dashboard",
]
```

### Pattern 3: import-linter Layers Contract
**What:** Enforces that within the project, gateway depends on services which depend on core -- never backwards.
**Configuration:**
```toml
[[tool.importlinter.contracts]]
name = "Layered architecture"
type = "layers"
layers = [
    "gateway",
    "services",
    "core",
]
```

### Pattern 4: import-linter Forbidden Contract for Service Internals
**What:** Gateway can import `services.X.routes` but not `services.X.app` internals beyond routes.
**Note:** This is optional -- the layers contract already prevents core from importing services. The main concern (cross-service imports) is covered by the independence contract.

### Pattern 5: Alembic Empty-Diff CI Step
**What:** Run `alembic revision --autogenerate -m "empty_check"` and verify the generated migration body is empty.
**Command:**
```bash
cd backend && PYTHONPATH=. alembic -c api/alembic.ini revision --autogenerate -m "ci_empty_check" 2>&1
# Check that the generated file contains only pass in upgrade() and downgrade()
# Then delete the generated file
```

### Anti-Patterns to Avoid
- **Re-export shims:** User locked decision says NO re-exports from old locations. All imports must point to canonical locations (core.*, gateway.*, services.*)
- **Blanket test skip:** Every failure must be investigated and resolved, not skipped with `@pytest.mark.skip`
- **Coverage threshold gates:** User explicitly said no coverage thresholds -- zero regressions is the goal
- **Separate audit scripts:** User decided tests ARE the compatibility verification -- no separate API shape audit

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Import boundary enforcement | Custom AST walker | import-linter independence contract | Handles transitive imports, has CI integration, standard in Python ecosystem |
| Import layering | Manual code review | import-linter layers contract | Automated, catches indirect violations human reviewers miss |
| Schema diff detection | Manual model comparison | `alembic revision --autogenerate` empty-diff check | Alembic already knows the schema; an empty migration proves no drift |
| Test client switching | Custom ASGI transport wrapper | httpx `AsyncClient(transport=ASGITransport(app=gateway_app))` | Already the established pattern in conftest.py |

**Key insight:** This phase has no novel tooling. Every verification mechanism already exists in the project (pytest, alembic) or is a single-purpose standard tool (import-linter). The work is configuration and migration, not invention.

## Common Pitfalls

### Pitfall 1: Dependency Override Targets Wrong get_db
**What goes wrong:** Tests override `get_db` on the old `api.database.get_db` function, but gateway routes use `core.database.get_db`. The override has no effect -- all queries hit the production database.
**Why it happens:** `api.database.get_db` and `core.database.get_db` are different function objects even though they do the same thing. FastAPI dependency overrides are keyed by identity, not by name.
**How to avoid:** Conftest must `from core.database import get_db` and then `app.dependency_overrides[get_db] = _override_get_db`. Verify by running one test and confirming it uses the test database.
**Warning signs:** Tests pass but database state leaks between runs; tests fail with "database does not exist" for the production database URL.

### Pitfall 2: test_models_for_station.py Direct Model Import
**What goes wrong:** This file imports `from api.tests.conftest import _session_factory` and `from api.models.station import Station` to directly modify the database (setting `gpu_info`). After migration, `api.tests.conftest` no longer exists.
**Why it happens:** The test bypasses the HTTP API to set station data that has no PATCH endpoint.
**How to avoid:** Update to import from the new conftest location and from `core.models.station`. Alternatively, expose `_session_factory` from the new top-level conftest.
**Warning signs:** ImportError on test collection.

### Pitfall 3: import-linter Not Finding Modules
**What goes wrong:** import-linter reports "Module not found" or silently passes because it can't resolve the project's import graph.
**Why it happens:** `root_packages` not configured correctly, or PYTHONPATH doesn't include `backend/` when running `lint-imports`.
**How to avoid:** Run from `backend/` directory with `PYTHONPATH=.`. Set `root_packages` to include all top-level packages that participate in the import graph: `["core", "services", "gateway", "api"]`.
**Warning signs:** `lint-imports` exits 0 with "0 contracts checked" or "Module 'services' not found".

### Pitfall 4: api.schemas Still in Services
**What goes wrong:** Services currently import from `api.schemas.*` (e.g., `from api.schemas.auth import TokenResponse`). import-linter's layers contract would flag `services -> api` as a violation since `api` is not in the layers list.
**Why it happens:** Schemas have not been moved to `core/schemas/` yet (only `core/schemas/base.py` exists).
**How to avoid:** Either (a) add `api` to the `root_packages` and exclude `api.schemas` imports from the contract via `ignore_imports`, or (b) configure contracts to only check the specific boundaries that matter: cross-service independence and gateway->services->core for non-schema imports. The practical approach is to use `ignore_imports` for `api.schemas` since moving schemas is out of scope for this phase.
**Warning signs:** import-linter fails on every service due to `api.schemas.*` imports.

### Pitfall 5: Alembic Autogenerate Finds Enum Drift
**What goes wrong:** `alembic revision --autogenerate` generates a non-empty migration that modifies PostgreSQL enum types, even though the schema is logically identical.
**Why it happens:** Alembic's autogenerate has historically poor support for PostgreSQL enum changes. Adding/removing enum values or changing their order can trigger spurious diffs.
**How to avoid:** If the autogenerate produces enum-only changes, verify manually that the enum values match the model definitions. If they're cosmetic diffs, the check should still consider the migration "empty" for those specific known cases.
**Warning signs:** Generated migration contains `ALTER TYPE ... ADD VALUE` or `CREATE TYPE` statements.

### Pitfall 6: Session-Scoped Fixtures with Test Reorganization
**What goes wrong:** Moving test files to new directories changes pytest's conftest.py resolution. Tests can no longer find the `client`, `seeded_users`, or `ed25519_keypair` fixtures.
**Why it happens:** Pytest resolves conftest.py by walking up from the test file's directory. If the shared conftest.py is at `tests/conftest.py` but tests are at `tests/services/auth/test_auth.py`, the resolution works. But if conftest.py stays at `api/tests/conftest.py` and tests are moved elsewhere, it breaks.
**How to avoid:** Place the shared conftest.py at the new top-level `tests/` directory. All tests in subdirectories automatically inherit its fixtures.
**Warning signs:** `fixture 'client' not found` errors during test collection.

### Pitfall 7: run_agg_tests.py Has Hardcoded sys.path
**What goes wrong:** `run_agg_tests.py` contains `sys.path.insert(0, "/tmp/teleop-worktrees/aggregation-opt")` -- a hardcoded worktree path from a previous development session.
**Why it happens:** It was a standalone test runner, not a pytest test.
**How to avoid:** Either remove this file (it's a duplicate of `test_dataset_aggregation.py` which covers the same tests properly) or fix the sys.path. Recommend removal since the pytest version is the canonical test.

## Code Examples

### Conftest.py Migration (Critical Path)
```python
# BEFORE (api/tests/conftest.py)
from api.database import get_db
from api.main import app
from api.models import Base
from api.models.user import User

# AFTER (tests/conftest.py)
from core.database import get_db
from gateway.main import app
from core.models import Base
from core.models.user import User
```

### import-linter Full Configuration
```toml
# In pyproject.toml (backend/api/pyproject.toml or a new backend/pyproject.toml)
[tool.importlinter]
root_packages = ["core", "services", "gateway"]

[[tool.importlinter.contracts]]
name = "Services are independent"
type = "independence"
modules = [
    "services.auth",
    "services.users",
    "services.invitations",
    "services.hardware",
    "services.vocabularies",
    "services.stations",
    "services.tasks",
    "services.trials",
    "services.episodes",
    "services.sync",
    "services.uploads",
    "services.collections",
    "services.qc",
    "services.annotations",
    "services.assignments",
    "services.ensemble",
    "services.dashboard",
]

[[tool.importlinter.contracts]]
name = "Gateway > Services > Core layering"
type = "layers"
layers = [
    "gateway",
    "services",
    "core",
]

[[tool.importlinter.contracts]]
name = "Services cannot import gateway"
type = "forbidden"
source_modules = [
    "services",
    "core",
]
forbidden_modules = [
    "gateway",
]
```

### Alembic Empty-Diff CI Script
```bash
#!/bin/bash
set -e
cd backend
PYTHONPATH=. alembic -c api/alembic.ini revision --autogenerate -m "ci_empty_check" 2>&1

# Find the generated migration file
MIGRATION_FILE=$(ls -t core/migrations/versions/*ci_empty_check*.py | head -1)

if [ -z "$MIGRATION_FILE" ]; then
    echo "ERROR: No migration file generated"
    exit 1
fi

# Check if upgrade() and downgrade() contain only 'pass'
UPGRADE_BODY=$(python3 -c "
import ast, sys
tree = ast.parse(open('$MIGRATION_FILE').read())
for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef) and node.name == 'upgrade':
        body = [n for n in node.body if not isinstance(n, ast.Expr) or not isinstance(n.value, ast.Constant)]
        if len(body) == 1 and isinstance(body[0], ast.Pass):
            print('EMPTY')
        else:
            print('HAS_CHANGES')
        break
")

# Clean up
rm "$MIGRATION_FILE"

if [ "$UPGRADE_BODY" != "EMPTY" ]; then
    echo "FAIL: Schema drift detected -- autogenerate produced non-empty migration"
    exit 1
fi

echo "PASS: Schema unchanged (empty migration)"
```

### Test File for gateway_app vs service app Split
```python
# tests/services/auth/test_auth.py -- tests HTTP endpoints via gateway
# Uses: client fixture (gateway app)
async def test_login_success(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/login", json={...})
    assert resp.status_code == 200

# tests/unit/test_core_infrastructure.py -- tests imports only, no HTTP
# Uses: no client fixture needed (--noconftest compatible)
def test_model_registry_complete():
    from core.models import Base
    assert len(Base.metadata.tables) == 25
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| import-linter 1.x (INI config) | import-linter 2.10 (TOML config in pyproject.toml) | 2024-2025 | Native pyproject.toml support, better error messages |
| `event_loop` fixture (pytest-asyncio) | `asyncio_mode = "auto"` in pyproject.toml | pytest-asyncio 0.21+ | Session-scoped `event_loop` fixture is deprecated in favor of `loop_scope` |
| Manual import checking | import-linter independence + layers | Ongoing | Automated, CI-integrated, catches transitive violations |

**Deprecated/outdated:**
- `event_loop` fixture: The current conftest.py defines a session-scoped `event_loop` fixture. With pytest-asyncio >= 0.21, this approach is deprecated in favor of `@pytest_asyncio.fixture(loop_scope="session")` or the `asyncio_mode = "auto"` + scope markers. However, since the installed version is 1.3.0 (custom/forked?) which may still support the old pattern, this should be verified but not changed unless it causes failures.

## Open Questions

1. **api.schemas location for import-linter**
   - What we know: Services import from `api.schemas.*` (15+ schema modules). These schemas haven't been moved to `core/schemas/`. import-linter's layers contract would flag `services -> api` as a violation.
   - What's unclear: Whether to (a) add `api` to root_packages and use `ignore_imports`, (b) configure contracts to only check specific boundaries, or (c) treat `api.schemas` as part of the "shared" package allowed for all services.
   - Recommendation: Use `ignore_imports` to whitelist `services.* -> api.schemas.*` patterns. This keeps the architectural intent (no cross-service imports) while acknowledging that schema migration is complete when schemas move to `core/schemas/` in a future effort. Alternatively, exclude `api` entirely from root_packages since the focus is `services -> services` independence.

2. **pytest-asyncio version compatibility**
   - What we know: Version 1.3.0 is installed, which is unusual (latest mainstream is 0.25.x). The `event_loop` fixture pattern used in conftest.py is deprecated in 0.21+.
   - What's unclear: Whether 1.3.0 is a fork or custom build; whether it honors `asyncio_mode = "auto"` correctly.
   - Recommendation: Don't change the event_loop fixture unless tests fail. If they pass, preserve the working pattern.

3. **CI integration mechanism**
   - What we know: The project has no CI configuration visible in the repository (no `.github/workflows/`, no `Jenkinsfile`, etc.).
   - What's unclear: Where CI steps should be configured.
   - Recommendation: Add `lint-imports` and alembic empty-diff as documented scripts in `scripts/` or as pyproject.toml tool entries. The "CI step" can be a documented command that runs in whatever CI system the project adopts.

## Sources

### Primary (HIGH confidence)
- Project codebase: `backend/api/tests/conftest.py` -- 4 api.* imports identified for migration
- Project codebase: `backend/gateway/main.py` -- SERVICE_REGISTRY with 19 router entries (17 logical services)
- Project codebase: `backend/services/*/routes.py` -- verified all services import from `core.*` and `api.schemas.*` only, zero cross-service imports
- [import-linter PyPI](https://pypi.org/project/import-linter/) -- version 2.10, Python >=3.10
- [import-linter DeepWiki configuration](https://deepwiki.com/seddonym/import-linter/3.1-configuration) -- TOML contract syntax

### Secondary (MEDIUM confidence)
- [import-linter GitHub](https://github.com/seddonym/import-linter) -- contract types, configuration patterns
- [Import Linter changelog](https://import-linter.readthedocs.io/en/v2.7/changelog.html) -- version history

### Tertiary (LOW confidence)
- pytest-asyncio version 1.3.0 -- unusual version number, may be custom/forked; standard releases are 0.x.y

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH -- import-linter is the only viable tool; all other tools already in place
- Architecture: HIGH -- test structure and import patterns fully mapped from codebase analysis
- Pitfalls: HIGH -- identified from direct codebase inspection; `get_db` override, api.schemas, test_models_for_station.py imports are concrete findings

**Research date:** 2026-02-22
**Valid until:** 2026-03-22 (stable domain, no fast-moving dependencies)
