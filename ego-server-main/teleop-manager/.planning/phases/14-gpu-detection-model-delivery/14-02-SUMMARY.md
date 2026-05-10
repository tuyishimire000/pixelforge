---
phase: 14-gpu-detection-model-delivery
plan: 02
subsystem: station
tags: [nvml, gpu, nvidia, tauri, rust, heartbeat]

# Dependency graph
requires:
  - phase: 13-control-mode-infrastructure
    provides: Station Tauri app with heartbeat, AppState, and Tauri commands
provides:
  - NVML GPU detection module (gpu_detect.rs) with detect_gpu() and get_live_stats()
  - GPU static info stored in AppState at startup
  - GPU data in heartbeat payload (static on first send, live every 5s)
  - get_gpu_info and get_gpu_live_stats Tauri commands for frontend
affects: [14-03 model registry, 14-04 model download, 14-05 VRAM gating, 15 VLA inference]

# Tech tracking
tech-stack:
  added: [nvml-wrapper 0.11]
  patterns: [NVML dynamic loading with graceful no-GPU fallback, tiered heartbeat data (static once + live always)]

key-files:
  created:
    - station/src-tauri/src/gpu_detect.rs
  modified:
    - station/src-tauri/Cargo.toml
    - station/src-tauri/src/state.rs
    - station/src-tauri/src/heartbeat.rs
    - station/src-tauri/src/commands.rs
    - station/src-tauri/src/lib.rs

key-decisions:
  - "Init NVML fresh per get_live_stats() call rather than storing a long-lived handle -- cheap at 5s intervals, avoids lifetime/threading issues"
  - "GPU detection runs synchronously in Tauri setup() before heartbeat starts -- prevents first heartbeats from sending null gpu_status"
  - "gpu_static_sent flag resets on connectivity restore so API gets full static info after reconnect"

patterns-established:
  - "NVML graceful degradation: detect_gpu() returns GpuStaticInfo::default() (available=false) on no-GPU systems"
  - "Tiered heartbeat GPU data: static info on first send, live stats every heartbeat"
  - "AtomicBool for one-shot flags in AppState (gpu_static_sent) -- no mutex needed for simple bool"

# Metrics
duration: 3min
completed: 2026-02-15
---

# Phase 14 Plan 02: GPU Detection Summary

**NVML GPU detection via nvml-wrapper with graceful no-GPU fallback, heartbeat integration (static+live), and Tauri commands for real-time GPU polling**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-14T23:50:49Z
- **Completed:** 2026-02-14T23:53:41Z
- **Tasks:** 2
- **Files modified:** 6

## Accomplishments
- GPU detection module that safely handles systems with and without NVIDIA GPUs
- Heartbeat sends GPU static info on first beat (and re-sends after connectivity restore) plus live stats every 5s
- Two Tauri commands (get_gpu_info, get_gpu_live_stats) for station UI GPU info panel
- Zero panics/unwraps in GPU code path -- all NVML errors caught via Option chaining

## Task Commits

Each task was committed atomically:

1. **Task 1: Add nvml-wrapper dependency and create gpu_detect module** - `139cf41` (feat)
2. **Task 2: Heartbeat GPU integration and Tauri GPU commands** - `a9476de` (feat)

## Files Created/Modified
- `station/src-tauri/src/gpu_detect.rs` - NVML GPU detection (detect_gpu, get_live_stats) with GpuStaticInfo and GpuLiveStats structs (115 lines)
- `station/src-tauri/Cargo.toml` - Added nvml-wrapper 0.11 dependency
- `station/src-tauri/src/state.rs` - Added gpu_info (Mutex<GpuStaticInfo>) and gpu_static_sent (AtomicBool) to AppState
- `station/src-tauri/src/heartbeat.rs` - GPU data in build_payload(), gpu_static_sent reset on connectivity restore
- `station/src-tauri/src/commands.rs` - get_gpu_info and get_gpu_live_stats Tauri commands
- `station/src-tauri/src/lib.rs` - mod gpu_detect, synchronous GPU detection in setup(), commands registered

## Decisions Made
- NVML handle initialized fresh per `get_live_stats()` call rather than stored long-lived -- research pitfall #2 confirmed this is cheap at 5s intervals and avoids lifetime complexity
- GPU detection placed in synchronous Tauri `setup()` before heartbeat loop spawn -- prevents sending null gpu_status in early heartbeats (research pitfall #5)
- `gpu_static_sent` uses `AtomicBool` with Relaxed ordering -- no need for stronger ordering since this is a best-effort optimization (at worst, static info is sent twice)

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None

## User Setup Required
None - nvml-wrapper dynamically loads libnvidia-ml.so at runtime. No compile-time NVIDIA dependency. Works on all systems (returns available=false without GPU).

## Next Phase Readiness
- GPU detection foundation complete for model checkpoint delivery (plans 03-06)
- Station reports GPU capabilities to API via heartbeat, enabling VRAM gating
- get_gpu_live_stats ready for station info panel UI (2s polling)
- API heartbeat handler needs update to persist gpu_status.static in station.gpu_info column (plan 03 or later)

## Self-Check: PASSED

---
*Phase: 14-gpu-detection-model-delivery*
*Completed: 2026-02-15*
