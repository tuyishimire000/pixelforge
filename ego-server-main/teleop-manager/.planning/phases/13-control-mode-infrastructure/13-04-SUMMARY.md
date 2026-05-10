---
phase: 13-control-mode-infrastructure
plan: 04
subsystem: station
tags: [station, ui, control-mode, badge, keyboard-shortcut, zustand]

# Dependency graph
requires:
  - phase: 13-01
    provides: "IPC protocol with set_control_mode command and control_mode status fields"
  - phase: 13-02
    provides: "ActionChunkPlayer and control mux in teleop_controller"
provides:
  - "ControlModeBadge component showing TELEOP (blue) or POLICY (amber) in station header"
  - "Ctrl+M keyboard shortcut for control mode toggle"
  - "doraStore controlMode and modelLoaded state updated from status broadcasts"
  - "Tauri set_control_mode command wired to IPC"
  - "Teleop toggle panel with mode switch button"
affects: [15-vla-inference-adapters]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "ControlModeBadge: useRef + useEffect flash on mode transition"
    - "Keyboard shortcut guard: modelLoaded check before toggle"

key-files:
  created:
    - station/src/components/control-mode-badge.tsx
    - station/src/components/teleop-toggle.tsx
  modified:
    - station/src/stores/doraStore.ts
    - station/src/hooks/useKeyboardShortcuts.ts
    - station/src/lib/tauri.ts
    - station/src-tauri/src/commands.rs
    - station/src/App.tsx

key-decisions:
  - "Badge uses Tooltip from shadcn for hover info rather than simple title attribute"
  - "Optimistic update on setControlMode -- real state confirmed from 5Hz status broadcasts"
  - "Ctrl+M silently ignored (console.warn) when no model loaded, no toast/dialog"

patterns-established:
  - "Control mode badge pattern: color-coded status badge with pulse animation on state change"
  - "Keyboard shortcut with store guard: read getState() directly, not via hook selector"

# Metrics
duration: pre-existing
completed: 2026-02-16
note: Implementation pre-existed in codebase, summary written retroactively
---

# Phase 13 Plan 04: Station UI Control Mode Badge Summary

**ControlModeBadge component with Ctrl+M toggle, doraStore state management, and Tauri command wiring — all 7 must-have truths satisfied.**

## Performance

- **Duration:** Pre-existing (implemented alongside earlier plans)
- **Completed:** 2026-02-16 (summary retroactive)
- **Files modified:** 7

## Accomplishments
- ControlModeBadge component in station header shows "TELEOP" (blue) or "POLICY" (amber) with 2s pulse animation on transitions
- Ctrl+M keyboard shortcut toggles control mode, guarded by modelLoaded check
- doraStore includes controlMode and modelLoaded state, updated from status broadcasts at ~5Hz
- setControlMode and toggleControlMode actions with optimistic updates
- Tauri set_control_mode command dispatches IPC message to control_node
- Teleop toggle panel includes "Switch to Policy"/"Switch to Teleop" button (variant="outline", disabled when no model)
- Tooltip shows guidance when model not loaded

## Files Created/Modified
- `station/src/components/control-mode-badge.tsx` — Badge component: blue/amber styling, pulse animation, tooltip with mode description
- `station/src/components/teleop-toggle.tsx` — Mode switch button with outline variant, disabled state, tooltip
- `station/src/stores/doraStore.ts` — controlMode + modelLoaded state, setControlMode + toggleControlMode actions, updateFromStatus integration
- `station/src/hooks/useKeyboardShortcuts.ts` — Ctrl+M handler with modelLoaded guard
- `station/src/lib/tauri.ts` — setControlMode command wrapper
- `station/src-tauri/src/commands.rs` — set_control_mode Tauri command with IPC dispatch
- `station/src/App.tsx` — ControlModeBadge imported and rendered in header

## Decisions Made
- Badge uses shadcn Tooltip for hover info (not simple title attribute)
- Optimistic state update on mode change, real state confirmed from broadcasts
- Ctrl+M logs console.warn when model not loaded (no toast or dialog)
- Toggle button uses variant="outline" (grey) per Station UI Rules

## Deviations from Plan

None — implementation matches all plan requirements. Code pre-existed in codebase.

## Issues Encountered
None

## User Setup Required
None

## Next Phase Readiness
- Phase 13 complete — all 4 plans executed
- Control mode infrastructure ready for Phase 15 (VLA Inference Node)
- Badge will display policy mode when real VLA inference node sends model_loaded=true

## Self-Check: PASSED

All 7 must-have truths verified in codebase:
1. ✓ Persistent control mode badge in station header (App.tsx line 71)
2. ✓ Ctrl+M keyboard shortcut (useKeyboardShortcuts.ts lines 63-73)
3. ✓ Toggle disabled when no model loaded (teleop-toggle.tsx, useKeyboardShortcuts.ts guard)
4. ✓ Blue for teleop, amber for policy (control-mode-badge.tsx)
5. ✓ Badge flashes on mode transition (2s animate-pulse)
6. ✓ F1 E-stop resets to TELEOP (useKeyboardShortcuts.ts E-stop handler)
7. ✓ doraStore controlMode and modelLoaded from status broadcasts (doraStore.ts lines 229-231)

---
*Phase: 13-control-mode-infrastructure*
*Completed: 2026-02-16*
