# Phase 15: VLA Inference Node (LeRobot-Native) - Research

**Researched:** 2026-02-15
**Re-researched:** 2026-02-17 (verified against actual codebase state after Phase 13+14 implementation)
**Domain:** VLA model inference via LeRobot PreTrainedPolicy, custom backend protocol for proprietary models, Dora Python operator with GPU, action chunk production, latency monitoring
**Confidence:** HIGH

## Summary

This phase creates a single VLA inference Dora operator (`lerobot_inference_node.py`) with three inference modes:

1. **LeRobot mode** (default) -- resolves any LeRobot-compatible policy via `PreTrainedConfig.from_pretrained()` + `get_policy_class()`, loads via `policy_cls.from_pretrained()`, delegates preprocessing to `make_pre_post_processors()`, runs inference via `predict_action_chunk()` (returns full action chunks) or `select_action()` (manages internal action queue). Covers SmolVLA, ACT, PI0, PI0.5, PI0Fast, GR00T, Diffusion, VQ-BeT, SARM, X-VLA, WallX, and any future LeRobot policy without code changes.

2. **Custom backend mode** -- loads a customer-provided Python module with an `InferenceBackend` class implementing `load(config, device)`, `predict(cameras, state)`, `unload()`. For proprietary/custom VLAs not built on LeRobot (JAX models, custom architectures, remote inference servers, etc.). The customer owns all preprocessing.

3. **Dummy mode** -- sinusoidal test actions, no ML deps. For testing the pipeline without GPU/LeRobot.

The existing codebase provides strong foundations. Phase 13 built the complete control mux with ActionChunkPlayer (hold-last replay, 5Hz-to-60Hz expansion), control mode switching (teleop/policy) via IPC, and DummyVla as a timer-driven sinusoidal test node. Phase 14 built GPU detection (NVML via `nvml-wrapper`), model checkpoint download/cache (`model_cache.rs` with S3 and HuggingFace Hub support), download progress events, and the model registry (API + webapp). The inference node replaces DummyVla's timer-driven approach with real camera/state inputs and model inference while producing the same Arrow output format.

**Primary recommendation:** Build `lerobot_inference_node.py` as a single Dora operator that accepts camera frames + robot state as Dora inputs, loads models via `load_model` commands from `control/vla_control`, and emits action chunks in the same Arrow format as the existing DummyVla. Wire it through `control_node.py` (which needs new `vla_control` output and `inference_status` input) and create dataflow YAMLs for eval scenarios.

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- Architecture: Use LeRobot as the inference engine (NOT a custom adapter framework)
- LeRobot's `PreTrainedPolicy` already provides a unified interface across 11+ model families (SmolVLA, ACT, PI0, PI0.5, GR00T, Diffusion, VQ-BeT, X-VLA, etc.)
- LeRobot's `make_pre_post_processors()` factory automatically handles per-model preprocessing differences (tokenization, normalization, image resize, device transfer)
- No custom VLAAdapter ABC, no adapter registry, no per-adapter preprocessing. The inference node wraps LeRobot directly.
- Single Dora operator with three modes: LeRobot (default), custom backend escape hatch, dummy (sinusoidal)
- Mode selection via environment: `LEROBOT_POLICY_PATH` for LeRobot, `CUSTOM_BACKEND_MODULE` for custom, `LEROBOT_POLICY_PATH=dummy` for dummy
- LeRobot mode: `make_pre_post_processors(policy.config, pretrained_path)` creates the correct pipeline; no manual normalization/resize/denormalization
- Custom backend mode: customer's `predict()` receives raw BGR numpy arrays and raw state
- Camera key mapping: `LEROBOT_CAMERA_MAPPING` env var maps station camera names to observation keys
- Lazy loading on trial start, warm-up passes, staged progress feedback
- Model persists between trials, only unloads on explicit model switch or session end
- Inference crash triggers E-stop, out-of-range actions clamp + warn
- As-fast-as-possible inference (no timer pacing), ActionChunkPlayer handles timing
- DAgger compatibility: inference continues even when control mux is in teleop mode
- Custom backend escape hatch: `InferenceBackend` class with `load()`, `predict()`, `unload()`
- What we intentionally do NOT build: No VLAAdapter ABC, no decorator registry, no per-adapter config schemas, no separate adapter files, no custom preprocessing pipeline

### Claude's Discretion
- Slow inference handling: let ActionChunkPlayer hold-last (no special logic)
- Out-of-range action handling: clamp + warn (not E-stop)
- Camera readiness gate: wait for all expected cameras before first inference

### Deferred Ideas (OUT OF SCOPE)
- LeRobot PolicyServer (gRPC) mode for remote GPU inference -- add when needed (can also be done today via custom backend)
- LeRobot RTC (Real-Time Chunking) for smooth chunk transitions -- evaluate after basic inference works
- Example custom backend implementations (JAX template, gRPC client template) -- ship when first customer needs it
</user_constraints>

## Standard Stack

### Core

| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| `lerobot` | 0.4.3 (latest stable, PyPI Jan 2026) | Policy loading, preprocessing, inference | Official HuggingFace framework; `PreTrainedConfig.from_pretrained()`, `get_policy_class()`, `predict_action_chunk()`, `make_pre_post_processors()` |
| `torch` | 2.x | GPU inference, tensor operations | Required by lerobot; CUDA kernel management |
| `transformers` | 4.x | VLM backbone for SmolVLA, PI0, etc. | Transitive dependency of lerobot |
| `dora-rs` | 0.4.1+ (already installed) | Dora node API for dataflow integration | Existing framework for all operators |
| `pyarrow` | 14+ (already installed) | Arrow serialization for Dora IPC | Existing pattern for all Dora node inputs/outputs |
| `numpy` | 1.24+ (already installed) | Array operations, frame decoding | Already used by teleop_controller and other operators |

