---
phase: 15-vla-inference-adapters
plan: 02
subsystem: control-flow
tags: [dora, ipc, tauri, rust, vla, inference, unix-socket, dataflow]

# Dependency graph
requires:
  - phase: 15-vla-inference-adapters
    plan: 01
    provides: lerobot_inference_node.py with three modes (LeRobot/custom/dummy)
  - phase: 13-control-mode-mux
    provides: control_node IPC, teleop_controller policy mux, ActionChunkPlayer
provides:
  - "control_node load_model/unload_model/reset_policy IPC routing via vla_control output"
  - "control_node inference_status input handling with GUI broadcast"
  - "CombinedStatus.inference field propagated through full Rust status pipeline"
  - "Rust OutgoingMessage LoadModel/UnloadModel/ResetPolicy variants with Tauri commands"
  - "teleop_controller vla_estop input for inference E-stop path"
  - "test_eval.yaml with lerobot_inference in dummy mode"
  - "test_eval_smolvla.yaml with SmolVLA CUDA inference"
affects: [15-03, 16-eval-trials, 17-dashboard]

# Tech tracking
tech-stack:
  added: [serde_json::Value]
  patterns: [dynamic-json-passthrough-for-inference-metrics, vla-estop-dual-input]

key-files:
  created:
    - dora/dataflows/test_eval_smolvla.yaml
  modified:
    - dora/operators/python/control_node.py
    - dora/operators/python/teleop_controller.py
    - dora/dataflows/test_eval.yaml
    - station/src-tauri/src/ipc_protocol.rs
    - station/src-tauri/src/state.rs
    - station/src-tauri/src/ipc_client.rs
    - station/src-tauri/src/commands.rs
    - station/src-tauri/src/lib.rs

key-decisions:
  - "inference field as Option<serde_json::Value> -- dynamic schema passthrough avoids dedicated Rust struct for evolving metrics"
  - "reset_policy does NOT require lease -- technical cleanup between trials, not user-facing action"
  - "vla_estop handled identically to teleop_control via tuple match -- avoids code duplication"
  - "test_eval.yaml replaces dummy_vla with lerobot_inference in dummy mode -- single inference pipeline for all testing"

patterns-established:
  - "Dynamic JSON passthrough: use serde_json::Value for inference metrics that have evolving schema"
  - "Dual-input E-stop: vla_estop wired separately from teleop_control since Dora forbids multiple sources for same input name"

# Metrics
duration: 6min
completed: 2026-02-17
---

# Phase 15 Plan 02: Control Flow Wiring Summary

**Full control flow wiring: station GUI to Rust IPC to control_node vla_control output to lerobot_inference_node, with inference_status metrics propagated back through Rust status pipeline to frontend**

## Performance

- **Duration:** 6 min
- **Started:** 2026-02-17T00:03:02Z
- **Completed:** 2026-02-17T00:08:54Z
- **Tasks:** 4
- **Files modified:** 9

## Accomplishments
- Complete lazy loading flow: station GUI -> Rust Tauri command -> IPC -> Unix socket -> control_node -> vla_control Dora output -> lerobot_inference_node
- Complete metrics flow: lerobot_inference_node -> inference_status -> control_node -> CombinedStatus -> Rust StatusBroadcast -> StatusState -> StatusSnapshot -> frontend dora:status event
- Complete E-stop flow: inference failure -> lerobot_inference teleop_control output -> vla_estop input -> teleop_controller emergency_stop handler
- Both eval dataflows (dummy and SmolVLA) with correct node wiring validated via YAML parsing

## Task Commits

Each task was committed atomically:

1. **Task 1: Add VLA IPC routing and inference_status to control_node** - `f6b1081` (feat)
2. **Task 2: Add vla_estop handling to teleop_controller** - `f37f236` (feat)
3. **Task 3: Rust IPC messages, status pipeline, and Tauri commands** - `1ee349e` (feat)
4. **Task 4: Update test_eval.yaml and create test_eval_smolvla.yaml** - `aa4f76d` (feat)

## Files Created/Modified
- `dora/operators/python/control_node.py` - load_model/unload_model/reset_policy routing via vla_control, inference_status input, CombinedStatus.inference field
- `dora/operators/python/teleop_controller.py` - vla_estop input handling in bimanual and single-arm branches
- `station/src-tauri/src/ipc_protocol.rs` - LoadModel/UnloadModel/ResetPolicy OutgoingMessage variants, inference field on StatusBroadcast
- `station/src-tauri/src/state.rs` - inference field on StatusState, StatusSnapshot, update_from_status, get_status_snapshot
- `station/src-tauri/src/ipc_client.rs` - inference destructured from StatusBroadcast and passed to update_from_status
- `station/src-tauri/src/commands.rs` - load_model and unload_model Tauri commands
- `station/src-tauri/src/lib.rs` - load_model and unload_model registered in generate_handler!
- `dora/dataflows/test_eval.yaml` - Replaced dummy_vla with lerobot_inference in dummy mode, added vla_control/inference_status/vla_estop wiring
- `dora/dataflows/test_eval_smolvla.yaml` - New SmolVLA eval dataflow with CUDA and camera mapping

## Decisions Made
- Used `Option<serde_json::Value>` for inference field in Rust types -- the inference dict has a dynamic schema (inference_ms, loading_stage, gpu metrics) that would not benefit from a dedicated struct since it is passed through to the frontend as-is
- `reset_policy` does NOT require lease (not in LEASE_REQUIRED_TYPES) -- it is a technical cleanup between trials, not a user-facing control action
- `vla_estop` handled via `input_id in ("teleop_control", "vla_estop")` tuple match -- identical handler code for both inputs avoids duplication
- Replaced standalone `dummy_vla` node with `lerobot_inference` in dummy mode in test_eval.yaml -- unifies the inference pipeline so all testing uses the same node that production will use

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Full control loop wired: GUI -> Rust -> IPC -> control_node -> vla_control -> lerobot_inference_node -> action_chunk -> teleop_controller -> robot
- Full metrics loop wired: inference_status -> control_node -> CombinedStatus -> Rust -> frontend
- Plan 03 (frontend VLA controls UI) can now build UI components that invoke the load_model/unload_model Tauri commands and display inference status from the dora:status event

## Self-Check: PASSED

- [x] `dora/operators/python/control_node.py` modified (VLA IPC routing + inference_status)
- [x] `dora/operators/python/teleop_controller.py` modified (vla_estop)
- [x] `station/src-tauri/src/ipc_protocol.rs` modified (LoadModel/UnloadModel/ResetPolicy)
- [x] `station/src-tauri/src/state.rs` modified (inference field)
- [x] `station/src-tauri/src/ipc_client.rs` modified (inference passthrough)
- [x] `station/src-tauri/src/commands.rs` modified (load_model/unload_model commands)
- [x] `station/src-tauri/src/lib.rs` modified (command registration)
- [x] `dora/dataflows/test_eval.yaml` modified (lerobot_inference wiring)
- [x] `dora/dataflows/test_eval_smolvla.yaml` created
- [x] Commit `f6b1081` exists
- [x] Commit `f37f236` exists
- [x] Commit `1ee349e` exists
- [x] Commit `aa4f76d` exists
- [x] `cargo check` passes

---
*Phase: 15-vla-inference-adapters*
*Completed: 2026-02-17*
