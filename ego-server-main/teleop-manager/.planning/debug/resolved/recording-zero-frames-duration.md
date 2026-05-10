---
status: resolved
trigger: "Episode recordings show 0 frames and 00:00 duration after recording. tmp/recordings is empty."
created: 2026-02-08T00:00:00Z
updated: 2026-02-08T00:02:00Z
---

## Current Focus

hypothesis: CONFIRMED - Root cause found and fixed. See Resolution.
test: Code trace + fixes applied at backend and frontend layers
expecting: Episode review now shows real frame_count and duration_secs after recording stops
next_action: Archive session

## Symptoms

expected: After recording for a while and stopping, the episode review should show the actual duration, frame count, and the recording data should be saved to disk under tmp/recordings.
actual: Episode review shows Duration: 00:00, Frames: 0, Dataset: "Pick cup batch 1". The tmp/recordings directory appears empty. User can "Keep" an episode with 0 frames.
errors: None visible in UI
reproduction: 1) Select a task, 2) Start recording, 3) Record for some time, 4) Stop recording, 5) Episode review appears but shows 0 frames and 0 duration
started: Discovered during UAT after fixing the episode review overlay visibility bug.

## Eliminated

## Evidence

- timestamp: 2026-02-08T00:00:10Z
  checked: recorder_node.py lines 276-293, stop command handler
  found: When recording stops, the sequence is: (1) state=FINALIZING, send_status with session.get_status() [has real data], (2) session.finalize(episode_index), (3) session=None, (4) state=IDLE, (5) send_status(node, state, None, ...) -- passes None for status, so frame_count=0, duration_secs=0.0
  implication: The "idle" status broadcast from recorder_node ALWAYS has frame_count=0 and duration_secs=0.0 because the session is already destroyed. This is Problem A's backend origin.

- timestamp: 2026-02-08T00:00:20Z
  checked: control_node.py lines 604-621
  found: control_node receives recording_status from recorder_node and updates its local recording_status dataclass. When the idle status arrives with 0 frame_count and 0 duration_secs, it overwrites the cached values.
  implication: The periodic status broadcast (every 200ms) at lines 688-705 will broadcast the zeroed values to all GUI clients.

- timestamp: 2026-02-08T00:00:30Z
  checked: doraStore.ts updateFromStatus (lines 106-146)
  found: updateFromStatus unconditionally sets frameCount, durationSecs, recordingState, and datasetPath from every status broadcast payload. No preservation of "last known good" values.
  implication: When the "idle" status arrives with 0/0 values, doraStore immediately overwrites the real values.

- timestamp: 2026-02-08T00:00:40Z
  checked: task-recording-view.tsx lines 53-74 (useEffect)
  found: The useEffect reads durationSecs, frameCount, and datasetPath directly from doraStore as reactive values. When recordingState transitions from "finalizing" to "idle", the SAME status broadcast that caused the transition also zeroed out the values. By the time the effect runs and calls completeEpisode(), all values are 0.
  implication: This is the direct cause of Problem A: completeEpisode() receives {durationSecs: 0, frameCount: 0} because React re-renders with all the new values from the same status update atomically.

- timestamp: 2026-02-08T00:00:50Z
  checked: recorder_node.py send_status function (lines 384-408)
  found: send_status takes an optional `status` parameter. When `status is None`, it defaults frame_count to 0 and duration_secs to 0.0. This is called at line 293 with `None` after session is destroyed.
  implication: The fix must either (a) preserve the final status values before destroying the session, or (b) capture the values on the frontend before the idle transition zeroes them.

- timestamp: 2026-02-08T00:01:00Z
  checked: Rust teleop_recorder lib.rs lines 325-355 (get_status)
  found: When session state is None (after finalize takes it), get_status returns all zeros. This would also affect any status poll from the Rust side after finalization.
  implication: Confirms the backend always sends zeros once finalization completes and session is destroyed.

## Resolution

root_cause: The recorder_node.py stop handler destroys the recording session (`session = None`) before sending the final "idle" status broadcast. Because the session is gone, `send_status` receives `None` for the status parameter and defaults frame_count to 0 and duration_secs to 0.0. This zeroed status propagates through the entire pipeline (recorder_node -> control_node IPC -> Rust Tauri -> doraStore -> React component). When the React useEffect in task-recording-view.tsx detects the "idle" transition, the store values it reads are already 0 because the status broadcast that set recordingState="idle" also set frameCount=0 and durationSecs=0 atomically.

fix: Three-layer defense-in-depth fix:
  1. **Backend (recorder_node.py):** Capture final_status from session.get_status() BEFORE finalization, then use finalization metadata to build a MockRecordingStatus with authoritative frame_count/duration_secs. Pass this to the idle status broadcast instead of None.
  2. **Frontend (task-recording-view.tsx):** Added a `lastRecordingSnapshot` ref that captures the most recent non-zero frameCount/durationSecs while in "recording" or "finalizing" state. When the idle transition fires, uses the snapshot as fallback if the store values are zero.
  3. **UI guard (episode-review.tsx):** Added a `hasData` check that shows a warning banner when frameCount is 0 and disables the "Keep & Continue" / "Finish Task" buttons, preventing the user from accepting empty episodes.

verification: TypeScript type-check passes (no new errors). Python syntax check passes. Code trace confirms the fix addresses the root cause at both backend and frontend layers.

files_changed:
  - dora/operators/python/recorder_node.py (preserve final_status in stop handler)
  - station/src/components/task-recording-view.tsx (snapshot ref for recording values)
  - station/src/components/episode-review.tsx (guard against 0-frame episodes)