### Supporting

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| `opencv-python` | 4.8+ (already installed) | JPEG decoding for camera frames | Decode JPEG bytes from camera_node into numpy arrays |
| `nvidia-ml-py` | 12+ | GPU utilization sampling in Python | For live GPU metrics (ms/chunk, VRAM usage) |
| `safetensors` | 0.4+ | Fast model weight loading | Transitive dependency of lerobot; used by `from_pretrained()` |
| `importlib` | stdlib | Dynamic module loading | For custom backend escape hatch |

### Alternatives Considered

| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| LeRobot `PreTrainedPolicy` | Direct `transformers` model loading | Would lose LeRobot's preprocessor pipeline, action space handling, and config management. Not worth reimplementing. |
| `importlib` dynamic import for custom backends | Formal plugin system (`entry_points`, decorator registry) | Over-engineered for the use case. Customers ship one file; we import one class. No framework needed. |
| In-process inference | Separate policy server (gRPC) | In-process is simpler for v1.1. gRPC adds network latency and a second process to manage. Customers who need remote inference can implement it in their custom backend. |

**Installation:**

```bash
# In dora/pyproject.toml, add optional dependency group for VLA inference
pip install lerobot[smolvla]  # Installs torch, transformers, smolvla deps
pip install nvidia-ml-py      # GPU metrics from Python
```

## Architecture Patterns

### Existing Codebase State (Verified 2026-02-17)

These are the actual interfaces Phase 15 must integrate with.

#### Dora Operator Files (Python)
```
dora/operators/python/
    camera_node.py           # Outputs: frame (JPEG-encoded {timestamp_ns, width, height, encoding, data})
    control_node.py          # Unix socket IPC bridge; outputs: control, teleop_control, gui_status
    dummy_camera_node.py     # Synthetic JPEG frames for testing
    dummy_robot.py           # Simulated robot for testing
    dummy_vla_node.py        # Timer-driven sinusoidal action chunks (existing test node)
    follower_node.py         # Physical follower arm control
    leader_node.py           # Physical leader arm reading
    recorder_node.py         # Episode recording
    robot_interface.py       # Feetech servo interface
    teleop_controller.py     # Control mux: teleop/policy mode, ActionChunkPlayer
```

#### Dataflow YAMLs
```
dora/dataflows/
    test_eval.yaml           # Eval with DummyVla: dummy robots + dummy cameras + DummyVla + recorder
    test_full_stack.yaml     # Full stack without VLA: dummy robots + dummy cameras + recorder
    teleop_recording.yaml    # Production teleop recording
    teleop.yaml              # Production teleop (no recording)
```

#### Station-Side Files (already implemented in Phase 13+14)
```
station/src-tauri/src/
    gpu_detect.rs            # NVML GPU detection: GpuStaticInfo, GpuLiveStats
    model_cache.rs           # Checkpoint download/cache: S3 + HuggingFace Hub, SHA-256, progress events
    commands.rs              # Tauri commands: download_model, cancel_model_download, is_model_cached,
                             #   get_model_cache_status, clear_model_cache, clear_all_model_cache,
                             #   set_control_mode, get_gpu_info, get_gpu_live_stats
    api_client/models.rs     # ModelResponse struct (id, name, model_type, checkpoint_source, hf_repo_id, etc.)

station/src/
    stores/doraStore.ts      # Zustand store: controlMode, modelLoaded, gpuAvailable, setControlMode, toggleControlMode
    lib/tauri.ts             # Type-safe invoke wrappers: setControlMode, getGpuInfo, getGpuLiveStats
    components/
        control-mode-badge.tsx     # TELEOP/POLICY badge with flash animation
        gpu-info-panel.tsx         # GPU name, VRAM, utilization bars, temperature
        model-download-modal.tsx   # Blocking download dialog with progress/cancel
```

### Pattern 1: Existing Action Chunk Arrow Format

**Source:** `dora/operators/python/dummy_vla_node.py` (lines 77-83)

The inference node MUST produce this exact Arrow format to be compatible with the existing ActionChunkPlayer in `teleop_controller.py`.

```python
# Arrow output format for action chunks (from dummy_vla_node.py)
chunk_data = pa.array([{
    "timestamp_ns": int(time.time() * 1e9),
    "actions": chunk,          # list[list[float]] -- chunk_size x action_dim
    "chunk_size": chunk_size,  # int
    "inference_hz": inference_hz,  # float (informational)
}])
node.send_output("action_chunk", chunk_data, {})
```

**Consumer:** `teleop_controller.py` (lines 589-598 / 659-668) parses `policy_actions` input:
```python
elif input_id == "policy_actions":
    actions = record.get("actions", [])
    if actions:
        action_chunk_player.enqueue_chunk(actions)
        if not model_loaded:
            model_loaded = True
```

### Pattern 2: Existing Camera Frame Format

**Source:** `dora/operators/python/camera_node.py` (lines 130-141)

Camera frames arrive as JPEG-encoded bytes in Arrow structs:
```python
# Camera output format (from camera_node.py)
frame_data = {
    "timestamp_ns": timestamp_ns,
    "width": frame.shape[1],
    "height": frame.shape[0],
    "encoding": "jpeg",
    "data": jpeg_data.tobytes(),    # JPEG bytes
}
node.send_output("frame", pa.array([frame_data]), {"timestamp": timestamp_ns, "camera": camera_name})
```

