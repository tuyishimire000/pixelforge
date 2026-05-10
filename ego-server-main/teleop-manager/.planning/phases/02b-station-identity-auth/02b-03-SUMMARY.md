---
phase: 02b-station-identity-auth
plan: 03
subsystem: auth
tags: [reqwest, reqwest-middleware, ed25519, api-client, state-machine, serde]

# Dependency graph
requires:
  - phase: 02b-02
    provides: "Ed25519 keypair (StationKeypair.sign), identity module"
provides:
  - "ApiClient with Ed25519 signing middleware for all outgoing requests"
  - "API methods: register, login, refresh_token, logout, get_station"
  - "StationAuthState enum with 4 lifecycle states and permission gates"
  - "AuthStateSnapshot discriminated union for frontend serialization"
affects: [02b-04, 02b-05, 02b-06]

# Tech tracking
tech-stack:
  added: [async-trait, http]
  patterns: [reqwest-middleware signing, single-flight token refresh, serde tag discriminated union]

key-files:
  created:
    - station/src-tauri/src/api_client/mod.rs
    - station/src-tauri/src/api_client/client.rs
    - station/src-tauri/src/api_client/middleware.rs
    - station/src-tauri/src/api_client/models.rs
    - station/src-tauri/src/auth/mod.rs
    - station/src-tauri/src/auth/state.rs
  modified:
    - station/src-tauri/src/lib.rs
    - station/src-tauri/Cargo.toml

key-decisions:
  - "reqwest-middleware json feature required for RequestBuilder::json() method"
  - "http crate added explicitly for http::Extensions in middleware trait"

patterns-established:
  - "Signing middleware: every request gets X-Station-Signature and X-Station-ID headers"
  - "Single-flight token refresh: tokio::sync::Mutex guards concurrent 401 handling"
  - "Auth state snapshot: serde(tag='status') discriminated union for frontend IPC"

# Metrics
duration: 4min
completed: 2026-02-08
---

# Phase 02b Plan 03: API Client + Auth State Summary

**Rust API client with Ed25519 request signing middleware and four-state auth machine gating teleop/recording permissions**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-07T23:27:16Z
- **Completed:** 2026-02-07T23:30:47Z
- **Tasks:** 2
- **Files modified:** 8

## Accomplishments
- API client wraps reqwest with signing middleware that signs every request body with Ed25519
- Registration, login, token refresh (single-flight), logout, and station status check methods
- Auth state machine with 4 states matching user decisions: Unregistered, PendingApproval, Registered, OperatorLoggedIn
- Permission gates: pending=teleop-only, registered=nothing, active=everything
- 7 unit tests for state machine covering all variants and serialization

## Task Commits

Each task was committed atomically:

1. **Task 1: Create API client with signing middleware and API models** - `922c88f` (feat)
2. **Task 2: Create auth state machine module** - `b513353` (feat)

## Files Created/Modified
- `station/src-tauri/src/api_client/mod.rs` - Module root with re-exports
- `station/src-tauri/src/api_client/client.rs` - ApiClient with register, login, refresh, logout, get_station
- `station/src-tauri/src/api_client/middleware.rs` - StationSigningMiddleware (X-Station-Signature + X-Station-ID)
- `station/src-tauri/src/api_client/models.rs` - Request/response types matching Python API schemas
- `station/src-tauri/src/auth/mod.rs` - Module root with re-exports
- `station/src-tauri/src/auth/state.rs` - StationAuthState enum + AuthStateSnapshot + permission methods
- `station/src-tauri/src/lib.rs` - Added mod api_client and mod auth
- `station/src-tauri/Cargo.toml` - Added async-trait, http; enabled reqwest-middleware json feature

## Decisions Made
- reqwest-middleware `json` feature must be explicitly enabled for `RequestBuilder::json()` -- not available by default
- `http` crate added as explicit dependency for `http::Extensions` type in Middleware trait signature
- `async-trait` added as explicit dependency (transitive via reqwest-middleware but needed for `#[async_trait]` attribute)

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Enabled reqwest-middleware json feature**
- **Found during:** Task 1
- **Issue:** `reqwest_middleware::RequestBuilder` did not have `.json()` method -- gated behind `json` cargo feature
- **Fix:** Changed `reqwest-middleware = "0.4"` to `reqwest-middleware = { version = "0.4", features = ["json"] }`
- **Files modified:** station/src-tauri/Cargo.toml
- **Verification:** cargo check passes
- **Committed in:** 922c88f (Task 1 commit)

**2. [Rule 3 - Blocking] Added http crate as explicit dependency**
- **Found during:** Task 1
- **Issue:** Middleware trait requires `http::Extensions` type which was only available as transitive dep
- **Fix:** Added `http = "1"` to Cargo.toml
- **Files modified:** station/src-tauri/Cargo.toml
- **Verification:** cargo check passes
- **Committed in:** 922c88f (Task 1 commit)

---

**Total deviations:** 2 auto-fixed (2 blocking)
**Impact on plan:** Both auto-fixes were necessary for compilation. No scope creep.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- API client ready for use in Tauri commands (02b-04 wires registration + login commands)
- Auth state machine ready for AppState integration
- StationSigningMiddleware pattern established for all future API calls
- Token refresh pattern ready for automatic 401 retry logic

## Self-Check: PASSED

---
*Phase: 02b-station-identity-auth*
*Completed: 2026-02-08*
