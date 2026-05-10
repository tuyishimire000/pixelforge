---
phase: 02a-station-core-shell
plan: 02
type: execute
wave: 1
depends_on: []
files_modified:
  - station/src/stores/doraStore.ts
  - station/src/stores/cameraStore.ts
  - station/src/lib/tauri.ts
autonomous: true

must_haves:
  truths:
    - "Zustand stores exist with correct slices for connection, lease, recording, teleop, and cameras"
    - "doraStore and cameraStore are separate to prevent camera updates from re-rendering status components"
    - "Type-safe Tauri invoke wrappers exist for all planned Rust commands"
  artifacts:
    - path: "station/src/stores/doraStore.ts"
      provides: "Connection, lease, recording, teleop state with action methods"
      exports: ["useDoraStore"]
    - path: "station/src/stores/cameraStore.ts"
      provides: "Camera frame state at 15-30Hz, separate from doraStore"
      exports: ["useCameraStore"]
    - path: "station/src/lib/tauri.ts"
      provides: "Type-safe invoke wrappers and TypeScript types for IPC messages"
      exports: ["commands"]
  key_links:
    - from: "station/src/stores/doraStore.ts"
      to: "station/src/lib/tauri.ts"
      via: "import invoke wrappers for action methods"
      pattern: "import.*tauri"
    - from: "station/src/stores/doraStore.ts"
      to: "@tauri-apps/api/core"
      via: "invoke() calls in action methods"
      pattern: "invoke\\("
---

<objective>
Create the Zustand state architecture and type-safe Tauri command bridge for the station app. Two separate stores (doraStore at 5Hz for status, cameraStore at 15-30Hz for frames) prevent camera updates from triggering unnecessary re-renders of status components.

Purpose: Establish the data layer that all UI components will subscribe to. Without well-typed stores and command wrappers, every subsequent plan would need to define its own ad-hoc state management.
Output: Two Zustand stores and a type-safe Tauri invoke wrapper module.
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
</context>

<tasks>

<task type="auto">
  <name>Task 1: Create TypeScript types and Tauri invoke wrappers</name>
  <files>station/src/lib/tauri.ts</files>
  <action>
    Create `station/src/lib/tauri.ts` with:

    1. TypeScript types mirroring the Python IPC protocol (`teleop_ipc/ipc_protocol.py`). These types represent data that flows between Rust and the frontend:

       ```
       // Connection status (managed by Rust, pushed via events)
       ConnectionStatus = 'disconnected' | 'connecting' | 'connected' | 'reconnecting'

       // Recording info (from StatusBroadcast.recording)
       RecordingInfo {
         state: 'idle' | 'recording' | 'finalizing'
         is_recording: boolean
         episode_index: number
         dataset_path: string
         frame_count: number
         duration_secs: number
         memory_mb: number
         state_count: number
         action_count: number
         encoding_progress: number | null
       }

       // Teleop info (from StatusBroadcast.teleop)
       TeleopInfo {
         enabled: boolean
         leader_connected: boolean
         follower_connected: boolean
         tracking_error: number
       }

       // Lease info
       LeaseInfo {
         held: boolean
         lease_id: string | null
         holder: string | null
       }

       // Camera frame (from CameraFramesBroadcast.frames[])
       CameraFrame {
         camera: string
         image: string  // data:image/jpeg;base64,...
         width: number
         height: number
         fps: number
       }

       // Dora status event payload (Rust emits this via Tauri events)
       DoraStatusPayload {
         connection: ConnectionStatus
         reconnect_attempt: number
         lease: LeaseInfo
         recording: RecordingInfo
         teleop: TeleopInfo
       }

       // Disk status (from get_disk_usage command)
       DiskStatus {
         total_bytes: number
         available_bytes: number
         used_percent: number
         warning: boolean   // >= 90%
         critical: boolean  // >= 95%
       }

       // Start recording params
       StartRecordingParams {
         dataset_path: string
         task: string
         cameras: string[]
         episode_index?: number
       }
       ```

    2. Type-safe invoke wrappers using `@tauri-apps/api/core` invoke():

       ```
       commands = {
         // Connection
         connect: (socketPath: string) => invoke<void>('connect_dora', { socketPath }),
         disconnect: () => invoke<void>('disconnect_dora'),
         getStatus: () => invoke<DoraStatusPayload>('get_dora_status'),

         // Lease
         acquireLease: (clientName?: string) => invoke<void>('acquire_lease', { clientName }),
         releaseLease: () => invoke<void>('release_lease'),

         // Teleop
         enableTeleop: () => invoke<void>('enable_teleop'),
         disableTeleop: () => invoke<void>('disable_teleop'),
         emergencyStop: () => invoke<void>('emergency_stop'),

         // Recording
         startRecording: (params: StartRecordingParams) => invoke<void>('start_recording', params),
         stopRecording: () => invoke<void>('stop_recording'),
         discardRecording: () => invoke<void>('discard_recording'),

         // Camera
         getCameraFrames: () => invoke<CameraFrame[]>('get_camera_frames'),

         // System
         getDiskUsage: (recordingPath: string) => invoke<DiskStatus>('get_disk_usage', { recordingPath }),
       }
       ```

    3. Event name constants for Tauri events emitted by Rust:
       ```
       EVENTS = {
         DORA_STATUS: 'dora:status',
         CAMERA_UPDATE: 'dora:camera_update',
         CONNECTION_PROGRESS: 'dora:connection_progress',
       }
       ```

    All types should be exported. The invoke wrappers use the actual command names that will be registered in Rust's generate_handler![] macro (Plans 03-07).
  </action>
  <verify>
    - `bun run build` passes (TypeScript type-checks the file)
    - `grep "export" station/src/lib/tauri.ts` shows exported types and commands
    - File imports from `@tauri-apps/api/core`
  </verify>
  <done>
    Type-safe Tauri invoke wrappers exist for all planned Rust commands (connect, disconnect, lease, teleop, recording, camera, disk). TypeScript types mirror the Python IPC protocol. Event name constants defined.
  </done>
