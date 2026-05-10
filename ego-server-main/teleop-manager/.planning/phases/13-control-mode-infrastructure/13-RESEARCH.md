# Phase 13: Control Mode Infrastructure - Research

**Researched:** 2026-02-13
**Domain:** Robot control mux, action chunk replay, VLA adapter pattern, IPC protocol extension
**Confidence:** HIGH

## Summary

This phase adds control mode switching (teleop vs policy) to the existing control_node, an action chunk player that expands 5Hz VLA output to 60Hz follower commands, E-stop propagation across both control sources, and a DummyVla adapter for testing without a real model or GPU.

The codebase is well-structured for this change. The control_node already acts as the IPC bridge between the station UI and the Dora dataflow. The teleop_controller already handles enable/disable and emergency_stop commands. The key architectural insight is that the mux logic belongs in the teleop_controller (which already generates the `command` output consumed by the follower_node), not in a new node. The control_node routes commands to the teleop_controller, and the teleop_controller decides whether to source actions from the leader arm or from a policy action queue.

The action chunk player is a simple queue-based component inside the teleop_controller. When a VLA inference node sends an action chunk (N joint positions at 5Hz), the player holds one action per 60Hz tick (12 ticks per action at 60Hz/5Hz) until the next chunk arrives. If the queue runs dry, the last action is held indefinitely (hold-last strategy), which is the safest and simplest approach for this phase.

**Primary recommendation:** Implement the mux as a state variable inside teleop_controller, add a new `policy_actions` Dora input, and extend the IPC protocol with `set_control_mode` and `control_mode_changed` messages. DummyVla is a new standalone Dora operator node.

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- Auto-switch on trial lifecycle: starting a trial switches to policy, ending/e-stopping switches back to teleop
- Manual toggle also available via UI button + keyboard shortcut for non-trial use
- Visual feedback: persistent mode badge in station header ("TELEOP" / "POLICY") plus brief color flash/banner on transition
- Instant switch -- no confirmation dialog when entering policy mode
- Mode toggle button disabled (grayed out with tooltip) when no model is loaded
- Mode toggle locked to policy during an active trial -- only E-stop and End Trial available
- E-stop in policy mode: freeze in place immediately, then relax servos after short delay (1-2s) so operator can manually reposition
- After E-stop release: always return to teleop mode -- operator must explicitly re-enter policy mode
- E-stop during a trial: trial ends immediately with distinct `e_stopped` result (separate from success/failure/partial) for analytics differentiation
- Policy mode has configurable velocity/torque limits per model (in model config) as an extra safety layer beyond E-stop
- Trials are fully autonomous -- policy drives the follower, leader arm is idle/gravity-comp
- Operator's only actions during a trial: watch camera feeds, E-stop if dangerous, End Trial when done
- No mid-trial takeover or manual intervention in this phase
- DummyVla visible in UI as a selectable test model with a "Test" badge
- DummyVla produces sinusoidal motion on all joints -- predictable, visually verifiable
- DummyVla runs on CPU only, loads instantly -- no GPU required

### Claude's Discretion
- Exact keyboard shortcut for mode toggle
- Badge colors and flash animation timing
- Sinusoidal frequency and amplitude parameters for DummyVla
- Servo relax delay duration after E-stop
- Action chunk player interpolation details (hold-last vs other strategies)

### Deferred Ideas (OUT OF SCOPE)
- Leader arm active tracking (mirroring follower) -- needed for DAgger intervention, not for autonomous eval trials
- Force threshold detection for auto-takeover -- needed for DAgger, not for hands-off trials
- Mid-trial intervention mode -- separate from pure eval; allows operator to take over and correct, logging interventions
- DAgger workflow -- full intervention + data collection during policy execution, separate milestone
</user_constraints>

## Standard Stack

This phase does not introduce new external libraries. It extends existing components with internal logic.

