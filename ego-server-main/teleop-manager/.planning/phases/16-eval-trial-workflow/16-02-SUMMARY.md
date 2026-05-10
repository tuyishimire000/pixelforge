---
phase: 16-eval-trial-workflow
plan: 02
subsystem: station
tags: [zustand, typescript, react, state-machine, eval, trial, countdown, keyboard]

# Dependency graph
requires:
  - phase: 16-eval-trial-workflow
    plan: 01
    provides: "Trial CRUD Tauri commands, TypeScript TrialResponse/TaskContext types with eval fields"
  - phase: 15-inference-pipeline
    provides: "doraStore controlMode, loadingStage, inferenceError for cross-store subscriptions"
provides:
  - "trialStore.ts Zustand store with idle->active->judging->scoring->idle state machine"
  - "Compound startTrial action (create API record + start recording + switch to policy)"
  - "4 termination handlers: operator end, e-stop, timeout, policy error"
  - "Cross-store subscriptions for automatic e-stop and policy error detection"
  - "CountdownTimer component with glass-morphism styling and color progression"
  - "Trial-aware keyboard shortcut gating (Space/Escape/Ctrl+M disabled during trial)"
  - "initTrialSubscriptions() for cross-store subscription setup"
affects: [16-03 trial UI panels, 16-04 trial summary view]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "subscribeWithSelector middleware for cross-store Zustand subscriptions"
    - "First-termination-wins guard: all termination handlers check phase === 'active'"
    - "Absolute timestamp timer (Date.now() - startTime) to avoid drift"
    - "Trial creation rollback: PATCH errored trial if subsequent steps fail"

key-files:
  created:
    - station/src/stores/trialStore.ts
    - station/src/components/countdown-timer.tsx
  modified:
    - station/src/stores/doraStore.ts
    - station/src/hooks/useKeyboardShortcuts.ts

key-decisions:
  - "subscribeWithSelector middleware added to doraStore for cross-store selector subscriptions"
  - "Cross-store subscriptions stored as module-level variables (not state) for cleanup"
  - "initTrialSubscriptions() exported as named function, called by consumer on mount"

patterns-established:
  - "Trial state machine: idle->active->judging->scoring->idle lifecycle"
  - "Cross-store subscription pattern: useDoraStore.subscribe(selector, callback) for reactive detection"
  - "Keyboard shortcut gating: trialPhase !== idle disables recording/discard/mode-switch shortcuts"

# Metrics
duration: 4min
completed: 2026-02-18
---

# Phase 16 Plan 02: Trial State Machine Summary

**Zustand trial state machine with 4-phase lifecycle, cross-store e-stop/policy-error detection, countdown timer component, and trial-aware keyboard shortcut gating**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-17T23:47:27Z
- **Completed:** 2026-02-17T23:51:17Z
- **Tasks:** 2
- **Files modified:** 4

## Accomplishments
- Created trialStore.ts with complete state machine (idle->active->judging->scoring->idle) and all compound actions
- Implemented 4 termination paths (operator, e-stop, timeout, policy_error) with first-termination-wins guard preventing race conditions
- Set up cross-store subscriptions to doraStore for automatic e-stop detection (controlMode policy->teleop) and policy error detection (loadingStage error)
- Created CountdownTimer component with glass-morphism styling and green->yellow->red color progression
- Gated keyboard shortcuts (Space, Escape, Ctrl+M) during trial phases while keeping F1 E-stop always active

## Task Commits

Each task was committed atomically:

1. **Task 1: Create trialStore.ts with state machine and compound actions** - `01b6e00` (feat)
2. **Task 2: Create countdown timer component and wire keyboard shortcuts** - `8d25890` (feat)

## Files Created/Modified
- `station/src/stores/trialStore.ts` - Trial state machine Zustand store with full lifecycle management
- `station/src/components/countdown-timer.tsx` - Floating glass-morphism countdown timer with color progression
- `station/src/stores/doraStore.ts` - Added subscribeWithSelector middleware for cross-store subscriptions
- `station/src/hooks/useKeyboardShortcuts.ts` - Added trial phase gating for Space/Escape/Ctrl+M shortcuts

## Decisions Made
- Added `subscribeWithSelector` middleware to doraStore to enable cross-store selector subscriptions from trialStore. This is a non-breaking change (subscribeWithSelector only adds the selector overload to `.subscribe()`).
- Stored cross-store unsubscribe functions as module-level variables rather than in state, since they are internal cleanup references that should not trigger re-renders.
- Exported `initTrialSubscriptions()` as a named function rather than auto-initializing at import time, giving consumers control over subscription lifecycle.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Added subscribeWithSelector middleware to doraStore**
- **Found during:** Task 1 (trialStore cross-store subscriptions)
- **Issue:** Cross-store subscriptions use `useDoraStore.subscribe(selector, callback)` which requires the target store to use `subscribeWithSelector` middleware. doraStore was created with plain `create()`.
- **Fix:** Added `subscribeWithSelector` middleware wrapper to doraStore's `create()` call
- **Files modified:** station/src/stores/doraStore.ts
- **Verification:** TypeScript compiles, no errors in doraStore or trialStore
- **Committed in:** 01b6e00 (Task 1 commit)

---

**Total deviations:** 1 auto-fixed (1 blocking)
**Impact on plan:** Necessary middleware addition to enable cross-store subscriptions. Non-breaking change to doraStore API. No scope creep.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- trialStore is ready for UI components in Plan 03 (trial panel, judgment screen, scoring form)
- CountdownTimer component ready for integration into the trial active view
- Keyboard shortcuts safely gated for all trial phases
- Cross-store subscriptions ready for initialization when trial UI mounts

## Self-Check: PASSED

All 4 created/modified files verified present. Both task commits (01b6e00, 8d25890) verified in git log. SUMMARY.md exists.

---
*Phase: 16-eval-trial-workflow*
*Completed: 2026-02-18*
