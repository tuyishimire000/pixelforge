---
phase: 02a-station-core-shell
plan: 03
type: execute
wave: 1
depends_on: []
files_modified:
  - station/src-tauri/Cargo.toml
  - station/src-tauri/src/error.rs
  - station/src-tauri/src/ipc_protocol.rs
  - station/src-tauri/src/ipc_client.rs
  - station/src-tauri/src/state.rs
  - station/src-tauri/src/lib.rs
autonomous: true

must_haves:
  truths:
    - "Rust IPC client connects to a Unix socket with dual wire format (newline JSON out, length-prefixed JSON in)"
    - "Auto-reconnect works with exponential backoff from 1s to 30s cap"
    - "Request/response correlation uses HashMap of oneshot channels keyed by message ID"
    - "Camera frames are cached in a latest-frame buffer with parking_lot::RwLock"
    - "Status broadcasts update AppState which can be read by Tauri commands"
  artifacts:
    - path: "station/src-tauri/src/ipc_protocol.rs"
      provides: "Serde types matching all 18 Python IPC message types"
      contains: "IpcMessage"
    - path: "station/src-tauri/src/ipc_client.rs"
      provides: "Async IPC client with connect, read loop, write, reconnect logic"
      contains: "connect_and_run"
    - path: "station/src-tauri/src/state.rs"
      provides: "AppState struct with Mutex for status and RwLock for camera frames"
      contains: "AppState"
    - path: "station/src-tauri/src/error.rs"
      provides: "thiserror error types for IPC and command errors"
      contains: "IpcError"
  key_links:
    - from: "station/src-tauri/src/ipc_client.rs"
      to: "station/src-tauri/src/ipc_protocol.rs"
      via: "serde deserialization of incoming messages"
      pattern: "serde_json::from"
    - from: "station/src-tauri/src/ipc_client.rs"
      to: "station/src-tauri/src/state.rs"
      via: "updates AppState on status/camera broadcasts"
      pattern: "app_state"
    - from: "station/src-tauri/src/lib.rs"
      to: "station/src-tauri/src/ipc_client.rs"
      via: "spawns IPC client task in setup hook"
      pattern: "tokio::spawn"
---

<objective>
Build the Rust IPC client that connects to a running Dora dataflow via Unix socket, implements dual wire format (newline-delimited JSON outbound, length-prefixed JSON inbound), auto-reconnects with exponential backoff, and maintains request/response correlation for command dispatch.

Purpose: This is the data backbone of the station app. Every feature (cameras, teleop, recording) depends on IPC messages flowing between the Tauri app and the Dora dataflow.
Output: Complete Rust IPC client module with protocol types, state management, error handling, and connection lifecycle.
</objective>

<execution_context>
@/home/mateoclean/.claude/get-shit-done/workflows/execute-plan.md
@/home/mateoclean/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@.planning/PROJECT.md
@.planning/ROADMAP.md
@.planning/phases/02a-station-core-shell/02a-RESEARCH.md

@teleop_ipc/ipc_protocol.py
@teleop_ipc/ipc_protocol.schema.json
@station/src-tauri/Cargo.toml
@station/src-tauri/src/lib.rs
@station/src-tauri/src/main.rs
@.planning/codebase/ARCHITECTURE.md
</context>

<tasks>

