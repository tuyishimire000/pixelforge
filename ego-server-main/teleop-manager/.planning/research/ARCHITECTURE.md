# Architecture Patterns: v1.1 VLA Model Evaluation Pipeline

**Domain:** VLA inference integration, control mode muxing, eval trial lifecycle, model checkpoint delivery
**Researched:** 2026-02-13
**Builds on:** v1.0 architecture (Tauri + Dora dataflow + FastAPI + MinIO)
**Overall confidence:** HIGH (verified against codebase, OpenPI docs, SmolVLA docs, PLATFORM_DESIGN.md)

> **PIVOT NOTE (2026-02-15):** This document describes the original custom adapter framework
> architecture (VLAAdapter ABC, per-model adapter files, decorator registry). **Phase 15 has been
> revised to use LeRobot's native `PreTrainedPolicy` interface directly** — no custom adapter layer.
> References to `VLAAdapter`, `SmolVlaAdapter`, `OpenPiAdapter`, `DummyVlaAdapter`, and the
> `adapters/` directory are superseded. The control mux, dataflow wiring, IPC protocol, and safety
> patterns described here remain valid. See `15-CONTEXT.md` for the revised approach.

---

## 1. Existing Architecture (Relevant Context)

Understanding the current system is critical before adding VLA inference. The dataflow graph is the central constraint.

### 1.1 Current Dora Dataflow Graph (Bimanual)

```
leader_left/joint_state     ----\
leader_left/gripper_state   -----\
leader_left/button_state    ------\
follower_left/joint_state   -------+--> teleop_controller --+--> command_left  --> follower_left
                                   |                        +--> command_right --> follower_right
leader_right/joint_state    ------/|                        +--> command_combined --> recorder
leader_right/gripper_state  -----/ |                        +--> state_combined   --> recorder
leader_right/button_state   ----/  |                        +--> status           --> control
                                   |
control/teleop_control      -------+

camera_wrist_left/frame  --> control (preview) + recorder
camera_wrist_right/frame --> control (preview) + recorder
camera_env1/frame        --> control (preview) + recorder
camera_env2/frame        --> control (preview) + recorder

control_node:
  inputs: recording_status, teleop_status, follower_joints, command, camera_*
  outputs: control (to recorder), teleop_control (to teleop_controller), gui_status
  IPC: Unix socket <--> Tauri app
```

### 1.2 Key Architectural Facts

1. **teleop_controller owns the action pipeline.** It receives leader arm positions and emits `command_left`, `command_right`, `command_combined`. The follower nodes consume these commands directly.

2. **control_node is the IPC bridge.** It translates GUI commands into Dora outputs. It does NOT touch the action data path -- it only sends enable/disable signals to teleop_controller.

3. **recorder_node records whatever flows through `follower_joints` and `command` inputs.** It does not care about the source -- teleop, policy, or manual.

4. **The dataflow graph is static (defined in YAML).** Nodes and wiring are fixed at `dora start` time. You cannot add/remove nodes at runtime.

5. **Actions flow through Arrow channels at 60Hz.** This is the real-time control loop. Any inference node must publish actions at a compatible rate.

### 1.3 Current IPC Protocol State

The control_node currently handles these command types:
- `acquire_lease`, `release_lease`
- `enable_teleop`, `emergency_stop`
- `start_recording`, `stop_recording`, `discard_recording`
- `get_status`, `enable_robot_forwarding`

The `LEASE_REQUIRED_TYPES` set gates mutating commands. All VLA-related commands will also be lease-required.

---

## 2. VLA Inference Node Architecture

### 2.1 vla_inference_node.py -- New Dora Operator

**Responsibility:** Load a VLA model, consume camera frames and robot state, produce action commands.

**Inputs:**
| Input | Source | Rate | Purpose |
|-------|--------|------|---------|
| `camera_wrist_left` | camera_wrist_left/frame | 30Hz | Visual observation |
| `camera_wrist_right` | camera_wrist_right/frame | 30Hz | Visual observation |
| `camera_env1` | camera_env1/frame | 30Hz | Visual observation |
| `camera_env2` | camera_env2/frame | 30Hz | Visual observation |
| `follower_state` | teleop_controller/state_combined | 60Hz | Proprioceptive state |
| `inference_control` | control/inference_control | On-demand | Load/unload/start/stop |
| `tick` | dora/timer/millis/200 | 5Hz | Inference trigger |

**Outputs:**
| Output | Consumer | Rate | Purpose |
|--------|----------|------|---------|
| `policy_action` | control_node (for muxing) | 5-10Hz | Predicted action chunk |
| `inference_status` | control_node (for broadcast) | 1Hz | Model loaded, Hz, GPU util |

**Why 5Hz tick, not 30Hz or 60Hz:**
VLA models run inference at 3-10Hz depending on model size and GPU. The tick triggers inference; the action chunk (16-25 steps) is executed open-loop between inference calls. This matches how OpenPI and SmolVLA are designed to operate.

**Action chunk execution pattern:**
```
Inference tick (every 200ms at 5Hz):
  1. Gather latest camera frames (cached from 30Hz stream)
  2. Gather latest proprioceptive state (cached from 60Hz stream)
  3. Run model.infer(observation) -> action_chunk[action_horizon, action_dim]
  4. Publish full action_chunk to policy_action output
  5. Update inference_status

Action consumer (control_node or mux) at 60Hz:
  1. Pop next action from chunk queue
  2. Forward to follower nodes
  3. When chunk exhausted, hold last action until next chunk arrives
```

