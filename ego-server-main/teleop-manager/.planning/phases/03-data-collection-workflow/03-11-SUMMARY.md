---
phase: 03-data-collection-workflow
plan: 11
subsystem: station-ui
tags: [react, zustand, upload, episode-history, auto-accept]

requires:
  - "03-05: Upload store and UploadIndicator/UploadSummary components"
  - "03-06: Episode history component"
  - "03-08: Task recording view and task store"
  - "03-10: Episode persistence (SQLite episode table)"

provides:
  - "Auto-accept episodes on recording completion (no review overlay)"
  - "Compact episode history rows fitting w-72 sidebar"
  - "Upload badges visible (uploadStore initialized on mount)"
  - "UploadSummary rendered in both home and task view sidebars"
  - "Task card progress bars refresh after episode acceptance"

affects:
  - "Future UAT passes should see all 5 gaps closed"

tech-stack:
  added: []
  patterns:
    - "Optimistic UI update for collection progress on episode accept"
    - "Fire-and-forget async finalization from sync Zustand action"

key-files:
  created: []
  modified:
    - station/src/stores/taskStore.ts
    - station/src/components/task-recording-view.tsx
    - station/src/components/episode-history.tsx
    - station/src/App.tsx

key-decisions:
  - id: "03-11-01"
    decision: "Auto-accept replaces review overlay (showReview never set to true)"
    rationale: "User explicitly requested removal of review overlay in favor of auto-accept"
  - id: "03-11-02"
    decision: "Optimistic update of selectedCollection.completed_episodes in completeEpisode"
    rationale: "Task card progress bar updates immediately without waiting for API round-trip"
  - id: "03-11-03"
    decision: "Episode history rows use stacked 2-line layout instead of fixed-width columns"
    rationale: "Fixed-width columns (w-20 + w-16 + w-20 = 332px) exceeded 288px sidebar; stacked layout uses flex wrapping"

duration: 3min
completed: 2026-02-08
---

# Phase 03 Plan 11: UAT Gap Closure (5 Fixes) Summary

Auto-accept episodes, compact episode rows for w-72 sidebar, initialize uploadStore for badges, render UploadSummary in both sidebars, refresh task card progress after finalization.

## Performance

| Metric | Value |
|--------|-------|
| Duration | 3min |
| Tasks | 2/2 |
| Deviations | 0 |

## Accomplishments

1. **Removed review overlay, auto-accept episodes (UAT #8):** `completeEpisode` now fires finalization and increments the episode counter immediately. `EpisodeReview` component import and render removed from `task-recording-view.tsx`. `showReview` is never set to `true`.

2. **Compact episode history rows (UAT #10):** Replaced fixed-width column layout (w-20 + w-16 + w-20 = ~332px) with a stacked 2-line layout: episode label + inline stats on row 1, upload indicator on row 2. Fits comfortably in 288px (w-72) sidebar. Removed unused `Clock` and `Layers` icon imports.

3. **Upload badges appear (UAT #11):** Added `useEffect` in `OperatorDashboard` that calls `useUploadStore.getState().initialize()` on mount and `dispose()` on unmount. This starts the event listener, polling, and initial queue fetch.

4. **UploadSummary rendered in sidebars (UAT #12):** Added `<UploadSummary />` to the controls sidebar in both `App.tsx` (home view, after DiskUsage) and `task-recording-view.tsx` (task view, after RecordingControls).

5. **Task card progress bars refresh (UAT #13):** `finalizeCurrentEpisode` now calls `get().refreshCollections()` after episode lists are refreshed. `completeEpisode` also optimistically updates `selectedCollection.completed_episodes`.

## Task Commits

| Task | Name | Commit | Files |
|------|------|--------|-------|
| 1 | Remove review overlay, auto-accept episodes, and refresh collections | `14a3b2f` | taskStore.ts, task-recording-view.tsx |
| 2 | Compact episode history rows, initialize uploadStore, render UploadSummary | `d36f2af` | episode-history.tsx, App.tsx, task-recording-view.tsx |

## Files Modified

- `station/src/stores/taskStore.ts` -- completeEpisode auto-accepts, finalizeCurrentEpisode calls refreshCollections, optimistic selectedCollection update
- `station/src/components/task-recording-view.tsx` -- removed EpisodeReview import/render/showReview gate, added UploadSummary to right sidebar
- `station/src/components/episode-history.tsx` -- compact 2-line row layout, removed Clock/Layers icons, removed fixed-width columns
- `station/src/App.tsx` -- added uploadStore initialization useEffect, imported and rendered UploadSummary in controls sidebar

## Decisions Made

| ID | Decision | Rationale |
|----|----------|-----------|
| 03-11-01 | Auto-accept replaces review overlay | User explicitly requested removal of review overlay |
| 03-11-02 | Optimistic update of completed_episodes | Task card progress bar updates instantly without API round-trip |
| 03-11-03 | Stacked 2-line episode row layout | Fixed-width columns exceeded sidebar width; flex layout adapts |

## Deviations from Plan

None -- plan executed exactly as written.

## Issues Encountered

- Pre-existing TypeScript errors in Badge variant types (design system mismatch) caused `tsc` to fail, but `vite build` succeeds. These are not related to this plan's changes.

## Next Phase Readiness

All five UAT gaps (8, 10, 11, 12, 13) are addressed. The station UI now:
- Auto-accepts episodes without a review overlay
- Displays episode history compactly in the sidebar
- Shows upload status badges (uploadStore initialized)
- Renders the UploadSummary panel in both views
- Refreshes task card progress after each episode

## Self-Check: PASSED
