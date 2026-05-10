---
phase: 16-eval-trial-workflow
plan: 03
subsystem: station
tags: [react, typescript, zustand, trial-ui, eval, judgment, conditional-routing]

# Dependency graph
requires:
  - phase: 16-eval-trial-workflow
    plan: 01
    provides: "Trial CRUD Tauri commands, TaskContext.task_type field, model_id, eval_criteria"
  - phase: 16-eval-trial-workflow
    plan: 02
    provides: "trialStore state machine, CountdownTimer component, initTrialSubscriptions, keyboard shortcut gating"
provides:
  - "TrialView full-screen component with idle/active/judging/scoring phase rendering"
  - "JudgmentPrompt inline component with Success/Partial/Failure color-coded buttons"
  - "Conditional routing in TaskRecordingView: model_eval -> TrialView, data_collection -> existing flow"
  - "Amber ring/tint visual treatment + animated bar during active trial"
  - "Trial counter showing 'Trial N of M' or 'Trial N'"
affects: [16-04 scoring page replaces placeholder in TrialView scoring phase]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Phase-dependent sidebar rendering via switch on trialStore.phase"
    - "Sub-component decomposition for sidebar phases to isolate hook usage and minimize re-renders"
    - "Conditional routing via task_type at component top-level (before hooks)"

key-files:
  created:
    - station/src/components/trial-view.tsx
    - station/src/components/judgment-prompt.tsx
  modified:
    - station/src/components/task-recording-view.tsx

key-decisions:
  - "TrialView sidebar uses sub-components (IdleSidebar, ActiveSidebar, JudgingSidebar) to isolate hooks per phase and prevent unnecessary re-renders"
  - "Conditional routing placed after hooks in TaskRecordingView to satisfy React rules of hooks"
  - "Scoring phase renders placeholder div for Plan 04 to replace with ScoringPage import"

patterns-established:
  - "Phase-dependent sidebar: each trial phase gets its own sidebar sub-component"
  - "Visual treatment pattern: ring-2 + bg tint + animate-pulse bar for active state indication"
  - "Inline judgment (not modal): keeps camera feeds visible for operator reference"

# Metrics
duration: 3min
completed: 2026-02-18
---

# Phase 16 Plan 03: Trial Station UI Summary

**TrialView full-screen component with amber active-state visual treatment, phase-dependent sidebar controls, inline JudgmentPrompt, and conditional routing from TaskRecordingView for model_eval tasks**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-17T23:53:53Z
- **Completed:** 2026-02-17T23:56:35Z
- **Tasks:** 2
- **Files modified:** 3

## Accomplishments
- Created TrialView component handling all 4 trial phases (idle/active/judging/scoring) with phase-appropriate sidebar controls
- Implemented amber ring + animated bar visual treatment so operator always knows they are in eval mode
- Created JudgmentPrompt inline component with color-coded Success/Partial/Failure buttons and context-aware E-stop messaging
- Wired conditional routing in TaskRecordingView to render TrialView for model_eval tasks while preserving data_collection flow

## Task Commits

Each task was committed atomically:

1. **Task 1: Create TrialView component with trial controls and visual treatment** - `193ff0c` (feat)
2. **Task 2: Create JudgmentPrompt and wire conditional routing** - `0abbad2` (feat)

## Files Created/Modified
- `station/src/components/trial-view.tsx` - Full-screen trial view with idle/active/judging/scoring phases, amber visual treatment, countdown timer overlay, trial counter
- `station/src/components/judgment-prompt.tsx` - Inline judgment selection with Success/Partial/Failure color-coded buttons and E-stop context awareness
- `station/src/components/task-recording-view.tsx` - Added TrialView import and model_eval routing conditional

## Decisions Made
- Used sub-components (IdleSidebar, ActiveSidebar, JudgingSidebar, ScoringPlaceholder) for each phase's sidebar content, isolating hooks and preventing cross-phase re-renders
- Placed routing conditional after hooks in TaskRecordingView to satisfy React rules of hooks -- hooks remain unconditional, early return happens after
- Scoring phase renders a placeholder div that Plan 04 will replace with the actual ScoringPage import
- JudgmentPrompt is inline (not modal) to keep camera feeds visible so operator can reference robot's final state during judgment

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- TrialView is ready for Plan 04 scoring page integration (replace ScoringPlaceholder)
- All 4 trial phases have UI coverage: idle (Start Trial), active (End Trial + stats), judging (JudgmentPrompt), scoring (placeholder)
- Cross-store subscriptions initialized on TrialView mount via initTrialSubscriptions()

## Self-Check: PASSED

All 3 created/modified files verified present. Both task commits (193ff0c, 0abbad2) verified in git log. SUMMARY.md exists.

---
*Phase: 16-eval-trial-workflow*
*Completed: 2026-02-18*