### 2.2 Model Adapter Pattern

```python
class VLAAdapter(ABC):
    """Base adapter for VLA model inference."""

    @abstractmethod
    def load(self, checkpoint_path: str, config: dict) -> None: ...

    @abstractmethod
    def infer(self, observation: dict) -> np.ndarray: ...
        """Returns action_chunk of shape (action_horizon, action_dim)."""

    @abstractmethod
    def unload(self) -> None: ...

    @property
    @abstractmethod
    def action_horizon(self) -> int: ...

    @property
    @abstractmethod
    def action_dim(self) -> int: ...

    @property
    @abstractmethod
    def min_vram_mb(self) -> int: ...
```

**Concrete adapters:**

| Adapter | Model | VRAM | Action Horizon | Inference Hz | Confidence |
|---------|-------|------|---------------|-------------|------------|
| `OpenPiAdapter` | pi0-FAST / pi0.5 | 12-24GB | 16-25 | 3-5 Hz | HIGH -- OpenPI has WebSocket server, well-documented |
| `SmolVlaAdapter` | SmolVLA-450M | 3-5GB | Configurable | 5-10 Hz | HIGH -- LeRobot native, 450M params, runs on consumer GPU |
| `DummyVlaAdapter` | Fake sinusoidal | 0 | 16 | 10 Hz | HIGH -- for testing without GPU |

**OpenPI adapter approach -- two options:**

Option A (recommended): **Embed OpenPI client, run server externally.** OpenPI provides a WebSocket inference server (`serve_policy.py`) and a lightweight client (`openpi-client`). The adapter starts the server as a subprocess or connects to an already-running server.

Option B: **Direct model loading.** Import OpenPI's model code directly into the adapter. More complex, tighter coupling to OpenPI's internal API.

**Recommendation: Option A.** OpenPI is designed as a client-server architecture. The VLA inference node embeds the `openpi-client` WebSocket client. The server process is managed separately (started by Dora dataflow or by a setup script). This keeps the inference node thin and avoids importing heavyweight ML frameworks into the Dora operator.

**SmolVLA adapter approach:** Direct loading via LeRobot's Python API (`SmolVLAPolicy.from_pretrained()`). SmolVLA is 450M parameters, lightweight enough to load directly in-process. The LeRobot integration is native.

### 2.3 Camera Frame Caching Strategy

The inference node receives camera frames at 30Hz but only runs inference at 5Hz. It must cache the latest frame per camera.

```python
class FrameCache:
    """Thread-safe latest-only cache for camera frames."""
    def __init__(self):
        self._frames: Dict[str, bytes] = {}  # camera_name -> JPEG bytes
        self._lock = threading.Lock()

    def update(self, camera_name: str, jpeg_bytes: bytes):
        with self._lock:
            self._frames[camera_name] = jpeg_bytes

    def get_all(self) -> Dict[str, bytes]:
        with self._lock:
            return dict(self._frames)
```

Same pattern as control_node's existing `camera_frames` dict.

---

## 3. Control Mode Muxing

This is the central architectural decision. The system needs to switch between:
- **Teleop mode:** Leader arms drive followers (current behavior)
- **Policy mode:** VLA model drives followers
- **DAgger mode:** (Future) Blended control with intervention

### 3.1 Where Does the Mux Live?

**Option A: Mux in control_node.py** (RECOMMENDED)
Control_node already bridges IPC commands and Dora outputs. It receives `set_control_mode` from GUI and routes accordingly.

**Option B: Mux in teleop_controller.py**
Teleop_controller already handles enable/disable. Could add a mode that forwards external actions instead of leader positions.

**Option C: New mux_node.py**
Dedicated node that sits between action sources and follower nodes.

**Recommendation: Option A (control_node as mux).**