### Core (existing, modified)
| Component | Location | Purpose | Modification |
|-----------|----------|---------|-------------|
| control_node.py | `dora/operators/python/control_node.py` | IPC bridge, GUI commands | Add `set_control_mode` command, broadcast `control_mode_changed`, relay mode to teleop_controller |
| teleop_controller.py | `dora/operators/python/teleop_controller.py` | 60Hz control loop | Add mux logic: teleop vs policy source selection, action chunk player, velocity limits |
| ipc_protocol.py | `teleop_ipc/ipc_protocol.py` | Pydantic IPC schema | Add new message types for mode switching |
| ipc_protocol.rs | `station/src-tauri/src/ipc_protocol.rs` | Rust IPC types | Mirror new message types |
| doraStore.ts | `station/src/stores/doraStore.ts` | Frontend state | Add controlMode, modelLoaded state |

### New (created)
| Component | Location | Purpose |
|-----------|----------|---------|
| dummy_vla_node.py | `dora/operators/python/dummy_vla_node.py` | DummyVla adapter: generates sinusoidal action chunks at 5Hz |
| action_chunk_player.py | `dora/operators/python/action_chunk_player.py` or inline in teleop_controller | Queue + hold-last replay |
| ControlModeBadge | `station/src/components/control-mode-badge.tsx` | Visual mode indicator |

### Supporting (no changes needed)
| Component | Purpose | Why Unchanged |
|-----------|---------|--------------|
| follower_node.py | Executes commands at 60Hz | Receives `command` output from teleop_controller regardless of source |
| leader_node.py | Reads leader arm state | Continues publishing; teleop_controller just ignores it in policy mode |
| dummy_robot.py | Simulates robot for testing | Unchanged; works with any command source |

## Architecture Patterns

### Current Data Flow (Teleop Only)
```
leader_node → teleop_controller → command → follower_node
                    ↑                            ↑
              teleop_control              reads joint_state
              (from control_node)
```

### New Data Flow (Teleop + Policy Mux)
```
leader_node ────────┐
                    ↓
              teleop_controller ──→ command ──→ follower_node
                    ↑      ↑
         teleop_control    policy_actions
         (control_node)    (dummy_vla_node or vla_inference_node)
```

### Recommended Project Structure Changes
```
dora/operators/python/
├── control_node.py          # Modified: new IPC commands
├── teleop_controller.py     # Modified: mux logic + action chunk player
├── dummy_vla_node.py        # NEW: test VLA adapter
├── follower_node.py         # Unchanged
├── leader_node.py           # Unchanged
└── ...

teleop_ipc/
├── ipc_protocol.py          # Modified: new message types
└── ipc_protocol.schema.json # Regenerated

station/src-tauri/src/
├── ipc_protocol.rs          # Modified: new message variants
├── ipc_client.rs            # Modified: dispatch new broadcasts
└── state.rs                 # Modified: control_mode field

station/src/
├── components/
│   ├── control-mode-badge.tsx  # NEW: mode indicator
│   └── e-stop-button.tsx       # Modified or unchanged (already works)
├── stores/
│   └── doraStore.ts            # Modified: controlMode state
└── hooks/
    └── useKeyboardShortcuts.ts # Modified: add mode toggle shortcut

dora/dataflows/
├── teleop_recording.yaml           # Modified: add dummy_vla_node (optional)
├── test_full_stack.yaml            # Modified: add dummy_vla_node
└── test_eval.yaml                  # NEW: eval-focused test dataflow
```

### Pattern 1: Control Mux in teleop_controller

**What:** The teleop_controller gains a `control_mode` state variable ("teleop" or "policy"). On each 60Hz tick, it checks the mode and sources the command from either leader arm data (teleop) or the action chunk player (policy).

**When to use:** Always. This is the core pattern for this phase.

**Why in teleop_controller, not a separate mux_node:** The teleop_controller already owns the `command` output that follower_node consumes. Adding a mux_node would mean re-routing all dataflow connections and adding latency. The decision "Control mux in control_node" from STATE.md refers to the control system broadly (not literally control_node.py) -- the mux logic lives where the command is generated.

