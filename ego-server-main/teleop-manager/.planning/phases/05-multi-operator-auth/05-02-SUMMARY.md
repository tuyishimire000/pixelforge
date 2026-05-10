---
phase: 05-multi-operator-auth
plan: 02
subsystem: auth
tags: [multi-operator, operator-picker, fast-switch, zustand, cached-sessions, login-ui]

# Dependency graph
requires:
  - phase: 05-multi-operator-auth/01
    provides: SessionStore backend, CachedOperator type, get_cached_operators/remove_cached_operator/switch_operator Tauri commands
  - phase: 02b-station-identity-auth
    provides: AuthGate, LoginScreen, OperatorBadge, authStore, auth state machine
provides:
  - Operator picker UI on login screen with cached operator cards
  - Fast-switch via cached token refresh (tap card, instant login)
  - Password fallback with email pre-fill for expired sessions
  - authStore multi-operator actions (loadCachedOperators, switchToOperator, removeCachedOperator)
  - Switch Operator navigates to picker (preserves cache, unlike full logout)
  - Task context cleared on all operator switches
affects: []

# Tech tracking
tech-stack:
  added: []
  patterns: [OperatorPicker component with cached operator cards, switchError/switchingTo state for async switch UX, errorCode helper for structured Tauri error handling]

key-files:
  created: []
  modified:
    - station/src/stores/authStore.ts
    - station/src/components/auth-gate.tsx

key-decisions:
  - "switchOperator (header action) preserves cache + navigates to picker; logout removes cached session entirely"
  - "Task context always cleared on operator switch (safe default -- operator re-selects task)"
  - "Email pre-filled from cached operator entry on SESSION_EXPIRED (operator just types password)"
  - "OperatorPicker uses flex-wrap card layout with 50% basis (2 columns, responsive)"
  - "autoFocus on email field only when no cached operators (picker gets visual priority)"
  - "operator-badge.tsx unchanged -- store action update sufficient to change behavior"

patterns-established:
  - "errorCode() helper: extract structured error codes from Tauri CommandError for conditional handling"
  - "OperatorPicker: cached operator card UI with switchingTo loading state per card"
  - "switchError state: separate from general error for switch-specific error display"

# Metrics
duration: 3min
completed: 2026-02-10
---

# Phase 5 Plan 2: Operator Picker UI & Fast Switching Summary

**Operator picker with cached operator cards on login screen, fast-switch via token refresh, and Switch Operator header action navigating to picker instead of full logout**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-10T18:46:05Z
- **Completed:** 2026-02-10T18:49:06Z
- **Tasks:** 2
- **Files modified:** 2

## Accomplishments
- OperatorPicker component with cached operator cards (User icon, name, email, X remove button, loading spinner on switch)
- authStore extended with cachedOperators/switchError/switchingTo state and loadCachedOperators/switchToOperator/removeCachedOperator actions
- Fast-switch: tap cached operator card triggers silent token refresh -- instant login on success
- Expired token fallback: switchError displayed, email field pre-filled from cached operator entry
- Switch Operator from header preserves session cache and navigates to picker (not full logout)
- Full logout removes cached session (operator must re-enter credentials next time)
- Task context cleared on all operator switches (safe default)

## Task Commits

Each task was committed atomically:

1. **Task 1: Update authStore with multi-operator actions** - `e6f679b` (feat)
2. **Task 2: Build operator picker on login screen and wire switch** - `acaa64e` (feat)

## Files Created/Modified
- `station/src/stores/authStore.ts` - Added cachedOperators/switchError/switchingTo state, loadCachedOperators/switchToOperator/removeCachedOperator actions, updated switchOperator to preserve cache, updated logout to remove cached session, added errorCode helper
- `station/src/components/auth-gate.tsx` - Added OperatorPicker component with cached operator cards, integrated into LoginScreen with switchError alert, email pre-fill on expired session, "or sign in with a different account" divider

## Decisions Made
- **switchOperator vs logout distinction**: switchOperator preserves cached session (for fast re-login) while logout removes it. This gives operators two clear paths: "switch to another operator" (quick) vs "fully sign out" (clears credentials).
- **Task context always cleared on switch**: Rather than checking if the new operator is assigned to the current collection (requires API call that may fail offline), we always clear task context. The operator selects their task from the queue. This is the safe default.
- **Email pre-fill on expired session**: When switchToOperator fails with SESSION_EXPIRED, the login form pre-fills the email from the cached operator entry. The operator only needs to type their password -- minimal friction.
- **operator-badge.tsx unchanged**: The switchOperator action in the store was updated (Task 1) to preserve cache and navigate to picker. The OperatorBadge component already calls `switchOperator()` -- no component changes needed.
- **Flex-wrap card layout**: Operator cards use `flex-1 basis-[calc(50%-0.25rem)]` for a responsive 2-column layout that wraps to 1 column on narrow screens.

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
- Pre-existing TypeScript errors in Badge variant types (connectivity-badge, episode-history, task-card, task-recording-view) and an unused variable in upload-indicator. Verified these exist on prior commit -- not introduced by this plan's changes.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Phase 5 complete: multi-operator auth is fully implemented (backend session store + frontend picker UI)
- SessionStore backend (plan 01) handles per-operator JSON files, LRU eviction, legacy migration
- Operator picker UI (plan 02) provides fast-switch cards, error handling, password fallback
- All features ready for end-to-end testing with multiple operator accounts

## Self-Check: PASSED