**Inference node must decode:** `cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)` to get BGR numpy arrays.

### Pattern 3: Existing Robot State Format

**Source:** `teleop_controller.py` (lines 491-495)

Robot state is sent as Arrow structs from the follower:
```python
# Command output format (from teleop_controller.py)
command_data = pa.array([{
    "timestamp_ns": timestamp_ns,
    "position": command.tolist(),    # list[float] -- joint positions
}])
```

The inference node receives `follower_joints` in the same format:
```python
# Expected input: follower/joint_state
record = {"position": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8], ...}
```

### Pattern 4: Existing IPC Command Routing

**Source:** `dora/operators/python/control_node.py` (lines 560-581)

Control mode switching flows: GUI -> IPC socket -> control_node -> teleop_control output -> teleop_controller.

The `set_control_mode` command is already implemented:
```python
elif cmd_type == "set_control_mode":
    mode = cmd.get("mode", "teleop")
    if mode not in ("teleop", "policy"):
        # error
    else:
        teleop_cmd = {"type": "set_control_mode", "mode": mode}
        node.send_output("teleop_control", pa.array([teleop_cmd]), {})
        control_mode = mode
        server.send_to_all(make_envelope("control_mode_changed", mode=mode, reason="user"))
```

**Phase 15 must add:**
- New `vla_control` output from control_node for `load_model`/`unload_model`/`reset_policy` commands
- New `inference_status` input to control_node for metrics broadcasting
- New `load_model`/`unload_model` IPC command handlers in control_node
- Add `"load_model"` and `"unload_model"` to `LEASE_REQUIRED_TYPES`

### Pattern 5: Existing Status Broadcasting

**Source:** `dora/operators/python/control_node.py` (lines 229-231, 679-688)

The combined status already includes `control_mode` and `model_loaded`:
```python
@dataclass
class CombinedStatus:
    recording: RecordingStatus
    teleop: TeleopStatus
    available_cameras: List[str] = field(default_factory=list)
    bimanual: bool = False
    arms: List[Dict] = field(default_factory=list)
    timestamp_ns: int = 0
    control_mode: str = "teleop"
    model_loaded: bool = False
```

The `model_loaded` field is already updated from `teleop_status` input:
```python
new_model_loaded = record.get("model_loaded", model_loaded)
if new_model_loaded != model_loaded:
    model_loaded = new_model_loaded
```

And `teleop_controller.py` already sets `model_loaded = True` when first `policy_actions` arrives (line 594-596).

### Pattern 6: Existing Dataflow Wiring (test_eval.yaml)

**Source:** `dora/dataflows/test_eval.yaml` (lines 47-83)

The DummyVla node is wired:
```yaml
# DummyVla: timer-driven, tick -> action_chunk
- id: dummy_vla
  path: ../operators/python/dummy_vla_node.py
  inputs:
    tick: dora/timer/millis/200
  outputs:
    - action_chunk

# Teleop controller receives action chunks as policy_actions
- id: teleop_controller
  inputs:
    policy_actions: dummy_vla/action_chunk   # <-- THIS IS THE WIRING
```

**Phase 15 replaces** `dummy_vla` with `lerobot_inference` which:
- Has camera + state inputs instead of a timer tick
- Has a `load_model` input from `control/vla_control`
- Produces the same `action_chunk` output format
- Adds `inference_status` and `teleop_control` outputs

### Pattern 7: Existing Station-Side Model Cache Path

**Source:** `station/src-tauri/src/model_cache.rs` (lines 101-118)

Models are cached at `{app_data_dir}/model_cache/{model_id}/`:
```rust
pub fn model_cache_path(app_data_dir: &Path, model_id: &str) -> PathBuf {
    cache_dir(app_data_dir).join(model_id)
}

pub fn is_model_cached(app_data_dir: &Path, model_id: &str) -> bool {
    model_cache_path(app_data_dir, model_id).join(".complete").exists()
}
```

The `download_model` Tauri command returns the local cache path as a string. This path is what the station will pass via `load_model` IPC command's `policy_path` field.

### Anti-Patterns to Avoid

- **Building a custom adapter framework:** No VLAAdapter ABC, no decorator registry, no per-model adapter files. LeRobot IS the adapter layer. Custom backends are a convention, not a framework.

- **Inference node pacing itself with a timer:** As-fast-as-possible inference. The ActionChunkPlayer handles timing.

- **Inference node handling preprocessing for LeRobot models:** `make_pre_post_processors()` does it all. Don't reimplement normalization, resize, or denormalization.

- **Running inference with partial camera data:** Gate on all expected cameras having at least one frame before first inference.

- **Using control_node's Unix socket from the inference node:** Dora nodes communicate via Dora outputs/inputs, not direct socket access.

- **Loading model at node startup:** Lazy loading on `load_model` input only. Saves VRAM when no trial is running.

- **Hardcoding camera key mappings in Python:** Use `LEROBOT_CAMERA_MAPPING` env var. Different models need different mappings.

