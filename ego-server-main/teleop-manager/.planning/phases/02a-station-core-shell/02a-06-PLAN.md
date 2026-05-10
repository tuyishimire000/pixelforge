---
phase: 02a-station-core-shell
plan: 06
type: execute
wave: 3
depends_on: ["02a-04"]
files_modified:
  - station/src-tauri/src/commands.rs
  - station/src-tauri/src/lib.rs
  - station/src/components/teleop-toggle.tsx
  - station/src/components/e-stop-button.tsx
  - station/src/App.tsx
autonomous: true

must_haves:
  truths:
    - "Operator can enable/disable teleoperation with visual feedback"
    - "Emergency stop button is always visible, large, and functional even during IPC degradation"
    - "Teleop toggle shows leader/follower connection status and tracking error"
    - "UI is lease-aware: teleop controls disabled when lease not held"
  artifacts:
    - path: "station/src/components/teleop-toggle.tsx"
      provides: "Teleop enable/disable toggle with status feedback"
    - path: "station/src/components/e-stop-button.tsx"
      provides: "Always-visible emergency stop button"
  key_links:
    - from: "station/src/components/teleop-toggle.tsx"
      to: "station/src/stores/doraStore.ts"
      via: "reads teleop state, calls toggleTeleop action"
      pattern: "useDoraStore.*teleop"
    - from: "station/src/components/e-stop-button.tsx"
      to: "station/src/lib/tauri.ts"
      via: "direct invoke for maximum reliability"
      pattern: "commands.emergencyStop"
---

<objective>
Implement teleop control UI: enable/disable toggle showing teleoperation status (tracking error, leader/follower connection) and a large always-visible emergency stop button that works even during IPC degradation.

Purpose: Teleop control and emergency stop are safety-critical features. The operator must be able to enable/disable robot control and instantly stop all motion.
Output: TeleopToggle component with status display and EStopButton with safety guarantees.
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
@.planning/phases/02a-station-core-shell/02a-04-SUMMARY.md
</context>

<tasks>

<task type="auto">
  <name>Task 1: Add teleop and e-stop Rust commands</name>
  <files>
    station/src-tauri/src/commands.rs
    station/src-tauri/src/lib.rs
  </files>
  <action>
    Add three commands to `station/src-tauri/src/commands.rs`:

    1. `enable_teleop(state: State<Arc<AppState>>) -> Result<(), CommandError>`
       - Constructs EnableTeleopRequest with `enable: true`
       - Sends via IPC channel as a fire-and-forget command (no response wait needed -- status update confirms)

    2. `disable_teleop(state: State<Arc<AppState>>) -> Result<(), CommandError>`
       - Constructs EnableTeleopRequest with `enable: false`
       - Sends via IPC channel

    3. `emergency_stop(state: State<Arc<AppState>>) -> Result<(), CommandError>`
       - Constructs EmergencyStopRequest
       - Sends via IPC channel
       - This command should NEVER fail from the Tauri side. If the IPC channel is closed (disconnected), log the error but still return Ok(()). The e-stop button must never show an error to the user.
       - Additionally, on e-stop: update AppState to set `teleopEnabled = false` locally even if IPC is down, so the UI reflects the intended state.

    Register all three commands in `generate_handler![]` in lib.rs alongside existing commands.

    IMPORTANT: emergency_stop must be maximally resilient. Wrap the IPC send in a try/catch equivalent and return Ok regardless. The Rust command handler is the last line of defense.
  </action>
  <verify>
    - `cd station/src-tauri && cargo check` passes
    - `grep "enable_teleop\|disable_teleop\|emergency_stop" station/src-tauri/src/commands.rs` shows all 3 commands
    - `grep "emergency_stop" station/src-tauri/src/lib.rs` confirms registered in generate_handler
  </verify>
  <done>
    Three teleop commands registered: enable_teleop, disable_teleop, emergency_stop. Emergency stop is maximally resilient -- never fails, updates local state even if IPC is down. Project compiles.
  </done>
</task>