**Example:**
```python
# In teleop_controller.py main loop, on tick:

if control_mode == "teleop":
    # Existing behavior: source from leader arm
    command = run_arm_control(arm, arm_joints, control_rate, ...)
elif control_mode == "policy":
    # New behavior: source from action chunk player
    command = action_chunk_player.get_next_action()
    if command is not None:
        # Apply velocity limits
        if velocity_limits is not None:
            command = apply_velocity_limits(command, last_command, velocity_limits, dt)

if command is not None:
    command_data = pa.array([{
        "timestamp_ns": timestamp_ns,
        "position": command.tolist(),
    }])
    node.send_output("command", command_data, {"timestamp": timestamp_ns})
```

### Pattern 2: Action Chunk Player (Queue + Hold-Last)

**What:** A simple FIFO queue that receives action chunks from the VLA node and dispenses one action per 60Hz tick. When the queue empties, it repeats the last action (hold-last).

**Why hold-last:** It is the safest strategy -- the robot holds its current position rather than interpolating or extrapolating (which could amplify errors). LeRobot's async inference docs confirm that queue exhaustion is a real concern. For this phase (DummyVla testing, not production inference), hold-last is optimal. RTC and temporal ensembling can be added later.

**Example:**
```python
import collections
import numpy as np

class ActionChunkPlayer:
    """Expands VLA action chunks (5Hz) to robot control rate (60Hz) via hold-last replay."""

    def __init__(self, control_hz: float = 60.0, inference_hz: float = 5.0):
        self.control_hz = control_hz
        self.inference_hz = inference_hz
        self.steps_per_action = int(control_hz / inference_hz)  # 12 at 60/5
        self._queue: collections.deque = collections.deque()
        self._current_action: np.ndarray | None = None
        self._steps_remaining: int = 0

    def enqueue_chunk(self, chunk: list[list[float]]):
        """Add an action chunk (list of N joint position arrays) to the queue."""
        for action in chunk:
            self._queue.append(np.array(action, dtype=np.float64))

    def get_next_action(self) -> np.ndarray | None:
        """Get the next action for the current 60Hz tick. Returns None if no actions ever received."""
        if self._steps_remaining <= 0:
            if self._queue:
                self._current_action = self._queue.popleft()
                self._steps_remaining = self.steps_per_action
            # If queue is empty, hold last action (steps_remaining stays 0)

        if self._current_action is not None:
            self._steps_remaining = max(0, self._steps_remaining - 1)
            return self._current_action.copy()

        return None

    def clear(self):
        """Clear the queue and reset state. Called on mode switch or e-stop."""
        self._queue.clear()
        self._current_action = None
        self._steps_remaining = 0

    @property
    def queue_depth(self) -> int:
        """Number of actions remaining in the queue."""
        return len(self._queue)

    @property
    def is_holding(self) -> bool:
        """True if we're repeating the last action because the queue is empty."""
        return len(self._queue) == 0 and self._steps_remaining <= 0 and self._current_action is not None
```

### Pattern 3: IPC Protocol Extension

**What:** New message types for mode switching and mode status.

**New IPC messages (client -> server):**
```json
{"type": "set_control_mode", "mode": "teleop|policy"}
```

**New IPC broadcasts (server -> all):**
```json
{"type": "control_mode_changed", "mode": "teleop|policy", "reason": "user|trial_start|trial_end|estop"}
```

**Status broadcast extension:**
```json
{
  "type": "status",
  "recording": {...},
  "teleop": {...},
  "control_mode": "teleop",
  "model_loaded": false,
  ...
}
```

**Implementation:** Add to `teleop_ipc/ipc_protocol.py` (Pydantic models), regenerate JSON schema, then mirror in `station/src-tauri/src/ipc_protocol.rs`.

### Pattern 4: DummyVla as Standalone Dora Node