Rationale:
1. **control_node already handles all IPC commands.** Adding `set_control_mode` follows the established pattern.
2. **control_node already receives `command` (teleop action) as input.** Adding `policy_action` (VLA action) as another input is natural.
3. **No modification to teleop_controller needed.** It keeps producing commands regardless of whether anyone consumes them.
4. **No modification to follower_node needed.** It consumes commands from the same source (control_node's new `muxed_command` output).
5. **Single point of truth for control state.** The GUI asks control_node "what mode are we in?" -- it already knows.

### 3.2 Mux Architecture in control_node

```
                                                    TELEOP MODE
leader_* --> teleop_controller --> command_combined ----\
                                                        \
                                                         +--> control_node --> muxed_command --> follower_left
                                                        /     (mux logic)                   --> follower_right
camera_* --> vla_inference_node --> policy_action ------/
                                                    POLICY MODE

                                                    control_node also:
                                                      --> muxed_command --> recorder (as action)
```

**Implementation in control_node:**

```python
class ControlMode(str, Enum):
    TELEOP = "teleop"
    POLICY = "policy"
    # DAGGER = "dagger"  # Future

# State
control_mode = ControlMode.TELEOP
latest_teleop_command = None   # from teleop_controller/command_combined
latest_policy_action = None    # from vla_inference_node/policy_action
policy_action_queue = deque()  # action chunk buffer (FIFO)

# In the event loop, on each tick:
if control_mode == ControlMode.TELEOP:
    if latest_teleop_command is not None:
        node.send_output("muxed_command", latest_teleop_command)
elif control_mode == ControlMode.POLICY:
    action = policy_action_queue.popleft() if policy_action_queue else latest_policy_action
    if action is not None:
        node.send_output("muxed_command", action)
```

### 3.3 Dataflow YAML Changes

The key change: follower nodes and recorder consume `control/muxed_command` instead of `teleop_controller/command_*`.

**Before (teleop only):**
```yaml
follower_left:
  inputs:
    command: teleop_controller/command_left

recorder:
  inputs:
    command: teleop_controller/command_combined
```

**After (muxed):**
```yaml
control:
  inputs:
    # ... existing inputs ...
    teleop_command_left: teleop_controller/command_left
    teleop_command_right: teleop_controller/command_right
    teleop_command_combined: teleop_controller/command_combined
    policy_action: vla_inference/policy_action
    inference_status: vla_inference/inference_status
  outputs:
    - control
    - teleop_control
    - inference_control    # NEW: commands to VLA node
    - muxed_command_left   # NEW: muxed per-arm commands
    - muxed_command_right  # NEW: muxed per-arm commands
    - muxed_command        # NEW: muxed combined command (14-DOF)
    - gui_status

follower_left:
  inputs:
    command: control/muxed_command_left   # CHANGED: was teleop_controller/command_left

follower_right:
  inputs:
    command: control/muxed_command_right  # CHANGED: was teleop_controller/command_right

recorder:
  inputs:
    command: control/muxed_command        # CHANGED: was teleop_controller/command_combined
    follower_joints: teleop_controller/state_combined  # UNCHANGED: still from follower sensors

vla_inference:
  inputs:
    camera_wrist_left: camera_wrist_left/frame
    camera_wrist_right: camera_wrist_right/frame
    camera_env1: camera_env1/frame
    camera_env2: camera_env2/frame
    follower_state: teleop_controller/state_combined
    inference_control: control/inference_control
    tick: dora/timer/millis/200
  outputs:
    - policy_action
    - inference_status
```

### 3.4 Backward Compatibility

**Critical:** The muxed dataflow MUST also work for pure teleop (when no VLA node is present or loaded). This is achieved by:

1. **Default mode is TELEOP.** On startup, control_node passes teleop commands through.
2. **VLA node absence is tolerated.** If `policy_action` input never fires, that is fine -- control_node just never has policy actions to mux.
3. **Separate YAML files.** `teleop_recording_bimanual.yaml` remains unchanged for pure data collection. `eval_bimanual.yaml` is a new YAML that adds the VLA node and rewires through the mux.

Alternatively, a single YAML with the VLA node present but idle (no model loaded) works since the VLA node in disabled mode simply never publishes actions.

### 3.5 Action Chunk to 60Hz Command Expansion

VLA models output action chunks (e.g., 16 actions at 5Hz = 3.2s of actions). The follower nodes expect commands at 60Hz. The mux in control_node must expand chunks to 60Hz.

**Expansion strategy:**

```python
class ActionChunkPlayer:
    """Expands VLA action chunks to 60Hz commands."""

    def __init__(self, control_rate_hz: int = 60):
        self.control_rate_hz = control_rate_hz
        self._queue: deque = deque()
        self._last_action: Optional[np.ndarray] = None

    def load_chunk(self, chunk: np.ndarray):
        """Load a new action chunk [horizon, action_dim]."""
        # Each chunk action covers (1/inference_hz) seconds
        # At 5Hz inference, each action covers 200ms = 12 ticks at 60Hz
        # Simplest: repeat each action for (control_rate / inference_rate) ticks
        steps_per_action = self.control_rate_hz // 5  # 12
        for action in chunk:
            for _ in range(steps_per_action):
                self._queue.append(action)

    def next_action(self) -> Optional[np.ndarray]:
        """Get the next 60Hz action. Returns None if queue empty."""
        if self._queue:
            self._last_action = self._queue.popleft()
            return self._last_action
        return self._last_action  # Hold last action if queue exhausted
```

**Alternative: Linear interpolation between chunk actions.** More sophisticated but may not be worth the complexity for v1.1. Hold-last is sufficient for initial evaluation.

---

## 4. IPC Protocol Extensions

### 4.1 New Message Types

All new commands require the control lease (added to `LEASE_REQUIRED_TYPES`).

**Client -> Server (requests):**

```python
# --- VLA Model Management ---
{"v":1, "id":"...", "type":"load_model", "ts":...,
 "model_type": "openpi",                    # openpi | smolvla | dummy
 "checkpoint_path": "/models/pi0-fast/",    # local path or S3 key
 "config": {},                               # model-specific config
 "task_instruction": "Pick up the red cup"} # natural language instruction

{"v":1, "id":"...", "type":"unload_model", "ts":...}

# --- Inference Control ---
{"v":1, "id":"...", "type":"start_inference", "ts":...}
{"v":1, "id":"...", "type":"stop_inference", "ts":...}

# --- Control Mode ---
{"v":1, "id":"...", "type":"set_control_mode", "ts":...,
 "mode": "teleop"}    # teleop | policy

# --- Eval Trials ---
{"v":1, "id":"...", "type":"start_trial", "ts":...,
 "trial_index": 3}

{"v":1, "id":"...", "type":"end_trial", "ts":...,
 "result": "success",        # success | failure | partial | error
 "notes": "Clean grasp",
 "rubric_scores": {           # Optional rubric scoring
   "success": true,
   "smoothness": 4,           # 1-5 scale
   "speed": 3,
   "custom_criteria": {...}   # Client-defined rubric dimensions
 }}
```

**Server -> Client (broadcasts):**

```python
# --- VLA Status (1Hz when model loaded) ---
{"v":1, "id":null, "type":"vla_status", "ts":...,
 "model_loaded": true,
 "model_type": "openpi",
 "model_name": "pi0-fast-v1",
 "inference_active": true,
 "inference_hz": 5.2,
 "gpu_utilization_pct": 78.5,
 "gpu_vram_used_mb": 8192,
 "gpu_vram_total_mb": 24576,
 "action_queue_depth": 12}    # How many actions buffered

# --- Eval Status (during active trial) ---
{"v":1, "id":null, "type":"eval_status", "ts":...,
 "control_mode": "policy",
 "trial_index": 5,
 "total_trials": 20,
 "successes": 3,
 "failures": 2,
 "current_trial_active": true,
 "current_trial_duration_secs": 12.5}
```

### 4.2 Integration with Existing Lease Management

VLA commands join the existing lease gate:

```python
LEASE_REQUIRED_TYPES = {
    # Existing
    "enable_teleop",
    "emergency_stop",
    "start_recording",
    "stop_recording",
    "discard_recording",
    # NEW: VLA commands
    "load_model",
    "unload_model",
    "start_inference",
    "stop_inference",
    "set_control_mode",
    "start_trial",
    "end_trial",
}
```

### 4.3 Command Flow Through control_node

```python
# In control_node.py command handler loop:

elif cmd_type == "load_model":
    inference_cmd = {
        "type": "load",
        "model_type": cmd.get("model_type"),
        "checkpoint_path": cmd.get("checkpoint_path"),
        "config": cmd.get("config", {}),
        "task_instruction": cmd.get("task_instruction", ""),
    }
    node.send_output("inference_control", pa.array([inference_cmd]), {})
    server.send_to_client(client_sock, make_envelope(
        "ack", request_id=request_id, command=cmd_type, success=True, error=None,
    ))

elif cmd_type == "set_control_mode":
    new_mode = cmd.get("mode", "teleop")
    if new_mode == "policy" and not vla_model_loaded:
        server.send_to_client(client_sock, make_envelope(
            "error", request_id=request_id,
            code="MODEL_NOT_LOADED",
            message="Cannot switch to policy mode without a loaded model",
        ))
    else:
        control_mode = ControlMode(new_mode)
        # If switching to teleop, disable inference
        if control_mode == ControlMode.TELEOP:
            node.send_output("inference_control", pa.array([{"type": "stop"}]), {})
        server.send_to_client(client_sock, make_envelope(
            "ack", request_id=request_id, command=cmd_type, success=True, error=None,
        ))

elif cmd_type == "start_trial":
    # Start trial = start recording + set control mode to policy + start inference
    # This is a compound operation
    trial_index = cmd.get("trial_index", 0)
    # ... (detailed in section 6)
```

### 4.4 State Broadcast Extension

The existing status broadcast (every 200ms) is extended:

```python
# Existing status payload:
status = {
    "recording": {...},
    "teleop": {...},
    "available_cameras": [...],
    "bimanual": True,
    "arms": [...],
    "timestamp_ns": ...,
}

# Extended with VLA fields (only present when VLA node is in the dataflow):
status["vla"] = {
    "model_loaded": vla_model_loaded,
    "model_type": vla_model_type,
    "inference_active": vla_inference_active,
    "inference_hz": vla_inference_hz,
    "action_queue_depth": len(policy_action_queue),
}
status["eval"] = {
    "control_mode": control_mode.value,
    "trial_active": trial_active,
    "trial_index": current_trial_index,
    "total_trials": target_trials,
    "successes": trial_successes,
    "failures": trial_failures,
}
```

---

## 5. Model Checkpoint Lifecycle

### 5.1 Checkpoint Delivery Flow

```
Manager Dashboard                    API                   MinIO                  Station
     |                                |                      |                       |
     |  POST /models (register)       |                      |                       |
     |------------------------------->|                       |                       |
     |                                |                      |                       |
     |  Upload checkpoint to MinIO    |                      |                       |
     |------------------------------------------------->     |                       |
     |  (or: model.checkpoint_path = "hf://lerobot/smolvla_base")                    |
     |                                |                      |                       |
     |  Assign model_eval collection  |                      |                       |
     |------------------------------->|                       |                       |
     |                                |                      |                       |
     |                                |  Station fetches      |                       |
     |                                |  collection           |                       |
     |                                |<----------------------------------------------|
     |                                |                      |                       |
     |                                |                      |  Download checkpoint  |
     |                                |                      |<----------------------|
     |                                |                      |  (S3 GetObject)       |
     |                                |                      |                       |
     |                                |                      |  OR: huggingface_hub  |
     |                                |                      |  .download()          |
     |                                |                      |                       |
     |                                |                      |  load_model IPC cmd   |
     |                                |                      |<----> Dora VLA node   |
```

### 5.2 Checkpoint Storage Strategy

**Two delivery paths:**

| Path | When | How | Storage |
|------|------|-----|---------|
| **MinIO upload** | Client uploads custom checkpoint | S3 multipart to `s3://teleop-models/{model_id}/` | MinIO bucket |
| **HuggingFace Hub** | Public/shared model | `checkpoint_path = "hf://org/repo"` | HF cache on station |

**Station-side download on demand:**

When the operator selects a model_eval collection, the station:
1. Reads `model_id` from the collection's task
2. Fetches model metadata from API (`GET /api/v1/models/{model_id}`)
3. Checks if checkpoint exists locally (cache dir: `~/.cache/teleop-models/{model_id}/`)
4. If not cached: downloads from MinIO or HF Hub
5. Sends `load_model` IPC command with local path

**Why download-on-demand (not pre-push):**
- Stations have limited disk space
- Models are large (500MB - 20GB)
- Only download what is needed for assigned collections
- Cache persists across sessions (no re-download)

### 5.3 Model Record in API

The existing `Model` SQLAlchemy model already has the right fields:

```python
class Model(Base):
    id: str           # UUID
    name: str         # "pi0-fast-v1"
    version: str      # "1.0.0"
    checkpoint_path: str  # "s3://teleop-models/{id}/" or "hf://lerobot/smolvla_base"
    model_type: str   # "openpi" | "smolvla" | "xvla"
    config: dict      # Model-specific config (JSON)
    min_vram_mb: int  # Minimum VRAM for inference
    created_by: str   # User who registered the model
```

**Additions needed:**
- `checkpoint_size_bytes: int` -- for download progress estimation
- `status: str` -- "pending_upload" | "ready" | "archived"
- Consider: `framework_version: str` -- e.g., "openpi==0.2.0"

### 5.4 S3 Bucket Layout for Models

```
s3://teleop-models/
  {model_id}/
    checkpoint/           # Model weights
      model.safetensors   # or pytorch_model.bin
      config.json
      tokenizer/
    metadata.json         # Model card, training info
```

---

## 6. Eval Trial Lifecycle

### 6.1 Trial State Machine

```
                    start_trial
    IDLE ---------------------------------> TRIAL_ACTIVE
     ^                                          |
     |                                          | end_trial(success/failure/partial/error)
     |                                          |
     +------------------------------------------+
                    (reset)

During TRIAL_ACTIVE:
  - Recording is active (parquet + video)
  - Inference is running (policy_action flowing)
  - Control mode is POLICY
  - Timer counting trial duration
  - Operator watches and judges
```

### 6.2 Trial as Compound Operation

`start_trial` is NOT a simple command -- it orchestrates multiple subsystems:

```
start_trial(trial_index=3):
  1. Verify model is loaded (else error: MODEL_NOT_LOADED)
  2. Verify not already in a trial (else error: INVALID_STATE)
  3. Set control_mode = POLICY
  4. Start recording (same as start_recording, but with trial metadata)
  5. Start inference (if not already running)
  6. Begin trial timer
  7. Broadcast eval_status

end_trial(result="success", notes="...", rubric_scores={...}):
  1. Stop inference
  2. Set control_mode = TELEOP
  3. Stop recording (finalize episode)
  4. Record trial result + rubric scores
  5. Report to API: POST /trials with episode_id, result, metrics, rubric_scores
  6. Broadcast eval_status (updated counts)
```

### 6.3 Rubric Scoring Architecture

Eval trials support two types of scoring:

**Standard rubric dimensions** (always available):
- `success`: bool -- did the robot complete the task?
- `smoothness`: 1-5 -- how smooth was the motion?
- `speed`: 1-5 -- how fast was task completion?

**Client-defined rubric dimensions** (configured per task):
- Stored in `task.eval_criteria` JSONB field
- Example: `{"grasp_quality": {"type": "scale", "min": 1, "max": 5, "description": "Quality of grasp"}, "object_damage": {"type": "bool", "description": "Was the object damaged?"}}`
- Station UI dynamically renders rubric form from eval_criteria schema

**Trial result structure:**
```python
# In Trial model
metrics = {
    "standard": {
        "success": True,
        "smoothness": 4,
        "speed": 3,
    },
    "custom": {
        "grasp_quality": 5,
        "object_damage": False,
    },
    "inference": {
        "avg_hz": 5.1,
        "total_steps": 312,
        "avg_action_queue_depth": 8.2,
    },
}
```

### 6.4 Recording During Eval

**Yes, eval trials MUST record episodes.** This provides:
1. Video evidence for client review (was the "success" actually successful?)
2. Parquet data for analysis (action trajectories, timing)
3. Potential training data (successful autonomous episodes)

**Metadata distinguishing eval from data collection:**
- `episode.source = "eval"` (vs "teleop" for data collection) -- new field needed
- `episode.model_id` FK -- which model produced the actions
- `episode.trial_id` FK -- link to trial record
- The trial record itself has `result`, `rubric_scores`, `intervention_count`

**Implementation:** Recorder_node does not change. It records whatever flows through `follower_joints` and `command`. The only change is that `start_recording` includes additional metadata fields:

```python
# Extended start_recording for eval:
{"type": "start_recording",
 "dataset_path": "eval_pi0fast_pick_cup",
 "task": "Pick up the red cup",
 "episode_index": 3,
 "cameras": ["wrist_left", "wrist_right", "env1", "env2"],
 "source": "eval",          # NEW: distinguishes from teleop
 "model_id": "uuid",        # NEW: which model
 "trial_index": 3}          # NEW: trial number
```

---

## 7. GPU Detection

### 7.1 Station-Side GPU Detection

**In Tauri (Rust):**

```rust
// gpu_detect.rs
pub struct GpuInfo {
    pub available: bool,
    pub name: String,           // "NVIDIA RTX 4090"
    pub vram_total_mb: u32,     // 24576
    pub vram_free_mb: u32,      // 20480
    pub driver_version: String, // "535.183.01"
    pub cuda_version: String,   // "12.2"
}

pub fn detect_gpu() -> Option<GpuInfo> {
    // Parse nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version
    // --format=csv,noheader,nounits
}

pub fn capability_tier(gpu: &Option<GpuInfo>) -> CapabilityTier {
    match gpu {
        None => CapabilityTier::NoGpu,
        Some(g) if g.vram_total_mb < 6000 => CapabilityTier::Insufficient,
        Some(g) if g.vram_total_mb < 12000 => CapabilityTier::SmolVlaOnly,
        Some(g) if g.vram_total_mb < 24000 => CapabilityTier::Standard,
        Some(_) => CapabilityTier::Full,
    }
}
```

| Tier | VRAM | Models | UI Behavior |
|------|------|--------|-------------|
| NoGpu | 0 | None | Eval features hidden |
| Insufficient | <6GB | DummyVLA only (testing) | Eval features hidden, debug option to use dummy |
| SmolVlaOnly | 6-12GB | SmolVLA | Show eval, filter model list |
| Standard | 12-24GB | SmolVLA + OpenPI | Show all |
| Full | 24GB+ | All models | Show all |

**In Dora (vla_inference_node.py):**

```python
def check_gpu():
    """Check GPU availability and return info."""
    try:
        import torch
        if torch.cuda.is_available():
            return {
                "available": True,
                "name": torch.cuda.get_device_name(0),
                "vram_total_mb": torch.cuda.get_device_properties(0).total_mem // (1024*1024),
                "vram_free_mb": (torch.cuda.get_device_properties(0).total_mem - torch.cuda.memory_allocated(0)) // (1024*1024),
            }
    except ImportError:
        pass
    return {"available": False}
```

### 7.2 GPU Info in Heartbeat

Station heartbeat already has a `gpu_status` field in the design. This gets populated:

```python
heartbeat = {
    "gpu_status": {
        "available": True,
        "name": "NVIDIA RTX 4090",
        "vram_total_mb": 24576,
        "vram_used_mb": 8192,
        "utilization_pct": 45.0,
    }
}
```

Dashboard uses this to show which stations can run which models.

---

## 8. Component Inventory: New vs Modified

### 8.1 New Components

| Component | Path | Purpose | Complexity |
|-----------|------|---------|------------|
| `vla_inference_node.py` | `dora/operators/python/` | VLA model loading + inference | HIGH |
| `adapters/` | `dora/operators/python/adapters/` | Model adapter implementations | MEDIUM per adapter |
| `adapters/base.py` | | Abstract VLAAdapter class | LOW |
| `adapters/dummy.py` | | Sinusoidal fake actions | LOW |
| `adapters/openpi.py` | | OpenPI WebSocket client adapter | MEDIUM |
| `adapters/smolvla.py` | | SmolVLA direct loading adapter | MEDIUM |
| `gpu_detect.rs` | `station/src-tauri/src/` | nvidia-smi parsing, capability tiers | LOW |
| `eval_bimanual.yaml` | `dora/dataflows/` | Dataflow with VLA node + mux wiring | LOW |
| `test_vla.yaml` | `dora/dataflows/` | Test dataflow with dummy VLA | LOW |
| Station eval UI components | `station/src/components/eval/` | Model selector, trial controls, rubric form | MEDIUM |
| Dashboard model pages | `dashboard/src/...` | Model registry, trial results, analytics | MEDIUM |

### 8.2 Modified Components

| Component | Path | Changes | Risk |
|-----------|------|---------|------|
| `control_node.py` | `dora/operators/python/` | Add mux logic, VLA IPC commands, eval state, action chunk player | **HIGH** -- core of the system |
| `ipc_protocol.rs` | `station/src-tauri/src/` | Add VLA message types (IpcMessage enum variants) | LOW -- additive |
| `ipc_client.rs` | `station/src-tauri/src/` | Handle new broadcast types (vla_status, eval_status) | LOW -- additive |
| `commands.rs` | `station/src-tauri/src/` | Add load_model, start_inference, set_control_mode, start/end_trial commands | MEDIUM |
| `doraStore.ts` | `station/src/stores/` | Add VLA state slice (model, inference, eval, rubric) | MEDIUM |
| `state.rs` | `station/src-tauri/src/` | Add GPU info, VLA status to AppState | LOW |
| API `models.py` router | `api/routers/` | Add checkpoint upload, status field | LOW |
| API `trials.py` router | `api/routers/` | Add rubric_scores to trial create/update | LOW |
| API `Model` model | `api/models/task.py` | Add status, checkpoint_size_bytes fields | LOW |
| API `Episode` model | `api/models/episode.py` | Add source, model_id, trial_id fields | LOW |
| `types.py` | `dora/schemas/` | Add VLA action, inference status schemas | LOW |

### 8.3 Unchanged Components

| Component | Why Unchanged |
|-----------|---------------|
| `teleop_controller.py` | Keeps producing commands regardless of control mode. Mux is in control_node. |
| `recorder_node.py` | Records whatever flows through its inputs. No VLA awareness needed. |
| `follower_node.py` | Consumes commands from whoever sends them. |
| `leader_node.py` | Reads leader arm positions. Unaffected by VLA. |
| `camera_node.py` | Captures frames. New consumer (VLA node) does not change it. |
| `s3_pusher.rs` | Uploads whatever the recorder produces. No VLA awareness needed. |

---

## 9. Data Flow Diagrams

### 9.1 Teleop Mode (Unchanged from v1)

```
leader_left ----\                    /---> follower_left
leader_right ----+--> teleop_ctrl --+--> control_node --+--> follower_right
                                    |    (passthrough)  +--> recorder
                                    +--> status
cameras -----> control_node (preview)
          \--> recorder (video)
```

### 9.2 Policy Mode (VLA Evaluation)

```
leader_left ----\                    /--> (ignored by mux)
leader_right ----+--> teleop_ctrl --+
                                    +--> status --> control_node

cameras -----> vla_inference ---> policy_action --> control_node --+--> follower_left
          |                                        (mux: policy)  +--> follower_right
          \--> control_node (preview)                             +--> recorder
          \--> recorder (video)

follower sensors --> teleop_ctrl/state_combined --> vla_inference (proprioception)
                                                --> recorder (observation.state)
```

### 9.3 Eval Trial Composite Flow

```
Operator clicks "Start Trial #3":
  Station UI -> Tauri command (start_trial)
    -> IPC (start_trial, trial_index=3)
      -> control_node:
        1. mode = POLICY
        2. send start_recording to recorder
        3. send start to vla_inference
        4. trial_active = True, trial_timer starts
        5. broadcast eval_status

Policy runs, operator watches cameras:
  vla_inference -> policy_action -> control_node (mux) -> followers + recorder
  cameras -> control_node (preview to UI) + recorder (video)

Operator judges "Success" with rubric scores:
  Station UI -> Tauri command (end_trial, result=success, rubric_scores={...})
    -> IPC (end_trial)
      -> control_node:
        1. send stop to vla_inference
        2. mode = TELEOP
        3. send stop_recording to recorder
        4. trial_active = False
        5. POST trial to API with result + rubric_scores + episode_id
        6. broadcast eval_status (updated counts)
```

---

## 10. Suggested Build Order

Priority: maximize early testability. Each phase produces something runnable.

### Phase 1: VLA Inference Node + Dummy Adapter (Weeks 1-2)

**Deliverables:**
- `vla_inference_node.py` with `DummyVlaAdapter` (sinusoidal actions, no GPU)
- `adapters/base.py` (abstract interface)
- `adapters/dummy.py` (generates smooth sinusoidal action chunks)
- `test_vla.yaml` (full dataflow with dummy VLA node)
- Basic `inference_control` handling in control_node (load/unload/start/stop)

**Why first:** This proves the dataflow wiring works without any ML dependencies. The dummy adapter generates deterministic action sequences that are easy to debug. You can verify the mux, action chunk expansion, and recording all work correctly before touching real models.

**Test:** `dora start test_vla.yaml` + connect Tauri app, load dummy model, see followers move with sinusoidal pattern.

### Phase 2: Control Mode Mux in control_node (Week 2)

**Deliverables:**
- Mux logic in control_node (teleop/policy mode switching)
- `muxed_command_left`, `muxed_command_right`, `muxed_command` outputs
- `set_control_mode` IPC command
- `ActionChunkPlayer` for 5Hz-to-60Hz expansion
- Updated eval dataflow YAML

**Why second:** The mux is the riskiest component. It modifies the hot path (60Hz control loop). Must be tested thoroughly with dummy actions before real VLA models are involved.

**Test:** Switch between teleop and policy modes. Verify followers track leader in teleop, track dummy VLA in policy. Verify recording captures correct data in both modes.

### Phase 3: IPC Protocol Extensions + Station UI (Week 3)

**Deliverables:**
- All new IPC message types in control_node (load_model, unload_model, start/stop_inference, start/end_trial)
- `ipc_protocol.rs` updated with new message variants
- Tauri commands for VLA operations
- Station eval UI: model selector dropdown, trial controls (start/end), result buttons (success/failure), rubric scoring form
- `doraStore.ts` extended with VLA state slice

**Why third:** Once the dummy adapter and mux work, the UI integration is straightforward. The station can be tested end-to-end with dummy models.

**Test:** Full eval workflow with dummy model through the Tauri UI.

### Phase 4: GPU Detection + Model Checkpoint Delivery (Week 3-4)

**Deliverables:**
- `gpu_detect.rs` with nvidia-smi parsing
- Capability tiers gating UI features
- Model download logic (MinIO S3 GetObject + HuggingFace Hub)
- Model cache directory management
- GPU info in heartbeat

**Why fourth:** GPU detection is important but not blocking. The dummy adapter works without GPU. Checkpoint delivery is independent of the inference logic.

**Test:** On a machine with GPU: detect correctly, show capability tier. On a machine without GPU: hide eval features. Download a small test checkpoint from MinIO.

### Phase 5: Real VLA Adapters -- SmolVLA, then OpenPI (Weeks 4-5)

**Deliverables:**
- `adapters/smolvla.py` -- direct LeRobot loading, in-process inference
- `adapters/openpi.py` -- WebSocket client to OpenPI server
- Model-specific observation preprocessing (image resize, normalization)
- Action denormalization (model output to robot joint commands)

**Why fifth:** Real adapters are the last piece. They depend on all infrastructure being in place (mux, IPC, checkpoint delivery, GPU detection). SmolVLA first because it is simpler (direct loading, smaller model). OpenPI second because it requires managing an external server process.

**Test:** Load SmolVLA on a GPU station. Run inference. Verify action commands reach followers. Record eval trial.

### Phase 6: API + Dashboard Integration (Week 5-6)

**Deliverables:**
- API model endpoints: upload checkpoint, update status
- API trial endpoints: rubric scores, eval analytics aggregation
- API episode extensions: source, model_id, trial_id
- Dashboard model registry page
- Dashboard trial management page
- Dashboard eval analytics (success rates, rubric breakdowns per model)

**Why last:** Dashboard is consumption of data that the station produces. Can be built in parallel with Phase 5 once the API schema is finalized.

**Test:** Full end-to-end: register model on dashboard, assign eval collection, operator runs trials on station, results appear on dashboard with rubric breakdowns.

---

## 11. Anti-Patterns to Avoid

### Anti-Pattern 1: Modifying teleop_controller for muxing

**What:** Adding policy action handling to teleop_controller.py.
**Why bad:** teleop_controller's job is mapping leader to follower. Mixing in policy actions violates single responsibility. It would need to know about model state, which it should not.
**Instead:** Keep teleop_controller pure. Mux in control_node where all state already converges.

### Anti-Pattern 2: Running VLA inference in control_node

**What:** Loading the ML model inside control_node.py.
**Why bad:** control_node is the IPC bridge. ML inference is slow (100-300ms), would block the 60Hz event loop, camera frame broadcasting, and IPC command handling.
**Instead:** Separate vla_inference_node running in its own process (Dora node isolation). Communicates via Arrow channels.

### Anti-Pattern 3: Synchronous model loading

**What:** `load_model` IPC command blocks until model is loaded (could take 30-60 seconds for large models).
**Why bad:** IPC client has a 5-second response timeout. Model loading takes much longer.
**Instead:** `load_model` returns ack immediately. Model loading happens asynchronously in vla_inference_node. Status broadcast reports loading progress. UI shows loading spinner based on `vla_status.model_loaded`.

### Anti-Pattern 4: Sending raw images over IPC socket

**What:** Forwarding camera JPEG bytes from control_node to vla_inference_node via IPC.
**Why bad:** Camera frames are already flowing through Dora Arrow channels. The IPC socket is for GUI<->Dora communication, not inter-node communication.
**Instead:** VLA inference node subscribes directly to camera node outputs in the Dora dataflow YAML. Zero-copy Arrow transfer.

### Anti-Pattern 5: Action normalization in control_node

**What:** Putting model-specific action denormalization (converting normalized model outputs to joint angles) in control_node.
**Why bad:** Different models have different action spaces, normalization schemes, and coordinate frames. control_node should not know about any of this.
**Instead:** Each VLAAdapter is responsible for outputting actions in the robot's native joint space. The adapter handles all normalization/denormalization internally.

### Anti-Pattern 6: Single YAML for all modes

**What:** One dataflow YAML that includes VLA node, DAgger controller, uncertainty estimator, and all possible nodes.
**Why bad:** Unused nodes still consume resources. Adds complexity to every dataflow. Makes debugging harder.
**Instead:** Separate YAMLs per mode: `teleop_recording_bimanual.yaml` (data collection), `eval_bimanual.yaml` (VLA eval), `dagger_bimanual.yaml` (future DAgger). Share common node definitions via YAML anchors or Jinja2 templates (Phase 7).

---

## 12. Scalability Considerations

| Concern | Current (v1.1) | Future |
|---------|----------------|--------|
| Model count | 1 model loaded at a time per station | Sufficient -- stations run one task at a time |
| Inference latency | 100-300ms per chunk | Acceptable -- VLA is 5Hz by design |
| GPU memory | One model per GPU | Could support model sharding for larger models |
| Checkpoint storage | MinIO bucket | Could add CDN/caching layer for fleet-wide distribution |
| Trial throughput | Sequential (one trial at a time) | Sufficient -- operator is the bottleneck |
| Action queue | In-memory deque | Sufficient -- at most 25 actions buffered |

---

## 13. Risk Assessment

| Risk | Severity | Likelihood | Mitigation |
|------|----------|------------|------------|
| control_node mux introduces latency in 60Hz loop | HIGH | MEDIUM | Benchmark mux overhead. Keep mux logic < 1ms. Action chunk player is O(1) deque pop. |
| VLA actions cause unsafe robot motion | HIGH | MEDIUM | E-stop always available. Velocity/torque limits in follower_node (existing). Action magnitude clipping in mux. |
| OpenPI server process management | MEDIUM | HIGH | Start server as subprocess with health check. Fall back to error if server unreachable. |
| Model loading timeout | LOW | HIGH | Async loading with progress. UI shows loading state. Cancel support. |
| Action space mismatch (model vs robot) | HIGH | MEDIUM | Adapter validates action_dim matches robot DOF on load. Reject mismatched models. |
| Existing teleop dataflow breaks | HIGH | LOW | Separate YAML files. Teleop YAML is unchanged. Only eval YAML has mux wiring. |

---

## 14. Sources

- OpenPI remote inference architecture: [github.com/Physical-Intelligence/openpi/docs/remote_inference.md](https://github.com/Physical-Intelligence/openpi/blob/main/docs/remote_inference.md)
- SmolVLA architecture and integration: [huggingface.co/blog/smolvla](https://huggingface.co/blog/smolvla)
- OpenPI repository: [github.com/Physical-Intelligence/openpi](https://github.com/Physical-Intelligence/openpi)
- Dora-rs framework: [github.com/dora-rs/dora](https://github.com/dora-rs/dora)
- VLA inference requirements: [exxactcorp.com/blog/vla-models-powers-robotics](https://www.exxactcorp.com/blog/deep-learning/vision-language-action-vla-models-powers-robotics)
- Codebase: All Dora operators, IPC protocol, dataflow YAMLs, API models, Tauri commands verified by direct file reading
- PLATFORM_DESIGN.md Phase 5 specification: verified and cross-referenced
