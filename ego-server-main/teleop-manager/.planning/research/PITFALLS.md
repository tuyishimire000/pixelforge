# Domain Pitfalls: VLA Model Evaluation

**Domain:** Adding VLA inference and autonomous evaluation to an existing robot teleoperation platform
**Researched:** 2026-02-13
**Overall confidence:** HIGH (verified against codebase architecture, VLA framework documentation, and Dora operator lifecycle)

> **PIVOT NOTE (2026-02-15):** This document references a custom adapter framework (`VLAAdapter`,
> `OpenPiAdapter`, `SmolVlaAdapter`, etc.) that has been superseded. **Phase 15 now uses LeRobot's
> native `PreTrainedPolicy` directly.** The pitfalls themselves remain valid — VRAM exhaustion, action
> space mismatch, E-stop propagation, model loading blocking, etc. are framework-agnostic concerns.
> Where mitigations reference "adapter" code, read as "inference node" instead. LeRobot's
> `make_pre_post_processors()` handles normalization/denormalization (Pitfall 4), reducing but not
> eliminating action space mismatch risk. See `15-CONTEXT.md` for the revised approach.

**Context:** The existing platform has a complete data collection pipeline: Dora dataflow with leader/follower nodes, teleop_controller, recorder_node, control_node (IPC bridge via Unix socket), Tauri station app, FastAPI API with Model/Trial tables, and MinIO storage. Operators are non-technical. ML researchers send VLA checkpoints for evaluation. We are adding: lerobot_inference_node.py, GPU detection, model checkpoint delivery, autonomous eval trials, and evaluation UI.

---

## Critical Pitfalls

Mistakes that cause safety incidents, rewrites, or major system failures.

---

### Pitfall 1: Control Mode Switching Race Condition Between Teleop and Policy

**What goes wrong:** The `control_node.py` currently routes action commands from a single source: the `teleop_controller` which reads leader arm input and sends commands to followers. When adding VLA inference, a second action source (`vla_inference_node`) produces commands on a different channel. The `set_control_mode` IPC command switches which source drives the robot. If the mode switch message is processed by the control_node but the teleop_controller and vla_inference_node have not yet received or processed the mode change, both sources briefly emit commands. The follower arm receives conflicting position targets in the same control cycle, causing a discontinuous jump or oscillation.

The existing code has no notion of control modes. Looking at `control_node.py` (line 142 onward), the teleop controller always publishes commands on every tick when enabled. There is no gate that says "stop publishing because we are in policy mode." Similarly, the new VLA node will publish actions whenever inference completes. Both outputs arrive at the follower node simultaneously via Dora's dataflow wiring.

**Why it happens:**
- Dora operators run as **separate processes** communicating via shared memory. There is no atomic "switch mode" primitive across multiple operators. The `set_control_mode` IPC message arrives at the control_node, which must then propagate the mode change to both the teleop_controller and vla_inference_node via separate Dora output channels. These arrive at different times due to scheduling jitter.
- The existing `teleop_controller.py` publishes commands at 60Hz on `command` / `command_combined` outputs. It only stops when `enabled = False`. There is no concept of "yield to policy."
- The follower node (`follower_node.py`) accepts a single `command` input. If the dataflow wires both teleop_controller/command and vla_inference_node/command to the same input, Dora will deliver whichever arrives first, creating non-deterministic interleaving.

**Consequences:** The follower arm oscillates between teleop and policy positions, potentially with large jumps. In a bimanual setup (14-DOF), this is especially dangerous because each arm could be following a different source. At worst, the robot collides with itself or objects in the workspace. At minimum, the operator loses trust in the system.

**Prevention:**
1. **Single action mux point.** Do NOT wire both action sources to the follower. Instead, add a `control_mux` operator (or extend `control_node.py`) that receives actions from both sources and forwards only the active one. The mux holds the mode state and gates output.
2. **Stop-then-switch-then-start pattern.** When switching modes: (a) disable the current source (send `enable=false` to teleop_controller or `stop_inference` to VLA node), (b) wait for acknowledgment that the source has stopped producing actions, (c) hold the robot at current position for 200ms (dead zone), (d) enable the new source. This prevents overlap.
3. **Sequence numbers on actions.** Tag each action with a `control_source` field and `sequence_number`. The mux rejects actions from the non-active source. Even if a stale action arrives after the switch, it is discarded.
4. **Velocity-limited transition.** When switching from teleop to policy, the policy's first action may be far from the current robot position (the policy starts from its own predicted trajectory). Apply the same velocity-limited sync logic used in `teleop_controller.py` lines 82-118 (`MAX_SYNC_VELOCITY = 0.8 rad/s`) during the first 10-20 steps of policy execution.

**Detection (warning signs):**
- Follower arm oscillates or jitters during mode switch
- Logs show interleaved command sources within the same 100ms window
- Tracking error spikes during mode transitions
- Operator reports "the robot jerked when I switched to policy mode"

**Confidence:** HIGH -- verified against `control_node.py` architecture (single control output, no mode concept), `teleop_controller.py` continuous publishing (always publishes when enabled), and Dora's process-isolated operator model.

**Phase mapping:** Must be addressed in the VLA inference integration phase. The control_mux is a prerequisite for any autonomous execution.

---

### Pitfall 2: GPU VRAM Exhaustion Crashes the Entire Dora Dataflow

**What goes wrong:** The `vla_inference_node.py` runs as a Dora operator -- a separate process within the Dora dataflow. When this process loads a VLA model (e.g., OpenPI pi0 at ~3.5GB, X-VLA-0.9B, or OpenVLA-7B at ~14GB with float16), the CUDA context alone consumes ~500-700MB per process. If the model weights plus CUDA context exceed available VRAM, PyTorch throws a `torch.cuda.OutOfMemoryError`. This crashes the VLA inference process. Because Dora operators are part of a directed graph, a crashed operator can cause downstream nodes to stall (no data flowing) or trigger Dora's error handling, potentially killing the entire dataflow -- including the teleop_controller, recorder, and camera nodes.

Additionally, Dora spawns each Python operator as a separate process. If any other process (even the Dora daemon itself) has initialized a CUDA context, that is another ~500MB of VRAM consumed before the VLA model even begins loading.

**Why it happens:**
- Each PyTorch process creates its own CUDA context (~500-700MB overhead), and VLA models are large. An OpenVLA-7B model in float16 needs ~14GB for weights alone. With CUDA context + KV cache + activations, a 16GB GPU (RTX 4080) runs at the edge, and a 24GB GPU (RTX 4090) has only ~8GB headroom for the model after context overhead.
- Dora does not monitor per-operator GPU memory. There is no pre-flight check that says "this model requires 18GB but this GPU only has 16GB."
- The crash propagation is the real danger. Unlike a web service where an OOM just kills one request, a Dora operator crash can cascade. The recorder_node depends on camera frames flowing; if the VLA crash disrupts the dataflow graph, recording stops.