<task type="auto">
  <name>Task 1: Add Rust dependencies and create protocol types + error types</name>
  <files>
    station/src-tauri/Cargo.toml
    station/src-tauri/src/ipc_protocol.rs
    station/src-tauri/src/error.rs
  </files>
  <action>
    1. Update `station/src-tauri/Cargo.toml` dependencies:
       ```toml
       [dependencies]
       tauri = { version = "2", features = [] }
       tauri-plugin-opener = "2"
       serde = { version = "1", features = ["derive"] }
       serde_json = "1"
       tokio = { version = "1", features = ["full"] }
       bytes = "1"
       uuid = { version = "1", features = ["v4", "serde"] }
       thiserror = "2"
       sysinfo = "0.33"
       parking_lot = "0.12"
       tokio-util = { version = "0.7", features = ["rt"] }
       log = "0.4"
       ```

    2. Create `station/src-tauri/src/ipc_protocol.rs` with serde types matching ALL 18 Python IPC message types from `teleop_ipc/ipc_protocol.py`:

       **Base fields:** All messages have `v: u32`, `id: Option<String>`, `ts: i64`, `type` (as serde tag)

       **Requests (client sends these as newline-delimited JSON):**
       - AcquireLeaseRequest: client_name: Option<String>
       - ReleaseLeaseRequest
       - EnableTeleopRequest: enable: bool
       - EmergencyStopRequest
       - StartRecordingRequest: dataset_path: String, task: String, cameras: Vec<String>, episode_index: u32
       - StopRecordingRequest
       - DiscardRecordingRequest
       - GetStatusRequest
       - EnableRobotForwardingRequest: enable: bool

       **Responses (server sends these as length-prefixed JSON):**
       - LeaseGrantedResponse: lease_id: String, ttl_secs: u32
       - LeaseDeniedResponse: current_holder: Option<String>, reason: String
       - AckResponse: command: String, success: bool, error: Option<String>
       - ErrorResponse: code: String, message: String

       **Broadcasts (server sends these as length-prefixed JSON):**
       - LeaseChangedBroadcast: lease_id: String, holder: Option<String>
       - LeaseReleasedBroadcast: reason: String
       - StatusBroadcast: recording: RecordingInfo, teleop: TeleopInfo, timestamp_ns: i64
       - CameraFramesBroadcast: frames: Vec<CameraFrameItem>
       - RobotFrameBroadcast: state: Option<RobotStateInfo>, action: Option<RobotActionInfo>

       **Nested types:**
       - RecordingInfo: state, is_recording, episode_index, dataset_path, frame_count, duration_secs, memory_mb, state_count, action_count, encoding_progress
       - TeleopInfo: enabled, leader_connected, follower_connected, tracking_error
       - CameraFrameItem: camera, image, width, height, fps
       - RobotStateInfo: timestamp_ns, position, velocity, effort (all Vec<f64>)
       - RobotActionInfo: timestamp_ns, position (Vec<f64>)

       Use `#[serde(tag = "type")]` on the IpcMessage enum for discriminated union deserialization. Use `#[serde(rename_all = "snake_case")]` on the enum variants. Provide a helper to construct request messages with auto-generated UUID id and current timestamp.

       Also create an `OutgoingMessage` enum or struct for the request types that serializes as newline-delimited JSON (these go FROM client TO server).

    3. Create `station/src-tauri/src/error.rs`:
       - Define `IpcError` enum with thiserror:
         - `ConnectionFailed(String)` -- socket connection error
         - `SendFailed(String)` -- write to socket failed
         - `RecvFailed(String)` -- read from socket failed
         - `ParseError(String)` -- JSON parse error
         - `Timeout` -- response timeout
         - `NotConnected` -- operation attempted while disconnected
         - `LeaseNotHeld` -- tried to execute a lease-required command without lease
       - Implement `Into<String>` for IpcError so it can be returned from Tauri commands (Tauri commands need error types that are serializable or convertible to String).
       - Also define `CommandError` that wraps IpcError and implements `serde::Serialize` for use as Tauri command error type. Use the pattern: `impl From<IpcError> for CommandError`.

    IMPORTANT:
    - Use `#[serde(default)]` on optional fields to handle missing fields gracefully
    - CameraFrameItem.image is a base64 data URI string (e.g., "data:image/jpeg;base64,...") -- keep it as String, NOT bytes
    - The discriminant field is "type" in JSON (use `#[serde(tag = "type")]`)
    - Request message IDs should use `uuid::Uuid::new_v4().to_string()`
    - Timestamps: `std::time::SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_millis() as i64`
  </action>
  <verify>
    - `cd station/src-tauri && cargo check` compiles without errors
    - `grep "IpcMessage" station/src-tauri/src/ipc_protocol.rs` confirms enum exists
    - `grep "IpcError" station/src-tauri/src/error.rs` confirms error type exists
    - Count of enum variants in IpcMessage matches 18 message types
  </verify>
  <done>
    All 18 IPC message types defined as Rust serde types matching the Python protocol. Error types defined with thiserror. Cargo dependencies updated for tokio, bytes, uuid, sysinfo, parking_lot, tokio-util. Project compiles.
  </done>
</task>