<task type="auto">
  <name>Task 2: Create TeleopToggle and EStopButton components, wire into App</name>
  <files>
    station/src/components/teleop-toggle.tsx
    station/src/components/e-stop-button.tsx
    station/src/App.tsx
  </files>
  <action>
    1. Create `station/src/components/teleop-toggle.tsx`:
       - Reads from doraStore: teleopEnabled, leaderConnected, followerConnected, trackingError, leaseHeld, connectionStatus
       - Layout (vertical card/panel):
         a. Header: "Teleoperation" label with on/off status badge
         b. Toggle button: shadcn Button or Switch. Label: "Enable Teleop" / "Disable Teleop"
            - Disabled when: !leaseHeld OR connectionStatus !== 'connected'
            - On click: calls `useDoraStore.getState().toggleTeleop()`
            - Visual state: primary color when enabled, muted when disabled
         c. Status indicators (small badges or pills):
            - "Leader" with green/red dot based on leaderConnected
            - "Follower" with green/red dot based on followerConnected
            - "Tracking Error: {trackingError.toFixed(3)}" -- show in warning color if > 0.1
         d. When lease not held: show a subtle message "Acquire control lease to enable teleop"
       - Use Verlet styling: card with glass morphism, muted text for status
       - Keyboard shortcut hint: small "Ctrl+E" text next to the toggle

    2. Create `station/src/components/e-stop-button.tsx`:
       - Large, always-visible emergency stop button
       - Position: fixed, bottom-right corner (`fixed bottom-6 right-6 z-50`)
       - Size: at least 64x64px (h-16 w-16)
       - Shape: circular
       - Color: destructive (red) background, white text
       - Text: "E-STOP" in bold uppercase
       - Ring: thick ring around the button for visibility (`ring-4 ring-destructive/25`)
       - On click: calls `commands.emergencyStop()` directly (NOT through the store, for maximum reliability -- fewer code paths between click and command)
       - Wrap in try/catch: log error to console but never show error to user
       - Active state: `active:scale-95` for tactile feedback
       - Title attribute: "Emergency Stop (F1)" for tooltip
       - The button must ALWAYS render regardless of connection state, lease state, or any other condition
       - DO NOT conditionally render this component. It is ALWAYS visible.

    3. Update `station/src/App.tsx`:
       - Import and add CameraGrid to the main content area
       - Add a right sidebar panel containing TeleopToggle (stacked with recording controls that come in Plan 07)
       - Add EStopButton (fixed position, renders outside the layout flow)
       - Layout structure:
         ```
         <div className="flex flex-col h-screen">
           {/* Header bar */}
           <header>...</header>
           {/* Lease banner */}
           <LeaseBanner />
           {/* Main content */}
           <div className="flex flex-1 min-h-0 p-4 gap-4">
             {/* Camera grid (takes most space) */}
             <div className="flex-1 min-w-0">
               <CameraGrid />
             </div>
             {/* Right sidebar (controls) */}
             <aside className="w-72 flex-shrink-0 flex flex-col gap-4 overflow-y-auto">
               <TeleopToggle />
               {/* Recording controls will go here in Plan 07 */}
             </aside>
           </div>
           {/* E-Stop is fixed position, always visible */}
           <EStopButton />
         </div>
         ```

    IMPORTANT:
    - EStopButton uses `commands.emergencyStop()` directly, not `useDoraStore.getState().emergencyStop()`. Both paths work, but the direct command has fewer failure points for a safety-critical action.
    - TeleopToggle must be disabled when lease is not held -- this prevents the operator from trying to control the robot when they don't have permission.
    - The right sidebar will grow in Plan 07 (recording controls) and Plan 08 (disk usage).
  </action>
  <verify>
    - `bun run build` passes from station/ directory
    - `grep "fixed bottom" station/src/components/e-stop-button.tsx` confirms fixed positioning
    - `grep "commands.emergencyStop" station/src/components/e-stop-button.tsx` confirms direct command call
    - `grep "leaseHeld" station/src/components/teleop-toggle.tsx` confirms lease-aware
    - `grep "CameraGrid" station/src/App.tsx` confirms camera grid rendered
    - `grep "TeleopToggle" station/src/App.tsx` confirms teleop toggle rendered
    - `grep "EStopButton" station/src/App.tsx` confirms e-stop rendered
  </verify>
  <done>
    TeleopToggle shows enable/disable with leader/follower status, tracking error, and lease-aware disabling. EStopButton is fixed bottom-right, always visible, 64x64px red circle, calls emergency_stop directly with error swallowing. App.tsx has full layout: header, lease banner, camera grid + sidebar with teleop controls, e-stop overlay. Build passes.
  </done>
</task>

</tasks>

<verification>
1. `cargo check` and `bun run build` both pass
2. Three Rust commands: enable_teleop, disable_teleop, emergency_stop
3. Emergency stop never fails (error swallowed in both Rust command and React component)
4. TeleopToggle disabled when lease not held or disconnected
5. EStopButton is always rendered, fixed position, z-50
6. App.tsx has complete layout with camera grid, sidebar, e-stop overlay
</verification>

<success_criteria>
- Both `cargo check` and `bun run build` pass
- enable_teleop and disable_teleop send IPC messages
- emergency_stop never fails (Rust: returns Ok even on IPC error; React: swallows catch)
- TeleopToggle: lease-aware, shows leader/follower status, tracking error, Ctrl+E hint
- EStopButton: fixed bottom-right, z-50, red circle, "E-STOP" text, F1 tooltip
- App layout: header + camera grid + sidebar + e-stop overlay
</success_criteria>

<output>
After completion, create `.planning/phases/02a-station-core-shell/02a-06-SUMMARY.md`
</output>