**What:** A new Dora operator that publishes action chunks at 5Hz. It generates deterministic sinusoidal motion so the operator can visually verify the mux is working.

**Why a separate node (not inline):** Real VLA inference will be a separate node. DummyVla should have the same interface so the mux works identically with both.

**Dora output:** `action_chunk` -- an Arrow array containing a list of N joint position arrays.

**Example:**
```python
# dummy_vla_node.py
import math
import time
import os
import numpy as np
import pyarrow as pa
from dora import Node

def main():
    node = Node()

    num_joints = int(os.environ.get("VLA_NUM_JOINTS", "7"))
    chunk_size = int(os.environ.get("VLA_CHUNK_SIZE", "10"))  # 10 actions per chunk
    inference_hz = float(os.environ.get("VLA_INFERENCE_HZ", "5.0"))
    amplitude = float(os.environ.get("VLA_AMPLITUDE", "0.15"))  # radians
    frequency = float(os.environ.get("VLA_FREQUENCY", "0.3"))  # Hz

    start_time = time.monotonic()

    for event in node:
        if event["type"] == "STOP":
            break
        if event["type"] == "INPUT" and event["id"] == "tick":
            elapsed = time.monotonic() - start_time
            chunk = []
            for step in range(chunk_size):
                t = elapsed + step / inference_hz
                action = []
                for j in range(num_joints):
                    phase = j * 0.7
                    action.append(amplitude * math.sin(2 * math.pi * frequency * t + phase))
                chunk.append(action)

            chunk_data = pa.array([{
                "timestamp_ns": int(time.time() * 1e9),
                "actions": chunk,
                "chunk_size": chunk_size,
                "inference_hz": inference_hz,
            }])
            node.send_output("action_chunk", chunk_data, {})

if __name__ == "__main__":
    main()
```

### Pattern 5: E-stop Propagation in Policy Mode

**What:** E-stop must stop policy actions and return to teleop. The current e-stop path is: UI -> control_node -> teleop_controller (sets `enabled = False`). This already stops the follower from receiving new commands. For policy mode, the e-stop must additionally:

1. Clear the action chunk player queue
2. Switch control_mode back to "teleop"
3. Signal the VLA inference node to stop generating actions (optional for DummyVla)
4. After 1-2s delay, relax servos (stop sending position commands)

**Current e-stop flow (already works for teleop):**
```
UI (F1) -> commands.emergencyStop()
  -> IPC: {"type": "emergency_stop"}
  -> control_node: node.send_output("teleop_control", {"type": "emergency_stop"})
  -> teleop_controller: enabled = False, handle_disable(arm)
```

**Extended e-stop flow (policy mode):**
```
UI (F1) -> commands.emergencyStop()
  -> IPC: {"type": "emergency_stop"}
  -> control_node:
      1. node.send_output("teleop_control", {"type": "emergency_stop"})
      2. Set control_mode = "teleop"
      3. Broadcast control_mode_changed with reason "estop"
  -> teleop_controller:
      1. enabled = False
      2. action_chunk_player.clear()
      3. control_mode = "teleop"
      4. Schedule servo relax after delay
```

### Pattern 6: Velocity Limiting in Policy Mode

**What:** An optional safety layer that clamps the rate of change of commanded joint positions. Configured per-model in model config.

**Example:**
```python
def apply_velocity_limits(
    command: np.ndarray,
    last_command: np.ndarray,
    max_velocity: np.ndarray,  # rad/s per joint
    dt: float,  # 1/60 for 60Hz
) -> np.ndarray:
    """Clamp command to not exceed max_velocity from last_command."""
    max_delta = max_velocity * dt
    delta = command - last_command
    clamped_delta = np.clip(delta, -max_delta, max_delta)
    return last_command + clamped_delta
```

### Anti-Patterns to Avoid

- **Separate mux_node:** Adding a new Dora node between teleop_controller and follower_node adds latency (inter-process Dora message passing) to the 60Hz hot path. The mux belongs inside teleop_controller.