<task type="auto">
  <name>Task 2: Implement IPC client with dual wire format, auto-reconnect, and state management</name>
  <files>
    station/src-tauri/src/ipc_client.rs
    station/src-tauri/src/state.rs
    station/src-tauri/src/lib.rs
  </files>
  <action>
    1. Create `station/src-tauri/src/state.rs`:
       - `AppState` struct containing:
         a. `status: std::sync::Mutex<StatusState>` where StatusState holds:
            - connection_status: String (disconnected/connecting/connected/reconnecting)
            - reconnect_attempt: u32
            - lease: LeaseState { held: bool, lease_id: Option<String>, holder: Option<String> }
            - recording: RecordingInfo (from ipc_protocol)
            - teleop: TeleopInfo (from ipc_protocol)
         b. `camera_frames: parking_lot::RwLock<HashMap<String, CameraFrameItem>>` -- latest frame per camera, using parking_lot::RwLock because camera reads are far more frequent than writes
         c. `ipc_tx: std::sync::Mutex<Option<tokio::sync::mpsc::Sender<IpcCommand>>>` -- channel to send commands to the IPC task
       - `IpcCommand` enum: `Send(OutgoingMessage, tokio::sync::oneshot::Sender<Result<IpcMessage, IpcError>>)`, `Connect(String)`, `Disconnect`
       - AppState methods: `new()`, `update_from_status(StatusBroadcast)`, `update_camera_frames(Vec<CameraFrameItem>)`, `update_lease(...)`, `set_connection_status(...)`, `get_status_snapshot() -> StatusSnapshot` (for Tauri commands to read)

    2. Create `station/src-tauri/src/ipc_client.rs`:
       The IPC client runs as a single tokio task that owns the Unix socket connection.

       **Wire format (CRITICAL):**
       - **Outbound (client -> server):** Newline-delimited JSON. Serialize message to JSON, append `\n`, write to socket.
       - **Inbound (server -> client):** Length-prefixed JSON. Read 4 bytes as big-endian u32 length, then read that many bytes, parse as JSON.

       **Connection lifecycle:**
       ```
       pub async fn run_ipc_client(
           app_handle: tauri::AppHandle,
           app_state: Arc<AppState>,
           mut cmd_rx: tokio::sync::mpsc::Receiver<IpcCommand>,
           cancel: tokio_util::sync::CancellationToken,
       )
       ```

       The function runs a loop:
       a. Wait for a `Connect(socket_path)` command on cmd_rx
       b. On connect: set status to "connecting", attempt `tokio::net::UnixStream::connect(path)`
       c. On success: set status to "connected", send AcquireLeaseRequest, enter the read/write loop
       d. Read loop uses `tokio::select!` over:
          - Reading next length-prefixed frame from socket (incoming messages)
          - Receiving next IpcCommand from cmd_rx (outgoing commands)
          - cancel.cancelled() (clean shutdown)
       e. On incoming message: parse as IpcMessage, then dispatch:
          - StatusBroadcast: update app_state.status, emit "dora:status" event via app_handle
          - CameraFramesBroadcast: update app_state.camera_frames, emit "dora:camera_update" event (no payload, just notification)
          - LeaseGrantedResponse: update lease state in app_state
          - LeaseDeniedResponse: update lease state
          - LeaseChangedBroadcast: update lease state
          - LeaseReleasedBroadcast: clear lease state
          - AckResponse / ErrorResponse: resolve the pending oneshot channel (see correlation below)
          - RobotFrameBroadcast: ignore for now (Phase 3 will use this)
       f. On IpcCommand::Send: serialize the OutgoingMessage as JSON + newline, write to socket, store the oneshot sender in a `HashMap<String, oneshot::Sender>` keyed by message ID for correlation
       g. On IpcCommand::Disconnect: close socket, set status to "disconnected", break loop

       **Request/response correlation:**
       - When sending a request, generate a UUID id, store `(id, oneshot::Sender)` in a pending HashMap
       - When receiving a response with an `id` field, look up the pending sender and resolve it
       - Add a timeout (5 seconds) -- if no response comes, resolve with IpcError::Timeout

       **Auto-reconnect:**
       - On socket read/write error or unexpected disconnect:
         - Set status to "reconnecting"
         - Enter backoff loop: sleep 1s, 2s, 4s, 8s, 16s, 30s (cap at 30s)
         - On each attempt: try connect, if success set status to "connected" and re-acquire lease
         - On cancel: exit cleanly
         - Emit connection status changes via "dora:status" event

       **Key implementation details:**
       - Length-prefixed read: Use `bytes::BytesMut` for buffered reading. Read exactly 4 bytes (big-endian u32), then read exactly that many bytes.
       - Newline-delimited write: `serde_json::to_string(&msg)` + "\n", write_all to socket.
       - The "dora:camera_update" event should have NO payload (empty). The frontend pulls actual frames via invoke(). This is the pull-based pattern from research.
       - The "dora:status" event carries a serialized DoraStatusPayload so the frontend can update the doraStore.
       - Use `log::info!`, `log::warn!`, `log::error!` for connection lifecycle logging.

    3. Update `station/src-tauri/src/lib.rs`:
       - Add `mod error; mod ipc_protocol; mod ipc_client; mod state;`
       - Remove the demo `greet` command
       - In the `run()` function:
         a. Create `AppState::new()` wrapped in `Arc`
         b. Create an `mpsc::channel::<IpcCommand>(32)` for sending commands to the IPC client
         c. Store the sender in AppState
         d. Create a CancellationToken
         e. Use `.manage(app_state.clone())` to make AppState available to Tauri commands
         f. Use `.setup(|app| { ... })` hook to spawn the IPC client tokio task
         g. Register placeholder commands for now: `get_dora_status`, `connect_dora`, `disconnect_dora`. These will be fleshed out in Plans 04-07. For now they can return basic data from AppState.
         h. The `get_dora_status` command reads the current StatusSnapshot from AppState and returns it as JSON.
         i. The `connect_dora` command sends `IpcCommand::Connect(socket_path)` to the IPC task channel.
         j. The `disconnect_dora` command sends `IpcCommand::Disconnect`.
       - Keep the `tauri_plugin_opener::init()` plugin

    CRITICAL:
    - Do NOT block the async runtime with synchronous locks. Use `std::sync::Mutex` (not tokio::sync::Mutex) for AppState because lock durations are microseconds (just copying data).
    - parking_lot::RwLock for camera_frames because reads vastly outnumber writes.
    - The IPC client task is the ONLY owner of the Unix socket. All commands go through the mpsc channel.
    - The camera_update event has NO payload to avoid 30-50ms Channel::send blocking.
  </action>
  <verify>
    - `cd station/src-tauri && cargo check` compiles without errors
    - `grep "connect_and_run\|run_ipc_client" station/src-tauri/src/ipc_client.rs` confirms main function exists
    - `grep "AppState" station/src-tauri/src/state.rs` confirms state struct exists
    - `grep "mod ipc_client" station/src-tauri/src/lib.rs` confirms module registered
    - `grep "connect_dora\|get_dora_status" station/src-tauri/src/lib.rs` confirms commands registered
    - `cargo check` in src-tauri directory succeeds
  </verify>
  <done>
    Rust IPC client implemented with: Unix socket connection, dual wire format (newline JSON out, length-prefixed JSON in), auto-reconnect with exponential backoff (1s to 30s cap), request/response correlation via HashMap of oneshot channels, camera frame caching in parking_lot::RwLock, status updates via std::sync::Mutex, CancellationToken for clean shutdown. Basic Tauri commands registered for connect/disconnect/status. Project compiles.
  </done>
</task>

</tasks>

<verification>
1. `cd station/src-tauri && cargo check` compiles without errors
2. All 18 IPC message types have corresponding Rust serde types
3. ipc_client.rs implements dual wire format (newline out, length-prefixed in)
4. Auto-reconnect with exponential backoff (1s start, 30s cap)
5. Request/response correlation via HashMap<String, oneshot::Sender>
6. AppState uses parking_lot::RwLock for camera frames, std::sync::Mutex for status
7. lib.rs spawns IPC client in setup hook and registers basic commands
</verification>

<success_criteria>
- `cargo check` passes with zero errors
- 18 serde message types matching Python IPC protocol
- Dual wire format: newline-delimited JSON (outbound), length-prefixed JSON (inbound)
- Exponential backoff: 1s, 2s, 4s, 8s, 16s, 30s cap
- oneshot channel correlation for request/response
- parking_lot::RwLock for camera frame buffer
- CancellationToken for clean shutdown
- Basic connect/disconnect/status commands registered
</success_criteria>

<output>
After completion, create `.planning/phases/02a-station-core-shell/02a-03-SUMMARY.md`
</output>
