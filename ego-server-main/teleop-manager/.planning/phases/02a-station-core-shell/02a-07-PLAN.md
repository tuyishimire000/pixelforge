---
phase: 02a-station-core-shell
plan: 07
type: execute
wave: 3
depends_on: ["02a-04"]
files_modified:
  - station/src-tauri/src/commands.rs
  - station/src-tauri/src/lib.rs
  - station/src/components/recording-controls.tsx
  - station/src/hooks/useKeyboardShortcuts.ts
  - station/src/App.tsx
autonomous: true

must_haves:
  truths:
    - "Operator can start, stop, and discard recordings with clear state display"
    - "Real-time recording status shows frame count, duration, and encoding progress"
    - "Keyboard shortcuts work: Space=toggle, Escape=discard, Ctrl+E=teleop, F1=e-stop"
    - "Shortcuts do NOT fire when typing in input fields"
    - "Recording controls are lease-aware and connection-aware"
  artifacts:
    - path: "station/src/components/recording-controls.tsx"
      provides: "Start/stop/discard recording with live status"
    - path: "station/src/hooks/useKeyboardShortcuts.ts"
      provides: "App-level keyboard shortcut handler"
      exports: ["useKeyboardShortcuts"]
  key_links:
    - from: "station/src/components/recording-controls.tsx"
      to: "station/src/stores/doraStore.ts"
      via: "reads recording state, calls toggleRecording/discardRecording actions"
      pattern: "useDoraStore.*recording"
    - from: "station/src/hooks/useKeyboardShortcuts.ts"
      to: "station/src/stores/doraStore.ts"
      via: "calls store actions on key events"
      pattern: "useDoraStore.getState"
---

<objective>
Implement recording controls with start/stop/discard buttons, real-time recording status display (frame count, duration, memory, encoding progress), and application-level keyboard shortcuts (Space, Escape, Ctrl+E, F1) that filter out input field interactions.

Purpose: Recording is the core data collection action. The operator needs clear visual feedback and efficient keyboard shortcuts to manage recording flow without mouse interaction.
Output: RecordingControls component with live status and useKeyboardShortcuts hook wired into App.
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
  <name>Task 1: Add recording Rust commands and create recording controls component</name>
  <files>
    station/src-tauri/src/commands.rs
    station/src-tauri/src/lib.rs
    station/src/components/recording-controls.tsx
  </files>
  <action>
    1. Add three recording commands to `station/src-tauri/src/commands.rs`:

       a. `start_recording(dataset_path: String, task: String, cameras: Vec<String>, episode_index: Option<u32>, state: State<Arc<AppState>>) -> Result<(), CommandError>`
          - Constructs StartRecordingRequest with provided params (default episode_index to 0 if None)
          - Sends via IPC channel
          - Pre-check: if not connected or lease not held, return appropriate error

       b. `stop_recording(state: State<Arc<AppState>>) -> Result<(), CommandError>`
          - Constructs StopRecordingRequest
          - Sends via IPC channel

       c. `discard_recording(state: State<Arc<AppState>>) -> Result<(), CommandError>`
          - Constructs DiscardRecordingRequest
          - Sends via IPC channel

       Register all three in `generate_handler![]` in lib.rs.

    2. Create `station/src/components/recording-controls.tsx`:
       Reads from doraStore selectors:
       - `recordingState` ('idle' | 'recording' | 'finalizing')
       - `isRecording`, `frameCount`, `durationSecs`, `memoryMb`, `encodingProgress`
       - `leaseHeld`, `connectionStatus`

       Layout (card in the right sidebar):

       a. **Header**: "Recording" label with state badge
          - idle: muted badge "Idle"
          - recording: red pulsing badge "Recording"
          - finalizing: yellow badge "Finalizing..."

       b. **Control buttons** (visible based on state):
          - idle state:
            - "Start Recording" button (primary color, play icon)
            - Disabled when: !leaseHeld OR connectionStatus !== 'connected'
            - On click: `useDoraStore.getState().toggleRecording()`
            - Keyboard hint: "Space" in small text
          - recording state:
            - "Stop Recording" button (destructive color, stop icon)
            - "Discard" button (ghost/outline, trash icon)
            - On stop click: `useDoraStore.getState().toggleRecording()`
            - On discard click: `useDoraStore.getState().discardRecording()`
            - Keyboard hints: "Space" for stop, "Esc" for discard
          - finalizing state:
            - Buttons disabled, show "Finalizing..." with spinner

       c. **Live status** (visible when recording or finalizing):
          - Frame count: "{frameCount} frames" with JetBrains Mono font (font-mono)
          - Duration: format as MM:SS (e.g., "02:34") with font-mono
          - Memory: "{memoryMb.toFixed(1)} MB" -- show in warning color if > 500 MB
          - Encoding progress (when not null): shadcn-style progress bar with percentage

       d. **Duration formatting helper**:
          ```
          function formatDuration(secs: number): string {
            const m = Math.floor(secs / 60);
            const s = Math.floor(secs % 60);
            return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
          }
          ```

       Styling:
       - Use Verlet card with glass morphism: `backdrop-blur-sm bg-card rounded-lg border border-border p-4`
       - Recording state has a subtle red glow or border to indicate active recording
       - Status numbers use font-mono for fixed-width alignment
       - Use lucide-react icons: Play, Square (stop), Trash2 (discard)
  </action>
  <verify>
    - `cd station/src-tauri && cargo check` passes
    - `bun run build` passes from station/ directory
    - `grep "start_recording\|stop_recording\|discard_recording" station/src-tauri/src/commands.rs` shows 3 commands
    - `grep "recordingState\|frameCount\|durationSecs" station/src/components/recording-controls.tsx` confirms status display
    - `grep "toggleRecording\|discardRecording" station/src/components/recording-controls.tsx` confirms action wiring
  </verify>
  <done>
    Three recording Rust commands registered. RecordingControls component shows state-dependent buttons (start/stop/discard), live status (frame count, duration in MM:SS, memory, encoding progress bar), lease-aware disabling, and keyboard shortcut hints.
  </done>