- **Importing concrete policy classes (e.g., `SmolVLAPolicy`):** Use `get_policy_class(config.type)` for model-agnostic loading. The node never needs to know which policy class to import.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Model loading (LeRobot) | Custom weight loading, config parsing | `PreTrainedConfig.from_pretrained(path)` + `get_policy_class(config.type)` + `policy_cls.from_pretrained(path, config=config)` | Config auto-resolves via draccus ChoiceRegistry; `get_policy_class()` maps type string to class via lazy imports; handles safetensors, device mapping, dtype |
| Preprocessing (LeRobot) | Manual resize, normalize, tensor conversion | `make_pre_post_processors(policy.config, pretrained_path, preprocessor_overrides={"device_processor": {"device": device_str}})` | Creates `PolicyProcessorPipeline` with correct steps: RenameObservations, AddBatchDimension, Tokenizer, Device, Normalizer |
| Denormalization (LeRobot) | Manual stat lookup + un-normalize | Second element of `make_pre_post_processors()` tuple | Postprocessor pipeline: Device(cpu) + Unnormalizer. Co-designed with preprocessor. |
| Action chunk Arrow serialization | Custom byte packing | `pa.array([{"timestamp_ns": ..., "actions": ..., "chunk_size": ...}])` | Matches existing DummyVla output format at dummy_vla_node.py:77-83 |
| GPU utilization sampling | Parse nvidia-smi | `nvidia-ml-py` (`pynvml.nvmlDeviceGetUtilizationRates`) | Same NVML library used by station Rust side (nvml-wrapper) |
| Custom model loading | Plugin framework, ABC, registry | `importlib.import_module()` + `InferenceBackend` convention | One import, one class, three methods. No framework needed. |
| Observation frame building | Manual tensor construction | `build_inference_frame(observation, ds_features, device, task, robot_type)` from `lerobot.policies.utils` | Handles key extraction, tensor conversion, task injection |

**Key insight:** SmolVLA's preprocessing is not trivial -- it involves PixelShuffle compression (64 visual tokens per 512x512 image), mean/std normalization per dataset statistics, and action-specific denormalization. Using LeRobot's built-in pipeline avoids reimplementing these correctly. The `make_pre_post_processors()` factory loads processor configs from the pretrained model's JSON files.

## Common Pitfalls

### Pitfall 1: CUDA Context Isolation in Dora

**What goes wrong:** PyTorch CUDA operations in the VLA inference node conflict with other processes or cause memory fragmentation.
**Why it happens:** Dora nodes run as separate Python processes. Each process gets its own CUDA context. If the station also uses NVML from Rust (heartbeat), both processes access the same GPU.
**How to avoid:** NVML (read-only queries) and PyTorch CUDA (compute) coexist fine -- NVML does not allocate GPU memory. Set `CUDA_VISIBLE_DEVICES` in the dataflow YAML to pin the inference node to a specific GPU. Use `torch.cuda.empty_cache()` on unload.
**Warning signs:** Unexpectedly high VRAM usage; CUDA OOM on a GPU that should have enough memory.

### Pitfall 2: Camera Key Mapping Mismatch

**What goes wrong:** LeRobot model expects `observation.image` / `observation.image2` but receives `observation.images.wrist` / `observation.images.env1`. Inference produces garbage or crashes with KeyError.
**Why it happens:** Each LeRobot model was trained with specific observation key conventions. Station cameras use different names. Without explicit mapping, keys don't match.
**How to avoid:** Always set `LEROBOT_CAMERA_MAPPING` in the dataflow YAML for LeRobot mode. For SmolVLA: `wrist:observation.image,env1:observation.image2`. Check the model's config.json for expected input feature keys.
**Warning signs:** `KeyError` on `observation.image`, silent zeros in image inputs, garbage inference results.

### Pitfall 3: State Dimension Mismatch

**What goes wrong:** Robot has 7 DOF (6 joints + 1 gripper) but model expects 6-DOF state.
**Why it happens:** SmolVLA base was trained on SO100 (6-DOF). Passing 7 values causes shape mismatch.
**How to avoid:** The inference node's DOF padding handles this: model outputs N actions, node pads to `joint_count` using current state values (e.g., gripper passthrough). `LEROBOT_JOINT_COUNT` env var declares the robot's actual DOF.
**Warning signs:** RuntimeError about tensor shape mismatch in the state projection layer.

### Pitfall 4: First Inference Latency Spike

**What goes wrong:** First inference takes 5-10x longer than subsequent ones.
**Why it happens:** PyTorch/CUDA lazy initialization: kernel compilation, memory allocation, cuDNN autotuning.
**How to avoid:** Warm-up pass runs 1-2 dummy inferences after loading. Construct dummy observations matching model's expected input shapes. Run 2 warm-up passes to also warm cuDNN autotuner. Report this as the "Warming up..." stage.
**Warning signs:** First action chunk arrives seconds late; robot holds position abnormally long at trial start.

### Pitfall 5: LeRobot Import Path Changes

**What goes wrong:** Code imports from `lerobot.common.policies` which no longer exists in 0.4.x.
**Why it happens:** LeRobot restructured from `lerobot.common.*` to `lerobot.*` in the 0.4.x series. The `src/` layout means actual paths are `lerobot.policies.*`, `lerobot.configs.policies`, `lerobot.policies.factory`.
**How to avoid:** Use ONLY these verified import paths (from v0.4.3 source):
  - `from lerobot.configs.policies import PreTrainedConfig`
  - `from lerobot.policies.factory import get_policy_class, make_pre_post_processors`
  - `from lerobot.policies.pretrained import PreTrainedPolicy`
  - `from lerobot.policies.utils import build_inference_frame, make_robot_action`
**Warning signs:** `ImportError: No module named 'lerobot.common'`.

### Pitfall 6: select_action vs predict_action_chunk

