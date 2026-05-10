# Phase 15: VLA Inference Node (LeRobot-Native) - Context

**Gathered:** 2026-02-15
**Revised:** 2026-02-15 (architectural pivot: LeRobot-native, no custom adapter framework)
**Status:** Ready for planning

<domain>
## Phase Boundary

A VLA model can load on the station GPU, receive camera frames and robot state, and produce valid action commands through the control mux to drive the robot. Uses LeRobot's native `PreTrainedPolicy` interface as the default path — supports any LeRobot-compatible policy (SmolVLA, ACT, PI0, Diffusion, GR00T, etc.) out of the box. For custom/proprietary models not built on LeRobot, a custom backend escape hatch allows customers to provide a single Python module implementing `load/predict/unload`. Includes async model loading, latency monitoring, and action validation. Eval trial workflow (Phase 16), dashboard integration (Phase 17), and analytics (Phase 18) are separate phases.

</domain>

<decisions>
## Implementation Decisions

### Architecture: Use LeRobot as the inference engine (NOT a custom adapter framework)
- LeRobot's `PreTrainedPolicy` already provides a unified interface across 11+ model families (SmolVLA, ACT, PI0, PI0.5, GR00T, Diffusion, VQ-BeT, X-VLA, etc.)
- LeRobot's `make_pre_post_processors()` factory automatically handles per-model preprocessing differences (tokenization, normalization, image resize, device transfer)
- **No custom VLAAdapter ABC, no adapter registry, no per-adapter preprocessing.** The inference node wraps LeRobot directly.
- Rationale: Building a custom adapter layer would reinvent what LeRobot already ships and tests across all model families. Our value-add is the station orchestration (fleet management, VRAM gating, checkpoint delivery), control mux, and eval workflow — not the inference abstraction.

### Inference node architecture: Single Dora operator with three modes
- `lerobot_inference_node.py` — a Dora operator with three inference backends:
  1. **LeRobot mode** (default): loads any LeRobot policy via `PreTrainedConfig.from_pretrained()` + `get_policy_class()` + `policy_cls.from_pretrained()`, calls `predict_action_chunk()` for full action chunks. Covers SmolVLA, ACT, PI0, Diffusion, GR00T, and any future LeRobot-compatible policy.
  2. **Custom backend mode**: loads a customer-provided Python module that implements `load(config, device)`, `predict(cameras, state) -> actions`, `unload()`. For proprietary models not built on LeRobot (JAX models, custom architectures, remote inference servers, etc.).
  3. **Dummy mode**: sinusoidal test actions, no ML deps. For testing without GPU/LeRobot.
- Mode selection via environment: `LEROBOT_POLICY_PATH` for LeRobot, `CUSTOM_BACKEND_MODULE` for custom, `LEROBOT_POLICY_PATH=dummy` for dummy
- Environment-driven config: `LEROBOT_POLICY_PATH`, `CUSTOM_BACKEND_MODULE`, `LEROBOT_DEVICE`, `LEROBOT_TASK_INSTRUCTION`

### Preprocessing & postprocessing: Delegate to the backend
- **LeRobot mode:** `make_pre_post_processors(policy.config, pretrained_path)` creates the correct pipeline. The inference node does NOT handle normalization, image resize, or denormalization — LeRobot's processors do it all.
- **Custom backend mode:** The customer's `predict()` method receives raw BGR numpy arrays and raw state — preprocessing is the customer's responsibility. This is intentional: custom models have custom preprocessing that only the customer understands.
- Camera key mapping: LeRobot mode uses `LEROBOT_CAMERA_MAPPING` env var (e.g., `wrist:observation.image,env1:observation.image2`) to map station camera names to the observation keys the model expects. Custom backends receive frames keyed by station camera name directly.

