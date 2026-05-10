---
phase: 13-control-mode-infrastructure
plan: 02
subsystem: dora-operators
tags: [control-mux, action-chunk-player, policy-mode, teleop, e-stop, dora]

# Dependency graph
requires:
  - phase: 13-01
    provides: "IPC protocol types for set_control_mode, control_mode_changed"
provides:
  - "Control mux in teleop_controller (teleop vs policy action source selection)"
  - "ActionChunkPlayer for 5Hz-to-60Hz hold-last replay"
  - "set_control_mode IPC command handling in control_node"
  - "control_mode_changed broadcast to GUI clients"
  - "E-stop propagation resets to teleop mode in both nodes"
  - "Status broadcasts include control_mode and model_loaded"
affects:
  - 13-03 (DummyVla adapter feeds policy_actions to teleop_controller)
  - 13-04 (station UI reads control_mode/model_loaded from status)
  - 14 (trial execution uses set_control_mode to switch modes)

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Hold-last action replay: each 5Hz action held for 12 ticks at 60Hz"
    - "Control mux pattern: mode variable selects command source in tick handler"
    - "Velocity limiting for policy mode safety"
    - "Servo relax delay after E-stop (1.5s)"

key-files:
  created: []
  modified:
    - "dora/operators/python/teleop_controller.py"
    - "dora/operators/python/control_node.py"

key-decisions:
  - "ActionChunkPlayer uses hold-last replay (not interpolation) for simplicity and predictability"
  - "Mode switch clears action queue on both enter and exit of policy mode (clean slate)"
  - "Servo relax delay is 1.5s after E-stop to allow position hold before relaxing"
  - "Bimanual policy mode uses combined DOF array, split at arm_joints+1 boundary"

patterns-established:
  - "ActionChunkPlayer: deque-based action queue with configurable steps_per_action"
  - "apply_velocity_limits: per-joint velocity clamping for policy safety"
  - "E-stop always resets to teleop mode (never stays in policy after E-stop)"

# Metrics
duration: 5min
completed: 2026-02-13
---

# Phase 13 Plan 02: Control Mux Summary

**Control mux in teleop_controller with ActionChunkPlayer (5Hz-to-60Hz hold-last replay), policy mode velocity limits, E-stop propagation, and control_node set_control_mode routing**

## Performance

- **Duration:** 5 min
- **Started:** 2026-02-13T18:50:15Z
- **Completed:** 2026-02-13T18:55:00Z
- **Tasks:** 2
- **Files modified:** 2

## Accomplishments
- ActionChunkPlayer class expands VLA action chunks from 5Hz to 60Hz via hold-last replay (12 ticks per action at 60Hz/5Hz)
- Control mux in teleop_controller selects command source based on control_mode state variable (teleop or policy)
- E-stop in any mode clears action queue, resets to teleop, and schedules servo relax after 1.5s delay
- control_node handles set_control_mode IPC command with validation, forwards to teleop_controller, broadcasts control_mode_changed to all GUI clients
- Status broadcasts in both nodes carry control_mode and model_loaded fields
- Bimanual policy mode splits combined DOF (14 joints) into per-arm commands at arm_joints+1 boundary

## Task Commits

Each task was committed atomically:

1. **Task 1: Add ActionChunkPlayer and mux logic to teleop_controller** - `4cda6d5` (feat)
2. **Task 2: Extend control_node with set_control_mode command handling** - `b8080ab` (feat)

## Files Created/Modified
- `dora/operators/python/teleop_controller.py` - Added ActionChunkPlayer class, apply_velocity_limits, control mux logic, policy_actions input handler, set_control_mode handler, servo relax, status fields
- `dora/operators/python/control_node.py` - Added set_control_mode to LEASE_REQUIRED_TYPES, command handler with validation, control_mode_changed broadcast, E-stop mode reset, CombinedStatus fields, teleop_status parsing

## Decisions Made
- ActionChunkPlayer uses hold-last replay (simplest strategy, holds last action indefinitely when queue empties) rather than interpolation or zero-hold
- Mode switch clears action queue in both directions (teleop->policy and policy->teleop) for clean slate
- Servo relax delay set to 1.5 seconds after E-stop -- enough time for position hold before servos relax
- Bimanual policy mode expects combined DOF array from VLA and splits at arm_joints+1 (joints + gripper per arm)
- POLICY_MAX_VELOCITY env var defaults to 0 (disabled) -- safety layer activated per-model via environment

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- teleop_controller is ready to receive policy_actions from DummyVla (13-03) or real VLA adapters
- control_node routes set_control_mode commands -- station UI (13-04) can wire up the mode toggle
- E-stop propagation complete for both teleop and policy modes
- Status broadcasts carry all fields needed for UI mode badge and model indicator

## Self-Check: PASSED

---
*Phase: 13-control-mode-infrastructure*
*Completed: 2026-02-13*
