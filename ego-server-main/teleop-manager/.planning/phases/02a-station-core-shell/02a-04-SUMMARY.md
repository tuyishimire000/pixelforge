---
phase: 02a-station-core-shell
plan: 04
subsystem: station-ipc-bridge
tags: [tauri-commands, react-hooks, zustand, connection-ui, lease-management]
dependency_graph:
  requires:
    - phase: 02a-03
      provides: IPC client with Unix socket, AppState, IpcCommand channel
    - phase: 02a-02
      provides: doraStore, cameraStore, typed commands wrapper, EVENTS constants
    - phase: 02a-01
      provides: Verlet design system, shadcn components (Badge, Alert), theme provider
  provides:
    - 5 Tauri command handlers (connect_dora, disconnect_dora, get_dora_status, acquire_lease, release_lease)
    - get_camera_frames command for pull-based camera pattern
    - useDoraConnection hook (event subscription + auto-connect)
    - ConnectionStatus visual indicator component
    - LeaseBanner read-only mode warning component
    - Glass-morphism header layout in App.tsx
  affects: [02a-05, 02a-06, 02a-07, 02a-08]
tech_stack:
  added: []
  patterns: [async-command-fire-and-forget, primitive-zustand-selectors, glass-morphism-header, serde-rename-for-ts-compat]
key_files:
  created:
    - station/src-tauri/src/commands.rs
    - station/src/hooks/useDoraConnection.ts
    - station/src/components/connection-status.tsx
    - station/src/components/lease-banner.tsx
  modified:
    - station/src-tauri/src/lib.rs
    - station/src-tauri/src/state.rs
    - station/src/App.tsx
key_decisions:
  - "Lease commands fire-and-forget via IPC channel (no await on response); grant/deny arrives via dora:status event"
  - "StatusSnapshot.connection_status renamed to 'connection' via serde to match TypeScript DoraStatusPayload type"
  - "get_camera_frames added to commands.rs for pull-based camera pattern (linter-assisted)"
  - "ConnectionStatus uses primitive selectors (connectionStatus, reconnectAttempt) to prevent cross-slice re-renders"
patterns_established:
  - "Fire-and-forget Tauri commands: send IPC message, drop oneshot receiver, let event system deliver result"
  - "Glass-morphism header: sticky top-0, backdrop-blur-md, bg-card/80, border-b"
  - "Conditional banner pattern: render null when irrelevant state, show alert when active"
duration: 3min
completed: 2026-02-06
---

# Phase 2a Plan 04: Connection UI, Tauri Commands, and Lease Management Summary

**Five Tauri command handlers bridging Rust IPC to React, with useDoraConnection hook for auto-connect and event subscription, ConnectionStatus pill with 4 visual states, and LeaseBanner for read-only mode warning.**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-06T16:30:45Z
- **Completed:** 2026-02-06T16:33:59Z
- **Tasks:** 2
- **Files modified:** 7

## Accomplishments
- Five Tauri command handlers extracted to dedicated commands.rs module: connect_dora, disconnect_dora, get_dora_status, acquire_lease, release_lease (plus get_camera_frames)
- useDoraConnection hook subscribes to "dora:status" Tauri events and auto-connects to Unix socket on mount
- ConnectionStatus component shows colored dot badge with 4 states (green connected, yellow connecting, orange reconnecting with attempt count, red disconnected)
- LeaseBanner conditionally renders warning when another client holds the control lease
- App.tsx restructured with glass-morphism header (backdrop-blur, frosted glass) containing title, connection status, and mode toggle

## Task Commits

Each task was committed atomically:

1. **Task 1: Create Tauri command handlers for connection and lease management** - `c48913c` (feat)
2. **Task 2: Create connection hook, status indicator, lease banner, and wire into App** - `6baef99` (feat)

## Files Created/Modified

- `station/src-tauri/src/commands.rs` - 5 Tauri command handlers + get_camera_frames for IPC bridge
- `station/src-tauri/src/lib.rs` - Module registration, 6 commands in generate_handler![]
- `station/src-tauri/src/state.rs` - StatusSnapshot field renamed via serde for TS compatibility
- `station/src/hooks/useDoraConnection.ts` - Side-effect hook: event subscription + auto-connect
- `station/src/components/connection-status.tsx` - Colored dot badge with 4 connection states
- `station/src/components/lease-banner.tsx` - Read-only warning banner when lease held by another
- `station/src/App.tsx` - Glass-morphism header layout with connection status + mode toggle

## Decisions Made

| Decision | Rationale |
|----------|-----------|
| Lease commands fire-and-forget (no await) | Response comes via dora:status event system, not via invoke return value; avoids blocking UI thread |
| StatusSnapshot.connection_status serde renamed to "connection" | TypeScript DoraStatusPayload uses `connection` field name; serde rename avoids runtime mismatch |
| get_camera_frames added to commands.rs | TypeScript commands wrapper already references `get_camera_frames`; Rust side needed matching handler for pull-based camera pattern |
| Primitive Zustand selectors in ConnectionStatus | `useDoraStore(s => s.connectionStatus)` instead of object selector prevents re-renders from unrelated state changes |
| Default socket path fallback in connect_dora | Empty string maps to `/tmp/teleop_control.sock` for convenience; configurable path can come later |

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] StatusSnapshot field name mismatch with TypeScript type**
- **Found during:** Task 1 (analyzing existing code)
- **Issue:** Rust `StatusSnapshot.connection_status` serializes as `connection_status` but TypeScript `DoraStatusPayload` expects `connection`; would cause silent data loss at runtime
- **Fix:** Added `#[serde(rename = "connection")]` to the `connection_status` field in StatusSnapshot
- **Files modified:** station/src-tauri/src/state.rs
- **Verification:** cargo check passes; field names now align
- **Committed in:** c48913c (Task 1 commit)

**2. [Rule 3 - Blocking] Missing get_camera_frames Rust command**
- **Found during:** Task 2 (linter-assisted)
- **Issue:** TypeScript `commands.getCameraFrames()` invokes `get_camera_frames` but no Rust command handler existed
- **Fix:** Added `get_camera_frames` command to commands.rs reading from parking_lot::RwLock camera frame buffer, registered in generate_handler![]
- **Files modified:** station/src-tauri/src/commands.rs, station/src-tauri/src/lib.rs
- **Verification:** cargo check passes; command registered
- **Committed in:** 6baef99 (Task 2 commit)

---

**Total deviations:** 2 auto-fixed (1 bug, 1 blocking)
**Impact on plan:** Both fixes essential for runtime correctness. No scope creep.

## Issues Encountered

None -- plan executed cleanly with only the two auto-fixed deviations above.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

All subsequent plans can now:
- Import `useDoraConnection` hook in App.tsx (already wired)
- See live connection status via `ConnectionStatus` component
- See lease state warnings via `LeaseBanner` component
- Call all 6 Tauri commands from TypeScript: connect, disconnect, getStatus, acquireLease, releaseLease, getCameraFrames
- Build camera streaming (02a-05) using the get_camera_frames command and dora:camera_update event
- Build teleop controls (02a-06) and recording controls (02a-07) using the IpcCommand::Send pattern

No blockers identified.

## Self-Check: PASSED

---
*Phase: 02a-station-core-shell*
*Completed: 2026-02-06*