- **Dual command outputs:** Having teleop_controller output `teleop_command` and VLA node output `policy_command`, with follower_node choosing between them. This splits the safety logic and makes E-stop harder.

- **Interpolation in the action chunk player:** Linear or spline interpolation between action chunk boundaries introduces complexity and potential overshoots. Hold-last is the correct starting point. RTC/temporal ensembling comes in a later phase if needed.

- **Modifying follower_node.py for mode awareness:** The follower should remain a dumb executor. It receives commands and applies them. Mode logic belongs upstream.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Action chunk queue | Thread-safe custom queue | `collections.deque` (thread-safe for append/popleft in CPython) | CPython GIL makes deque operations atomic for single-producer/single-consumer |
| IPC message serialization | Ad-hoc JSON construction | Pydantic v2 models in `teleop_ipc/ipc_protocol.py` | Schema drift detection, golden schema CI test, type safety |
| Arrow serialization | Custom byte packing | `pa.array([dict])` pattern used everywhere | Consistent with existing codebase, Dora expects Arrow |
| Servo relax timer | `threading.Timer` | Simple timestamp check in main loop | The teleop_controller is single-threaded event loop; no need for threads |

## Common Pitfalls

### Pitfall 1: Mode Switch During Active Command
**What goes wrong:** If mode switches from teleop to policy mid-motion, the last teleop command and first policy action might be discontinuous, causing a jerk.
**Why it happens:** Teleop command follows leader arm position; policy action starts from its own trajectory.
**How to avoid:** On mode switch to policy, seed the action chunk player's initial state with the current follower position. The first policy action chunk should start from where the robot actually is.
**Warning signs:** Visible jerk on mode switch; large tracking error spike.

### Pitfall 2: E-stop Race Condition
**What goes wrong:** E-stop arrives while a policy action chunk is being processed. The chunk player dispatches one more action after e-stop.
**Why it happens:** Dora events are processed sequentially in the node's event loop. If the tick event fires before the teleop_control event, one more command goes out.
**How to avoid:** Process e-stop with highest priority in the event loop. Check an `estopped` flag before sending any command, not just before processing the tick. In the current architecture, events are sequential (no true race), but the teleop_control input should be checked before the tick action.
**Warning signs:** Robot moves one frame after e-stop button press.

### Pitfall 3: Action Chunk Format Mismatch
**What goes wrong:** DummyVla and real VLA node produce different Arrow schemas, causing deserialization failures in teleop_controller.
**Why it happens:** No shared schema definition for the action chunk format.
**How to avoid:** Define the action chunk Arrow schema in `dora/schemas/types.py` and use it in both DummyVla and the future VLA inference node. At minimum: `{"timestamp_ns": int64, "actions": list<list<float64>>, "chunk_size": int32, "inference_hz": float64}`.
**Warning signs:** `KeyError` or `TypeError` when parsing action chunks.

### Pitfall 4: DummyVla Amplitude Safety
**What goes wrong:** DummyVla sinusoidal amplitude exceeds safe joint range, damaging robot.
**Why it happens:** The amplitude parameter is tuned for simulation but tested on real hardware.
**How to avoid:** Default amplitude should be small (0.15 rad ~ 8.6 degrees). Real hardware testing should use even smaller values. The velocity limiter (Pattern 6) provides a second safety layer.
**Warning signs:** Robot hits joint limits or moves faster than expected.

### Pitfall 5: Status Broadcast Size Growth
**What goes wrong:** Adding `control_mode` and `model_loaded` to the status broadcast increases its size, and the 5Hz broadcast frequency means more data over the Unix socket.
**Why it happens:** Status broadcast already carries recording, teleop, and camera info.
**How to avoid:** Keep new fields small (strings and booleans). The current broadcast is already JSON-over-socket; a few extra fields are negligible.
**Warning signs:** Socket buffer pressure warnings in control_node logs.

