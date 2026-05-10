---
status: complete
phase: 15-vla-inference-adapters
source: 15-01-SUMMARY.md, 15-02-SUMMARY.md, 15-03-SUMMARY.md
started: 2026-02-17T00:30:00Z
updated: 2026-02-17T01:10:00Z
---

## Current Test
<!-- OVERWRITE each test - shows where we are -->

[testing complete]

## Tests

### 1. Station TypeScript compiles
expected: Running `bun run check` in station/ passes with no new errors. Existing Badge variant errors in unrelated components are acceptable.
result: pass

### 2. Inference panel hidden in teleop-only mode
expected: Opening the station app with no model loaded — the controls sidebar shows teleop toggle and recording controls, but NO inference metrics panel visible between them.
result: pass

### 3. Inference panel loading state
expected: When a model load is triggered (loadingStage changes from "unloaded" to "loading_weights"), the inference panel appears with a spinner icon and stage progression dots showing the current loading step.
result: pass

### 4. Inference panel active metrics
expected: When a model is loaded and running inference, the panel shows: inference latency (ms) with color-coded bar (green/yellow/red), actions/sec count, and GPU utilization + VRAM bars.
result: pass

### 5. Load/Unload model commands wired
expected: `load_model` and `unload_model` Tauri commands are registered in lib.rs and callable from TypeScript via the `loadModel()`/`unloadModel()` wrappers in tauri.ts.
result: pass

### 6. Control node routes VLA IPC messages
expected: control_node.py handles `load_model`, `unload_model`, and `reset_policy` IPC messages by forwarding them via vla_control output, and reads `inference_status` input to include inference metrics in CombinedStatus broadcasts.
result: pass

### 7. Inference node three modes
expected: lerobot_inference_node.py supports three modes via INFERENCE_MODE env var: "lerobot" (PreTrainedPolicy), "custom" (InferenceBackend class via CUSTOM_BACKEND_MODULE), and "dummy" (sinusoidal actions without GPU).
result: pass

### 8. Eval dataflows updated
expected: test_eval.yaml uses `lerobot_inference` node in dummy mode (not the old standalone dummy_vla), and test_eval_smolvla.yaml exists with SmolVLA CUDA configuration. Both have vla_control, inference_status, and vla_estop wiring.
result: pass

### 9. E-stop propagation to VLA inference
expected: teleop_controller.py handles vla_estop input identically to teleop_control — when inference node detects failure, it sends E-stop via its teleop_control output, which reaches teleop_controller via the vla_estop input and halts the robot.
result: pass

## Summary

total: 9
passed: 9
issues: 0
pending: 0
skipped: 0

## Gaps

[none yet]
