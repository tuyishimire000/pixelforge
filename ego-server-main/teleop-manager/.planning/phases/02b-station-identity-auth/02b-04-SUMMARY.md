---
phase: 02b-station-identity-auth
plan: 04
subsystem: auth
tags: [tauri-commands, session-persistence, auth-gate, operator-login, identity-registration]

# Dependency graph
requires:
  - phase: 02b-02
    provides: "StationKeypair, identity storage, fingerprint, IdentityConfig"
  - phase: 02b-03
    provides: "ApiClient with signing middleware, StationAuthState machine"
provides:
  - "6 Tauri auth commands: initialize_auth, generate_identity, check_approval_status, operator_login, operator_logout, get_auth_state"
  - "Session persistence via refresh token JSON file"
  - "Operator login/logout orchestration functions"
  - "Recording gate on OperatorLoggedIn auth state"
  - "AppState extended with auth_state, api_client, app_data_dir"
affects: ["02b-05", "02b-06", "03-upload"]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Arc<ApiClient> in Mutex for async access across Tauri commands"
    - "SessionFile JSON persistence at app_data_dir/auth/session.json"
    - "Auth state hydration on startup (initialize_auth command)"
    - "Auth gate pattern: lock auth_state, check can_record(), return early with error code"

key-files:
  created:
    - "station/src-tauri/src/auth/session.rs"
    - "station/src-tauri/src/auth/operator.rs"
  modified:
    - "station/src-tauri/src/auth/mod.rs"
    - "station/src-tauri/src/commands.rs"
    - "station/src-tauri/src/state.rs"
    - "station/src-tauri/src/lib.rs"
    - "station/src-tauri/src/identity/keypair.rs"

key-decisions:
  - "ApiClient stored as Arc in Mutex (not Clone) to avoid cloning middleware/client internals"
  - "Session restore trusts refresh token success without re-fetching /me (reduces network calls on startup)"
  - "Rejected stations revert to Unregistered (forces re-registration from scratch)"
  - "Corrupted keypair treated as Unregistered (graceful degradation, not crash)"

patterns-established:
  - "Auth commands return AuthStateSnapshot for frontend to update UI immediately"
  - "Auth gate on start_recording checks can_record() before IPC/connection checks"
  - "StationKeypair.signing_key() exposes clone of inner key for ApiClient construction"

# Metrics
duration: 6min
completed: 2026-02-08
---

# Phase 2b Plan 04: Auth Commands Summary

**Tauri command layer wiring identity, API client, and auth state into 6 frontend-callable commands with session persistence and recording auth gate**

## Performance

- **Duration:** 6 min
- **Started:** 2026-02-07T23:34:10Z
- **Completed:** 2026-02-07T23:40:09Z
- **Tasks:** 2
- **Files modified:** 7

## Accomplishments

- 6 auth Tauri commands registered and callable from frontend (initialize_auth, generate_identity, check_approval_status, operator_login, operator_logout, get_auth_state)
- Session persistence saves/loads refresh token + operator info from JSON file for cross-restart session survival
- start_recording gated on OperatorLoggedIn state (returns AUTH_NOT_READY if not logged in)
- Auth state hydrates on startup from persisted config + session, gracefully handling API unreachability, corrupted keys, and expired sessions

## Task Commits

Each task was committed atomically:

1. **Task 1: Create session persistence and operator logic modules, update AppState** - `f9a8d6f` (feat)
2. **Task 2: Create auth Tauri commands, update recording gate, wire into app** - `f229d75` (feat)

## Files Created/Modified

- `station/src-tauri/src/auth/session.rs` - SessionFile struct with save/load/delete for refresh token + operator info JSON persistence
- `station/src-tauri/src/auth/operator.rs` - OperatorInfo struct, login_operator, logout_operator, try_restore_session orchestration functions
- `station/src-tauri/src/auth/mod.rs` - Updated to export session and operator modules
- `station/src-tauri/src/commands.rs` - 6 new auth Tauri commands + AUTH_NOT_READY gate on start_recording
- `station/src-tauri/src/state.rs` - AppState extended with auth_state (Mutex), api_client (Mutex<Option<Arc>>), app_data_dir (PathBuf)
- `station/src-tauri/src/lib.rs` - Resolve app_data_dir, pass to AppState::new(), register 6 auth commands in invoke_handler
- `station/src-tauri/src/identity/keypair.rs` - Added signing_key() method to expose inner SigningKey for ApiClient construction

## Decisions Made

- **Arc<ApiClient> in Mutex:** ApiClient wraps reqwest ClientWithMiddleware which isn't Clone. Storing in Arc allows cloning the reference for async use outside mutex locks.
- **Session restore trusts refresh success:** After a successful token refresh, we return the operator info from the session file rather than making an additional /me API call. This reduces startup latency. The refresh itself validates the token.
- **Rejected stations revert to Unregistered:** Rather than showing a "rejected" UI, rejected stations clear their state and force re-registration. Simple and recoverable.
- **Corrupted keypair = Unregistered:** If the stored key can't be loaded, the station logs a warning and falls back to Unregistered state for re-registration, rather than crashing.
- **API unreachable fallback:** If the API can't be reached during initialize_auth, the presence of a session file is used as a heuristic for "approved" status (you can't have a session without prior approval).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Added StationKeypair.signing_key() method**
- **Found during:** Task 1 (AppState setup)
- **Issue:** ApiClient::new() requires an ed25519_dalek::SigningKey, but StationKeypair only exposed private_key_bytes() (raw bytes). No way to get the SigningKey type needed by the API client constructor.
- **Fix:** Added `signing_key()` method to StationKeypair that returns a clone of the inner SigningKey.
- **Files modified:** station/src-tauri/src/identity/keypair.rs
- **Verification:** cargo check passes, commands use keypair.signing_key() to construct ApiClient
- **Committed in:** f9a8d6f (Task 1 commit)

**2. [Rule 3 - Blocking] AppState::new(app_data_dir) required lib.rs update in Task 1**
- **Found during:** Task 1 (AppState::new signature change)
- **Issue:** Changing AppState::new() to require a PathBuf parameter broke lib.rs compilation. Task 2 was supposed to update lib.rs, but cargo check (Task 1 verification) would fail.
- **Fix:** Updated lib.rs AppState::new() call in Task 1 to resolve app_data_dir and pass it.
- **Files modified:** station/src-tauri/src/lib.rs
- **Verification:** cargo check passes after Task 1
- **Committed in:** f9a8d6f (Task 1 commit)

---

**Total deviations:** 2 auto-fixed (2 blocking)
**Impact on plan:** Both fixes were necessary to maintain compilation. No scope creep.

## Issues Encountered

None - both tasks executed smoothly after the blocking fixes above.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

- All auth Tauri commands are ready for the React frontend to call
- Plan 05 (frontend auth UI) can now invoke initialize_auth on startup, generate_identity from setup wizard, operator_login from login form, etc.
- Session persistence enables cross-restart operator sessions
- Recording auth gate is active -- frontend recording UI will see AUTH_NOT_READY if not logged in

## Self-Check: PASSED

---
*Phase: 02b-station-identity-auth*
*Completed: 2026-02-08*