### Pitfall 6: Bimanual Mode Interaction
**What goes wrong:** Policy mode works for single-arm but breaks for bimanual because the action chunk has 14 joints and the mux needs to handle both arms.
**Why it happens:** Bimanual support has separate `command_left` and `command_right` outputs plus `command_combined`.
**How to avoid:** The action chunk player should work with the combined DOF count (7 for single, 14 for bimanual). The mux dispatches to `command_left`/`command_right` by splitting the first 7 and last 7 joints, same as current teleop bimanual logic.
**Warning signs:** Index-out-of-bounds errors in bimanual policy mode.

## Code Examples

### Extending the IPC Protocol (Pydantic)
```python
# In teleop_ipc/ipc_protocol.py

class SetControlModeRequest(MessageBase):
    type: Literal["set_control_mode"] = "set_control_mode"
    mode: str  # "teleop" or "policy"

class ControlModeChangedBroadcast(MessageBase):
    type: Literal["control_mode_changed"] = "control_mode_changed"
    mode: str  # "teleop" or "policy"
    reason: str = ""  # "user", "trial_start", "trial_end", "estop"

# Add to StatusBroadcast:
class StatusBroadcast(MessageBase):
    type: Literal["status"] = "status"
    recording: RecordingInfo = Field(default_factory=RecordingInfo)
    teleop: TeleopInfo = Field(default_factory=TeleopInfo)
    control_mode: str = "teleop"  # NEW
    model_loaded: bool = False     # NEW
    timestamp_ns: int = 0

# Add to IpcMessage union and ALL_MESSAGE_TYPES / LEASE_REQUIRED_TYPES
```

### Extending the Rust IPC Types
```rust
// In station/src-tauri/src/ipc_protocol.rs

// Add to IpcMessage enum:
#[serde(rename = "set_control_mode")]
SetControlModeRequest {
    #[serde(default = "default_version")]
    v: u32,
    #[serde(default)]
    id: Option<String>,
    #[serde(default)]
    ts: i64,
    mode: String,
},

#[serde(rename = "control_mode_changed")]
ControlModeChangedBroadcast {
    #[serde(default = "default_version")]
    v: u32,
    #[serde(default)]
    id: Option<String>,
    #[serde(default)]
    ts: i64,
    mode: String,
    #[serde(default)]
    reason: String,
},

// Add to StatusBroadcast:
#[serde(rename = "status")]
StatusBroadcast {
    // ... existing fields ...
    #[serde(default)]
    control_mode: String,
    #[serde(default)]
    model_loaded: bool,
},

// Add to OutgoingMessage enum:
#[serde(rename = "set_control_mode")]
SetControlMode {
    v: u32,
    id: String,
    ts: i64,
    mode: String,
},
```

### Dataflow YAML for DummyVla Integration
```yaml
# Addition to test_full_stack.yaml (or new test_eval.yaml)

  # DummyVla - generates sinusoidal action chunks for testing
  - id: dummy_vla
    path: ../operators/python/dummy_vla_node.py
    inputs:
      tick: dora/timer/millis/200  # 5Hz
    outputs:
      - action_chunk
    env:
      VLA_NUM_JOINTS: "7"
      VLA_CHUNK_SIZE: "10"
      VLA_INFERENCE_HZ: "5.0"
      VLA_AMPLITUDE: "0.15"
      VLA_FREQUENCY: "0.3"

  # Modified teleop_controller - add policy_actions input
  - id: teleop_controller
    path: ../operators/python/teleop_controller.py
    inputs:
      tick: dora/timer/millis/16
      leader_joints: leader/joint_state
      leader_gripper: leader/gripper_state
      leader_buttons: leader/button_state
      follower_joints: follower/joint_state
      teleop_control: control/teleop_control
      policy_actions: dummy_vla/action_chunk   # NEW
    outputs:
      - command
      - status
    env:
      TELEOP_CONTROL_RATE: "60"
      TELEOP_ARM_JOINTS: "6"
      TELEOP_ENABLE_ON_START: "true"
```

