---
phase: 02a-station-core-shell
plan: 05
subsystem: camera-streaming
tags: [rust, tauri, react, camera, requestanimationframe, zustand, parking-lot]
dependency_graph:
  requires: [02a-01, 02a-02, 02a-03]
  provides: [camera-pull-pipeline, camera-grid-component, camera-feed-component]
  affects: [02a-08]
tech_stack:
  added: []
  patterns: [pull-based-camera-invoke, raf-debounce, ref-based-img-update, per-camera-selector]
key_files:
  created:
    - station/src/hooks/useCameraFrames.ts
    - station/src/components/camera-feed.tsx
    - station/src/components/camera-grid.tsx
  modified:
    - station/src-tauri/src/commands.rs
    - station/src-tauri/src/lib.rs
decisions:
  - "Pull-based camera pattern: listen for notification -> rAF debounce -> invoke get_camera_frames -> update store"
  - "CameraFeed uses ref-based img.src updates to bypass React reconciliation overhead"
  - "useCameraFrames called once in CameraGrid, not per CameraFeed, to avoid duplicate pull loops"
  - "FPS badge and camera label updated via ref for high-frequency values"
metrics:
  duration: 2min
  completed: 2026-02-06
---

# Phase 2a Plan 05: Camera Streaming Pipeline Summary

Pull-based camera frame pipeline with Rust get_camera_frames command using parking_lot::RwLock, rAF-debounced React hook, and 2x2 CameraGrid with ref-based img.src updates.

## What Was Done

### Task 1: Add get_camera_frames Rust command and camera pull hook
- Added `get_camera_frames` Tauri command to `commands.rs` that reads from `parking_lot::RwLock<HashMap<String, CameraFrameItem>>` with microsecond read lock duration
- Registered command in `generate_handler![]` in `lib.rs`
- Created `useCameraFrames` hook implementing the pull-based pattern:
  - Subscribes to `dora:camera_update` event (lightweight notification, no payload)
  - Debounces via `requestAnimationFrame` -- cancels pending rAF before scheduling new one
  - In rAF callback: invokes `getCameraFrames()` and updates `useCameraStore`
  - Uses `activeRef` to prevent updates after unmount
  - Cleans up rAF and event listener on unmount

### Task 2: Create CameraFeed and CameraGrid components
- Created `CameraFeed` component:
  - Uses `useRef<HTMLImageElement>` for direct `img.src` updates (bypasses React reconciliation)
  - Per-camera selector: `useCameraStore(state => state.frames[cameraId])`
  - Camera label overlay (top-left) with human-readable names: "Wrist Left", "Wrist Right", "Environment 1", "Environment 2"
  - FPS badge overlay (top-right) updated via ref
  - No-signal placeholder with camera name when no frame available
  - `object-contain` for responsive sizing without distortion
- Created `CameraGrid` component:
  - 2x2 grid layout with `grid grid-cols-2 gap-2`
  - Camera order: wrist_left, wrist_right, env1, env2
  - Calls `useCameraFrames()` once for the entire grid
  - `aspect-video` on grid cells to prevent layout shifts

## Task Commits

| Task | Name | Commit | Key Files |
|------|------|--------|-----------|
| 1 | get_camera_frames command and pull hook | 4b8f11a | commands.rs, lib.rs, useCameraFrames.ts |
| 2 | CameraFeed and CameraGrid components | 98f09e3 | camera-feed.tsx, camera-grid.tsx |

## Decisions Made

| Decision | Rationale |
|----------|-----------|
| Pull-based invoke pattern (not Channels/Events) | Channel::send blocks 30-50ms on 3MB payloads; Events not designed for high throughput; invoke lets frontend control rate |
| Ref-based img.src updates | Avoids React reconciliation overhead for 15-30Hz frame updates; only the img element updates, not the React tree |
| Single useCameraFrames in CameraGrid | One pull loop for all four cameras; individual CameraFeed components use per-camera selectors for targeted re-renders |
| FPS badge via ref | FPS changes every frame; using ref avoids React re-render for pure display update |
| cancelAnimationFrame for backpressure | Only the most recent notification triggers a pull; dropped frames preferred over queued frames |

## Deviations from Plan

None -- plan executed exactly as written.

## Verification

- `cargo check` passes (Rust compiles with get_camera_frames command)
- `bun run build` passes (TypeScript compiles with all new files)
- get_camera_frames uses parking_lot::RwLock read lock (microsecond duration)
- useCameraFrames implements rAF-debounced pull pattern with backpressure
- CameraFeed uses `useRef<HTMLImageElement>` for direct img.src updates
- CameraGrid renders 2x2 layout with `grid-cols-2`

## Next Phase Readiness

The camera streaming pipeline is ready for integration:
- `CameraGrid` can be placed in the main App layout (02a-08 integration plan)
- Camera frames flow: Dora IPC -> AppState.camera_frames -> get_camera_frames -> useCameraFrames -> cameraStore -> CameraFeed ref update
- No blockers for subsequent plans

## Self-Check: PASSED
