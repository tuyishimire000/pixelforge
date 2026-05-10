# Phase 5: Gateway Composition - Context

**Gathered:** 2026-02-21
**Status:** Ready for planning

<domain>
## Phase Boundary

A single `gateway/main.py` composes all 17 service sub-applications behind one entry point. It configures CORS and rate limiting at the gateway level, exposes all existing API routes under their original prefixes, and provides an aggregated health endpoint. This replaces the monolith entry point. No new API capabilities — same behavior, unified composition.

</domain>

<decisions>
## Implementation Decisions

### Route mounting strategy
- Preserve exact same route prefixes the monolith uses today — zero URL changes for API consumers
- Use `include_router()` (not `app.mount()`) — services export routers, gateway includes them with shared middleware and exception handling at the gateway level
- Gateway replaces the monolith entry point entirely — `gateway/main.py` becomes THE app, old entry point is removed
- Services resolve their own dependencies (auth, DB, etc.) via core imports — gateway just composes routers, does not inject shared dependencies

### Startup & failure behavior
- Fail-fast: all 17 services must load successfully or the entire gateway refuses to start — no partial deployments
- Log mounted services on startup — list which services were registered and on what prefixes for debugging visibility
- Resources (DB pool, taskiq broker) stay where they currently are — gateway does not own shared resource lifecycle

### CORS & rate limiting policy
- Allow all origins (`Access-Control-Allow-Origin: *`) — open API
- Rate limiting matches current monolith config — no changes to existing behavior
- Strip any per-service CORS or rate limiting middleware added during Phase 4 — gateway is the single source for these concerns
- CORS and rate limiting config sourced from `core.config`/settings — consistent with the rest of the application

### Health aggregation
- Gateway `/health` calls each service's individual `/health` endpoint and aggregates results
- Response shape: `{"status": "ok", "services": {"auth": "ok", "users": "ok", ...}}` — overall status plus per-service breakdown
- If any service reports unhealthy, gateway overall status is `"unhealthy"` — binary, not degraded
- Health checks service availability only — external dependencies (DB, S3, taskiq) are out of scope
- Health endpoint is public (no auth) — accessible to load balancers, uptime monitors, k8s probes

### Claude's Discretion
- Service import/registration order — Claude determines from codebase if ordering matters
- Exact exception handler configuration at gateway level
- Middleware ordering details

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

*Phase: 05-gateway-composition*
*Context gathered: 2026-02-21*
