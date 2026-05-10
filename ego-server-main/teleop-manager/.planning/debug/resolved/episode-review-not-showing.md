---
status: investigating
trigger: "After stopping a recording, the episode review overlay does NOT appear. The episode counter never increments. Episodes don't seem to be saved at all."
created: 2026-02-08T00:00:00Z
updated: 2026-02-08T00:00:00Z
---

## Current Focus

hypothesis: recordingState transitions to "finalizing" instead of "idle" when recording stops, so the useEffect condition `prev === "recording" && recordingState === "idle"` never fires
test: Search for how recordingState transitions work in backend
expecting: If recordingState goes recording -> finalizing -> idle, the useEffect misses the transition
next_action: Search for recording state machine in Rust backend

## Symptoms

expected: After stopping a recording (recording state transitions from "recording" to "idle"), a glass-morphism review overlay should appear with Keep & Continue / Discard buttons. After accepting, the episode counter should increment.

actual: After stopping a recording, no review overlay appears. Episode counter stays at the same value. Episodes don't appear to be saved.

errors: None reported

reproduction:
1. Select a task from the collection list
2. Start recording an episode
3. Stop the recording
4. Observe: No review overlay appears

started: Unknown (reported as current bug)

## Eliminated

## Evidence

- timestamp: 2026-02-08T00:00:00Z
  checked: task-recording-view.tsx lines 51-74
  found: useEffect monitors recordingState transition with condition `prev === "recording" && recordingState === "idle"`
  implication: completeEpisode only fires if recordingState goes directly from "recording" to "idle"

- timestamp: 2026-02-08T00:00:00Z
  checked: doraStore.ts lines 36-42
  found: recordingState type is `"idle" | "recording" | "finalizing"`
  implication: There's a third state "finalizing" that's not being checked in the transition detection

- timestamp: 2026-02-08T00:00:00Z
  checked: taskStore.ts lines 202-204
  found: completeEpisode() sets showReview=true and stores lastEpisodeSummary
  implication: If completeEpisode is never called, showReview stays false

- timestamp: 2026-02-08T00:00:00Z
  checked: task-recording-view.tsx line 175
  found: EpisodeReview component only renders when `showReview && <EpisodeReview />`
  implication: Without showReview=true, the overlay never appears

- timestamp: 2026-02-08T00:00:01Z
  checked: recorder_node.py lines 276-293
  found: When stop command received, state transitions RECORDING -> FINALIZING (line 282), then after session.finalize(), transitions FINALIZING -> IDLE (line 292)
  implication: The recording state goes through a "finalizing" intermediate state, so the frontend's useEffect never sees "recording" -> "idle" directly

- timestamp: 2026-02-08T00:00:02Z
  checked: recorder_node.py lines 282-283 and 292-293
  found: Status is sent THREE times during stop: once at FINALIZING state, once after finalize completes at IDLE state
  implication: By the time the frontend receives the IDLE status, prevRecordingState.current is already "finalizing", not "recording"

## Resolution

root_cause: The useEffect in task-recording-view.tsx only detects "recording" → "idle" transitions, but when a recording stops, the state goes "recording" → "finalizing" → "idle". The intermediate "finalizing" state causes the useEffect to miss the transition, so completeEpisode() is never called, showReview never becomes true, and the review overlay never appears.

fix:

verification:

files_changed: []