### Frontend Mode Badge Component
```tsx
// station/src/components/control-mode-badge.tsx
// Uses Verlet design system (shadcn + tailwind)

interface ControlModeBadgeProps {
  mode: "teleop" | "policy";
  flash?: boolean;
}

export function ControlModeBadge({ mode, flash }: ControlModeBadgeProps) {
  const isTeleop = mode === "teleop";
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-md px-2.5 py-0.5 text-xs font-semibold tracking-wider uppercase transition-colors",
        isTeleop
          ? "bg-blue-500/15 text-blue-400 border border-blue-500/25"
          : "bg-amber-500/15 text-amber-400 border border-amber-500/25",
        flash && "animate-pulse"
      )}
    >
      {mode}
    </span>
  );
}
```

### Keyboard Shortcut for Mode Toggle
```typescript
// Recommendation: Ctrl+M for mode toggle
// Rationale:
// - Space: already taken (toggle recording)
// - Escape: already taken (discard recording)
// - Ctrl+E: already taken (toggle teleop)
// - F1: already taken (e-stop)
// - Ctrl+M: available, M for "mode", memorable
// In useKeyboardShortcuts.ts:
case e.ctrlKey && e.code === "KeyM": {
    e.preventDefault();
    useDoraStore.getState().toggleControlMode().catch((err) =>
        console.warn("Toggle control mode failed:", err)
    );
    break;
}
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Synchronous VLA inference (robot stops while model thinks) | Async inference with action chunk queue (LeRobot SmolVLA, 2025) | Mid-2025 | Eliminates idle frames, enables larger models |
| Single-step action prediction (1 action at a time) | Action chunking (N actions at a time) with RTC guidance | Late 2024-2025 | Smoother trajectories, better for high-latency models |
| Custom per-robot VLA integration | Adapter pattern (OpenPI env adapters, LeRobot policy configs) | 2025 | Standardized interface between VLA models and robot hardware |
| Separate mux node in ROS (twist_mux) | Inline mux in controller node | N/A (Dora vs ROS) | Lower latency, simpler dataflow graph |

**Relevant to this phase:** Hold-last replay is the correct starting point. LeRobot's RTC and temporal ensembling are more advanced techniques that apply to flow-matching policies (Pi0, SmolVLA) but are overkill for DummyVla testing. The action chunk player should be designed with a clean interface so RTC can be swapped in later.

## Discretion Recommendations

### Keyboard Shortcut: Ctrl+M
- `M` for "mode", easy to remember
- Consistent with existing Ctrl+letter pattern (Ctrl+E for teleop toggle)
- Will not conflict with browser/OS shortcuts in Tauri

### Badge Colors
- **Teleop mode:** Blue (trust, normal operation) -- `bg-blue-500/15 text-blue-400`
- **Policy mode:** Amber/Orange (caution, autonomous) -- `bg-amber-500/15 text-amber-400`
- Flash animation: 2-second CSS `animate-pulse` on transition, then steady

### DummyVla Parameters
- **Amplitude:** 0.15 rad (8.6 degrees) -- small enough for most robots, visible enough to verify
- **Frequency:** 0.3 Hz -- slow enough to watch, fast enough to not look frozen
- **Chunk size:** 10 actions (2 seconds of motion at 5Hz)

### Servo Relax Delay
- **1.5 seconds** after E-stop: long enough for operator to register the stop, short enough to quickly reposition
- Implementation: track `estop_timestamp` and stop sending commands after delay elapses

### Action Chunk Player Strategy
- **Hold-last** for this phase -- simplest, safest
- Queue depth monitoring: log warning when queue drops below 2 actions (potential stutter)
- Future: expose strategy as config for RTC/temporal ensembling swap

## Open Questions

1. **Action chunk Arrow schema consistency**
   - What we know: DummyVla needs to output action chunks that teleop_controller can parse. The format must work for both single-arm (7 joints) and bimanual (14 joints).
   - What's unclear: Whether to use `list<list<float64>>` (nested list) or a flat `list<float64>` with explicit chunk_size. Nested list is more natural but Arrow serialization of variable-length nested lists can be tricky with PyArrow.
   - Recommendation: Use `list<float64>` for each action in the chunk, passed as a list of records: `[{"position": [...], "step": 0}, {"position": [...], "step": 1}, ...]`. This matches the existing command schema pattern.

2. **`set_control_mode` vs `enable_teleop` overlap**
   - What we know: The existing `enable_teleop` command toggles teleop on/off. The new `set_control_mode` sets teleop vs policy.
   - What's unclear: Should `enable_teleop(false)` be equivalent to switching to policy mode? Or should they be independent?
   - Recommendation: Keep them independent. `enable_teleop` controls whether the robot is actively being controlled at all (safety kill). `set_control_mode` controls the source of commands. E-stop sets both to safe state.

3. **Trial lifecycle integration**
   - What we know: Starting a trial should auto-switch to policy mode. But the trial API/lifecycle is in a later phase.
   - What's unclear: Should this phase add trial-aware mode switching, or just the manual mode toggle?
   - Recommendation: This phase implements the manual toggle and the IPC protocol. The auto-switch on trial start/end is wired up when trials are implemented (Phase 14 or 15). The `reason` field in `control_mode_changed` broadcast supports this.

4. **Where to store "model loaded" state**
   - What we know: The mode toggle button should be disabled when no model is loaded.
   - What's unclear: In this phase, the only "model" is DummyVla which is a Dora node. There's no model loading concept yet.
   - Recommendation: Add `model_loaded` as a field in the status broadcast, initially hardcoded to `true` when the dataflow includes a VLA node (detected by receiving at least one action chunk). This is a pragmatic bridge until the model registry phase.

## Sources

### Primary (HIGH confidence)
- Codebase analysis: `dora/operators/python/control_node.py`, `teleop_controller.py`, `follower_node.py`
- Codebase analysis: `teleop_ipc/ipc_protocol.py`, `station/src-tauri/src/ipc_protocol.rs`
- Codebase analysis: `dora/dataflows/teleop_recording.yaml`, `test_full_stack.yaml`
- Codebase analysis: `station/src/stores/doraStore.ts`, `station/src/hooks/useKeyboardShortcuts.ts`
- Dora Python API: https://dora-rs.ai/dora/python-api.html

### Secondary (MEDIUM confidence)
- LeRobot async inference docs: https://huggingface.co/docs/lerobot/en/async -- action chunk player pattern, queue management
- LeRobot RTC docs: https://huggingface.co/docs/lerobot/rtc -- chunk transition guidance (for future reference, not this phase)
- OpenPI GitHub: https://github.com/Physical-Intelligence/openpi -- adapter pattern, client-server inference architecture

### Tertiary (LOW confidence)
- ROS twist_mux pattern: https://robofoundry.medium.com/controlling-a-robot-with-multiple-inputs-using-twist-mux-4535b8ed9559 -- priority-based mux concept (different framework, same pattern)

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH -- based on direct codebase analysis, all components are existing files
- Architecture (mux pattern): HIGH -- follows existing control_node/teleop_controller split, verified data flow
- Architecture (action chunk player): HIGH -- hold-last is well-understood, LeRobot docs confirm pattern
- IPC extension: HIGH -- follows established Pydantic + Rust mirror pattern with schema drift detection
- DummyVla: HIGH -- modeled on existing dummy_robot.py pattern
- Pitfalls: MEDIUM -- based on robotics domain knowledge and codebase analysis, not runtime-verified
- Velocity limits: MEDIUM -- standard robotics safety pattern, implementation details need per-robot tuning

**Research date:** 2026-02-13
**Valid until:** 2026-03-15 (stable -- this is internal architecture, not dependent on external library versions)