</task>

<task type="auto">
  <name>Task 2: Create keyboard shortcuts hook and wire everything into App</name>
  <files>
    station/src/hooks/useKeyboardShortcuts.ts
    station/src/App.tsx
  </files>
  <action>
    1. Create `station/src/hooks/useKeyboardShortcuts.ts`:
       Use the exact pattern from research (Pattern 6):

       ```typescript
       export function useKeyboardShortcuts() {
         const handleKeyDown = useCallback((e: KeyboardEvent) => {
           // Skip if user is typing in an input/textarea/contenteditable
           const target = e.target as HTMLElement;
           if (
             target.tagName === "INPUT" ||
             target.tagName === "TEXTAREA" ||
             target.isContentEditable
           ) {
             return;
           }

           switch (true) {
             case e.code === "Space":
               e.preventDefault();
               useDoraStore.getState().toggleRecording();
               break;
             case e.code === "Escape":
               e.preventDefault();
               useDoraStore.getState().discardRecording();
               break;
             case e.ctrlKey && e.code === "KeyE":
               e.preventDefault();
               useDoraStore.getState().toggleTeleop();
               break;
             case e.code === "F1":
               e.preventDefault();
               commands.emergencyStop(); // Direct command for max reliability
               break;
           }
         }, []);

         useEffect(() => {
           window.addEventListener("keydown", handleKeyDown, true); // capture phase
           return () => window.removeEventListener("keydown", handleKeyDown, true);
         }, [handleKeyDown]);
       }
       ```

       Key details:
       - Uses capture phase (`true` as third arg) to intercept before bubbling
       - Filters out INPUT, TEXTAREA, and contentEditable elements
       - Space: toggleRecording (start if idle, stop if recording)
       - Escape: discardRecording (only effective during recording)
       - Ctrl+E: toggleTeleop
       - F1: emergencyStop (direct command, not through store)
       - All shortcuts call `e.preventDefault()` to avoid default browser behavior

    2. Update `station/src/App.tsx`:
       - Import and call `useKeyboardShortcuts()` at the top of the App component
       - Add `RecordingControls` to the right sidebar, below TeleopToggle
       - Final sidebar structure:
         ```
         <aside className="w-72 flex-shrink-0 flex flex-col gap-4 overflow-y-auto">
           <TeleopToggle />
           <RecordingControls />
           {/* Disk usage will go here in Plan 08 */}
         </aside>
         ```
       - Verify all imports are correct and no unused imports remain

    IMPORTANT:
    - Do NOT use tauri-plugin-global-shortcut. Space/Escape conflict with text inputs and the plugin fires even when the app is unfocused.
    - F1 for e-stop uses the direct `commands.emergencyStop()` path (not store action), matching the EStopButton component for consistency and reliability.
    - The handleKeyDown uses `useCallback` with empty deps because it accesses store state via `getState()` (not via closure), so it never goes stale.
  </action>
  <verify>
    - `bun run build` passes from station/ directory
    - `grep "useKeyboardShortcuts" station/src/App.tsx` confirms hook wired
    - `grep "RecordingControls" station/src/App.tsx` confirms component in sidebar
    - `grep "Space.*toggleRecording" station/src/hooks/useKeyboardShortcuts.ts` confirms Space shortcut
    - `grep "Escape.*discardRecording" station/src/hooks/useKeyboardShortcuts.ts` confirms Escape shortcut
    - `grep "F1.*emergencyStop" station/src/hooks/useKeyboardShortcuts.ts` confirms F1 shortcut
    - `grep "INPUT.*TEXTAREA" station/src/hooks/useKeyboardShortcuts.ts` confirms input filtering
  </verify>
  <done>
    Keyboard shortcuts active: Space (toggle recording), Escape (discard), Ctrl+E (toggle teleop), F1 (emergency stop). Shortcuts skip input fields. RecordingControls added to sidebar below TeleopToggle. All hooks wired in App.tsx. Build passes.
  </done>
</task>

</tasks>

<verification>
1. `cargo check` and `bun run build` both pass
2. Three recording Rust commands: start_recording, stop_recording, discard_recording
3. RecordingControls shows state-dependent buttons and live status
4. Keyboard shortcuts: Space, Escape, Ctrl+E, F1 -- all with input field filtering
5. F1 e-stop uses direct command path
6. All components wired into App.tsx layout
</verification>

<success_criteria>
- Both `cargo check` and `bun run build` pass
- start_recording, stop_recording, discard_recording commands registered in Rust
- RecordingControls: idle (start button), recording (stop + discard buttons + live stats), finalizing (disabled + spinner)
- Live status: frame count, duration (MM:SS), memory (MB), encoding progress bar
- Keyboard shortcuts: Space=toggle recording, Escape=discard, Ctrl+E=toggle teleop, F1=e-stop
- Shortcuts filtered for INPUT/TEXTAREA/contentEditable
- Sidebar layout: TeleopToggle + RecordingControls
</success_criteria>

<output>
After completion, create `.planning/phases/02a-station-core-shell/02a-07-SUMMARY.md`
</output>