**What goes wrong:** Using `select_action()` when action chunks are needed, or using `predict_action_chunk()` when single actions are needed.
**Why it happens:** `select_action()` manages an internal action queue and returns one action per call. `predict_action_chunk()` returns the full chunk tensor. They are different interfaces for different use cases.
**How to avoid:** For our use case (feeding ActionChunkPlayer), use `predict_action_chunk()` to get the full chunk, then convert to list-of-lists and send via Arrow. Do NOT use `select_action()` which would conflict with our own ActionChunkPlayer queue management.
**Warning signs:** Getting single actions instead of chunks; double-queuing where both LeRobot and ActionChunkPlayer buffer.

### Pitfall 7: Action Chunk Size vs ActionChunkPlayer Queue

**What goes wrong:** SmolVLA outputs 50-step chunks but the ActionChunkPlayer was tested with DummyVla's 10-step chunks. Queue grows very large.
**Why it happens:** SmolVLA's `chunk_size=50` means 50 actions queued per inference. At 60Hz playback, that's ~0.83 seconds per action step at 5Hz inference.
**How to avoid:** ActionChunkPlayer's `enqueue_chunk()` handles variable sizes. Monitor queue depth -- if it exceeds 2x chunk_size, inference is running faster than consumption. Log when queue depth is excessive.
**Warning signs:** Queue depth growing monotonically; high GPU utilization for no benefit.

### Pitfall 8: JPEG Decode Performance

**What goes wrong:** Decoding 3 JPEG camera frames per inference adds 5-15ms latency.
**Why it happens:** Camera frames arrive as JPEG bytes from camera_node. Must decode to numpy arrays.
**How to avoid:** Use `cv2.imdecode()` -- ~2-3ms per 640x480 frame. 3 cameras = ~9ms total. Acceptable. If it becomes a bottleneck, consider raw BGR frames from camera_node.
**Warning signs:** Profiling shows >20ms in frame decoding.

### Pitfall 9: Custom Backend Module Not on PYTHONPATH

**What goes wrong:** `importlib.import_module("customer_vla.backend")` raises `ModuleNotFoundError`.
**Why it happens:** The customer's module directory isn't on `PYTHONPATH`. Dora operators run as separate processes with their own Python environment.
**How to avoid:** Document that `CUSTOM_BACKEND_MODULE` requires the module to be importable. In the dataflow YAML, set `PYTHONPATH` to include the customer's module directory.
**Warning signs:** `ModuleNotFoundError` on load_model.

### Pitfall 10: Inference on Partial Camera Data

