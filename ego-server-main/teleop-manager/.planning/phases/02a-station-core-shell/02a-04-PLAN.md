---
phase: 02a-station-core-shell
plan: 04
type: execute
wave: 2
depends_on: ["02a-01", "02a-02", "02a-03"]
files_modified:
  - station/src-tauri/src/commands.rs
  - station/src-tauri/src/lib.rs
  - station/src/hooks/useDoraConnection.ts
  - station/src/components/connection-status.tsx
  - station/src/components/lease-banner.tsx
  - station/src/App.tsx
autonomous: true

must_haves:
  truths:
    - "Connection status indicator shows connected/reconnecting/disconnected with appropriate visual state"
    - "App auto-connects to a configurable Unix socket path on startup"
    - "Lease acquisition happens automatically on connect"
    - "Read-only banner appears when another client holds the lease"
    - "Status updates from Rust flow to the doraStore via Tauri events"
  artifacts:
    - path: "station/src-tauri/src/commands.rs"
      provides: "Tauri command handlers for connect, disconnect, status, lease"
      exports: ["connect_dora", "disconnect_dora", "get_dora_status", "acquire_lease", "release_lease"]
    - path: "station/src/hooks/useDoraConnection.ts"
      provides: "Hook that subscribes to dora:status events and updates doraStore"
      exports: ["useDoraConnection"]
    - path: "station/src/components/connection-status.tsx"
      provides: "Visual connection indicator component"
    - path: "station/src/components/lease-banner.tsx"
      provides: "Read-only banner shown when lease held by another client"
  key_links:
    - from: "station/src/hooks/useDoraConnection.ts"
      to: "station/src/stores/doraStore.ts"
      via: "updateFromStatus action"
      pattern: "updateFromStatus"
    - from: "station/src/hooks/useDoraConnection.ts"
      to: "@tauri-apps/api/event"
      via: "listen for dora:status events"
      pattern: "listen.*dora:status"
    - from: "station/src-tauri/src/commands.rs"
      to: "station/src-tauri/src/state.rs"
      via: "reads/writes AppState"
      pattern: "State.*AppState"
---

<objective>
Wire the connection lifecycle from Rust IPC client to the React frontend: Tauri commands for connect/disconnect/lease, a React hook that subscribes to status events and updates the doraStore, and UI components showing connection status and lease state.

Purpose: Without this bridge, the frontend cannot know whether the app is connected to Dora, and no subsequent features (cameras, teleop, recording) can function.
Output: Working connection flow from Rust -> Tauri events -> React hook -> Zustand store -> UI components.
</objective>

<execution_context>
@/home/mateoclean/.claude/get-shit-done/workflows/execute-plan.md
@/home/mateoclean/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@.planning/PROJECT.md
@.planning/ROADMAP.md
@.planning/phases/02a-station-core-shell/02a-RESEARCH.md

@.planning/phases/02a-station-core-shell/02a-02-SUMMARY.md
@.planning/phases/02a-station-core-shell/02a-03-SUMMARY.md
</context>

<tasks>

<task type="auto">
  <name>Task 1: Create Tauri command handlers for connection and lease management</name>
  <files>
    station/src-tauri/src/commands.rs
    station/src-tauri/src/lib.rs
  </files>
  <action>
    1. Create `station/src-tauri/src/commands.rs` with Tauri #[command] handlers:

       a. `connect_dora(socket_path: String, state: State<Arc<AppState>>) -> Result<(), CommandError>`
          - Sends IpcCommand::Connect(socket_path) to the IPC task channel
          - Default socket_path if empty: "/tmp/teleop_control.sock"
          - Returns Ok immediately (connection happens asynchronously)

       b. `disconnect_dora(state: State<Arc<AppState>>) -> Result<(), CommandError>`
          - Sends IpcCommand::Disconnect to the IPC task channel

       c. `get_dora_status(state: State<Arc<AppState>>) -> Result<StatusSnapshot, CommandError>`
          - Reads current StatusSnapshot from AppState (non-blocking, microsecond lock)
          - StatusSnapshot is a serializable struct containing: connection_status, reconnect_attempt, lease (held/id/holder), recording info, teleop info

       d. `acquire_lease(client_name: Option<String>, state: State<Arc<AppState>>) -> Result<(), CommandError>`
          - Constructs AcquireLeaseRequest and sends via IPC channel
          - Does NOT wait for response (lease grant/deny comes asynchronously via events)

       e. `release_lease(state: State<Arc<AppState>>) -> Result<(), CommandError>`
          - Constructs ReleaseLeaseRequest and sends via IPC channel

    2. Update `station/src-tauri/src/lib.rs`:
       - Add `mod commands;`
       - Replace the placeholder command registrations with the real ones from commands.rs
       - Register all 5 commands in `generate_handler![]`: connect_dora, disconnect_dora, get_dora_status, acquire_lease, release_lease
       - Ensure AppState is managed as `Arc<AppState>` via `.manage()`

    IMPORTANT:
    - Commands that send IPC messages should NOT block waiting for responses. The response comes via the event system.
    - Use `State<'_, Arc<AppState>>` as the Tauri state extractor pattern.
    - The CommandError type from error.rs must implement Serialize for Tauri to return it as JSON error.
  </action>
  <verify>
    - `cd station/src-tauri && cargo check` compiles without errors
    - `grep "connect_dora\|disconnect_dora\|get_dora_status\|acquire_lease\|release_lease" station/src-tauri/src/commands.rs` shows all 5 commands
    - `grep "generate_handler" station/src-tauri/src/lib.rs` includes all 5 command names
  </verify>
  <done>
    Five Tauri commands registered: connect_dora, disconnect_dora, get_dora_status, acquire_lease, release_lease. Commands send IPC messages asynchronously. StatusSnapshot readable from AppState. Project compiles.
  </done>