### Loading & warm-up behavior (unchanged from original)
- Lazy loading on trial start — model loads to GPU when operator starts a trial or switches to policy mode
- Warm-up inference pass — run 1-2 dummy inferences after loading to prime GPU kernels/caches
- Staged progress feedback — operator sees: "Loading weights..." -> "Moving to GPU..." -> "Warming up..." -> "Ready"
- Model persists between trials — only unloads on explicit model switch or session end

### Runtime error handling (unchanged from original)
- Inference crash triggers E-stop — on GPU OOM, CUDA error, or Python exception
- Real-time inference metrics — live ms/chunk and GPU utilization visible in station UI
- Out-of-range actions: clamp + warn (not E-stop)

### Custom backend escape hatch
- For proprietary/custom VLAs not built on LeRobot (JAX models, custom PyTorch, remote inference servers, etc.)
- Customer provides a single Python module with a class implementing three methods:
  - `load(config: dict, device: str) -> None` — load model weights, connect to server, etc.
  - `predict(cameras: dict[str, np.ndarray], state: np.ndarray) -> list[list[float]]` — run inference, return action chunk as list of joint position lists
  - `unload() -> None` — release resources
- The class name must be `InferenceBackend` (convention, not enforced via ABC)
- The module is specified via `CUSTOM_BACKEND_MODULE` env var (e.g., `"customer_vla.backend"` — a dotted Python module path, importlib-loaded)
- The inference node passes raw BGR numpy frames and raw state — no LeRobot preprocessing. The customer owns all preprocessing.
- The inference node still handles: action clamping, DOF padding, E-stop on exception, metrics emission, Arrow output formatting
- Rationale: This is ~30 lines in the inference node (an `if/else` and a dynamic import). No framework, no registry, no ABC. Customers ship one file. Covers JAX, TensorFlow, gRPC servers, or anything else we can't predict.

### DAgger compatibility
- The inference node keeps producing action chunks even when the control mux is in teleop mode (human override)
- Both streams (policy intended actions + human corrections) can be recorded simultaneously
- The control mux, not the inference engine, handles DAgger-specific mode switching
- **Note on statefulness:** LeRobot's `select_action()` maintains internal state (action queue), but we use `predict_action_chunk()` which is stateless per call. Custom `predict()` is also stateless. `policy.reset()` must still be called between trials to clear any internal model state (e.g., temporal encoders in ACT).

### What we intentionally do NOT build
- No custom VLAAdapter abstract base class (the custom backend protocol is a convention, not an enforced ABC)
- No decorator-based adapter registry or plugin discovery
- No per-adapter config schemas (AdapterConfig, ActionChunkResult types)
- No separate adapter files shipped in our repo per model family
- No custom preprocessing pipeline (LeRobot handles its own; custom backends handle their own)

</decisions>

<specifics>
## Specific Ideas

- SmolVLA is the first test target — simplest, smallest, well-documented in LeRobot
- PI0/PI0.5 work via the same `from_pretrained()` interface — no special adapter needed
- If we later need LeRobot's async PolicyServer (gRPC) for remote GPU inference, the node can be extended to act as a gRPC client instead of running inference in-process. This is additive, not a rewrite. Alternatively, a customer can implement this as a custom backend today.
- DummyVla mode (sinusoidal) is a flag on the inference node, not a separate adapter class
- Custom backend example: a customer with a JAX model ships `my_jax_backend.py` with an `InferenceBackend` class that wraps their JAX inference. Set `CUSTOM_BACKEND_MODULE=my_jax_backend` in the dataflow YAML. No changes to our code needed.

</specifics>

<deferred>
## Deferred Ideas

- LeRobot PolicyServer (gRPC) mode for remote GPU inference — add when needed, not upfront (can also be done today via custom backend)
- LeRobot RTC (Real-Time Chunking) for smooth chunk transitions — evaluate after basic inference works
- Example custom backend implementations (JAX template, gRPC client template) — ship when first customer needs it

</deferred>

---

*Phase: 15-vla-inference-adapters*
*Context gathered: 2026-02-15*
*Architectural pivot: 2026-02-15 — LeRobot-native, custom adapter framework eliminated*
