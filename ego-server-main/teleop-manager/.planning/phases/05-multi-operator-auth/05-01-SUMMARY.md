---
phase: 05-multi-operator-auth
plan: 01
subsystem: auth
tags: [session-store, multi-operator, tauri, refresh-token, lru-cache]

# Dependency graph
requires:
  - phase: 02b-station-identity-auth
    provides: Single-operator session persistence (SessionFile), ApiClient token management, auth state machine
provides:
  - Per-operator session persistence with LRU eviction (SessionStore)
  - CachedOperator struct for operator picker UI
  - get_cached_operators, remove_cached_operator, switch_operator Tauri commands
  - TypeScript CachedOperator type and command wrappers
  - Legacy session.json auto-migration
affects: [05-02-PLAN (operator picker UI, auth store extension)]

# Tech tracking
tech-stack:
  added: []
  patterns: [per-operator JSON files in auth/sessions/, active operator pointer file, LRU eviction on save]

key-files:
  created:
    - station/src-tauri/src/auth/session_store.rs
  modified:
    - station/src-tauri/src/auth/mod.rs
    - station/src-tauri/src/auth/session.rs
    - station/src-tauri/src/commands.rs
    - station/src-tauri/src/lib.rs
    - station/src/lib/tauri.ts

key-decisions:
  - "Per-operator JSON files in auth/sessions/ (not SQLite or single sessions.json array)"
  - "Max 10 cached operators with LRU eviction by last_used_at"
  - "Logout preserves cached session (only clears active pointer) for fast re-login"
  - "switch_operator restores previous operator's tokens on refresh failure (graceful rollback)"
  - "Legacy session.json auto-migrated on initialize_auth (transparent upgrade)"

patterns-established:
  - "SessionStore: per-operator JSON file CRUD with LRU eviction"
  - "CachedOperator: lightweight frontend-safe struct (no refresh token exposure)"
  - "Token swap on switch: save current -> load target -> refresh -> rollback on failure"

# Metrics
duration: 6min
completed: 2026-02-10
---

# Phase 5 Plan 1: Multi-Operator Session Store Summary

**Per-operator session persistence with LRU eviction, 3 new Tauri commands for operator CRUD/switch, and TypeScript wrappers for frontend consumption**

## Performance

- **Duration:** 6 min
- **Started:** 2026-02-10T18:36:20Z
- **Completed:** 2026-02-10T18:42:16Z
- **Tasks:** 2
- **Files modified:** 6

## Accomplishments
- SessionStore module with per-operator JSON files in auth/sessions/, LRU eviction at 10 operators
- 3 new Tauri commands: get_cached_operators, remove_cached_operator, switch_operator
- operator_login now saves to SessionStore; operator_logout preserves session for fast re-login
- initialize_auth auto-migrates legacy session.json and restores from SessionStore
- TypeScript CachedOperator type and command wrappers ready for plan 02 (UI)
- 8 unit tests covering save/load roundtrip, sorted listing, LRU eviction, active pointer, legacy migration

## Task Commits

Each task was committed atomically:

1. **Task 1: Create multi-operator session store** - `7252a59` (feat)
2. **Task 2: Update Tauri commands and TypeScript wrappers** - `5faf223` (feat)

## Files Created/Modified
- `station/src-tauri/src/auth/session_store.rs` - SessionStore, OperatorSession, CachedOperator structs with CRUD, LRU eviction, legacy migration, 8 unit tests
- `station/src-tauri/src/auth/mod.rs` - Added session_store module and re-exports
- `station/src-tauri/src/auth/session.rs` - Marked as superseded by session_store for new code
- `station/src-tauri/src/commands.rs` - 3 new commands, updated login/logout/initialize_auth to use SessionStore
- `station/src-tauri/src/lib.rs` - Registered 3 new commands in generate_handler![]
- `station/src/lib/tauri.ts` - CachedOperator type and 3 command wrappers

## Decisions Made
- **Per-operator JSON files** (not SQLite table): Matches existing SessionFile pattern, trivially debuggable, simple cleanup (delete file). Refresh tokens rotate and expire -- file storage is sufficient.
- **Max 10 cached operators**: Lab environments rarely exceed 5-10 operators per station. LRU eviction keeps the list relevant without manual cleanup.
- **Logout preserves cached session**: Only clears active_operator.json pointer. The refresh token stays in sessions/{operator_id}.json so the operator can instant-login next time without password.
- **switch_operator graceful rollback**: On refresh failure, restores previous operator's tokens and re-validates. Target's stale session file is removed. Returns SESSION_EXPIRED error prompting password re-entry.
- **Legacy migration at startup**: SessionStore::migrate_from_legacy() runs in initialize_auth before session restore. Transparent one-time upgrade from single session.json to per-operator format.

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
- Pre-existing test failure in `identity::storage::tests::has_stored_key_detects_encrypted_file` -- not related to this plan's changes. Verified by checking the test fails on the prior commit as well.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- SessionStore backend is complete and tested -- ready for plan 02 (operator picker UI, auth store extension)
- TypeScript types and command wrappers are defined -- frontend can consume immediately
- Legacy migration is automatic -- no manual steps needed for existing stations

## Self-Check: PASSED

---
*Phase: 05-multi-operator-auth*
*Completed: 2026-02-10*