**What goes wrong:** Model receives frames from 1 of 3 cameras, other camera tensors are stale or zero-filled.
**Why it happens:** Camera frames arrive asynchronously. Without a readiness gate, inference triggers on the first camera frame before others have sent data.
**How to avoid:** Gate inference on all expected cameras (from `LEROBOT_CAMERA_NAMES`) having sent at least one frame: `set(camera_names).issubset(latest_frames.keys())`. Only enforced before the first inference; after that, stale frames are acceptable (they're at most ~33ms old at 30fps).
**Warning signs:** Garbage inference on first few chunks; model behaves as if blind in some cameras.

### Pitfall 11: PreTrainedPolicy.from_pretrained Does Auto-Resolve Subclasses (Changed)

**What goes wrong:** Previous research stated `PreTrainedPolicy.from_pretrained()` does NOT auto-resolve subclasses. However, the v0.4.3 `from_pretrained` on `PreTrainedPolicy` first loads the config via `PreTrainedConfig.from_pretrained()` (which DOES auto-resolve via draccus ChoiceRegistry), then uses `config.type` to select the right class.
**Why this matters:** The recommended approach is still `PreTrainedConfig.from_pretrained()` + `get_policy_class()` because it gives us explicit control over the loading steps. But understanding that `from_pretrained` handles config resolution internally is important for debugging.
**How to avoid:** Always use the explicit two-step pattern for transparency and error handling: config first, then policy class.

### Pitfall 12: make_pre_post_processors Device Override

**What goes wrong:** Preprocessor defaults to CUDA but the node runs on CPU or a specific GPU.
**Why it happens:** The pretrained processor config may have a hardcoded device. Without override, tensors go to wrong device.
**How to avoid:** Always pass `preprocessor_overrides={"device_processor": {"device": str(device)}}` to `make_pre_post_processors()`. Verified from SmolVLA example code.
**Warning signs:** `RuntimeError: Expected all tensors to be on the same device`.

## Code Examples

### LeRobot API Usage (Verified from v0.4.3 Source Code)

```python
# Source: lerobot v0.4.3, src/lerobot/policies/factory.py
# Source: examples/tutorial/smolvla/using_smolvla_example.py

# Step 1: Load config (auto-resolves subclass via draccus)
from lerobot.configs.policies import PreTrainedConfig
config = PreTrainedConfig.from_pretrained("lerobot/smolvla_base")
# config.type == "smolvla"

# Step 2: Get policy class (lazy imports, model-agnostic)
from lerobot.policies.factory import get_policy_class
policy_cls = get_policy_class(config.type)
# policy_cls == SmolVLAPolicy

# Step 3: Load pretrained weights
policy = policy_cls.from_pretrained("lerobot/smolvla_base", config=config)
policy.to("cuda").eval()

# Step 4: Create preprocessor/postprocessor
from lerobot.policies.factory import make_pre_post_processors
preprocessor, postprocessor = make_pre_post_processors(
    policy.config,
    "lerobot/smolvla_base",  # pretrained_path for loading processor JSON configs
    preprocessor_overrides={"device_processor": {"device": "cuda"}},
)

# Step 5: Build observation frame
from lerobot.policies.utils import build_inference_frame
obs_frame = build_inference_frame(
    observation=raw_obs_dict,  # {camera_key: image, state_key: positions}
    ds_features=dataset_features,
    device=torch.device("cuda"),
    task="Pick up the cube",
)

# Step 6: Run inference
obs = preprocessor(obs_frame)
with torch.inference_mode():
    action_chunk = policy.predict_action_chunk(obs)  # Returns Tensor
action_chunk = postprocessor(action_chunk)
# action_chunk is now a denormalized Tensor, shape (1, chunk_size, action_dim)

# Step 7: Convert to list-of-lists for ActionChunkPlayer
actions = action_chunk.squeeze(0).cpu().numpy().tolist()
# actions: list[list[float]], shape (chunk_size, action_dim)
```

### Inference Node Event Loop (Conceptual)

```python
# dora/operators/python/lerobot_inference_node.py (conceptual structure)

def main():
    node = Node()

    # Config from environment
    policy_path = os.environ.get("LEROBOT_POLICY_PATH", "dummy")
    custom_module = os.environ.get("CUSTOM_BACKEND_MODULE", "")
    device_str = os.environ.get("LEROBOT_DEVICE", "cuda")
    camera_names = os.environ.get("LEROBOT_CAMERA_NAMES", "").split(",")
    camera_mapping_str = os.environ.get("LEROBOT_CAMERA_MAPPING", "")
    joint_count = int(os.environ.get("LEROBOT_JOINT_COUNT", "7"))

    # Determine mode
    if policy_path == "dummy":
        mode = "dummy"
    elif custom_module:
        mode = "custom"
    else:
        mode = "lerobot"

    # State
    policy = None
    preprocessor = None
    postprocessor = None
    custom_backend = None
    loaded = False
    latest_frames = {}      # {camera_name: jpeg_bytes}
    latest_state = None     # list[float]

    for event in node:
        if event["type"] == "STOP":
            break
        elif event["type"] == "INPUT":
            input_id = event["id"]

            if input_id == "load_model":
                # Lazy loading triggered by control_node
                # ... load model, create preprocessor, warm up
                loaded = True

            elif input_id == "unload_model":
                # ... unload, torch.cuda.empty_cache()
                loaded = False

            elif input_id.startswith("camera_") and loaded:
                # Store latest frame
                ...

            elif input_id == "follower_joints" and loaded:
                # Store latest state, trigger inference if all cameras ready
                ...
                if all_cameras_ready():
                    actions = run_inference(...)
                    chunk_data = pa.array([{
                        "timestamp_ns": int(time.time() * 1e9),
                        "actions": actions,
                        "chunk_size": len(actions),
                        "inference_hz": 0,  # as-fast-as-possible
                    }])
                    node.send_output("action_chunk", chunk_data, {})
```

### Dataflow YAML (LeRobot Mode -- Eval)

```yaml
# dora/dataflows/test_eval_smolvla.yaml

  - id: lerobot_inference
    path: ../operators/python/lerobot_inference_node.py
    inputs:
      camera_wrist: camera_wrist/frame
      camera_env1: camera_env1/frame
      follower_joints: follower/joint_state
      load_model: control/vla_control        # load_model, unload_model, reset_policy
    outputs:
      - action_chunk
      - inference_status
      - teleop_control                        # E-stop on inference failure
    env:
      LEROBOT_POLICY_PATH: "lerobot/smolvla_base"
      LEROBOT_DEVICE: "cuda"
      LEROBOT_TASK_INSTRUCTION: "Pick up the cube"
      LEROBOT_JOINT_COUNT: "7"
      LEROBOT_CAMERA_NAMES: "wrist,env1"
      LEROBOT_CAMERA_MAPPING: "wrist:observation.image,env1:observation.image2"
      CUDA_VISIBLE_DEVICES: "0"

  # Teleop controller wired to receive action chunks from inference node
  - id: teleop_controller
    inputs:
      policy_actions: lerobot_inference/action_chunk   # replaces dummy_vla/action_chunk
      teleop_control: control/teleop_control

  # Control node needs new outputs/inputs
  - id: control
    inputs:
      inference_status: lerobot_inference/inference_status   # NEW
    outputs:
      - control
      - teleop_control
      - gui_status
      - vla_control                                          # NEW
```

### Inference Metrics Output

```python
# Emitted as Dora output from inference node
metrics_data = pa.array([{
    "inference_ms": 42.5,
    "chunk_size": 50,
    "actions_per_sec": 50 / 0.0425,
    "inference_mode": "lerobot",
    "policy_name": "lerobot/smolvla_base",
    "model_loaded": True,
    "loading_stage": "ready",       # "loading_weights" | "moving_to_gpu" | "warming_up" | "ready" | "error" | "unloaded"
    "gpu_utilization_pct": 65,
    "vram_used_mb": 2100,
    "vram_total_mb": 8192,
    "max_clamp_deg": 0.3,
    "error_message": None,
}])
node.send_output("inference_status", metrics_data, {})
```

### GPU Metrics Sampling (Python Side)

```python
def sample_gpu_metrics() -> dict:
    """Sample GPU utilization via nvidia-ml-py. Returns empty dict on failure."""
    try:
        import pynvml
        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        util = pynvml.nvmlDeviceGetUtilizationRates(handle)
        mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
        pynvml.nvmlShutdown()
        return {
            "gpu_utilization_pct": util.gpu,
            "vram_used_mb": mem.used // (1024 * 1024),
            "vram_total_mb": mem.total // (1024 * 1024),
        }
    except Exception:
        return {}
```

### Action Clamping

```python
def clamp_actions(actions, joint_limits):
    """Clamp action values to joint limits. Returns (clamped_actions, max_clamp_deg)."""
    clamped = []
    max_clamp = 0.0
    for action in actions:
        clamped_action = []
        for j, val in enumerate(action):
            lo, hi = joint_limits.get(j, (-3.14, 3.14))
            clamped_val = max(lo, min(hi, val))
            max_clamp = max(max_clamp, abs(val - clamped_val))
            clamped_action.append(clamped_val)
        clamped.append(clamped_action)
    return clamped, np.degrees(max_clamp)
```

### Control Node IPC Extensions (load_model handler)

```python
# New handler in control_node.py (after set_control_mode handler)
elif cmd_type == "load_model":
    policy_path = cmd.get("policy_path", "")
    device = cmd.get("device", "")
    model_config = cmd.get("model_config", {})
    task_instruction = cmd.get("task_instruction", "")
    vla_cmd = {
        "type": "load_model",
        "policy_path": policy_path,
        "device": device,
        "model_config": model_config,
        "task_instruction": task_instruction,
    }
    node.send_output("vla_control", pa.array([vla_cmd]), {})
    server.send_to_client(client_sock, make_envelope(
        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
    ))
```

## Discretion Recommendations

### Slow Inference Handling: Let ActionChunkPlayer Hold-Last (No Special Logic)

**Recommendation:** Do not add "discard late chunks" or "wait for slow result" logic.

**Rationale:** When inference is slow:
1. The ActionChunkPlayer queue runs low.
2. When the queue empties, `get_next_action()` returns the last action (hold-last).
3. The robot holds its current position -- the safest possible behavior.
4. When the next chunk arrives, the queue refills and the robot resumes.

The inference node should log when `inference_ms > 500`.

### Out-of-Range Action Handling: Clamp + Warn (Not E-stop)

**Recommendation:** Clamp out-of-range actions to robot's joint limits and log a warning. Do NOT trigger E-stop.

**Rationale:**
1. VLA models occasionally produce slightly out-of-range actions, especially at trajectory boundaries.
2. The existing `POLICY_MAX_VELOCITY` limiter in teleop_controller already clamps velocity.
3. If clamping exceeds 10 degrees on any joint, emit a warning in `inference_status`.

### Camera Readiness Gate: Wait for All Expected Cameras

**Recommendation:** Before first inference, require all cameras listed in `LEROBOT_CAMERA_NAMES` to have sent at least one frame. After that, use latest available frames (stale frames are at most ~33ms old at 30fps).

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Synchronous VLA inference (robot idles) | Async inference with action chunk queue | 2025 | Robot never idles; 2x throughput |
| Single-step action prediction | Action chunking (50 steps for SmolVLA) | 2024-2025 | Smoother trajectories; amortizes inference cost |
| Large VLA models (7B+, datacenter GPU) | SmolVLA 450M on consumer GPU | June 2025 | Deployable on RTX 3060+ |
| Manual preprocessing per model | `make_pre_post_processors()` factory | 2025 | Standardized handling across all LeRobot models |
| Custom adapter framework per model | LeRobot native + custom backend escape hatch | Feb 2026 | Zero per-model code for LeRobot models; simple protocol for everything else |
| Raw chunk transitions (stop-start) | RTC (Real-Time Chunking) guidance | 2025 | Smooth chunk transitions via flow-matching guidance (DEFERRED for later) |
| `lerobot.common.policies` imports | `lerobot.policies.*`, `lerobot.configs.policies` | 0.4.x | Old import path no longer exists |

**Deprecated/outdated:**
- `pynvml` PyPI package: deprecated, now redirects to `nvidia-ml-py`
- `lerobot.common.policies` import path: **eliminated entirely** in 0.4.x. Now `lerobot.policies`. The entire `lerobot.common` directory no longer exists.
- `PreTrainedPolicy.from_pretrained()` does NOT require a separate `get_policy_class` call -- it auto-resolves via config. But we USE the explicit two-step for error handling.
- `select_action()` returns a single action per call (manages internal queue). Use `predict_action_chunk()` for full chunks when feeding ActionChunkPlayer.

## Open Questions

1. **SmolVLA VRAM usage at inference time**
   - What we know: 450M params, ~1.7GB fp32, ~900MB fp16. Blog says "consumer hardware."
   - What's unclear: Peak VRAM during inference (activations, KV cache for VLM backbone).
   - Recommendation: Profile on actual hardware. Estimate 2-3GB at fp16. Set `min_vram_mb=2048` and adjust.

2. **build_inference_frame for custom observation dicts**
   - What we know: The SmolVLA example uses `build_inference_frame()` which requires `ds_features` and `robot_type`.
   - What's unclear: For our use case (not using LeRobot's robot abstraction), we need to construct `ds_features` manually or build the observation dict directly.
   - Recommendation: For LeRobot mode, construct the observation dict matching the expected key format, apply preprocessor, and skip `build_inference_frame()` (it's a convenience wrapper). Alternatively, construct `ds_features` from the model's config.

3. **LeRobot version pinning strategy**
   - What we know: Latest stable is 0.4.3 (Jan 2026). v0.5.0 is tracked in GitHub issues but not released.
   - Recommendation: Pin `lerobot[smolvla]>=0.4.3,<0.5` in `dora/pyproject.toml`. Log version at startup. Test full load-inference cycle when upgrading.

4. **Observation dict structure without LeRobot robot abstraction**
   - What we know: SmolVLA expects keys like `observation.image`, `observation.state`. The preprocessor expects a batched dict of tensors.
   - What's unclear: Whether we can directly construct this dict from our JPEG-decoded frames + joint state without `build_inference_frame()`.
   - Recommendation: Build the observation dict manually: decode JPEG to numpy, convert to `torch.Tensor`, apply camera key mapping, add state tensor. Then pass through preprocessor which handles normalization, batching, device placement.

## Sources

### Primary (HIGH confidence)
- **Codebase verified (2026-02-17):**
  - `dora/operators/python/teleop_controller.py` -- ActionChunkPlayer (lines 194-241), policy mode mux (lines 430-457), velocity limiting (lines 244-254), policy_actions handling (lines 589-598)
  - `dora/operators/python/dummy_vla_node.py` -- Arrow output format (lines 77-83), env var config
  - `dora/operators/python/control_node.py` -- IPC protocol, set_control_mode handler (lines 560-581), CombinedStatus with control_mode and model_loaded (lines 222-231), model_loaded from teleop_status (lines 679-688), LEASE_REQUIRED_TYPES (lines 70-77)
  - `dora/operators/python/camera_node.py` -- JPEG frame output format (lines 130-141)
  - `dora/dataflows/test_eval.yaml` -- DummyVla wiring pattern (lines 47-83)
  - `station/src-tauri/src/model_cache.rs` -- checkpoint download, cache path structure, `.complete` marker
  - `station/src-tauri/src/gpu_detect.rs` -- NVML detection, GpuStaticInfo/GpuLiveStats
  - `station/src-tauri/src/commands.rs` -- download_model, cancel_model_download, set_control_mode Tauri commands
  - `station/src/stores/doraStore.ts` -- controlMode, modelLoaded, gpuAvailable state
  - `station/src/lib/tauri.ts` -- DoraStatusPayload with control_mode and model_loaded fields
  - `station/src/components/control-mode-badge.tsx` -- TELEOP/POLICY badge
  - `station/src/components/gpu-info-panel.tsx` -- GPU utilization display
  - `station/src/components/model-download-modal.tsx` -- Download progress modal

- **LeRobot v0.4.3 source (verified from GitHub):**
  - `src/lerobot/policies/factory.py` -- `get_policy_class()` with lazy imports for 14+ policy types, `make_pre_post_processors()` signature, `make_policy()` factory
  - `src/lerobot/policies/pretrained.py` -- `PreTrainedPolicy` base class with `predict_action_chunk(batch, **kwargs)`, `select_action(batch, **kwargs)`, `from_pretrained()`, `reset()`
  - `src/lerobot/configs/policies.py` -- `PreTrainedConfig(draccus.ChoiceRegistry)` with `from_pretrained()`
  - `examples/tutorial/smolvla/using_smolvla_example.py` -- Complete inference example: SmolVLAPolicy.from_pretrained, make_pre_post_processors, build_inference_frame, select_action, postprocess, make_robot_action

### Secondary (MEDIUM confidence)
- [LeRobot Bring Your Own Policies docs](https://huggingface.co/docs/lerobot/en/bring_your_own_policies) -- Plugin system, PreTrainedConfig registration, processor factory convention
- [LeRobot Introduction to Processors docs](https://huggingface.co/docs/lerobot/introduction_processors) -- PolicyProcessorPipeline, RobotProcessorPipeline, EnvTransition, processor steps
- [LeRobot RTC docs](https://huggingface.co/docs/lerobot/rtc) -- predict_action_chunk with RTC parameters, ActionQueue (DEFERRED but informs API understanding)
- [LeRobot PyPI](https://pypi.org/project/lerobot/) -- v0.4.3 released Jan 22, 2026
- [SmolVLA blog](https://huggingface.co/blog/smolvla) -- 450M params, SmolVLM2-500M + 100M action expert

### Tertiary (LOW confidence)
- SmolVLA VRAM usage estimate (2-3GB at fp16) -- unverified, needs hardware profiling
- `build_inference_frame` applicability to our custom observation construction -- needs testing

## Metadata

**Confidence breakdown:**
- LeRobot integration: HIGH -- All import paths and API signatures verified against v0.4.3 source code on GitHub. `get_policy_class()`, `make_pre_post_processors()`, `predict_action_chunk()`, `from_pretrained()` all confirmed.
- Existing codebase integration: HIGH -- All Python operators, dataflow YAMLs, station files read and verified. Arrow formats, IPC protocol, status broadcasting patterns documented from actual code.
- Custom backend protocol: HIGH -- `importlib.import_module` is stdlib; protocol is trivially simple
- Inference node architecture: HIGH -- follows established Dora operator patterns (same as camera_node, dummy_vla_node)
- Action chunk format: HIGH -- matches existing DummyVla output (dummy_vla_node.py:77-83) and ActionChunkPlayer input (teleop_controller.py:589-598) exactly
- Control mode/IPC: HIGH -- set_control_mode already implemented end-to-end; load_model follows same pattern
- Latency monitoring: HIGH -- NVML Python bindings (`nvidia-ml-py`) same API as Rust side (`nvml-wrapper`)
- Error handling (E-stop): HIGH -- follows existing pattern from Phase 13 (teleop_controller.py:570-579)
- Camera key mapping: MEDIUM -- `LEROBOT_CAMERA_MAPPING` approach is sound but specific model key conventions need per-model verification
- VRAM requirements: LOW -- 2GB estimate for SmolVLA is unverified
- Observation dict construction without build_inference_frame: MEDIUM -- needs testing

**Research date:** 2026-02-17
**Valid until:** 2026-03-17 (LeRobot API may change; architecture patterns are stable)
