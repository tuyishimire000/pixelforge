---
phase: 02a
plan: "06"
subsystem: station-ui
tags: [teleop, e-stop, tauri-commands, safety]
dependency_graph:
  requires: ["02a-04"]
  provides: ["teleop-toggle-component", "e-stop-button", "app-layout-complete"]
  affects: ["02a-07", "02a-08"]
tech_stack:
  added: []
  patterns: ["direct-command-invocation-for-safety", "lease-aware-controls", "fire-and-forget-ipc"]
key_files:
  created:
    - station/src/components/teleop-toggle.tsx
    - station/src/components/e-stop-button.tsx
  modified:
    - station/src-tauri/src/commands.rs
    - station/src-tauri/src/lib.rs
    - station/src/App.tsx
decisions:
  - EStopButton uses direct commands.emergencyStop() bypassing Zustand store for maximum IPC resilience
  - emergency_stop command never returns errors -- logs and returns Ok(()) even on IPC failure
  - TeleopToggle disabled when lease not held OR connection not established
metrics:
  duration: 2min
  completed: "2026-02-06"
---

# Phase 2a Plan 06: Teleop Controls and Emergency Stop Summary

Teleop toggle with lease-aware disabling, leader/follower status dots, tracking error display, and a fixed-position e-stop button that bypasses Zustand for direct IPC resilience.

## Task Commits

| Task | Name | Commit | Key Files |
|------|------|--------|-----------|
| 1 | Add teleop and e-stop Rust commands | 27cd572 | commands.rs, lib.rs |
| 2 | Create TeleopToggle, EStopButton, wire App layout | a5263d4 | teleop-toggle.tsx, e-stop-button.tsx, App.tsx |

## What Was Built

### Rust Commands (Task 1)

Three new Tauri commands registered in `generate_handler![]`:

1. **enable_teleop** -- Sends `EnableTeleopRequest { enable: true }` via IPC as fire-and-forget
2. **disable_teleop** -- Sends `EnableTeleopRequest { enable: false }` via IPC as fire-and-forget
3. **emergency_stop** -- Sends `EmergencyStopRequest` AND immediately sets `teleop.enabled = false` in local state. NEVER returns an error -- if IPC channel is closed, logs the error but returns `Ok(())`

### TeleopToggle Component (Task 2)

Card-based component in the right sidebar showing:
- Header with "Teleoperation" title and ON/OFF badge
- Toggle button: "Enable Teleop" / "Disable Teleop"
- Disabled when: lease not held OR connection not established
- Status dots: Leader (green/red), Follower (green/red)
- Tracking error: numeric display with warning color at > 0.1
- Keyboard shortcut hint: "Ctrl+E"

### EStopButton Component (Task 2)

Fixed-position emergency stop button:
- Position: `fixed bottom-6 right-6 z-50`
- Size: `h-16 w-16`, circular
- Color: destructive red, white text, `ring-4 ring-destructive/25`
- Calls `commands.emergencyStop()` directly (NOT through store)
- Try/catch swallows all errors -- never shows error UI
- Title: "Emergency Stop (F1)"
- Always rendered regardless of application state

### App Layout (Task 2)

Updated `App.tsx` from placeholder to full layout:
```
flex flex-col h-screen
  header (sticky glass morphism)
  LeaseBanner (conditional)
  flex flex-1 min-h-0 p-4 gap-4
    flex-1 min-w-0 -> CameraGrid
    aside w-72 -> TeleopToggle
  EStopButton (fixed overlay)
```

## Decisions Made

| Decision | Rationale |
|----------|-----------|
| EStopButton bypasses Zustand, calls commands directly | Store layer is an unnecessary failure point for safety-critical operation |
| emergency_stop returns Ok(()) always | Frontend must never see e-stop failure; local state update + logging is sufficient |
| Toggle disabled without lease OR connection | Prevents teleop activation when control authority or communication is absent |

## Deviations from Plan

None -- plan executed exactly as written.

## Verification

- `cargo check` passes (warnings only for unused recording commands from 02a-03)
- `bun run build` passes (316 KB bundle, 1.20s build)
- All 3 commands registered and verified in commands.rs
- EStopButton: fixed position, direct command call, error swallowing confirmed
- TeleopToggle: lease-aware disabling, status dots, tracking error display confirmed
- App.tsx: complete layout with CameraGrid, TeleopToggle sidebar, EStopButton overlay

## Next Phase Readiness

- 02a-07 (recording controls): Right sidebar `<aside>` is ready for RecordingControls component below TeleopToggle
- 02a-08 (keyboard shortcuts): F1 and Ctrl+E hints documented in components, ready for implementation

## Self-Check: PASSED