**Consequences:** Operator sees a cryptic error or frozen UI. The recording session is interrupted. If this happens mid-trial, the trial data is lost. Non-technical operators cannot diagnose "CUDA out of memory."

**Prevention:**
1. **Pre-load VRAM check before model loading.** Before calling `model.to("cuda")`, query `torch.cuda.get_device_properties(0).total_mem` and `torch.cuda.mem_get_info()` to check available VRAM. Compare against the model's `min_vram_mb` from the `models` DB table. Reject loading with a user-friendly error: "This model requires 16GB VRAM but only 12GB is available. Use a smaller model or enable quantization."
2. **Isolate VLA inference from critical operators.** Run the VLA inference node as a **non-critical** operator in the Dora dataflow. If it crashes, the teleop_controller, recorder, and camera nodes must continue running. This may require Dora dataflow configuration that marks the VLA node as `optional: true` (if Dora supports this) or running it in a separate dataflow that communicates via shared memory/IPC rather than Dora's internal graph.
3. **GPU capability tiering.** The PLATFORM_DESIGN.md already specifies tiers: No GPU = VLA disabled, 8-12GB = SmolVLA only, 12-24GB = +OpenPI, 24GB+ = all. Enforce these in the model loading path. The station's `gpu_info` JSONB field in the `stations` table should be populated at registration and checked before allowing model assignment.
4. **Quantization as default.** Use 8-bit or 4-bit quantization (via bitsandbytes or GPTQ) as the default loading strategy for models above a VRAM threshold. SmolVLA (450M params) fits easily in float16; OpenVLA-7B should default to int8.
5. **CUDA context pooling.** Investigate NVIDIA MPS (Multi-Process Service) to share a single CUDA context across Dora operators, saving ~500MB per additional process. However, MPS has mixed benefits depending on workload and adds operational complexity. Test before committing.

**Detection (warning signs):**
- `nvidia-smi` shows VRAM near 100% during model loading
- `torch.cuda.OutOfMemoryError` in VLA node logs
- Other Dora operators stop producing data after VLA crash
- Tauri app shows "disconnected" after VLA OOM