</task>

<task type="auto">
  <name>Task 2: Create connection hook, connection status component, lease banner, and wire into App</name>
  <files>
    station/src/hooks/useDoraConnection.ts
    station/src/components/connection-status.tsx
    station/src/components/lease-banner.tsx
    station/src/App.tsx
  </files>
  <action>
    1. Create `station/src/hooks/useDoraConnection.ts`:
       - Uses `listen` from `@tauri-apps/api/event` to subscribe to "dora:status" events
       - On each event, calls `useDoraStore.getState().updateFromStatus(payload)`
       - On mount, calls `commands.connect('/tmp/teleop_control.sock')` to auto-connect (configurable path can come later)
       - On unmount, calls the unlisten cleanup function
       - Returns nothing (side-effect only hook)
       - Use `useEffect` with empty deps array for mount/unmount lifecycle
       - Import `EVENTS` from `@/lib/tauri` for event names

    2. Create `station/src/components/connection-status.tsx`:
       - Subscribes to doraStore with selector: `useDoraStore(state => state.connectionStatus)`
       - Renders a small status pill/badge:
         - "connected": green dot + "Connected" text
         - "connecting": yellow dot + "Connecting..." text (pulsing animation)
         - "reconnecting": orange dot + "Reconnecting..." text with attempt count from `useDoraStore(state => state.reconnectAttempt)`
         - "disconnected": red dot + "Disconnected" text
       - Use shadcn Badge component with appropriate variant
       - Small enough to fit in a header bar

    3. Create `station/src/components/lease-banner.tsx`:
       - Subscribes to doraStore: `useDoraStore(state => ({ leaseHeld: state.leaseHeld, leaseHolder: state.leaseHolder }))`
       - When lease is NOT held but another client holds it (`leaseHolder !== null && !leaseHeld`):
         - Show a warning banner across the top of the main content area
         - Text: "Read-only mode -- Control lease held by {leaseHolder}"
         - Use a muted/warning color scheme with an info icon
         - The banner should not be dismissible (it reflects real state)
       - When lease IS held or no holder: render nothing (null)
       - Use shadcn Alert component with variant "destructive" or a custom warning style

    4. Update `station/src/App.tsx`:
       - Call `useDoraConnection()` at the top of the App component
       - Add `ConnectionStatus` component to the header bar (next to ModeToggle)
       - Add `LeaseBanner` component below the header bar
       - Restructure layout:
         - Fixed header bar (full width, glass morphism background): app title (left), connection status + mode toggle (right)
         - LeaseBanner below header (conditional)
         - Main content area (will be filled by camera grid, controls in later plans)
         - Placeholder content: "Awaiting connection to Dora dataflow..."
       - Header should use `backdrop-blur-md bg-card/80 border-b border-border` for glass morphism effect

    IMPORTANT:
    - Use `useDoraStore(state => state.connectionStatus)` NOT `useDoraStore()` -- primitive selectors prevent unnecessary re-renders.
    - The useDoraConnection hook should handle the case where Tauri is not available (e.g., during Vite dev without Tauri) by catching invoke errors gracefully.
  </action>
  <verify>
    - `bun run build` completes without errors from station/ directory
    - `grep "useDoraConnection" station/src/App.tsx` confirms hook is wired
    - `grep "ConnectionStatus" station/src/App.tsx` confirms component rendered
    - `grep "LeaseBanner" station/src/App.tsx` confirms banner rendered
    - `grep "listen.*dora:status" station/src/hooks/useDoraConnection.ts` confirms event subscription
    - Full build: `cd station && bun run build` succeeds
  </verify>
  <done>
    Connection lifecycle fully wired: useDoraConnection hook subscribes to Rust status events and updates doraStore, ConnectionStatus pill shows live connection state (green/yellow/orange/red), LeaseBanner warns when another client holds the control lease. App.tsx has a glass-morphism header with title, connection status, and mode toggle. Build passes.
  </done>
</task>

</tasks>

<verification>
1. `cd station/src-tauri && cargo check` passes (Rust side)
2. `cd station && bun run build` passes (TypeScript side)
3. Connection commands registered in Rust and callable from TypeScript
4. Event bridge: Rust emits "dora:status" -> React hook listens -> doraStore updates -> UI re-renders
5. ConnectionStatus shows 4 states with colored dots
6. LeaseBanner conditionally renders when lease held by another client
</verification>

<success_criteria>
- Both `cargo check` and `bun run build` pass
- 5 Tauri commands registered: connect_dora, disconnect_dora, get_dora_status, acquire_lease, release_lease
- useDoraConnection hook subscribes to "dora:status" events and auto-connects on mount
- ConnectionStatus renders with 4 visual states (connected/connecting/reconnecting/disconnected)
- LeaseBanner shows "Read-only mode" when lease held by another client
- App.tsx has glass-morphism header with connection status and mode toggle
</success_criteria>

<output>
After completion, create `.planning/phases/02a-station-core-shell/02a-04-SUMMARY.md`
</output>
