# Phase 16: Eval Trial Workflow - Context

**Gathered:** 2026-02-17
**Status:** Ready for planning

<domain>
## Phase Boundary

Operator can run a complete eval trial: policy drives the robot autonomously, operator monitors and evaluates the outcome against task-specific success conditions, and the trial is recorded with video evidence. This phase covers the station-side trial lifecycle, condition-based scoring UX, and video capture. Dashboard trial viewing and model registration are Phase 17. Analytics are Phase 18.

</domain>

<decisions>
## Implementation Decisions

### Trial start & lifecycle
- One-click start: "Start Trial" immediately begins recording and switches to policy mode. No confirmation dialog.
- "Start Trial" replaces "Start Recording" when a model_eval task is active. Same button position, different label and behavior.
- Trials are numbered within a task. Operator sees "Trial 3 of 10" (if target count set) or "Trial 3".
- Auto-switch to policy mode on start. Operator positions the robot before hitting start, not after.

### Monitoring during trial
- Camera feeds remain visible with inference metrics overlay (latency ms, actions/sec from Phase 15 panel) plus prominent countdown timer.
- Countdown timer is large and prominent, visible at a glance. Color-coded: green -> yellow -> red as time runs low.
- E-stop only during trials. No mid-trial intervention (no teleop nudge and re-engage). Clean separation between policy and human control.
- Colored border or background tint distinguishes trial mode from normal teleop. Operator should never forget they're in autonomous eval mode.

### Termination & judgment
- "End Trial" button stops the robot and recording. Operator goes directly to the conditions scoring form (no judgment prompt — result is auto-derived from conditions).
- E-stop during trial: robot stops, recording stops, operator goes to conditions form. E-stop may be precautionary, not necessarily a failure.
- Timeout expiry: auto-marked as failure. Robot stops, recording stops, operator goes to conditions form.
- Policy error (model crash, inference failure): auto-fail with clear error message shown to operator (e.g., "Inference crashed: CUDA OOM"), then conditions form.

### Success conditions scoring form
- Manager defines ordered success conditions per task (binary, categorical, numeric). Binary conditions marked "required" form sub-task stages.
- Operator answers each condition after trial ends. Binary conditions rendered as large Yes/No toggles. Categorical as dropdown. Numeric as input with min/max.
- Trial result auto-derived: all required conditions pass → success, any fail → failure. No subjective judgment prompt.
- Trial progress auto-derived: stages_passed / stages_total (e.g., 2/3 = 0.667). Displayed as progress bar.
- Required conditions shown first in stage order. Non-required observations shown below a divider.
- Full-page scoring view after trial ends. Clean focus on evaluation, no distractions.
- Scoring is mandatory before starting the next trial. Ensures every trial has evaluation data.
- Free-text notes field for operator observations.
- Condition templates provided for common tasks (pick-and-place, insertion, wiping, pouring, assembly).

### Claude's Discretion
- Exact visual treatment of the trial-active border/tint (color, opacity, animation)
- Countdown timer placement and typography
- Conditions form layout and component choices
- Video player implementation on scoring page (reuse existing video infrastructure)
- Judgment prompt design (modal, inline, etc.)
- Trial state machine implementation details

</decisions>

<specifics>
## Specific Ideas

- "Start Trial" replaces "Start Recording" contextually based on task type -- same position, different behavior
- Timer color progression (green -> yellow -> red) should be obvious enough to notice from peripheral vision while watching the physical robot
- Scoring page is a full page, not a modal -- operator is in "evaluation" mindset, not rushing back to controls
- E-stop doesn't auto-fail because sometimes operators hit it precautiously (robot was fine but approaching a boundary)

</specifics>

<deferred>
## Deferred Ideas

None -- discussion stayed within phase scope

</deferred>

---

*Phase: 16-eval-trial-workflow*
*Context gathered: 2026-02-17*
