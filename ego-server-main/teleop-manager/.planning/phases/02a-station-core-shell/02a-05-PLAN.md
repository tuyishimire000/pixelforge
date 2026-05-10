---
phase: 02a-station-core-shell
plan: 05
type: execute
wave: 2
depends_on: ["02a-01", "02a-02", "02a-03"]
files_modified:
  - station/src-tauri/src/commands.rs
  - station/src/hooks/useCameraFrames.ts
  - station/src/components/camera-feed.tsx
  - station/src/components/camera-grid.tsx
autonomous: true

must_haves:
  truths:
    - "Four camera feeds display in a 2x2 grid"
    - "Camera frames update at display rate (15-30fps) without memory growth"
    - "Frontend pulls frames via invoke() on notification, not via push events"
    - "Dropped frames are preferred over queued frames"
  artifacts:
    - path: "station/src/hooks/useCameraFrames.ts"
      provides: "Pull-based camera frame hook using rAF + invoke"
      exports: ["useCameraFrames"]
    - path: "station/src/components/camera-grid.tsx"
      provides: "2x2 grid layout for four camera feeds"
    - path: "station/src/components/camera-feed.tsx"
      provides: "Single camera feed with direct img.src update via ref"
  key_links:
    - from: "station/src/hooks/useCameraFrames.ts"
      to: "@tauri-apps/api/event"
      via: "listen for dora:camera_update notification"
      pattern: "listen.*camera_update"
    - from: "station/src/hooks/useCameraFrames.ts"
      to: "station/src/lib/tauri.ts"
      via: "invoke get_camera_frames"
      pattern: "commands.getCameraFrames"
    - from: "station/src/components/camera-feed.tsx"
      to: "station/src/stores/cameraStore.ts"
      via: "selector for specific camera frame"
      pattern: "useCameraStore"
---

<objective>
Implement the camera streaming pipeline: a Rust command that returns cached camera frames, a React hook that pulls frames via requestAnimationFrame on notification events, and React components that display a 2x2 camera grid with direct img.src updates to avoid React reconciliation overhead.

Purpose: Camera feeds are the primary visual feedback for the operator during teleoperation and recording. This pipeline must handle 4 streams at 15-30Hz without memory growth.
Output: Working 2x2 camera grid that pulls frames from Rust, displays via direct DOM updates, and handles backpressure by dropping frames.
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
  <name>Task 1: Add get_camera_frames Rust command and camera pull hook</name>
  <files>
    station/src-tauri/src/commands.rs
    station/src/hooks/useCameraFrames.ts
  </files>
  <action>
    1. Add `get_camera_frames` command to `station/src-tauri/src/commands.rs`:
       ```rust
       #[tauri::command]
       fn get_camera_frames(state: State<'_, Arc<AppState>>) -> Vec<CameraFrameItem> {
           let frames = state.camera_frames.read();
           frames.values().cloned().collect()
       }
       ```
       - Uses parking_lot::RwLock read lock (microsecond duration, non-blocking for writers)
       - Returns a Vec of CameraFrameItem (each contains camera name, base64 image, width, height, fps)
       - The read lock is released immediately after the collect()
       - Register this command in `generate_handler![]` in lib.rs

    2. Create `station/src/hooks/useCameraFrames.ts`:
       - This implements the pull-based camera pattern from research (Pattern 5):
       a. Subscribe to "dora:camera_update" event (lightweight, no payload)
       b. On each notification, debounce via `requestAnimationFrame`
       c. In the rAF callback: call `commands.getCameraFrames()` to pull latest frames
       d. Call `useCameraStore.getState().setFrames(frames)` to update the store
       e. Use a ref (`useRef<number>`) for the rAF ID to cancel on cleanup
       f. Use a ref (`useRef<boolean>`) for active flag to prevent updates after unmount

       Key implementation:
       ```typescript
       export function useCameraFrames() {
         const rafRef = useRef<number>(0);
         const activeRef = useRef(true);

         useEffect(() => {
           activeRef.current = true;

           const unlisten = listen(EVENTS.CAMERA_UPDATE, () => {
             if (!activeRef.current) return;
             // Cancel previous pending frame request
             cancelAnimationFrame(rafRef.current);
             // Schedule new frame pull at display rate
             rafRef.current = requestAnimationFrame(async () => {
               try {
                 const frames = await commands.getCameraFrames();
                 if (activeRef.current) {
                   useCameraStore.getState().setFrames(frames);
                 }
               } catch {
                 // Silently drop -- camera frames are best-effort
               }
             });
           });

           return () => {
             activeRef.current = false;
             cancelAnimationFrame(rafRef.current);
             unlisten.then(f => f());
           };
         }, []);
       }
       ```

       This pattern ensures:
       - Only one frame pull is in flight at a time (rAF deduplication)
       - Frontend controls the pull rate (tied to display refresh, ~60fps max)
       - If Rust notifications come faster than the display can consume, frames are dropped (backpressure)
       - No memory leak: old frames are overwritten, not queued

    IMPORTANT:
    - Do NOT use Tauri Channels or Events for frame data (30-50ms blocking on 3MB payloads)
    - The "dora:camera_update" event has NO payload -- it's just a notification ping
    - The actual frame data comes via the invoke() call which returns CameraFrame[]
    - cancelAnimationFrame before scheduling a new one ensures we never queue frame pulls
  </action>
  <verify>
    - `cd station/src-tauri && cargo check` passes
    - `grep "get_camera_frames" station/src-tauri/src/commands.rs` confirms command exists
    - `grep "get_camera_frames" station/src-tauri/src/lib.rs` confirms registered in generate_handler
    - `grep "requestAnimationFrame" station/src/hooks/useCameraFrames.ts` confirms rAF debounce
    - `grep "cancelAnimationFrame" station/src/hooks/useCameraFrames.ts` confirms cleanup
    - `bun run build` passes
  </verify>
  <done>
    get_camera_frames Rust command reads from parking_lot::RwLock camera buffer. useCameraFrames hook implements pull-based pattern: listens for lightweight notification, debounces via rAF, pulls actual frames via invoke, updates cameraStore. Backpressure handled by dropping frames.
  </done>
