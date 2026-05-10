---
phase: 02a-station-core-shell
plan: 03
subsystem: ipc
tags: [rust, tokio, unix-socket, ipc, serde, tauri]
dependency_graph:
  requires: []
  provides: [ipc-protocol-types, ipc-client, app-state, tauri-commands-basic]
  affects: [02a-04, 02a-05, 02a-06, 02a-07]
tech_stack:
  added: [tokio, bytes, uuid, thiserror, sysinfo, parking_lot, tokio-util, log]
  patterns: [length-prefixed-json-inbound, newline-delimited-json-outbound, oneshot-correlation, exponential-backoff, cancellation-token, mpsc-command-channel]
key_files:
  created:
    - station/src-tauri/src/ipc_protocol.rs
    - station/src-tauri/src/error.rs
    - station/src-tauri/src/ipc_client.rs
    - station/src-tauri/src/state.rs
  modified:
    - station/src-tauri/Cargo.toml
    - station/src-tauri/src/lib.rs
decisions:
  - "IpcMessage uses serde(tag = \"type\") discriminated union matching all 18 Python message types"
  - "OutgoingMessage is a separate enum (not shared with IpcMessage) for type-safe outbound-only messages"
  - "ErrorResponse.code is String (not enum) to handle unknown error codes gracefully from the server"
  - "Pending request timeout is 5 seconds with no retry (caller decides retry policy)"
  - "Auto-reconnect sends acquire_lease immediately after reconnecting to restore lease state"
metrics:
  duration: 6min
  completed: 2026-02-06
---

# Phase 2a Plan 03: Rust IPC Client Summary

Dual-format Unix socket IPC client connecting Tauri station app to Dora dataflow with auto-reconnect, request correlation, and shared state management.

## What Was Done

### Task 1: Protocol Types and Error Types
- Added 8 new Cargo dependencies: tokio (full), bytes, uuid, thiserror, sysinfo, parking_lot, tokio-util, log
- Created `ipc_protocol.rs` with all 18 serde message types matching the Python IPC protocol exactly:
  - 9 request types (AcquireLease through EnableRobotForwarding)
  - 4 response types (LeaseGranted, LeaseDenied, Ack, Error)
  - 5 broadcast types (LeaseChanged, LeaseReleased, Status, CameraFrames, RobotFrame)
- Created `OutgoingMessage` enum with convenience constructors and `to_wire_bytes()` for newline-delimited JSON serialization
- Created `error.rs` with `IpcError` (thiserror) for IPC errors and `CommandError` (serde::Serialize) for Tauri command errors

### Task 2: IPC Client, State Management, and Tauri Integration
- Created `ipc_client.rs` with the full async IPC client:
  - **Dual wire format**: length-prefixed JSON (4-byte BE u32 + payload) for inbound, newline-delimited JSON for outbound
  - **Connection lifecycle**: wait for Connect command -> connect -> acquire lease -> enter read/write loop
  - **tokio::select! loop**: multiplexes socket reads, command channel receives, and cancellation
  - **Request/response correlation**: HashMap<String, oneshot::Sender> keyed by UUID message ID
  - **Auto-reconnect**: exponential backoff starting at 1s, doubling to 30s cap, resets on successful connection
  - **Message dispatch**: StatusBroadcast updates AppState and emits dora:status, CameraFramesBroadcast updates frame buffer and emits lightweight dora:camera_update (no payload), lease messages update lease state
- Created `state.rs` with `AppState`:
  - `std::sync::Mutex<StatusState>` for connection/lease/recording/teleop status
  - `parking_lot::RwLock<HashMap<String, CameraFrameItem>>` for camera frame buffer
  - `std::sync::Mutex<Option<mpsc::Sender<IpcCommand>>>` for command dispatch
  - `IpcCommand` enum: Send (with oneshot response), Connect, Disconnect
