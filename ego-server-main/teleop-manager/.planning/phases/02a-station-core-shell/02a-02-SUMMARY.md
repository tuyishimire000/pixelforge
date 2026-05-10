---
phase: 02a-station-core-shell
plan: 02
subsystem: station-frontend
tags: [zustand, tauri-ipc, typescript, state-management]
depends_on:
  requires: [01]
  provides: [zustand-stores, tauri-command-bridge, ipc-types]
  affects: [02a-03, 02a-04, 02a-05, 02a-06, 02a-07, 02a-08]
tech_stack:
  added: []
  patterns: [split-zustand-stores, type-safe-invoke-wrappers, error-swallowing-e-stop]
key_files:
  created:
    - station/src/lib/tauri.ts
    - station/src/stores/doraStore.ts
    - station/src/stores/cameraStore.ts
  modified: []
decisions:
  - Two separate Zustand stores (doraStore at 5Hz, cameraStore at 15-30Hz) prevent cross-contamination re-renders
  - All store actions use typed commands wrapper, no raw invoke() calls
  - emergencyStop swallows errors for IPC degradation resilience
  - toggleRecording uses placeholder params until Phase 3 adds task-driven recording
metrics:
  duration: 2min
  completed: 2026-02-06
---

# Phase 2a Plan 02: Zustand State Architecture and Tauri Command Bridge Summary

Type-safe Tauri invoke wrappers for 13 Rust commands, TypeScript types mirroring Python IPC protocol, and two split Zustand stores (doraStore for status at 5Hz, cameraStore for frames at 15-30Hz).

## What Was Done

### Task 1: TypeScript Types and Tauri Invoke Wrappers
Created `station/src/lib/tauri.ts` with:
- 8 exported TypeScript interfaces mirroring `teleop_ipc/ipc_protocol.py`: `ConnectionStatus`, `RecordingInfo`, `TeleopInfo`, `LeaseInfo`, `CameraFrame`, `DoraStatusPayload`, `DiskStatus`, `StartRecordingParams`
- 13 type-safe invoke wrappers in `commands` object: connect, disconnect, getStatus, acquireLease, releaseLease, enableTeleop, disableTeleop, emergencyStop, startRecording, stopRecording, discardRecording, getCameraFrames, getDiskUsage
- 3 event name constants in `EVENTS`: DORA_STATUS, CAMERA_UPDATE, CONNECTION_PROGRESS
- Static import from `@tauri-apps/api/core` (not dynamic imports)

### Task 2: doraStore and cameraStore
Created two separate Zustand stores:

**doraStore** (`station/src/stores/doraStore.ts`):
- Connection slice: `connectionStatus`, `reconnectAttempt`
- Lease slice: `leaseHeld`, `leaseId`, `leaseHolder`
- Recording slice: `isRecording`, `recordingState`, `frameCount`, `durationSecs`, `memoryMb`, `encodingProgress`, `episodeIndex`, `datasetPath`
- Teleop slice: `teleopEnabled`, `leaderConnected`, `followerConnected`, `trackingError`
- 8 action methods: `updateFromStatus`, `connect`, `disconnect`, `acquireLease`, `releaseLease`, `toggleRecording`, `discardRecording`, `toggleTeleop`, `emergencyStop`

**cameraStore** (`station/src/stores/cameraStore.ts`):
- `frames: Record<string, CameraFrame>` -- latest frame per camera key
- `generation: number` -- increment counter for React change detection
- `setFrames(frameList)` -- merges by camera key, overwrites stale frames

## Task Commits

| Task | Name | Commit | Files |
|------|------|--------|-------|
| 1 | TypeScript types and Tauri invoke wrappers | 6953665 | station/src/lib/tauri.ts |
| 2 | doraStore and cameraStore with Zustand | 9b75c84 | station/src/stores/doraStore.ts, station/src/stores/cameraStore.ts |

## Decisions Made

| Decision | Rationale |
|----------|-----------|
| Two separate stores (dora + camera) | High-frequency camera updates must not trigger re-renders of status components; separate stores keep each on its own update cadence |
| All actions through typed commands wrapper | Single source of truth for command names and argument types; no raw invoke() in stores |
| emergencyStop swallows errors | Must attempt to work even during IPC degradation; logging but not throwing preserves resilience |
| Placeholder recording params in toggleRecording | Phase 3 will add task-driven recording with proper dataset_path, task, cameras, episode_index |
| StartRecordingParams spread with `{ ...params }` | TypeScript interface not directly assignable to `Record<string, unknown>` (Tauri's InvokeArgs type); spread creates compatible object literal |

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] StartRecordingParams type incompatibility with invoke()**
- **Found during:** Task 1 verification
- **Issue:** TypeScript interfaces are not assignable to `Record<string, unknown>` (Tauri's `InvokeArgs` type), causing TS2345 error
- **Fix:** Spread params with `{ ...params }` in the invoke wrapper to create an object literal type compatible with `Record<string, unknown>`
- **Files modified:** station/src/lib/tauri.ts
- **Commit:** 6953665

## Verification

- `bun run build` passes with zero TypeScript errors
- All 3 files exist: tauri.ts, doraStore.ts, cameraStore.ts
- Types in tauri.ts match Python IPC protocol structures
- doraStore has 4 state slices and 8+ action methods
- cameraStore is a separate store with frames map and generation counter
- No raw invoke() calls in stores -- all go through typed commands wrapper

## Next Phase Readiness

All subsequent plans (02a-03 through 02a-08) can now import:
- Types from `@/lib/tauri` for TypeScript type safety
- `commands` from `@/lib/tauri` for Rust IPC
- `EVENTS` from `@/lib/tauri` for event subscription
- `useDoraStore` from `@/stores/doraStore` for status state
- `useCameraStore` from `@/stores/cameraStore` for camera frames

No blockers for next plans.

## Self-Check: PASSED