</task>

<task type="auto">
  <name>Task 2: Create CameraFeed and CameraGrid components</name>
  <files>
    station/src/components/camera-feed.tsx
    station/src/components/camera-grid.tsx
  </files>
  <action>
    1. Create `station/src/components/camera-feed.tsx`:
       - Displays a single camera feed as an `<img>` element
       - Props: `cameraId: string` (e.g., "wrist_left", "wrist_right", "env1", "env2")
       - Uses `useCameraStore` with a selector for the specific camera: `useCameraStore(state => state.frames[cameraId])`
       - Uses a `useRef<HTMLImageElement>` to directly update `img.src` without triggering React reconciliation
       - Use `useEffect` that watches the frame and updates `imgRef.current.src = frame.image` directly
       - Shows camera label in a small overlay badge (top-left corner): e.g., "Wrist Left"
       - Shows FPS in a small overlay badge (top-right corner): e.g., "30 fps"
       - When no frame is available: show a placeholder with camera name and a "No signal" text
       - The img element should have: `object-fit: contain`, responsive sizing to fill its grid cell
       - Style: rounded corners, subtle border, dark background for letterboxing
       - DO NOT use state for img.src updates -- use ref to bypass React reconciliation. This is critical for preventing memory growth at 15-30fps.

       Camera name display mapping:
       ```
       wrist_left -> "Wrist Left"
       wrist_right -> "Wrist Right"
       env1 -> "Environment 1"
       env2 -> "Environment 2"
       ```

    2. Create `station/src/components/camera-grid.tsx`:
       - Renders a 2x2 grid of CameraFeed components
       - Grid layout: `grid grid-cols-2 gap-2` (2 columns, small gap)
       - Camera order: wrist_left (top-left), wrist_right (top-right), env1 (bottom-left), env2 (bottom-right)
       - The grid should fill available space in the main content area
       - Uses `aspect-video` or a fixed aspect ratio on each grid cell to prevent layout shifts
       - Calls `useCameraFrames()` hook to start the pull-based frame loop
       - The grid cell should have `min-h-0` to properly shrink in a flex/grid parent

       Layout structure:
       ```tsx
       <div className="grid grid-cols-2 gap-2 flex-1 min-h-0">
         <CameraFeed cameraId="wrist_left" />
         <CameraFeed cameraId="wrist_right" />
         <CameraFeed cameraId="env1" />
         <CameraFeed cameraId="env2" />
       </div>
       ```

    IMPORTANT:
    - CameraFeed MUST use ref-based img.src updates, NOT React state for the image source. This prevents React from creating new string allocations for each frame.
    - Each CameraFeed subscribes to its own camera key via selector, so only the relevant CameraFeed re-renders when a specific camera frame updates.
    - The useCameraFrames() hook is called in CameraGrid (once), not in each CameraFeed.
  </action>
  <verify>
    - `bun run build` passes from station/ directory
    - `grep "useRef.*HTMLImageElement" station/src/components/camera-feed.tsx` confirms ref-based updates
    - `grep "useCameraFrames" station/src/components/camera-grid.tsx` confirms hook called
    - `grep "grid-cols-2" station/src/components/camera-grid.tsx` confirms 2x2 layout
    - CameraFeed uses per-camera selector (not subscribing to entire store)
  </verify>
  <done>
    CameraFeed component displays a single camera with ref-based img.src updates (bypassing React reconciliation), camera label overlay, FPS badge, and "No signal" placeholder. CameraGrid arranges four CameraFeed components in a 2x2 grid and activates the useCameraFrames pull loop. Build passes.
  </done>
</task>

</tasks>

<verification>
1. `cargo check` passes (Rust) and `bun run build` passes (TypeScript)
2. get_camera_frames command uses RwLock read (not write)
3. useCameraFrames implements rAF-debounced pull pattern
4. CameraFeed uses img ref (not React state) for frame updates
5. CameraGrid renders 2x2 layout with correct camera IDs
6. No Tauri Channels or Events used for frame data (only lightweight notification)
</verification>

<success_criteria>
- Both `cargo check` and `bun run build` pass
- get_camera_frames Rust command reads from parking_lot::RwLock
- Pull-based hook: listen for notification -> rAF debounce -> invoke get_camera_frames -> update store
- CameraFeed: ref-based img.src updates, per-camera store selector, camera label + FPS overlay
- CameraGrid: 2x2 grid layout (wrist_left, wrist_right, env1, env2), useCameraFrames hook active
- No memory leak pattern: rAF cancellation, active flag, frame overwrite (not queue)
</success_criteria>

<output>
After completion, create `.planning/phases/02a-station-core-shell/02a-05-SUMMARY.md`
</output>
