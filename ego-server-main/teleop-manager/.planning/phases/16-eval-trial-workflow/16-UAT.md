---
status: diagnosed
phase: 16-eval-trial-workflow
source: 16-01-SUMMARY.md, 16-02-SUMMARY.md, 16-03-SUMMARY.md, 16-04-SUMMARY.md
started: 2026-02-18T22:00:00Z
updated: 2026-02-19T12:15:00Z
---

## Current Test

[testing complete]

## Tests

### 1. Model Eval Task Routing
expected: When you select a task with task_type "model_eval", the station shows TrialView with trial idle controls (Start Trial button) instead of the normal data_collection recording UI.
result: pass

### 2. Start Trial & Active Visual Treatment
expected: Clicking "Start Trial" starts recording, switches control mode to policy, and the view shows an amber ring border plus an animated amber bar indicating active trial mode. A trial counter shows "Trial N of M" (or "Trial N" if no target).
result: issue
reported: "Yeah except the amber ring looks awful, get rid of it"
severity: cosmetic

### 3. Countdown Timer During Active Trial
expected: During an active trial with a configured timeout, a floating countdown timer appears showing remaining time. The timer color progresses from green to yellow to red as time runs out.
result: issue
reported: "Yes except this also looks ugly, propose a better ui placement"
severity: cosmetic

### 4. Keyboard Shortcut Gating During Trial
expected: During an active trial, Space (start/stop recording), Escape (discard), and Ctrl+M (mode switch) are disabled and do nothing. F1 (E-stop) still works.
result: pass

### 5. End Trial & Judgment Prompt
expected: Clicking "End Trial" (or E-stop, or timeout) stops recording and shows an inline judgment prompt with three color-coded buttons: Success (green), Partial (yellow), Failure (red). Camera feeds remain visible behind the prompt. If E-stop triggered the termination, the prompt shows that context.
result: pass

### 6. Scoring Page After Judgment
expected: After selecting a judgment (Success/Partial/Failure), a full-page scoring view replaces the entire trial layout. Left column shows trial video replay, right column shows a scrollable rubric form. There is no back button — the only exit is "Submit Scores & Continue".
result: pass

### 7. Rubric Scoring & Custom Dimensions
expected: The scoring form shows standard rubric dimensions (completion, progress, smoothness, speed, safety) each with a 1-5 Likert scale (Poor to Excellent). If the task has custom eval_criteria dimensions, they appear below the standard ones. A free-text notes field is available. All dimensions must be scored before the Submit button enables.
result: pass

### 8. Trial Video Replay
expected: The video player in the scoring page shows recorded trial footage from all cameras. Speed controls allow 0.5x, 1x, and 2x playback. If video is still finalizing when scoring page loads, a spinner shows until the video is ready.
result: skipped
reason: Feature intentionally removed — wasn't going to work cleanly

## Summary

total: 8
passed: 5
issues: 2
pending: 0
skipped: 1

## Gaps

- truth: "Active trial shows amber ring border as visual treatment"
  status: failed
  reason: "User reported: Yeah except the amber ring looks awful, get rid of it"
  severity: cosmetic
  test: 2
  root_cause: "trial-view.tsx lines 391-399: ring-2 ring-amber-500/60 ring-inset bg-amber-500/[0.03] on root div + h-1 animated pulse bar. User wants both removed entirely."
  artifacts:
    - path: "station/src/components/trial-view.tsx"
      issue: "Amber ring + pulse bar visual treatment on lines 391-399"
  missing:
    - "Remove ring-2/ring-amber/ring-inset/bg-amber classes from root div"
    - "Remove the animated pulse bar div"
  debug_session: ""

- truth: "Countdown timer appears as floating element with color progression"
  status: failed
  reason: "User reported: Yes except this also looks ugly, propose a better ui placement"
  severity: cosmetic
  test: 3
  root_cause: "countdown-timer.tsx renders as absolute-positioned floating overlay centered at top of camera grid (top-4 left-1/2). Large 4xl font with card background looks heavy and obtrusive over the camera feeds."
  artifacts:
    - path: "station/src/components/countdown-timer.tsx"
      issue: "Floating centered overlay with large font is visually heavy"
    - path: "station/src/components/trial-view.tsx"
      issue: "Timer mounted inside camera grid container at line 448-450"
  missing:
    - "Move countdown into the rubric panel sidebar or header bar instead of overlaying cameras"
    - "Reduce visual weight (smaller font, subtler styling)"
  debug_session: ""
