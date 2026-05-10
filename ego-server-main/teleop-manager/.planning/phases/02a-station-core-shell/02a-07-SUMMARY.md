---
phase: 02a
plan: "07"
subsystem: station-ui
tags: [recording, keyboard-shortcuts, tauri-commands, real-time-status]
dependency_graph:
  requires: ["02a-04"]
  provides: ["recording-commands", "recording-controls-component", "keyboard-shortcuts-hook"]
  affects: ["02a-08"]
tech_stack:
  added: []
  patterns: ["pre-check-before-ipc-send", "capture-phase-keyboard-events", "input-field-shortcut-filtering"]
key_files:
  created:
    - station/src/components/recording-controls.tsx
    - station/src/hooks/useKeyboardShortcuts.ts
  modified:
    - station/src-tauri/src/commands.rs
    - station/src-tauri/src/lib.rs
    - station/src/App.tsx
decisions:
  - start_recording pre-checks connection status and lease before sending IPC message
  - Keyboard shortcuts use capture phase (third arg=true) to intercept before DOM handlers
  - F1 e-stop uses direct commands.emergencyStop() bypassing Zustand store for max reliability
  - Shortcuts suppressed in INPUT/TEXTAREA/contentEditable elements
metrics:
  duration: 3min
  completed: "2026-02-06"
---

# Phase 2a Plan 07: Recording Controls and Keyboard Shortcuts Summary

Recording controls with start/stop/discard buttons, live real-time status display (frame count, duration, memory, encoding progress), and app-wide keyboard shortcuts with input field filtering.

## What Was Built

### Task 1: Recording Rust Commands + RecordingControls Component

Added three Tauri command handlers to `commands.rs`:

- **`start_recording`** -- takes dataset_path, task, cameras, optional episode_index. Pre-checks that connection is active and lease is held before sending the IPC message. Returns `NOT_CONNECTED` or `LEASE_NOT_HELD` errors early.
- **`stop_recording`** -- sends StopRecording outgoing message via IPC channel.
- **`discard_recording`** -- sends DiscardRecording outgoing message via IPC channel.

All three registered in `generate_handler![]` in `lib.rs`.

Created `RecordingControls` component with three visual states:
- **idle**: "Start Recording" button with Space keyboard hint, disabled when no lease or disconnected
- **recording**: "Stop Recording" (destructive) + "Discard" (ghost/trash icon) buttons, live stats panel
- **finalizing**: disabled "Finalizing..." button with spinner, encoding progress bar

Live stats during recording/finalizing: frame count (localized), duration (MM:SS), memory usage with >500MB warning, and encoding progress bar.

### Task 2: Keyboard Shortcuts Hook + App Wiring

Created `useKeyboardShortcuts` hook with four bindings:
- **Space**: toggle recording (start/stop via store)
- **Escape**: discard current recording
- **Ctrl+E**: toggle teleoperation
- **F1**: emergency stop (direct `commands.emergencyStop()` for max reliability)

Input filtering: shortcuts suppressed when focus is in INPUT, TEXTAREA, or contentEditable elements.

Wired into App.tsx:
- `useKeyboardShortcuts()` called at component root
- `RecordingControls` added to sidebar below `TeleopToggle`

## Task Commits

| Task | Name | Commit | Key Files |
|------|------|--------|-----------|
| 1 | Recording commands + RecordingControls | 7abc60b | commands.rs, lib.rs, recording-controls.tsx |
| 2 | Keyboard shortcuts + App wiring | 8d4b9f1 | useKeyboardShortcuts.ts, App.tsx |

## Deviations from Plan

None -- plan executed exactly as written. 02a-06 (teleop controls) had already completed in parallel, so TeleopToggle and EStopButton were already present in App.tsx and commands.rs. Recording commands and controls were added alongside without conflict.

## Decisions Made

1. **start_recording pre-checks**: Validates connection + lease locally before sending IPC message, avoiding unnecessary round-trips when state is clearly invalid.
2. **Capture phase keyboard events**: Using `addEventListener("keydown", handler, true)` ensures shortcuts fire before any component-level handlers that might stopPropagation.
3. **F1 direct command path**: Emergency stop bypasses Zustand store entirely, calling `commands.emergencyStop()` directly for maximum IPC reliability.
4. **Input field filtering**: Three-way check (INPUT, TEXTAREA, isContentEditable) prevents shortcut interference with text entry.

## Verification

- `cargo check` passes (only pre-existing dead_code warnings for unused OutgoingMessage variants)
- `bun run build` (tsc + vite) passes with no errors
- Three recording commands registered and visible in commands.rs
- RecordingControls shows state-dependent UI with live stats
- Keyboard shortcuts work with input filtering
- F1 uses direct command path

## Next Phase Readiness

All 7 of 8 plans in Phase 2a complete. Only 02a-08 remains. Recording controls are wired to the store and will receive live updates from Dora status broadcasts. Keyboard shortcuts provide efficient operator workflow for recording management.

## Self-Check: PASSED
