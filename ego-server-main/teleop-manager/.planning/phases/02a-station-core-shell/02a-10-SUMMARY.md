---
phase: 02a-station-core-shell
plan: 10
subsystem: station-ui, ipc, lease
tags: [zustand, lease, tauri, gap-closure, control-node]

# Dependency graph
requires:
  - phase: 02a-station-core-shell (plans 01-09)
    provides: Full station shell with IPC, camera, recording, disk usage, socket alignment
provides:
  - Lease acquisition UI with 5 visual states (acquiring, held, denied, no-lease, disconnected)
  - Auto-acquire detection on connect (frontend mirrors Rust-side auto-acquire)
  - Manual acquire/release via UI buttons
  - Lease never auto-expires (only released on disconnect or explicit release)
  - Recording params use correct camelCase keys for Tauri invoke
affects: [02b-identity-auth, phase-3-recording]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Zustand subscribe pattern for connection transition detection (no middleware needed)"
    - "Lease state change detection in updateFromStatus to prevent premature flag clearing"

key-files:
  created: []
  modified:
    - station/src/stores/doraStore.ts
    - station/src/components/lease-banner.tsx
    - station/src/hooks/useDoraConnection.ts
    - station/src/lib/tauri.ts
    - dora/operators/python/control_node.py

key-decisions:
  - "Lease TTL disabled by default (LEASE_TTL_SECS=0); socket disconnect handles cleanup"
  - "leaseAcquiring cleared only on lease state change, not every status broadcast"
  - "StartRecordingParams uses camelCase (datasetPath, episodeIndex) matching Tauri's auto-conversion"
  - "LeaseBanner uses primitive Zustand selectors per field to prevent cross-slice re-renders"
---

# Plan 02a-10: Lease Acquisition UI & Auto-Acquire

## What Was Built

Closed the lease acquisition gap: operators now see real-time lease state feedback, can manually acquire/release control, and the lease never silently expires during operation.

### Deliverables

1. **Zustand store lease state** (`doraStore.ts`) — Added `leaseAcquiring` boolean that tracks in-flight lease requests. `acquireLease` sets it before IPC call, `updateFromStatus` clears it only when lease state actually changes (not on every 5Hz broadcast). `releaseLease` does optimistic state clear.

2. **Connection transition detection** (`useDoraConnection.ts`) — New `useEffect` with `useDoraStore.subscribe` detects when `connectionStatus` transitions to "connected" and sets `leaseAcquiring: true`, giving the UI a pending indicator while the Rust-side auto-acquire completes.

3. **5-state LeaseBanner** (`lease-banner.tsx`) — Full rewrite from read-only banner to lease control center:
   - **Acquiring**: Loader2 spinner + "Acquiring control lease..." (info variant)
   - **Held**: ShieldCheck + "Control lease active" + Release button (green success)
   - **Denied**: ShieldAlert + "Control lease held by {name}" + Request Lease button (warning)
   - **No lease**: Shield + "No control lease" + Acquire Lease button (info)
   - **Disconnected**: renders null

4. **Recording params fix** (`tauri.ts`, `doraStore.ts`) — `StartRecordingParams` interface changed from snake_case (`dataset_path`) to camelCase (`datasetPath`) matching Tauri's automatic Rust param conversion.

5. **Lease TTL disabled** (`control_node.py`) — Default `LEASE_TTL_SECS` changed from 60 to 0 (disabled). `check_timeout()` returns `False` immediately when `ttl_secs <= 0`. Socket disconnect handler already cleans up crashed clients.

### Commits

| Commit | Type | Description |
|--------|------|-------------|
| 95ecfb6 | feat | Add lease acquisition state to store and wire auto-acquire detection |
| 46c9ab4 | feat | Upgrade LeaseBanner to full lease control component with 5 states |
| 97f3b47 | fix | Use camelCase keys for Tauri start_recording invoke |
| 0bd10e6 | fix | Disable lease TTL auto-expiry by default |

### Deviations

- **Recording params fix (auto-fix)**: Discovered during testing that `start_recording` command failed because TS interface used snake_case keys but Tauri expects camelCase. Fixed `StartRecordingParams` interface and usage.
- **Lease TTL disabled (auto-fix)**: User reported lease expiring during operation. Disabled time-based expiry since Unix socket disconnect handler already cleans up crashed clients.

## Self-Check: PASSED

- [x] doraStore.ts contains `leaseAcquiring` field and updated actions
- [x] lease-banner.tsx handles all 5 states with appropriate UI
- [x] useDoraConnection.ts detects connection transition and sets acquiring state
- [x] TypeScript compiles without errors
- [x] Recording params use correct camelCase keys
- [x] Lease TTL disabled by default
- [x] Human verification: approved
