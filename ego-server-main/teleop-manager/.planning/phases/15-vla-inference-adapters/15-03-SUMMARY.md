---
phase: 15-vla-inference-adapters
plan: 03
subsystem: ui
tags: [react, zustand, tauri, inference, metrics, vla, typescript]

# Dependency graph
requires:
  - phase: 15-vla-inference-adapters
    plan: 02
    provides: Rust IPC commands (load_model/unload_model), CombinedStatus.inference field, StatusSnapshot with inference
  - phase: 14-model-management
    plan: 04
    provides: gpu-info-panel visual pattern (frosted glass card, div bars, color coding)
provides:
  - "InferenceMetricsPanel component with loading/active/error states"
  - "DoraStore inference metrics slice (inferenceMs, loadingStage, gpuUtilizationPct, etc.)"
  - "InferenceMetrics TypeScript interface in tauri.ts"
  - "loadModel/unloadModel TypeScript command wrappers and store actions"
  - "updateFromStatus parsing of inference field from status broadcasts"
affects: [16-eval-trials, 17-dashboard]

# Tech tracking
tech-stack:
  added: []
  patterns: [individual-zustand-selectors-for-inference-panel, self-hiding-panel-pattern]

key-files:
  created:
    - station/src/components/inference-metrics-panel.tsx
  modified:
    - station/src/lib/tauri.ts
    - station/src/stores/doraStore.ts
    - station/src/App.tsx

key-decisions:
  - "InferenceMetrics import removed from doraStore -- type flows through DoraStatusPayload.inference, avoiding unused import TS error"
  - "Individual useDoraStore selectors in ActiveView sub-component -- minimizes re-renders for 5Hz inference updates"
  - "Panel self-hides on loadingStage=unloaded AND !modelLoaded -- prevents clutter in teleop-only workflow"
  - "Loading stages use progress dots (not bar) -- cannot determine percentage for sequential stages"

patterns-established:
  - "Self-hiding panel: check both loadingStage and modelLoaded before rendering to handle edge cases"
  - "Sub-component extraction: split ActiveView/LoadingView/ErrorView to isolate selector subscriptions"

# Metrics
duration: 2min
completed: 2026-02-17
---

# Phase 15 Plan 03: Station UI Inference Metrics Summary

**Real-time inference metrics panel with loading stages, latency/GPU bars, and error display, plus doraStore inference state slice and loadModel/unloadModel IPC wrappers**

## Performance

- **Duration:** 2 min
- **Started:** 2026-02-17T00:11:07Z
- **Completed:** 2026-02-17T00:14:03Z
- **Tasks:** 2 (of 3 -- Task 3 is human-verify checkpoint)
- **Files modified:** 4

## Accomplishments
- InferenceMetricsPanel component with four states: hidden, loading (spinner + stage dots), active (latency/actions/GPU bars), error (red banner)
- DoraStore inference metrics slice with 11 fields (inferenceMs, chunkSize, actionsPerSec, loadingStage, gpuUtilizationPct, vramUsedMb, etc.)
- loadModel/unloadModel TypeScript wrappers calling Rust Tauri commands, with optimistic store updates
- updateFromStatus parses inference field from CombinedStatus broadcasts at ~5Hz
- Panel wired into App.tsx controls sidebar between TeleopToggle and RecordingControls

## Task Commits

Each task was committed atomically:

1. **Task 1: Add inference state to doraStore and IPC types** - `8aca318` (feat)
2. **Task 2: Create inference metrics panel component and wire into App** - `61933c9` (feat)

## Files Created/Modified
- `station/src/components/inference-metrics-panel.tsx` - New 249-line component with loading/active/error states, GPU/VRAM bars, latency color coding
- `station/src/lib/tauri.ts` - InferenceMetrics interface, inference field on DoraStatusPayload, loadModel/unloadModel command wrappers
- `station/src/stores/doraStore.ts` - Inference metrics state slice (11 fields), updateFromStatus inference parsing, loadModel/unloadModel actions
- `station/src/App.tsx` - InferenceMetricsPanel import and placement in controls sidebar

## Decisions Made
- Removed InferenceMetrics import from doraStore since type flows implicitly through DoraStatusPayload.inference -- avoids TS6196 unused import error
- Used individual useDoraStore selectors in ActiveView sub-component to minimize re-renders on 5Hz updates
- Panel self-hides when loadingStage === "unloaded" AND !modelLoaded to avoid cluttering teleop-only workflow
- Loading stages use progress dots (not a progress bar) since we cannot determine percentage for sequential model loading stages
- Custom div bars for GPU/VRAM (not shadcn Progress) matching gpu-info-panel pattern per 14-04 decision

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Removed unused InferenceMetrics import**
- **Found during:** Task 1
- **Issue:** TypeScript TS6196 error -- InferenceMetrics imported but only used implicitly via DoraStatusPayload
- **Fix:** Removed explicit import; type flows through DoraStatusPayload.inference field
- **Files modified:** station/src/stores/doraStore.ts
- **Committed in:** 8aca318 (Task 1 commit)

---

**Total deviations:** 1 auto-fixed (1 bug)
**Impact on plan:** Minor import adjustment. No scope creep.

## Issues Encountered

None -- pre-existing Badge variant TS errors in unrelated components (connectivity-badge, episode-history, task-card, task-recording-view) are not caused by this plan.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Full VLA inference UI pipeline complete: station GUI displays real-time inference metrics from status broadcasts
- Task 3 (human-verify checkpoint) awaits end-to-end verification with running Dora dataflow
- Phase 16 (eval trials) can build on the inference panel to add trial management UI

## Self-Check: PASSED

- [x] `station/src/components/inference-metrics-panel.tsx` created (249 lines)
- [x] `station/src/lib/tauri.ts` modified (InferenceMetrics interface + loadModel/unloadModel wrappers)
- [x] `station/src/stores/doraStore.ts` modified (inference metrics slice + actions)
- [x] `station/src/App.tsx` modified (InferenceMetricsPanel wired in)
- [x] Commit `8aca318` exists
- [x] Commit `61933c9` exists
- [x] TypeScript compiles with no new errors

---
*Phase: 15-vla-inference-adapters*
*Completed: 2026-02-17*