</task>

<task type="auto">
  <name>Task 2: Create doraStore and cameraStore with Zustand</name>
  <files>
    station/src/stores/doraStore.ts
    station/src/stores/cameraStore.ts
  </files>
  <action>
    1. Create `station/src/stores/doraStore.ts`:
       - Import types from `@/lib/tauri`
       - Import `commands` from `@/lib/tauri`
       - Define `DoraState` interface with:
         a. **Connection slice:** `connectionStatus: ConnectionStatus`, `reconnectAttempt: number`
         b. **Lease slice:** `leaseHeld: boolean`, `leaseId: string | null`, `leaseHolder: string | null`
         c. **Recording slice:** `isRecording: boolean`, `recordingState: 'idle' | 'recording' | 'finalizing'`, `frameCount: number`, `durationSecs: number`, `memoryMb: number`, `encodingProgress: number | null`, `episodeIndex: number`, `datasetPath: string`
         d. **Teleop slice:** `teleopEnabled: boolean`, `leaderConnected: boolean`, `followerConnected: boolean`, `trackingError: number`
         e. **Actions:**
            - `updateFromStatus(payload: DoraStatusPayload): void` -- bulk update from Rust status event
            - `connect(socketPath: string): Promise<void>` -- calls commands.connect
            - `disconnect(): Promise<void>` -- calls commands.disconnect
            - `acquireLease(clientName?: string): Promise<void>` -- calls commands.acquireLease
            - `releaseLease(): Promise<void>` -- calls commands.releaseLease
            - `toggleRecording(): Promise<void>` -- if recording, stop; if not, start with current params
            - `discardRecording(): Promise<void>` -- calls commands.discardRecording
            - `toggleTeleop(): Promise<void>` -- if enabled, disable; if not, enable
            - `emergencyStop(): Promise<void>` -- calls commands.emergencyStop. Wrap in try/catch so it works even during IPC degradation (log error but do not throw).

       - All initial state values should be sensible defaults (disconnected, false, 0, null)
       - The `toggleRecording` action should pass `{ dataset_path: '/tmp/recordings', task: 'default', cameras: ['wrist_left', 'wrist_right', 'env1', 'env2'] }` as placeholder params (Phase 3 will add task-driven recording with proper params)
       - Export: `export const useDoraStore = create<DoraState>(...)`

    2. Create `station/src/stores/cameraStore.ts`:
       - Separate store for camera frames to prevent re-rendering status components at 15-30Hz
       - Define `CameraState` interface with:
         a. `frames: Record<string, CameraFrame>` -- latest frame per camera key
         b. `generation: number` -- increment on each update for React change detection
         c. `setFrames(frameList: CameraFrame[]): void` -- merge incoming frames into the map
       - The setFrames action merges by camera key (overwrites old frame for same camera)
       - Export: `export const useCameraStore = create<CameraState>(...)`

    IMPORTANT design choices:
    - Two stores, NOT one. High-frequency camera updates must not trigger re-renders of status components.
    - doraStore actions use the commands wrapper (not raw invoke) for type safety.
    - emergencyStop swallows errors -- it must attempt to work even if IPC is degraded.
    - Do NOT use dynamic imports for invoke (`await import("@tauri-apps/api/core")`). Use static imports from the tauri.ts wrapper.
  </action>
  <verify>
    - `bun run build` passes (no TypeScript errors)
    - `grep "useDoraStore" station/src/stores/doraStore.ts` confirms export
    - `grep "useCameraStore" station/src/stores/cameraStore.ts` confirms export
    - `grep "commands\." station/src/stores/doraStore.ts` confirms using type-safe wrappers
    - doraStore has separate slices for connection, lease, recording, teleop
    - cameraStore has frames map and generation counter
  </verify>
  <done>
    Two separate Zustand stores: doraStore (connection, lease, recording, teleop at 5Hz) and cameraStore (camera frames at 15-30Hz). Both use TypeScript types from the tauri.ts bridge. Store actions call type-safe invoke wrappers. Emergency stop swallows errors for degradation resilience.
  </done>
</task>

</tasks>

<verification>
1. `cd station && bun run build` completes with zero errors
2. All three files exist: `src/lib/tauri.ts`, `src/stores/doraStore.ts`, `src/stores/cameraStore.ts`
3. Types in tauri.ts match the Python IPC protocol message structures
4. doraStore has 4 state slices (connection, lease, recording, teleop) and 8+ action methods
5. cameraStore is a separate store with frames map
6. No raw `invoke()` calls in stores -- all go through the typed commands wrapper
</verification>

<success_criteria>
- Build passes with zero TypeScript errors
- doraStore exported with connection, lease, recording, teleop slices
- cameraStore exported as separate store (NOT merged into doraStore)
- Type-safe invoke wrappers in tauri.ts for all 13 Rust commands
- Event name constants defined for 3 Tauri event channels
- All TypeScript types mirror the Python IPC protocol structures
</success_criteria>

<output>
After completion, create `.planning/phases/02a-station-core-shell/02a-02-SUMMARY.md`
</output>
