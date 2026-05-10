---
phase: 16-eval-trial-workflow
plan: 04
subsystem: station
tags: [react, typescript, zustand, likert, video-player, scoring, rubric, eval]

# Dependency graph
requires:
  - phase: 16-eval-trial-workflow
    plan: 02
    provides: "trialStore with state machine, submitScores action, rubricConfig parsing"
  - phase: 16-eval-trial-workflow
    plan: 03
    provides: "TrialView component with phase-based rendering and scoring placeholder"
provides:
  - "LikertRow: reusable 1-5 discrete Likert scale input component"
  - "TrialVideoPlayer: multi-camera local video player with convertFileSrc, sync playback, finalization gate"
  - "ScoringPage: full-page two-column scoring view (video left, rubric form right)"
  - "Standard + custom rubric scoring with mandatory completion before submit"
  - "Free-text notes field for operator observations"
  - "ScoringPage wired into TrialView as full-page replacement for phase='scoring'"
affects: [phase-17 eval results dashboard, future training pipeline]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "convertFileSrc for local video file playback in Tauri WebView"
    - "Multi-video seek synchronization via onSeeked + ref array"
    - "Full-page phase replacement: ScoringPage replaces TrialView layout entirely"
    - "Local form state (useState) for scoring values, not Zustand (form state != lifecycle state)"

key-files:
  created:
    - station/src/components/likert-row.tsx
    - station/src/components/trial-video-player.tsx
    - station/src/components/scoring-page.tsx
  modified:
    - station/src/components/trial-view.tsx

key-decisions:
  - "ScoringPage replaces entire TrialView layout (not sidebar overlay) for distraction-free scoring"
  - "Scoring form state kept in local useState (not trialStore) since it's transient form data"
  - "Video playback uses convertFileSrc from @tauri-apps/api/core for local file access"
  - "Badge variant=chip for termination context (not outline, which doesn't exist in design system)"

patterns-established:
  - "LikertRow: 5-button discrete selection with Poor/Excellent anchors for standardized rubric scoring"
  - "TrialVideoPlayer: finalization gate pattern (show spinner during recordingState='finalizing')"
  - "Full-page replacement pattern: scoring phase exits normal TrialView layout entirely"

# Metrics
duration: 4min
completed: 2026-02-18
---

# Phase 16 Plan 04: Scoring Page & Video Replay Summary

**Full-page scoring view with 1-5 Likert rubric, multi-camera video replay via convertFileSrc, mandatory scoring validation, and free-text notes**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-17T23:54:47Z
- **Completed:** 2026-02-17T23:58:43Z
- **Tasks:** 2
- **Files modified:** 4

## Accomplishments
- Created LikertRow component providing reusable 1-5 discrete button selection with Poor/Excellent anchor labels
- Created TrialVideoPlayer with multi-camera sync playback, speed controls (0.5x/1x/2x), and finalization gate that shows spinner during video processing
- Created ScoringPage with two-column layout: video replay on left, scrollable rubric form on right with standard dimensions (completion, progress, smoothness, speed, safety) + dynamic custom dimensions from eval_criteria
- Wired ScoringPage into TrialView as a full-page replacement (no back button, no sidebar) enforcing mandatory scoring before proceeding

## Task Commits

Each task was committed atomically:

1. **Task 1: Create LikertRow and TrialVideoPlayer components** - `f099bbd` (feat)
2. **Task 2: Create ScoringPage and wire into TrialView** - `36a0cf2` (feat)

## Files Created/Modified
- `station/src/components/likert-row.tsx` - Reusable 1-5 Likert scale input with discrete buttons and anchor labels
- `station/src/components/trial-video-player.tsx` - Multi-camera local video player with convertFileSrc, sync playback, speed control, and finalization wait
- `station/src/components/scoring-page.tsx` - Full-page scoring view with standard + custom rubric, notes, mandatory validation, and submit action
- `station/src/components/trial-view.tsx` - Replaced scoring placeholder with ScoringPage import; full-page replacement when phase="scoring"

## Decisions Made
- ScoringPage replaces the entire TrialView layout during scoring (not just the sidebar). This enforces the CONTEXT requirement: "Full-page scoring view after trial ends. Clean focus on evaluation, no distractions." The only exit is "Submit Scores & Continue".
- Scoring form state uses local React useState (not trialStore) because scoring values are transient form data that don't need to survive across component unmounts. trialStore manages trial lifecycle, not form state.
- Used `convertFileSrc` from `@tauri-apps/api/core` for local video playback instead of presigned URLs, since videos are on the local filesystem and don't need network access.
- Used Badge `variant="chip"` for termination context badges since the design system has pill/inline/chip variants (not "outline" which is absent from Badge).

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- Full eval trial workflow is complete: start trial -> active recording -> judgment -> scoring -> submit -> next trial
- All 4 plans in Phase 16 have been executed
- Scoring data flows through trialStore.submitScores to the API as structured JSONB metrics
- Video replay works with local files; when episodes are uploaded to S3, the dashboard (Phase 17) can use presigned URLs for remote playback

## Self-Check: PASSED

All 3 created files and 1 modified file verified present. Both task commits (f099bbd, 36a0cf2) verified in git log. SUMMARY.md exists.

---
*Phase: 16-eval-trial-workflow*
*Completed: 2026-02-18*
