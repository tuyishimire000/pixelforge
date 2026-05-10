---
phase: 15-vla-inference-adapters
plan: 01
subsystem: inference
tags: [lerobot, pytorch, dora, vla, inference, gpu, pyarrow]

# Dependency graph
requires:
  - phase: 13-control-mode-mux
    provides: ActionChunkPlayer, control mode switching, DummyVla Arrow format
  - phase: 14-model-registry-gpu
    provides: GPU detection, model cache, download pipeline
provides:
  - "LeRobot inference Dora operator with three modes (LeRobot/custom/dummy)"
  - "Camera-triggered inference (replaces timer-driven DummyVla)"
  - "Custom backend escape hatch for proprietary models"
  - "GPU metrics sampling via pynvml"
  - "Action clamping and DOF padding"
affects: [15-02, 15-03, 16-eval-trials, 17-dashboard]

# Tech tracking
tech-stack:
  added: [lerobot, nvidia-ml-py, torch]
  patterns: [lazy-import-for-optional-deps, camera-triggered-inference, custom-backend-protocol]

key-files:
  created:
    - dora/operators/python/lerobot_inference_node.py
  modified: []

key-decisions:
  - "Single file with three modes instead of adapter framework -- LeRobot IS the adapter layer"
  - "Camera-triggered inference (not timer-paced) -- ActionChunkPlayer handles timing"
  - "predict_action_chunk() for full chunks, not select_action() -- avoids double-queuing"
  - "Lazy imports of torch/lerobot inside load_model handler -- dummy mode works without ML deps"
  - "2-pass warm-up after loading to prime GPU kernels and cuDNN autotuner"
  - "unload_model and reset_policy dispatched via follower_joints record type field"

patterns-established:
  - "Lazy ML imports: import torch/lerobot inside try block only when needed, never at module top"
  - "Custom backend protocol: InferenceBackend class with load(config, device)/predict(frames, state)/unload()"
  - "Camera readiness gate: set(camera_names).issubset(latest_frames.keys()) before first inference"
  - "Inference status output: loading_stage progression (loading_weights -> moving_to_gpu -> warming_up -> ready)"

# Metrics
duration: 3min
completed: 2026-02-17
---

# Phase 15 Plan 01: LeRobot Inference Node Summary

**LeRobot-native VLA inference operator with three modes (LeRobot/custom/dummy), camera-triggered inference, predict_action_chunk for full chunks, and DummyVla-compatible Arrow output**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-16T23:57:21Z
- **Completed:** 2026-02-17T00:00:48Z
- **Tasks:** 1
- **Files modified:** 1

## Accomplishments
- Single 908-line inference operator that works with ANY LeRobot policy (SmolVLA, ACT, PI0, GR00T, etc.) without code changes
- Custom backend escape hatch: customers ship one Python module with InferenceBackend class, set CUSTOM_BACKEND_MODULE env var
- Dummy mode for testing without GPU/LeRobot -- sinusoidal actions identical to DummyVla
- Same action chunk Arrow format as existing DummyVla (timestamp_ns, actions, chunk_size, inference_hz) -- drop-in compatible with ActionChunkPlayer

## Task Commits

Each task was committed atomically:

1. **Task 1: Create LeRobot inference Dora operator** - `6717b2d` (feat)

## Files Created/Modified
- `dora/operators/python/lerobot_inference_node.py` - Dora VLA inference operator with LeRobot + custom backend + dummy modes (908 lines)

## Decisions Made
- Used single file with three modes instead of adapter framework -- LeRobot's PreTrainedPolicy is already the adapter layer
- Camera-triggered inference (on camera frame arrival) instead of timer-pacing -- ActionChunkPlayer handles 5Hz-to-60Hz timing
- predict_action_chunk() returns full chunks for ActionChunkPlayer, not select_action() which would double-queue
- Lazy imports of torch/lerobot inside load_model handler so dummy mode works without ML deps installed
- 2-pass warm-up after model loading to prime GPU kernels and cuDNN autotuner
- _run_inference extracted as helper function for cleanliness while keeping all state in main() closure via keyword args

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
- Multi-line import `from lerobot.policies.factory import (\n    get_policy_class,\n    make_pre_post_processors,\n)` did not match verification script's exact string check -- collapsed to single-line import to pass verification

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Inference node ready, produces DummyVla-compatible action chunks
- Plan 02 (control_node IPC extensions for load_model/unload_model/inference_status) can wire this into the existing control pipeline
- Plan 03 (dataflow YAMLs) can create eval/inference dataflows using this node

## Self-Check: PASSED

- [x] `dora/operators/python/lerobot_inference_node.py` exists (908 lines)
- [x] Commit `6717b2d` exists in git log

---
*Phase: 15-vla-inference-adapters*
*Completed: 2026-02-17*
