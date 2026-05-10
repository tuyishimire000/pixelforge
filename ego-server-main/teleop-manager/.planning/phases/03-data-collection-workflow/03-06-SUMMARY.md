---
phase: 03-data-collection-workflow
plan: 06
subsystem: ui
tags: [react, zustand, recording, episode-tracking, task-view, collapsible-card]

# Dependency graph
requires:
  - phase: 03-04
    provides: taskStore with collection selection and task context
  - phase: 02a-station-core-shell
    provides: CameraGrid, RecordingControls, TeleopToggle, EStopButton components
provides:
  - Full-screen task recording view with episode counter
  - Setup instructions component with collapsible objects_list and setup_notes
  - Episode review overlay with Keep/Discard workflow
  - App.tsx task-based navigation (home vs task view)
  - Episode tracking state in taskStore
affects: [03-08, 03-09]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Recording state transition detection via useRef + useEffect for prev state comparison"
    - "Conditional full-screen view pattern: taskContext gates entire layout swap in App.tsx"
    - "Collapsible card pattern with chevron toggle for setup instructions"

key-files:
  created:
    - station/src/components/task-recording-view.tsx
    - station/src/components/setup-instructions.tsx
    - station/src/components/episode-review.tsx
  modified:
    - station/src/stores/taskStore.ts
    - station/src/App.tsx
    - station/src/components/ui/alert.tsx
    - station/src/components/ui/badge.tsx
    - station/src/components/ui/button.tsx
    - station/src/components/upload-indicator.tsx
    - station/src/components/upload-summary.tsx

key-decisions:
  - "Recording-to-idle transition detected via useRef prevState pattern to trigger episode review"
  - "Episode index starts at collection.completed_episodes for resume support"
  - "Task view replaces entire dashboard (not overlay) for focus during recording"

patterns-established:
  - "Full-screen task view: taskContext gates layout swap in OperatorDashboard"
  - "Episode lifecycle: start -> record -> stop -> review -> accept/discard -> next"

# Metrics
duration: 6min
completed: 2026-02-08
---

# Phase 3 Plan 6: Task Recording View Summary

**Full-screen task recording view with episode counter, collapsible setup instructions, and post-episode review overlay with Keep/Discard workflow**

## Performance

- **Duration:** 6 min
- **Started:** 2026-02-08T01:55:17Z
- **Completed:** 2026-02-08T02:01:49Z
- **Tasks:** 2
- **Files modified:** 9

## Accomplishments
- TaskRecordingView: full-screen layout with top bar (task name, "Recording episode N of M" counter, back button), left sidebar (collapsible SetupInstructions), center (CameraGrid), right sidebar (RecordingControls, TeleopToggle)
- SetupInstructions: collapsible card displaying task description, objects_list, setup_notes, and camera list
- EpisodeReview: glass morphism overlay after each episode with duration, frame count, dataset path, progress bar, Keep & Continue / Discard buttons, and Task Complete detection for last episode
- App.tsx navigation: home view (TaskList sidebar + cameras + controls) vs task view (full-screen TaskRecordingView)
- Episode tracking in taskStore: currentEpisodeIndex, showReview, lastEpisodeSummary, startTaskRecording, completeEpisode, acceptEpisode, discardEpisode

## Task Commits

Each task was committed atomically:

1. **Task 1: Create task recording view and setup instructions** - `6b34608` (feat) -- Note: files were created in a prior plan execution commit; episode-review, setup-instructions, task-recording-view, taskStore episode tracking, and UI variant fixes all included
2. **Task 2: Create episode review screen and wire into App** - `1f74d82` (feat) -- App.tsx updated with conditional TaskRecordingView rendering and TaskList sidebar

## Files Created/Modified
- `station/src/components/task-recording-view.tsx` - Full-screen task/recording view with episode counter, camera preview, recording controls
- `station/src/components/setup-instructions.tsx` - Collapsible card with task description, objects_list, setup_notes, cameras
- `station/src/components/episode-review.tsx` - Post-episode review overlay with Keep & Continue / Discard buttons
- `station/src/stores/taskStore.ts` - Added episode tracking state and actions (startTaskRecording, completeEpisode, acceptEpisode, discardEpisode)
- `station/src/App.tsx` - Conditional rendering: taskContext gates TaskRecordingView, home view adds TaskList sidebar
- `station/src/components/ui/alert.tsx` - Added AlertAction export, warning/info/success/error variants, icon prop
- `station/src/components/ui/badge.tsx` - Added inline and chip variants
- `station/src/components/ui/button.tsx` - Added highlight variant
- `station/src/components/upload-indicator.tsx` - Removed unused imports (CloudOff, Loader2)
- `station/src/components/upload-summary.tsx` - Removed unused cn import

## Decisions Made
- Recording-to-idle transition detected via useRef prevState pattern rather than a Zustand subscription, keeping the detection logic co-located with the component that reacts to it
- Episode index starts at `collection.completed_episodes` so resuming a partially-completed collection continues from the right episode number
- Task view replaces the entire dashboard layout (not an overlay) to give the operator maximum focus during task-driven recording

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Fixed pre-existing build errors in UI component variants**
- **Found during:** Task 1 (build verification)
- **Issue:** alert.tsx missing AlertAction export and warning/info/success/error variants; badge.tsx missing inline/chip variants; button.tsx missing highlight variant; upload-indicator.tsx and upload-summary.tsx had unused imports
- **Fix:** Added missing exports, variant definitions, and removed unused imports
- **Files modified:** station/src/components/ui/alert.tsx, badge.tsx, button.tsx, upload-indicator.tsx, upload-summary.tsx
- **Verification:** `npm run build` passes (tsc + vite)
- **Committed in:** 6b34608 (part of Task 1 commit)

---

**Total deviations:** 1 auto-fixed (1 blocking)
**Impact on plan:** Build fix was necessary -- pre-existing type errors in UI components prevented build verification. No scope creep.

## Issues Encountered
- Task 1 files (task-recording-view.tsx, setup-instructions.tsx, episode-review.tsx, taskStore.ts updates) were already committed in a prior plan execution (commit 6b34608 from 03-07). The write operations produced identical content, so git reported no changes. Task 2 (App.tsx wiring) was the net new commit for this plan.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Task recording view is wired and renders correctly
- Episode lifecycle (start, record, review, accept/discard) is ready for integration testing when Dora is connected
- Ready for plan 08 (free recording mode) and plan 09 (keyboard shortcuts for recording)

## Self-Check: PASSED

---
*Phase: 03-data-collection-workflow*
*Completed: 2026-02-08*
