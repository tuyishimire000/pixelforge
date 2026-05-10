# Phase 6: Compatibility and Quality - Context

**Gathered:** 2026-02-22
**Status:** Ready for planning

<domain>
## Phase Boundary

Verify the refactored modular codebase produces identical behavior to the pre-refactor monolith. Migrate all tests to the new structure, audit API response compatibility, configure architectural guardrails (import-linter), and confirm schema stability via alembic empty-diff. No new features — this phase is purely verification and quality enforcement.

</domain>

<decisions>
## Implementation Decisions

### Test migration strategy
- Bulk rewrite all import paths in a single pass — no re-export shims from old locations
- Reorganize test files to mirror the new service structure (tests/services/auth/, tests/services/robots/, etc.)
- Run tests against both the gateway app AND individual service apps for full coverage
- Top-level conftest for shared DB/session fixtures, per-service conftests for service-specific fixtures
- No pytest markers needed — directory structure is sufficient to distinguish test types
- No coverage thresholds — goal is zero test regressions, not a coverage number

### Response compatibility bar
- "Identical response shape" means same field names, types, and HTTP status codes — tolerate JSON field ordering differences
- Rely on existing test suite passing as the primary compatibility verification (no separate audit script)
- Error responses: status codes must match the old monolith, but error body format can be improved/standardized
- Alembic empty-diff check added as a CI step that runs on every push — catches schema drift permanently

### Import-linter rules
- Enforce both cross-service boundaries AND layering within services (router→service→repo, never backwards)
- Explicit shared/ package allowed for models, schemas, and utilities used by multiple services — import-linter permits imports from shared/
- Gateway allowed to import routers and lifespan/startup hooks from services — no direct access to service internals
- Violations are a hard CI fail — no merging until fixed

### Failure triage policy
- Case-by-case judgment on test failures: some are real service bugs, some are test assumptions that changed during refactor
- Manually review each import-related failure (not auto-fixed) to catch hidden dependency issues
- No threshold — work through every failure to get to green, regardless of count
- Produce a detailed report documenting every test fix, import change, and compatibility adjustment made during the pass

### Claude's Discretion
- How to handle test helper/fixture placement (shared test utils vs per-service duplication)
- Which tests target gateway_app vs individual service apps — Claude determines the right split per test
- Exact import-linter contract configuration syntax
- Report format and location for the compatibility change log

</decisions>

<specifics>
## Specific Ideas

No specific requirements — open to standard approaches

</specifics>

<deferred>
## Deferred Ideas

None — discussion stayed within phase scope

</deferred>

---

*Phase: 06-compatibility-and-quality*
*Context gathered: 2026-02-22*
