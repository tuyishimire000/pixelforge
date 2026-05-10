---
phase: 02b-station-identity-auth
plan: 05
subsystem: ui
tags: [zustand, react, tauri, auth, wizard, setup]

# Dependency graph
requires:
  - phase: 02b-04
    provides: "6 Tauri auth commands (initialize_auth, generate_identity, check_approval_status, operator_login, operator_logout, get_auth_state)"
  - phase: 02a-02
    provides: "Zustand store pattern (doraStore) and typed commands wrapper (lib/tauri.ts)"
  - phase: 02a-01
    provides: "shadcn components (Card, Button, Alert) and Verlet design tokens"
provides:
  - "authStore.ts -- Zustand store for four-state auth machine with Tauri command integration"
  - "auth-gate.tsx -- Root component that switches UI based on auth status"
  - "setup-wizard.tsx -- Multi-step first-launch wizard (API connection, identity generation, confirmation)"
  - "PendingApprovalBanner -- In-dashboard banner with manual Check Status button"
  - "LoginScreen -- Basic email/password login with station identity display"
  - "Auth command wrappers in lib/tauri.ts (6 commands)"
  - "Input UI component (shadcn-style)"
affects: [02b-06, phase-3]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "AuthGate pattern -- root-level component that conditionally renders entire app shell based on auth state"
    - "OperatorDashboard extraction -- hooks (useDoraConnection, useKeyboardShortcuts) only mount when auth allows"
    - "Discriminated union AuthStateSnapshot matching Rust serde(tag = 'status') format"

key-files:
  created:
    - station/src/stores/authStore.ts
    - station/src/components/auth-gate.tsx
    - station/src/components/setup-wizard.tsx
    - station/src/components/ui/input.tsx
  modified:
    - station/src/lib/tauri.ts
    - station/src/App.tsx

key-decisions:
  - "Auth commands added to shared lib/tauri.ts commands wrapper (not a separate auth-specific file) to maintain single source of truth for all Tauri invoke types"
  - "OperatorDashboard extracted from App so Dora hooks only run in pending/active states, preventing unnecessary IPC traffic during setup/login"
  - "PendingApprovalBanner placed inside dashboard layout (above LeaseBanner) rather than as standalone screen, per user decision allowing local teleop while pending"
  - "Input component created as minimal shadcn-style component since none existed in the UI library"

patterns-established:
  - "AuthGate wraps entire app -- all routes/views go through auth state check first"
  - "Auth actions use same typed commands wrapper pattern as Dora commands"
  - "Setup wizard uses step state machine (1|2|3) with auto-advance on state transitions"

# Metrics
duration: 3min
completed: 2026-02-08
---

# Phase 02b Plan 05: Frontend Auth UI Summary

**Zustand auth store with four-state machine, auth gate routing (wizard/pending/login/dashboard), and 3-step setup wizard with API connection test and identity generation**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-07T23:44:45Z
- **Completed:** 2026-02-07T23:47:46Z
- **Tasks:** 2
- **Files modified:** 6

## Accomplishments

- Auth store (authStore.ts) manages the four-state auth machine and maps all actions to Rust Tauri commands
- Auth gate conditionally renders setup wizard, pending dashboard with banner, login screen, or full dashboard based on auth status
- Setup wizard walks operator through API URL testing, station name entry, identity keypair generation, and registration confirmation
- Hooks (useDoraConnection, useKeyboardShortcuts) isolated to OperatorDashboard so they only fire when auth allows

## Task Commits

Each task was committed atomically:

1. **Task 1: Create authStore with Tauri command integration** - `396f271` (feat)
2. **Task 2: Create auth gate component and setup wizard, update App.tsx** - `65d1d92` (feat)

## Files Created/Modified

- `station/src/stores/authStore.ts` - Zustand store for four-state auth machine with 8 actions mapping to Tauri auth commands
- `station/src/components/auth-gate.tsx` - AuthGate root component, PendingApprovalBanner, LoginScreen
- `station/src/components/setup-wizard.tsx` - 3-step first-launch wizard with step indicator, API test, identity generation
- `station/src/components/ui/input.tsx` - Minimal shadcn-style Input component for form fields
- `station/src/lib/tauri.ts` - Added AuthStateSnapshot type, CommandError type, and 6 auth command wrappers
- `station/src/App.tsx` - Wrapped in AuthGate, extracted OperatorDashboard, added PendingApprovalBanner

## Decisions Made

- Auth commands added to shared `lib/tauri.ts` rather than a separate file -- maintains single typed commands wrapper per 02a-02 pattern
- OperatorDashboard extracted from App so Dora/keyboard hooks only mount when auth is pending or active (not during wizard or login)
- PendingApprovalBanner is an in-dashboard overlay (not a standalone screen) -- per user decision, local teleop allowed while pending
- Created Input UI component as a shadcn-style component since it was missing from the component library

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Created missing Input UI component**
- **Found during:** Task 2 (auth-gate and setup wizard)
- **Issue:** Setup wizard and login screen need text inputs but no shadcn Input component existed in the project
- **Fix:** Created minimal `station/src/components/ui/input.tsx` following existing shadcn component patterns (Button, Card)
- **Files modified:** station/src/components/ui/input.tsx
- **Verification:** `tsc --noEmit` passes, `npm run build` succeeds
- **Committed in:** 65d1d92 (Task 2 commit)

---

**Total deviations:** 1 auto-fixed (1 blocking)
**Impact on plan:** Input component was necessary for form fields. No scope creep.

## Issues Encountered

None

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

- Auth UI complete -- plan 06 can refine the login flow and add token-expired banner
- All four auth states render correctly: unregistered (wizard), pending (dashboard+banner), registered (login), active (dashboard)
- Store types match Rust AuthStateSnapshot exactly via discriminated union

## Self-Check: PASSED

---
*Phase: 02b-station-identity-auth*
*Completed: 2026-02-08*