- Updated `lib.rs`:
  - Registered all 4 modules (error, ipc_protocol, ipc_client, state)
  - Removed demo `greet` command
  - Setup hook: creates AppState, mpsc channel, CancellationToken, spawns IPC client task
  - Registered 3 Tauri commands: get_dora_status, connect_dora, disconnect_dora

## Task Commits

| Task | Name | Commit | Key Files |
|------|------|--------|-----------|
| 1 | Add IPC protocol types and error types | 39e6941 | ipc_protocol.rs, error.rs, Cargo.toml |
| 2 | Implement IPC client with dual wire format | eb2183c | ipc_client.rs, state.rs, lib.rs |

## Decisions Made

1. **Separate OutgoingMessage enum**: Rather than reusing IpcMessage for both directions, OutgoingMessage provides type-safe constructors that guarantee required fields (id, ts, v) are always populated. IpcMessage handles deserialization with defaults for optional fields.

2. **ErrorResponse.code as String**: The Python protocol uses an ErrorCode enum, but using a String on the Rust side is more resilient -- unknown error codes from future server versions won't cause deserialization failures.

3. **5-second response timeout**: Pending requests expire after 5 seconds. The caller (Tauri command) receives an `IpcError::Timeout` and decides whether to retry. This prevents resource leaks from unanswered requests.

4. **Auto-reconnect acquires lease**: On reconnect, the client immediately sends an acquire_lease request to restore the previous session state. This is critical because the Dora control node treats a new connection as a new client.

5. **Pending request check before resolve**: Used a `has()` check before `resolve()` to avoid ownership issues with the IpcMessage enum, allowing unsolicited responses (broadcasts) to flow to the dispatch handler even if they have an `id` field.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Missing tauri::Emitter import**
- **Found during:** Task 2 cargo check
- **Issue:** Tauri v2 requires explicit `use tauri::Emitter;` trait import for `app_handle.emit()` calls
- **Fix:** Added `use tauri::Emitter;` to ipc_client.rs
- **Files modified:** station/src-tauri/src/ipc_client.rs
- **Commit:** eb2183c

**2. [Rule 1 - Bug] IpcMessage ownership in dispatch_message**
- **Found during:** Task 2 cargo check
- **Issue:** `pending.resolve()` takes ownership of `IpcMessage`, but fallthrough to broadcast handling needed the value. Rust ownership rules prevent using a moved value.
- **Fix:** Added `has()` method to PendingRequests to check existence before taking ownership. Changed broadcast match to take ownership (`match msg` instead of `match &msg`) to avoid unnecessary clones.
- **Files modified:** station/src-tauri/src/ipc_client.rs
- **Commit:** eb2183c

**3. [Rule 3 - Blocking] IpcError Clone not derived**
- **Found during:** Task 2 cargo check
- **Issue:** `e.clone()` called on IpcError but Clone was not derived. Rather than adding Clone (which would allow accidental cloning of errors), changed the code to construct a new error from the string message.
- **Fix:** Replaced `e.clone()` with `IpcError::SendFailed(err_msg.clone())` pattern
- **Files modified:** station/src-tauri/src/ipc_client.rs
- **Commit:** eb2183c

**4. [Rule 3 - Blocking] Removed unused bytes::BytesMut import**
- **Found during:** Task 2 cargo check
- **Issue:** BytesMut was imported but not used (read_exact uses raw slices instead)
- **Fix:** Removed the import
- **Files modified:** station/src-tauri/src/ipc_client.rs
- **Commit:** eb2183c

## Next Phase Readiness

Plans 04-07 depend on this IPC client:
- **02a-04**: Will add full Tauri command handlers that use `IpcCommand::Send` with the oneshot response pattern
- **02a-05**: Camera streaming will use the camera_frames RwLock and the dora:camera_update event
- **02a-06**: Recording controls will send start/stop/discard via the IPC command channel
- **02a-07**: Teleop and emergency stop will use the same pattern

No blockers identified. The IPC client compiles and all public APIs are ready for consumption.

## Self-Check: PASSED
