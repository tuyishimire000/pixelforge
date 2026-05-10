---
phase: 13-control-mode-infrastructure
plan: 01
subsystem: ipc
tags: [ipc, pydantic, serde, tauri, typescript, control-mode]

# Dependency graph
requires: []
provides:
  - SetControlModeRequest IPC message type (Python, Rust, TypeScript)
  - ControlModeChangedBroadcast IPC message type (Python, Rust, TypeScript)
  - StatusBroadcast.control_mode and StatusBroadcast.model_loaded fields
  - Regenerated golden JSON schema with control mode types
  - OutgoingMessage::set_control_mode Rust constructor
  - set_control_mode in LEASE_REQUIRED_TYPES
affects:
  - 13-02 (control node mux depends on IPC message types)
  - 13-03 (VLA adapter needs control_mode_changed broadcasts)
  - 13-04 (station UI reads control_mode from StatusSnapshot)

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Three-layer IPC protocol sync: Python Pydantic -> golden JSON schema -> Rust serde -> TypeScript interfaces"

key-files:
  created: []
  modified:
    - teleop_ipc/ipc_protocol.py
    - teleop_ipc/ipc_protocol.schema.json
    - station/src-tauri/src/ipc_protocol.rs
    - station/src-tauri/src/ipc_client.rs
    - station/src-tauri/src/state.rs
    - station/src/lib/tauri.ts

key-decisions:
  - "control_mode field is a string ('teleop' | 'policy') not an enum -- allows future mode additions without protocol version bump"
  - "set_control_mode requires lease (in LEASE_REQUIRED_TYPES) -- prevents unauthorized mode switching"
  - "ControlModeChangedBroadcast includes reason field for audit trail (user, trial_start, trial_end, estop)"

patterns-established:
  - "IPC protocol extension: add Python model -> update union + constants -> regenerate schema -> mirror in Rust -> mirror in TypeScript"

# Metrics
duration: 4min
completed: 2026-02-13
---

# Phase 13 Plan 01: IPC Protocol Extension Summary

**Control mode IPC message types (set_control_mode, control_mode_changed) and StatusBroadcast.control_mode/model_loaded across Python, Rust, and TypeScript layers**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-13T18:42:30Z
- **Completed:** 2026-02-13T18:46:37Z
- **Tasks:** 2
- **Files modified:** 6

## Accomplishments
- Added SetControlModeRequest and ControlModeChangedBroadcast to Python IPC protocol with full Pydantic validation
- Extended StatusBroadcast with control_mode (default "teleop") and model_loaded (default false) across all three layers
- Mirrored all new types in Rust serde types with correct deserialization defaults
- Wired ControlModeChangedBroadcast dispatch in ipc_client.rs to update state and emit to frontend
- Added setControlMode TypeScript command wrapper and updated DoraStatusPayload interface
- Golden JSON schema regenerated and passing drift check

## Task Commits

Each task was committed atomically:

1. **Task 1: Extend Python IPC protocol with control mode messages** - `9526448` (feat)
2. **Task 2: Mirror control mode types in Rust and TypeScript** - `3fdba0e` (feat)

## Files Created/Modified
- `teleop_ipc/ipc_protocol.py` - Added SetControlModeRequest, ControlModeChangedBroadcast models; extended StatusBroadcast; updated IpcMessage union and constant sets
- `teleop_ipc/ipc_protocol.schema.json` - Regenerated golden schema with 20 message types
- `station/src-tauri/src/ipc_protocol.rs` - Rust serde mirrors of new IPC types, OutgoingMessage::SetControlMode variant and constructor
- `station/src-tauri/src/ipc_client.rs` - ControlModeChangedBroadcast dispatch handler, updated StatusBroadcast destructuring
- `station/src-tauri/src/state.rs` - control_mode and model_loaded in StatusState, StatusSnapshot, set_control_mode method
- `station/src/lib/tauri.ts` - control_mode and model_loaded in DoraStatusPayload, setControlMode command wrapper

## Decisions Made
- control_mode is a string ("teleop" or "policy") rather than a typed enum to allow future mode additions without protocol changes
- set_control_mode requires a lease (added to LEASE_REQUIRED_TYPES) to prevent unauthorized mode switching
- ControlModeChangedBroadcast includes a reason field for auditing why the mode changed (user action, trial lifecycle, e-stop)

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- All IPC message types are in place for Plan 02 (control node mux implementation)
- Plan 03 (VLA adapter) can use ControlModeChangedBroadcast for lifecycle management
- Plan 04 (station UI) can read control_mode and model_loaded from StatusSnapshot via DoraStatusPayload
- No blockers

## Self-Check: PASSED

---
*Phase: 13-control-mode-infrastructure*
*Completed: 2026-02-13*
