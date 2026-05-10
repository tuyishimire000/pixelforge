# Phase 3: Core Features - Context

**Gathered:** 2026-02-22
**Status:** Ready for planning

<domain>
## Phase Boundary

Move all existing `api/services/` business logic functions into `core/features/`. Every function that touches more than one domain model lives explicitly in core. Create base schema classes in `core/schemas/`. Delete `api/services/` entirely. After this phase, service feature layers have nothing left to copy when individual services are written.

</domain>

<decisions>
## Implementation Decisions

### Function interface design
- Claude's discretion on session parameter pattern (explicit AsyncSession vs context object) — pick what fits the existing codebase
- Functions return ORM instances in Phase 3 (internal feature-to-feature calls need ORM objects for mutation). Pydantic schema returns deferred to Phase 4+ to reduce risk.
- Signal errors by raising typed domain exceptions (NotFoundError, PermissionError, ConflictError) — routers/middleware catch and map to HTTP status codes
- Core/features/ functions own db.commit() — each function is a complete unit of work, simplifying routers

### Cross-domain cascade strategy
- Use orchestrator functions for multi-domain cascades (e.g., finalize_episode calls complete_episode + check_collection_completion in sequence)
- Atomic failure — if any step in a cascade fails, the whole operation rolls back. No partial states.
- Orchestrators live in their primary domain module (e.g., finalize_episode in episode_lifecycle.py), importing from other feature modules as needed
- Orchestrators return structured result objects with primary entity + side effects (e.g., EpisodeResult with episode + qc_assignment fields)

### Schema base classes
- Offset-based pagination: page/limit/total_count in PaginatedResponse[T]
- ErrorResponse includes machine-readable error codes (e.g., "AUTH_EXPIRED", "VRAM_INSUFFICIENT") alongside human message — frontends match on codes
- TimestampedResponse includes both created_at and updated_at
- snake_case everywhere — keep Python convention in API responses, frontend handles conversion

### Service layer cleanup
- Delete api/services/ entirely after migration — no re-exports, no thin wrappers
- Global FastAPI exception handler middleware maps domain exceptions to HTTPException responses (centralized, DRY)
- Incremental migration: move one service module at a time, update router imports at each step. Always-working state.
- Call chain for Phase 3: Router → core/features/ → core/repository/. Two layers. The use_cases/ adapter layer is deferred to Phase 4+ to reduce Phase 3 risk.

### Claude's Discretion
- Session parameter pattern (explicit AsyncSession vs context object)
- Exact exception class hierarchy and naming
- Module file organization within core/features/ (flat vs subdirectories)
- How to handle functions that only touch a single model (simple passthrough vs keep in feature module)

</decisions>

<specifics>
## Specific Ideas

No specific requirements — open to standard approaches.

</specifics>

<deferred>
## Deferred Ideas

None — discussion stayed within phase scope.

</deferred>

---

*Phase: 03-core-features*
*Context gathered: 2026-02-22*