**Confidence:** HIGH -- CUDA context overhead of ~500-700MB per process is well-documented (PyTorch issue #42080, NVIDIA MPS documentation). Model VRAM requirements verified against OpenPI docs (>8GB inference) and OpenVLA paper (7B params = ~14GB float16).

**Phase mapping:** GPU detection and capability tiering phase. Must be implemented before model loading.

**Sources:**
- [PyTorch: share CUDA context among multiple processes](https://discuss.pytorch.org/t/share-cuda-context-among-multiple-processes-on-same-gpu/62887)
- [PyTorch issue #42080: single CUDA context across processes](https://github.com/pytorch/pytorch/issues/42080)
- [NVIDIA MPS documentation](https://www.olcf.ornl.gov/wp-content/uploads/2021/06/MPS_ORNL_20210817.pdf)
- [OpenPI GitHub: GPU requirements table](https://github.com/Physical-Intelligence/openpi)

---

### Pitfall 3: E-Stop Unresponsive During VLA Inference Because Control Loop Is Blocked

**What goes wrong:** The existing emergency stop flow is: operator presses E-stop button in Tauri UI -> IPC message over Unix socket -> `control_node.py` receives `emergency_stop` command -> sends `teleop_control` output with `{"type": "emergency_stop"}` -> `teleop_controller.py` sets `enabled = False` and stops sending commands. The follower arm holds its last position (no new commands = servo hold mode).

When VLA inference is active, the action source is `vla_inference_node.py`, not `teleop_controller.py`. If the E-stop disables only the teleop_controller but the VLA inference node continues publishing actions, the robot keeps moving. The E-stop is functionally broken during autonomous execution.

Worse: if the VLA inference is slow (200ms per step for a large model), the inference thread may be blocked on `model.forward()`, unable to process the stop signal for up to 200ms. For a robot arm moving at 0.8 rad/s, that is 0.16 radians (~9 degrees) of uncontrolled motion.

**Why it happens:**
- The current E-stop only targets the teleop_controller. The `emergency_stop` command type is in `LEASE_REQUIRED_TYPES` in control_node.py and sends a `teleop_control` output. There is no corresponding output to a VLA inference node.
- The VLA inference node will have its own event loop (Dora `for event in node:` pattern). If the inference call (`model.forward()`) takes 200ms, the event loop is blocked and cannot receive a stop signal during that time.
- Python's GIL further complicates this. If inference runs on the main thread, signal handling is delayed.

**Consequences:** The robot continues executing a potentially bad policy for up to 200ms after E-stop is pressed. For a robot arm near workspace boundaries or in contact with objects, this delay can cause collisions or damage. Operators lose trust in the safety system.

**Prevention:**
1. **E-stop must be hardware-level, not software-level.** The PLATFORM_DESIGN.md already mentions a hardware E-stop bridge (Teensy/ESP32 via USB-Serial) that sends SIGTERM to the Dora process. This bypasses the entire IPC path. For autonomous execution, this is not optional -- it is required.
2. **VLA inference in a separate thread.** Run `model.forward()` in a background thread. The main Dora event loop remains responsive and can process stop signals immediately. When a stop signal arrives, set an `abort` flag that the inference thread checks before publishing the result. If the flag is set, discard the action.
3. **Heartbeat-based watchdog.** The VLA inference node must send a heartbeat action at least every 100ms. If the control_mux does not receive an action from the active source within 200ms, it automatically switches to "hold position" mode. This catches not only E-stop scenarios but also inference hangs and GPU crashes.
4. **E-stop propagation to all action sources.** The `emergency_stop` command in control_node.py must emit stop signals to ALL action-producing operators, not just the teleop_controller. Add a new output channel `vla_control` alongside the existing `teleop_control`.
5. **Velocity limiting as a safety layer.** Apply velocity limits (from `MAX_SYNC_VELOCITY = 0.8 rad/s` in teleop_controller.py) to ALL actions entering the follower, regardless of source. This caps the worst-case uncontrolled motion during E-stop delay.

**Detection (warning signs):**
- Robot continues moving after E-stop press during policy execution
- E-stop latency > 100ms measured from button press to robot stopping
- VLA inference call duration > 100ms (measured in logs)
- No hardware E-stop connected to the station

**Confidence:** HIGH -- verified against the E-stop flow in control_node.py (lines 539-544, only sends to `teleop_control`), VLA inference latency (OpenVLA at ~166ms per step on RTX 4090 without optimization), and Dora's single-threaded operator model.

**Phase mapping:** Must be addressed before any autonomous execution. Hardware E-stop should be a prerequisite for eval trials.

**Sources:**
- [OpenVLA: ~6Hz inference on RTX 4090](https://openvla.github.io/)
- [OpenVLA-OFT: 25-50x speedup with parallel decoding](https://openvla-oft.github.io/)

---

### Pitfall 4: Action Space Mismatch Between VLA Model and Robot -- Silent Wrong Behavior

**What goes wrong:** The robot uses 7-DOF joint position control per arm (6 joints + 1 gripper), with bimanual mode concatenating to 14-DOF. Joint positions are in radians. The VLA model, however, may output actions in a completely different format:

- **OpenVLA**: 7-DOF end-effector deltas (x, y, z, roll, pitch, yaw, gripper) -- NOT joint positions.
- **OpenPI (pi0)**: Flow-matching output whose action space depends on the training dataset.
- **X-VLA**: 20-dimensional padded action space with an action_mode registry that maps to the actual robot dimensions. Different action_modes have different loss functions and postprocessing.
- **SmolVLA**: Action expert module with dimensions depending on training configuration.

If the adapter does not correctly transform model output to joint-space commands, the robot receives semantically wrong positions. The command array has the right shape (7 floats) but the values are end-effector deltas interpreted as joint positions, causing the robot to move to nonsensical joint angles.

**Why it happens:**
- The model adapter pattern (`OpenPiAdapter`, `XvlaAdapter`, `SmolVlaAdapter`) must handle the conversion, but each model family has its own action representation, normalization, and output format. The adapter is the most error-prone component because it bridges two completely different coordinate systems.
- Models trained on datasets like DROID or Bridge use normalized end-effector deltas. Our robot uses absolute joint positions. The conversion requires inverse kinematics or a learned mapping, not a simple reshape.
- X-VLA's action registry adds another layer: the `action_mode` parameter determines preprocessing and postprocessing. Using the wrong `action_mode` produces padded or truncated actions that appear valid (correct tensor shape) but are semantically garbage.
- Normalization mismatches are particularly insidious. If the model outputs actions normalized to [-1, 1] and the adapter forgets to denormalize to the robot's actual joint range [-2.6, 3.1] radians, the robot barely moves (positions near zero).

**Consequences:** Robot moves to random joint positions. Best case: the robot makes small, meaningless movements and every trial fails. Worst case: the robot moves to extreme joint positions, colliding with itself or the environment. The failure is silent -- no error is thrown because the data types are correct. Only a human watching the robot can tell something is wrong.

**Prevention:**
1. **Action space validation in the adapter.** Each adapter must declare its output format: `joint_position_absolute`, `ee_delta_relative`, `ee_position_absolute`, etc. The control_mux validates that the adapter's declared format matches what the follower expects. If they do not match, refuse to execute.
2. **Range checking on adapter output.** After every adapter `predict()` call, validate that all joint positions are within the robot's joint limits (defined in `robot_interface.py`). Flag and reject actions where any joint exceeds limits. Log the raw model output for debugging.
3. **Dry-run mode for new models.** Before executing actions on the real robot, run the model against a sequence of recorded observations. Display the predicted actions in the UI alongside the actual human-demonstrated actions. The ML researcher can verify the output looks reasonable before enabling real execution.
4. **Adapter unit tests with known inputs/outputs.** For each adapter, provide test cases: given this observation tensor, the model should produce this action. Run these tests on model load, before any real execution.
5. **Config-driven normalization.** Store the action normalization statistics (`norm_stats.json` for OpenPI, action statistics for LeRobot policies) in the model's config JSONB in the `models` table. The adapter loads these at model load time and applies denormalization. Do not hardcode normalization parameters.

**Detection (warning signs):**
- Robot makes tiny movements (normalization off) or huge jumps (wrong coordinate frame)
- All eval trials fail with 0% success rate despite the model working in the original lab
- Predicted actions are all near zero or all near the same value
- Action values are outside the robot's joint range

**Confidence:** HIGH -- verified against OpenVLA action space (7-DOF EE deltas, documented at openvla.github.io), X-VLA action registry (20-dim padded, verified from LeRobot docs), and the existing robot's joint-space control (7-DOF absolute positions per arm, from teleop_controller.py).

**Phase mapping:** VLA inference node implementation phase. The adapter pattern is the most important abstraction to get right.

**Sources:**
- [OpenVLA action space: 7-DOF EE deltas](https://openvla.github.io/)
- [X-VLA action modes and dimension mapping](https://huggingface.co/docs/lerobot/en/xvla)
- [X-VLA: action_dim=20 with padding/trimming](https://huggingface.co/docs/lerobot/en/xvla)

---

### Pitfall 5: Model Loading Blocks the Dora Event Loop for 30-60 Seconds

**What goes wrong:** Loading a VLA checkpoint involves: downloading weights from disk/network, allocating GPU memory, initializing the model, and optionally compiling with `torch.compile`. For a 7B parameter model, this takes 30-60 seconds. If the `vla_inference_node.py` uses the standard Dora operator pattern (`for event in node:` with `node.next(timeout=...)`), the model loading blocks the event loop. During this time:

- The node cannot process Dora messages (including STOP signals)
- No status updates are sent to the control_node or IPC clients
- The Tauri UI shows the VLA node as "not responding"
- If the Dora daemon has a health check timeout shorter than the load time, it may kill the operator

The operator clicks "Load Model" in the UI, sees no feedback for 30-60 seconds, and thinks the system is frozen. They might press E-stop, restart the app, or try loading again -- creating a second model load that further saturates GPU memory.

**Why it happens:**
- `model.to("cuda")` is a synchronous call that allocates and copies all weights. For 14GB of weights, this involves large memory copies over PCIe.
- `torch.compile` (if used for inference optimization) adds another 10-30 seconds for the first compilation pass.
- The Dora operator event loop is single-threaded. There is no built-in async model loading.
- Checkpoint files stored on MinIO must be downloaded first. A 14GB checkpoint over 1Gbps LAN takes ~120 seconds.

**Consequences:** Poor operator UX. Operator thinks the system crashed. Multiple load attempts exhaust GPU memory. Dora may kill the "unresponsive" operator.

**Prevention:**
1. **Background thread for model loading.** Load the model in a background thread. The main Dora event loop continues processing events and sending status updates like `{"type": "vla_status", "state": "loading", "progress": 45}`.
2. **Progress reporting during load.** Break loading into stages with progress callbacks: (a) downloading checkpoint (with byte-level progress), (b) allocating GPU memory, (c) loading weights, (d) compiling (if applicable). Report each stage to the UI.
3. **Pre-download checkpoints.** When a model is assigned to a collection/task by a manager, trigger the checkpoint download to the station's local cache asynchronously. By the time the operator clicks "Load Model," the files are already on disk.
4. **Model pre-warming on station startup.** If the station has a default model assignment, begin loading it in the background when the Dora dataflow starts, before the operator even navigates to the eval page.
5. **Cancellation support.** Allow the operator to cancel a model load in progress. This requires the background thread to check a cancellation flag between loading stages. On cancel, free any partially allocated GPU memory.
6. **Dora heartbeat during load.** Even during model loading, the VLA node must send periodic Dora outputs (empty status) to prevent the Dora daemon from considering it dead. Implement a keepalive thread.

**Detection (warning signs):**
- UI shows "Loading model..." with no progress for > 10 seconds
- Operator clicks "Load" multiple times
- Dora daemon logs show operator health check failures
- GPU memory climbs to 100% with no inference activity

**Confidence:** HIGH -- model loading time verified against OpenPI docs (models cached in `~/.cache/openpi`), OpenVLA-7B size (~14GB), and PyTorch's synchronous `.to("cuda")` behavior.

**Phase mapping:** Model loading and checkpoint delivery phase.

---

## Moderate Pitfalls

Mistakes that cause delays, incorrect results, or poor evaluation quality.

---

### Pitfall 6: Inference Latency Too Slow for Safe Real-Time Control

**What goes wrong:** VLA model inference latency varies dramatically by model and optimization:

| Model | Raw Inference | Optimized | Actions per call |
|-------|---------------|-----------|-----------------|
| OpenVLA-7B | ~166ms (6Hz) | ~4ms with OFT (250Hz) | 1 |
| OpenPI (pi0) | ~50-100ms | Depends on flow steps | Chunk (8-16) |
| X-VLA-0.9B | ~30-50ms | Unknown | Chunk (32) |
| SmolVLA (450M) | ~15-30ms | Unknown | Chunk |

For safe robot control, the minimum acceptable rate is ~5-10Hz. At 6Hz (166ms per step), the robot moves in large discrete jumps. If the environment changes between inference calls (object slips, another arm moves in bimanual), the policy reacts too late. The robot either overshoots targets or fails to correct errors.

Action chunking (predicting N future actions per inference call) helps: with chunk_size=16 at 30fps, you need only 2 inference calls per second. But chunk-based execution introduces its own problem: the robot executes a pre-planned trajectory that cannot be corrected until the next inference call.

**Why it happens:**
- Large language model backbones (7B+ params) dominate inference cost. The autoregressive decoding in OpenVLA (predicting one token per action dimension) is particularly slow.
- Flow-matching models (OpenPI) require multiple denoising steps per inference, each involving a full forward pass.
- Without optimization (torch.compile, CUDA graphs, speculative decoding), inference is pure Python + PyTorch overhead.

**Prevention:**
1. **Enforce minimum control rate.** The control_mux should monitor the action publication rate from the VLA node. If the rate drops below 5Hz (configurable per-task), automatically switch to "hold position" and alert the operator: "Policy too slow for safe control (3Hz, minimum 5Hz). Reduce model size or enable optimization."
2. **Action chunking with interpolation.** For models that output action chunks (X-VLA chunk_size=32, OpenPI chunks), interpolate between chunk actions at the control rate (60Hz). The VLA publishes a chunk every ~500ms, and the control_mux interpolates intermediate actions to maintain 60Hz smooth motion.
3. **Latency monitoring and display.** Show real-time inference latency in the eval UI: "Inference: 42ms (24Hz)." Log the P50, P95, and P99 latencies per trial for post-analysis. Store in the `trials.metrics` JSONB field.
4. **torch.compile as default.** For models that support it, enable `torch.compile` with `mode="reduce-overhead"` during model load. This adds 10-30s to load time but significantly reduces per-step latency.
5. **Timeout per inference call.** If a single inference call takes > 500ms, abort it and hold position. This prevents hung inference from causing uncontrolled robot drift.

**Detection (warning signs):**
- Robot moves in visible discrete steps rather than smoothly
- Inference Hz displayed in UI is < 5Hz
- Trial success rate is significantly worse than the model's published benchmark
- Robot overshoots targets or fails to correct mid-motion errors

**Confidence:** HIGH -- latency figures verified against OpenVLA paper (6Hz on RTX 4090), OpenVLA-OFT (25-50x speedup), and X-VLA architecture (0.9B params with 10 denoising steps).

**Phase mapping:** VLA inference node implementation. Latency monitoring should be built into the first version.

**Sources:**
- [OpenVLA: 6Hz inference on RTX 4090](https://openvla.github.io/)
- [OpenVLA-OFT: 25-50x speedup](https://openvla-oft.github.io/)
- [X-VLA: num_denoising_steps=10](https://huggingface.co/docs/lerobot/en/xvla)

---

### Pitfall 7: Checkpoint Compatibility Hell -- PyTorch Version, CUDA, safetensors

**What goes wrong:** ML researchers train VLA models in their own environments with specific versions of PyTorch, CUDA, transformers, and safetensors. The station has a different environment. Common failures:

- **PyTorch version mismatch:** Model saved with PyTorch 2.5 uses features not in PyTorch 2.3. Loading fails with cryptic errors like `AttributeError: module 'torch' has no attribute 'compiler'`.
- **CUDA version mismatch:** Model compiled with CUDA 12.4 but station has CUDA 12.1. Warning: "detected CUDA version (12.1) mismatches the version that was used to compile PyTorch (12.4)." This may work but cause silent performance degradation or crashes in edge cases.
- **safetensors vs pickle:** Newer models save in safetensors format, older ones use pickle (.bin files). The loading code must handle both. Pickle files are also a security risk (arbitrary code execution).
- **transformers version:** VLA models often depend on specific HuggingFace transformers versions with custom model architectures. A version mismatch may cause `KeyError` during config parsing or weight loading.
- **Custom model code:** Some checkpoints (especially OpenPI) use custom model classes not in the standard transformers library. These require the model's source code to be available at load time.

**Why it happens:**
- No standardized checkpoint format exists for VLA models. Each framework (OpenPI, OpenVLA, LeRobot) uses its own conventions.
- Researchers send us checkpoints without specifying their exact environment. "It works on my machine" is the default assumption.
- The station environment is locked down (managed by us). We cannot install arbitrary pip packages per checkpoint.

**Prevention:**
1. **Standardize the station environment.** Pin PyTorch, CUDA, transformers, and safetensors versions. Document these in the `models` table schema and API: "Stations run PyTorch 2.5.1, CUDA 12.4, transformers 4.47."
2. **Checkpoint validation endpoint.** Add `POST /api/v1/models/{id}/validate` that tests loading the checkpoint in a sandboxed environment before deploying to stations. Report: compatible/incompatible with detailed error.
3. **Prefer safetensors over pickle.** Reject pickle-format checkpoints by default (security risk). Provide a conversion script for researchers: `python convert_to_safetensors.py checkpoint.bin`.
4. **Adapter-specific dependency specification.** Each model adapter (`OpenPiAdapter`, `XvlaAdapter`) declares its required packages and versions. At model load time, verify all dependencies are met. If not, report which packages are missing/wrong.
5. **Container per model family.** For truly incompatible environments, run the VLA inference in a Docker container with the correct environment. The container exposes an inference API (gRPC/HTTP). This adds latency (~1-5ms) but solves all compatibility issues. This is the nuclear option if standardization fails.
6. **Include environment metadata in model config.** Require researchers to include a `requirements.txt` or `environment.yaml` with their checkpoint. Store this in the `models.config` JSONB field.

**Detection (warning signs):**
- Model loading fails with import errors or attribute errors
- PyTorch version warning in logs
- Model loads but produces NaN or all-zero actions
- Inference speed is dramatically different from expected

**Confidence:** HIGH -- PyTorch/CUDA version mismatch is extremely common. Verified against PyTorch CUDA mismatch documentation and HuggingFace safetensors loading issues.

**Phase mapping:** Model checkpoint delivery phase. Validation must happen before deployment to stations.

**Sources:**
- [CUDA version mismatch - PyTorch Forums](https://discuss.pytorch.org/t/cuda-version-mismatch/82491)
- [Safetensors loading issues - HuggingFace](https://github.com/huggingface/transformers/issues/40635)

---

### Pitfall 8: Recorded Trial Data Does Not Match What the Robot Actually Executed

**What goes wrong:** During an eval trial, the system needs to record what happened for later analysis. The recording pipeline (recorder_node.py) captures `follower_joints` (actual robot state) and `command` (commanded action). But during VLA inference:

- The `command` input to the recorder comes from the teleop_controller, not the VLA inference node. If the teleop_controller is disabled (not publishing), the recorder receives no action data.
- Even if the VLA's actions are wired to the recorder, there is a timing mismatch. The VLA publishes actions at inference rate (e.g., 10Hz), but the recorder captures at 30fps. Some inference timesteps are missed; some are duplicated.
- Action chunks add another layer. The VLA predicts 16 actions at once, but the robot executes them sequentially at 60Hz. Should the recorder record the raw chunk (16 actions) or the interpolated per-step action? The raw chunk is what the model predicted; the interpolated action is what the robot actually executed. They are different.

**Why it happens:**
- The recorder_node was designed for teleop, where the teleop_controller produces one action per tick at 60Hz. The `command` and `follower_joints` streams are naturally synchronized because they come from the same control loop.
- VLA inference is async -- it runs at its own rate (model-dependent) and publishes action chunks. There is no synchronization between inference timestamps and recording timestamps.
- The existing dataflow wiring routes `command: teleop_controller/command_combined` to the recorder. This wiring must change for eval mode, but the YAML is static for the session.

**Prevention:**
1. **Record both commanded and executed actions.** The recorder should capture two action streams: (a) `policy_action` -- the raw output from the VLA inference node (what the model predicted), and (b) `executed_action` -- the actual command sent to the follower after muxing, interpolation, and safety clipping. Both are valuable for analysis.
2. **Timestamp-aligned recording.** Use the existing `timestamp_ns` field to align VLA predictions with robot state. The recorder should interpolate or nearest-neighbor match VLA actions to the recording frame rate.
3. **Dynamic dataflow wiring.** When switching to policy mode, the control_mux should route VLA actions to the recorder's `command` input instead of (or in addition to) the teleop_controller output. This can be done by having the mux forward the active action source to a unified `mux_output` channel that the recorder subscribes to.
4. **Metadata in trial records.** Store the VLA's inference rate, action chunk size, and interpolation method in the trial's `metrics` JSONB. This is essential for reproducing results.
5. **New Parquet columns for eval.** Extend the recording schema with: `control_source` (int8: 0=teleop, 1=policy), `inference_step` (which VLA inference call this frame corresponds to), `chunk_index` (position within the action chunk).

**Detection (warning signs):**
- Recorder action column contains zeros or stale values during policy execution
- Frame count in recorder does not match VLA inference step count
- Replaying recorded actions does not reproduce the trial trajectory
- Action column values do not match what was observed on the robot

**Confidence:** HIGH -- verified against recorder_node.py wiring (command input from teleop_controller, line 457) and the Dora dataflow YAML wiring patterns.

**Phase mapping:** Recording fidelity must be addressed alongside the VLA inference integration. The recorder must be extended before eval trials begin.

---

### Pitfall 9: Checkpoint Downloads Saturate Network and Fill Station Disk

**What goes wrong:** VLA checkpoints are large:

| Model | Checkpoint Size |
|-------|----------------|
| SmolVLA (450M) | ~900MB (float16) |
| X-VLA-0.9B | ~1.8GB (float16) |
| OpenVLA-7B | ~14GB (float16) |
| OpenPI (pi0) | ~3.5GB |

When a manager assigns a new model to 10 stations, all 10 stations simultaneously download the checkpoint from MinIO or HuggingFace Hub. 10 x 14GB = 140GB over the LAN. On a 1Gbps network, this takes ~20 minutes and saturates bandwidth, disrupting other traffic (heartbeats, uploads, dashboard updates).

Additionally, checkpoints accumulate on station disks. If researchers iterate through 10 model versions, that is 10 x 14GB = 140GB of checkpoints on each station. Station NVMe drives (typically 512GB-1TB) fill up, leaving no space for recordings.

**Why it happens:**
- No rate limiting or sequential rollout for checkpoint downloads.
- HuggingFace Hub caching (`~/.cache/huggingface/hub/`) never auto-deletes old versions. Each model revision is cached separately.
- MinIO downloads also cache locally. If using both MinIO and HF Hub paths, two copies of the same checkpoint may exist on disk.
- No pre-deployment staging. The download happens when the operator clicks "Load Model," blocking the eval session.

**Prevention:**
1. **Staged rollout.** When deploying a model to multiple stations, stagger downloads: 2-3 stations at a time, not all simultaneously. The API can manage a download queue with a configurable concurrency limit.
2. **LAN-side caching.** Deploy a local HuggingFace Hub mirror or cache proxy on the LAN. First station downloads from the internet; subsequent stations pull from the LAN cache. For MinIO, this is automatic (MinIO is already on the LAN).
3. **Pre-download on model assignment.** When a model is assigned to a task collection, trigger background downloads to all assigned stations immediately. Do not wait for the operator to click "Load."
4. **Disk space management.** Track checkpoint sizes in the `models` table. Before downloading, check available disk space. If space is low, offer to delete the oldest unused checkpoint. Show disk usage in the station detail page.
5. **Single checkpoint directory.** Use one cache location (`~/.cache/teleop-manager/models/`) rather than allowing both HF Hub cache and a custom cache. Symlink if needed.
6. **HuggingFace Hub cache cleanup.** Periodically run `huggingface-cli scan-cache` and delete model revisions not referenced by any active model in the database.

**Detection (warning signs):**
- Network throughput drops during model deployment (heartbeat latency increases)
- Station disk usage above 80%
- Download takes > 5 minutes on a LAN connection
- Multiple stations report download failures simultaneously

**Confidence:** HIGH -- checkpoint sizes verified against model documentation. HuggingFace Hub caching behavior verified from [official docs](https://huggingface.co/docs/huggingface_hub/en/guides/manage-cache).

**Phase mapping:** Model checkpoint delivery phase.

**Sources:**
- [HuggingFace Hub: cache management](https://huggingface.co/docs/huggingface_hub/en/guides/manage-cache)

---

### Pitfall 10: Eval Results Not Reproducible Across Stations

**What goes wrong:** The same model with the same task instruction produces a 70% success rate on Station-01 but 30% on Station-02. The ML researcher questions the evaluation methodology. Causes of variance:

- **Camera calibration differences.** Camera positions differ by 2-3cm between stations. The model was trained on one camera configuration. Small viewpoint changes cause large perception differences for VLAs.
- **Robot calibration differences.** Joint zero-point offsets differ between stations (Pitfall 1 from the existing PITFALLS.md). The same joint command produces slightly different physical positions on different robots.
- **Lighting differences.** Station-01 is near a window (variable natural light). Station-02 has consistent overhead LEDs. VLA visual processing is sensitive to lighting.
- **Object placement variance.** The task instruction says "pick up the red cup," but the cup's initial position varies. Some VLAs are robust to this; others are not.
- **Inference timing variance.** GPU thermal throttling on different stations causes different inference rates, which changes the control behavior (more interpolation steps on a faster GPU).
- **Software version differences.** Different PyTorch or CUDA driver versions across stations produce slightly different floating-point results.

**Why it happens:**
- Real-world robotics evaluation has inherent variance. The RoboArena paper (2025) documents this as a fundamental challenge: "real-world evaluation is costly and hard to reproduce."
- Our platform does not currently standardize station environments for evaluation. Each station is set up manually.
- There is no task setup protocol that defines object placement, camera positioning, or lighting conditions.

**Prevention:**
1. **Station calibration protocol.** Before running eval trials, run a calibration procedure: (a) verify camera positions using a fiducial marker, (b) verify robot zero-points match a reference, (c) verify lighting conditions meet a minimum lux level with consistent color temperature.
2. **Task setup standardization.** Define a "task setup spec" for each eval task: specific object positions (with a placement template/jig), camera angles, lighting requirements. Include a photo of the reference setup. Store in the `tasks.eval_criteria` JSONB.
3. **Statistical analysis over multiple trials.** Never report a single trial. Run N=20 trials minimum per model per station. Report mean, std, and confidence intervals. Store per-trial results in the `trials` table for aggregation.
4. **Cross-station normalization.** Run a known baseline model on all stations first. Use its success rate as a normalization factor. If baseline gets 80% on Station-01 and 60% on Station-02, normalize subsequent results proportionally.
5. **Environmental metadata recording.** During each trial, record: station_id, GPU temperature, inference Hz, camera exposure settings, ambient light level (if a lux sensor is available). Store in `trials.metrics` JSONB.
6. **Video recording of every trial.** The existing recording pipeline already captures video. Make video recording mandatory during eval trials (not optional). This enables post-hoc analysis of failures.

**Detection (warning signs):**
- Large variance in success rates across stations for the same model
- ML researchers dispute evaluation results
- Success rate correlates with station_id rather than model quality
- Same model produces different success rates on different days on the same station

**Confidence:** MEDIUM -- based on robotics evaluation literature (RoboArena, SimplerEnv, AutoEval papers) and general real-world robotics experience. Specific variance magnitudes depend on the actual station hardware.

**Phase mapping:** Eval trial workflow phase. Setup protocols should be defined before the first eval campaign.

**Sources:**
- [RoboArena: distributed real-world evaluation](https://arxiv.org/html/2506.18123v1)
- [SimplerEnv: evaluating robot policies in simulation](https://simpler-env.github.io/)
- [AutoEval: autonomous evaluation in the real world](https://arxiv.org/html/2503.24278v1)

---

## Minor Pitfalls

Mistakes that cause annoyance, UX issues, or minor technical debt.

---

### Pitfall 11: Dora Operator Process Isolation Prevents GPU Memory Sharing

**What goes wrong:** Dora runs each operator as a separate process. The `vla_inference_node.py` process creates its own Python interpreter, imports PyTorch, and initializes a CUDA context. No other Dora operator can access the model or share GPU memory. This means:

- If you want to add an uncertainty estimator (Phase 6 DAgger), it needs its own CUDA context (~500MB) plus its own model copy, even if it uses the same base model as the VLA inference node.
- The recorder_node cannot access the model's attention maps or embeddings for debugging, because they live in a different process's GPU memory.
- Running `nvidia-smi` from the Tauri app shows GPU utilization but cannot inspect per-operator memory breakdown.

**Prevention:**
1. **Combine related GPU workloads in one operator.** Put VLA inference AND uncertainty estimation in the same operator process. They share the CUDA context and can share model weights. This is a pragmatic departure from Dora's "one operator, one concern" philosophy, but the ~500MB CUDA context cost per process makes it necessary.
2. **If separation is needed, use NVIDIA MPS.** MPS allows multiple processes to share a CUDA context, reducing per-process overhead from ~500MB to ~50MB. Enable with `nvidia-cuda-mps-control`. However, MPS is not compatible with all GPU features (e.g., CUDA debugging, some profiling tools) and adds operational complexity.
3. **GPU memory reporting in heartbeat.** Add `torch.cuda.memory_allocated()` and `torch.cuda.memory_reserved()` to the VLA operator's status output. The control_node forwards this to the heartbeat, and the dashboard shows per-station GPU memory breakdown.

**Confidence:** HIGH -- Dora's process isolation is documented. CUDA context overhead is well-established.

**Phase mapping:** VLA inference node architecture decision.

---

### Pitfall 12: IPC Protocol Extension Overloads control_node.py

**What goes wrong:** The PLATFORM_DESIGN.md specifies 6 new IPC command types for VLA (`load_model`, `unload_model`, `start_inference`, `stop_inference`, `set_control_mode`, `start_trial`, `end_trial`) and 7 new IPC command types for DAgger. The existing `control_node.py` is already 730 lines with a monolithic `for event in node:` loop. Adding 13+ new command types with their own state management (model loaded?, inference active?, trial running?) to this loop will make it unmaintainable and error-prone.

**Prevention:**
1. **Command handler pattern.** Refactor control_node.py to dispatch commands to handler functions. Each handler receives the state context and returns the response. The main loop becomes a dispatcher, not a handler.
2. **Separate state machines.** The recording state machine (`IDLE -> RECORDING -> FINALIZING`) and the VLA state machine (`NO_MODEL -> LOADED -> INFERRING`) and the trial state machine (`IDLE -> TRIAL_ACTIVE`) are independent. Model them as separate state machine objects, each with their own transition rules and validation.
3. **Add `LEASE_REQUIRED_TYPES` entries for VLA commands.** The existing `LEASE_REQUIRED_TYPES` set (line 68) must include `load_model`, `start_inference`, `set_control_mode`, etc. Without this, any IPC client can start inference without holding the lease.
4. **Test the IPC extensions against the golden schema.** The CI-enforced schema test (`test_ipc_schema.py`) must be updated with fixtures for all new message types BEFORE implementing them.

**Confidence:** HIGH -- verified against the existing control_node.py structure and the PLATFORM_DESIGN.md IPC message catalog.

**Phase mapping:** IPC protocol extension phase. Refactoring should happen before adding new commands.

---

### Pitfall 13: Model Adapter Hot-Swap Leaves GPU Memory Leaked

**What goes wrong:** The operator loads Model A (OpenPI, 3.5GB), runs some trials, then loads Model B (X-VLA, 1.8GB). The unload/load sequence should free Model A's GPU memory before loading Model B. But if `unload_model` does not properly clear all references:

- PyTorch CUDA caching allocator holds freed memory in its cache. `torch.cuda.empty_cache()` is needed to release it to the OS.
- If the model has references held in global variables, closures, or circular references, Python's garbage collector does not free them immediately.
- Tokenizers, preprocessors, and normalization statistics may also hold GPU tensors that are not released.
- After several load/unload cycles, cumulative leaked memory causes OOM on a model that previously fit.

**Prevention:**
1. **Explicit cleanup sequence.** On `unload_model`: (a) set model reference to `None`, (b) run `gc.collect()`, (c) run `torch.cuda.empty_cache()`, (d) verify `torch.cuda.memory_allocated()` is near zero. If allocated memory is > 100MB after cleanup, log a warning.
2. **Model wrapper class.** Wrap each model adapter in a class that tracks all GPU-allocated objects. On unload, iterate through tracked objects and explicitly delete them.
3. **Memory monitoring between loads.** Before loading Model B, check that GPU memory usage is back to baseline (CUDA context only, ~500MB). If it is not, warn the operator and suggest restarting the VLA operator.
4. **Periodic memory leak detection.** In the VLA node's status output, include `gpu_mem_allocated_mb` and `gpu_mem_reserved_mb`. The dashboard can plot these over time and detect a leak pattern (steadily increasing memory without a loaded model).

**Confidence:** HIGH -- PyTorch CUDA memory management is a well-known source of leaks, especially with model hot-swapping.

**Phase mapping:** Model loading implementation. Cleanup logic is part of the adapter interface.

---

### Pitfall 14: Non-Technical Operators Cannot Interpret VLA Failures

**What goes wrong:** The operator runs 20 eval trials. The robot fails 14 of them. The rubric says to mark success or failure, but the operator does not know WHY the robot failed. Was it a perception error (wrong object identified)? A motion planning error (correct target, wrong trajectory)? A physical error (correct trajectory, but gripper did not close)? Without this information, the ML researcher cannot diagnose and improve the model.

The operator is not an ML expert. They see the robot fail and click "Failure." But the trial result is binary (success/failure), losing all diagnostic information.

**Prevention:**
1. **Structured failure taxonomy.** Replace binary success/failure with a rubric: "Did the robot approach the correct object? (yes/partial/no)", "Did the robot grasp successfully? (yes/partial/no)", "Did the robot place at the correct location? (yes/partial/no)." Derive overall success from the sub-scores.
2. **Operator-friendly language.** Use plain language in the rubric, not ML terminology. "Did the robot reach for the right thing?" not "Was the perception grounding correct?"
3. **Video annotation.** Allow the operator to mark the approximate timestamp where things went wrong. This gives the researcher a starting point for analysis.
4. **Predefined failure categories.** Provide checkboxes: "Wrong object", "Missed grasp", "Dropped object", "Wrong placement", "Robot too slow", "Robot collision", "Other (free text)." Store as JSONB in `trials.metrics`.
5. **Store the raw data.** Regardless of operator assessment, automatically record the full trial (video, robot state, VLA actions, inference timing). The researcher can always go back and re-analyze.

**Confidence:** HIGH -- based on the project context (operators are non-technical, clients are ML researchers who need diagnostic data).

**Phase mapping:** Eval trial UI design. The rubric should be designed with input from ML researchers.

---

### Pitfall 15: HuggingFace Hub Authentication Fails on Air-Gapped or Restricted Stations

**What goes wrong:** Some VLA checkpoints are hosted on HuggingFace Hub as gated models (requiring authentication) or in private repositories. The station needs a HuggingFace token to download. But:

- Tokens stored in `~/.cache/huggingface/token` may expire.
- Corporate firewalls may block `huggingface.co`.
- Stations in secure environments may not have internet access at all.
- Different models may require different tokens (if from different organizations).

**Prevention:**
1. **MinIO as primary checkpoint source.** Require all checkpoints to be uploaded to MinIO before deployment. The manager uploads the checkpoint via the dashboard; stations download from MinIO (always on the LAN). HuggingFace Hub is a convenience for researchers uploading, not the station download path.
2. **Pre-download and verify.** The API server (which has internet access) downloads from HF Hub, verifies integrity, and stores in MinIO. Stations never need internet access.
3. **Token management in the API.** If HF Hub access is needed, store the token in the API's environment, not on each station. The API proxies authenticated downloads.

**Confidence:** MEDIUM -- depends on deployment environment. For the initial setup (development lab), this is unlikely to be an issue. For production deployments at customer sites, it will be.

**Phase mapping:** Model checkpoint delivery phase.

---

## Phase-Specific Warnings

| Phase Topic | Likely Pitfall | Severity | Mitigation |
|-------------|---------------|----------|------------|
| VLA Inference Node | Control mode switching race condition (Pitfall 1) | **Critical** | Single action mux, stop-then-switch pattern |
| VLA Inference Node | Action space mismatch (Pitfall 4) | **Critical** | Adapter validation, range checking, dry-run mode |
| VLA Inference Node | Inference latency too slow (Pitfall 6) | Moderate | Minimum rate enforcement, action chunk interpolation |
| VLA Inference Node | Recording does not capture policy actions (Pitfall 8) | Moderate | Dual action stream recording, dynamic wiring |
| VLA Inference Node | Operator process isolation wastes GPU (Pitfall 11) | Minor | Combine GPU workloads in one operator |
| GPU Detection | VRAM exhaustion crashes dataflow (Pitfall 2) | **Critical** | Pre-load VRAM check, capability tiering, VLA isolation |
| GPU Detection | CUDA context overhead (Pitfall 11) | Minor | MPS or combined operator |
| Safety | E-stop unresponsive during inference (Pitfall 3) | **Critical** | Hardware E-stop, inference in background thread, watchdog |
| Model Loading | Blocks Dora event loop 30-60s (Pitfall 5) | Moderate | Background thread, progress reporting, pre-download |
| Model Loading | GPU memory leaked on hot-swap (Pitfall 13) | Minor | Explicit cleanup, memory monitoring |
| Checkpoint Delivery | Compatibility hell (Pitfall 7) | Moderate | Standardized environment, validation endpoint |
| Checkpoint Delivery | Network/disk saturation (Pitfall 9) | Moderate | Staged rollout, LAN caching, pre-download |
| Checkpoint Delivery | HF Hub auth failures (Pitfall 15) | Minor | MinIO as primary source |
| Eval Trials | Results not reproducible (Pitfall 10) | Moderate | Calibration protocol, statistical analysis |
| Eval Trials | Non-technical operators cannot diagnose failures (Pitfall 14) | Minor | Structured rubric, failure taxonomy |
| IPC Protocol | control_node.py overloaded (Pitfall 12) | Minor | Command handler pattern, separate state machines |

---

## Key Takeaway for Roadmap

The **three highest-risk areas** for VLA evaluation integration are:

### 1. Control Architecture (Pitfalls 1, 3, 8) -- CRITICAL
The existing system has a single action source (teleop_controller) and no concept of control modes. Adding VLA inference requires a **control action mux** that gates which source drives the robot. Without this, mode switching is unsafe, E-stop is broken during policy execution, and recordings do not capture the right data. This is the foundational architectural change that everything else depends on.

**Recommendation:** Build the control_mux as the FIRST deliverable of the VLA phase, before model loading or inference. Test it with the DummyVlaAdapter producing fake actions at 10Hz. Verify: mode switching, E-stop, recording capture, and velocity-limited transitions.

### 2. GPU/Model Management (Pitfalls 2, 5, 7, 9, 11, 13) -- MODERATE-TO-CRITICAL
GPU memory is the primary constraint. The system must accurately assess what it can run, load models without blocking the operator, handle compatibility issues gracefully, and clean up properly. The GPU capability tiering from PLATFORM_DESIGN.md is the right approach but must be enforced in code, not just documented.

**Recommendation:** Implement GPU detection and capability tiering as the SECOND deliverable. Gate model loading behind VRAM checks. Background-thread model loading with progress reporting. Only then implement inference.

### 3. Action Space Adaptation (Pitfalls 4, 6) -- CRITICAL FOR CORRECTNESS
Every VLA model family uses a different action representation. The adapter pattern is the right abstraction, but each adapter must correctly transform model outputs to the robot's joint-space commands. Incorrect adapters produce silent failures. This is the component most likely to cause "it works in the lab but not on our robot" issues.

**Recommendation:** Build adapters incrementally. Start with DummyVlaAdapter (fake actions for testing), then the adapter for whichever model the first ML client sends. Validate each adapter with dry-run mode before real execution.

**Recommended implementation ordering based on pitfall dependencies:**
1. Control action mux + E-stop propagation (resolves Pitfalls 1, 3)
2. GPU detection + capability tiering + VRAM checks (resolves Pitfall 2)
3. Background model loading with progress (resolves Pitfall 5)
4. DummyVlaAdapter + adapter validation framework (resolves Pitfall 4)
5. Inference latency monitoring + rate enforcement (resolves Pitfall 6)
6. Checkpoint delivery pipeline (resolves Pitfalls 7, 9, 15)
7. Recording pipeline extension for eval (resolves Pitfall 8)
8. Eval trial UI with structured rubric (resolves Pitfall 14)
9. Cross-station calibration protocol (resolves Pitfall 10)
10. IPC protocol extension (resolves Pitfall 12)

---

## Sources

**VLA Models and Inference:**
- [OpenVLA: 7B VLA model, 6Hz inference](https://openvla.github.io/)
- [OpenVLA GitHub repository](https://github.com/openvla/openvla)
- [OpenVLA-OFT: 25-50x inference speedup](https://openvla-oft.github.io/)
- [OpenPI GitHub: GPU requirements, checkpoint format](https://github.com/Physical-Intelligence/openpi)
- [X-VLA: action modes, soft prompts, domain IDs](https://huggingface.co/docs/lerobot/en/xvla)
- [SmolVLA: 450M parameter compact VLA](https://learnopencv.com/smolvla-lerobot-vision-language-action-model/)
- [VLA survey: cross-platform scaling](https://arxiv.org/html/2509.11480)

**GPU and CUDA Multi-Process:**
- [PyTorch: share CUDA context among multiple processes](https://discuss.pytorch.org/t/share-cuda-context-among-multiple-processes-on-same-gpu/62887)
- [PyTorch issue #42080: single CUDA context across processes](https://github.com/pytorch/pytorch/issues/42080)
- [NVIDIA MPS documentation (ORNL)](https://www.olcf.ornl.gov/wp-content/uploads/2021/06/MPS_ORNL_20210817.pdf)
- [CUDA context size per process (~500MB)](https://discuss.pytorch.org/t/cuda-context-size-per-process/79976)
- [PyTorch multiprocessing best practices](https://docs.pytorch.org/docs/stable/notes/multiprocessing.html)

**Model Loading and Checkpoint Management:**
- [HuggingFace Hub: cache management](https://huggingface.co/docs/huggingface_hub/en/guides/manage-cache)
- [CUDA version mismatch - PyTorch Forums](https://discuss.pytorch.org/t/cuda-version-mismatch/82491)
- [Safetensors loading issues - HuggingFace Transformers](https://github.com/huggingface/transformers/issues/40635)

**Robot Policy Evaluation:**
- [RoboArena: distributed real-world evaluation](https://arxiv.org/html/2506.18123v1)
- [SimplerEnv: evaluating robot policies in simulation](https://simpler-env.github.io/)
- [AutoEval: autonomous evaluation in the real world](https://arxiv.org/html/2503.24278v1)
- [RoboFail: analyzing failures in robot learning policies](https://arxiv.org/html/2412.02818v1)

**Robot Safety:**
- [ANSI/A3 R15.06-2025: robot safety standard](https://blog.ansi.org/ansi/ansi-a3-r15-06-2025-robot-safety/)
- [Safety control for service robots survey](https://www.sciencedirect.com/science/article/pii/S2949855425000589)

**Dora Framework:**
- [dora-rs GitHub: process isolation, shared memory](https://github.com/dora-rs/dora)
- [dora-rs documentation: dataflow architecture](https://dora-rs.ai/)

**Codebase Analysis (HIGH confidence):**
- `control_node.py` line 68: `LEASE_REQUIRED_TYPES` set missing VLA commands
- `control_node.py` lines 539-544: E-stop only sends to `teleop_control` output
- `teleop_controller.py` line 142: direct position copy, always publishes when enabled
- `teleop_controller.py` lines 82-118: velocity-limited sync mode
- `recorder_node.py` line 457: command input wired from teleop_controller only
- `types.py`: COMMAND_SCHEMA is 7-DOF joint positions, incompatible with VLA EE deltas
- `test_full_stack.yaml`: single control output to teleop_controller, no VLA node
- `teleop_recording_bimanual.yaml`: recorder wired to teleop_controller/command_combined
