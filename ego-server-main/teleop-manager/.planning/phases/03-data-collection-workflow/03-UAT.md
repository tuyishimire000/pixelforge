---
status: diagnosed
phase: 03-data-collection-workflow
source: 03-10-SUMMARY.md, 03-11-SUMMARY.md, 03.1-01-SUMMARY.md, 03.1-02-SUMMARY.md, 03.1-03-SUMMARY.md
started: 2026-02-09T01:00:00Z
updated: 2026-02-09T02:15:00Z
---

## Current Test

[testing complete]

## Tests

### 1. Auto-accept episode on recording complete
expected: After stopping a recording, the episode is automatically accepted — no review overlay appears. The episode counter increments immediately and the episode appears in the episode history sidebar.
result: issue
reported: "post recording processing of the video takes a long time especially for long videos. either we find a way to speed this process up or we need to find a way to make it async cos it is a big waste"
severity: major

### 2. Episode history fits in sidebar without horizontal scroll
expected: Episode history rows fit within the w-72 sidebar without horizontal scroll. Two-line stacked layout: episode label + stats on row 1, upload status on row 2. Delete button is visible without scrolling.
result: pass

### 3. Episode display numbering is gap-free after deletion
expected: After deleting an episode, remaining episodes renumber sequentially (Ep 1, Ep 2, Ep 3) — no gaps like "Ep 1, Ep 3". The underlying episode_index is preserved internally but display uses position.
result: pass

### 4. Upload status badges appear on episodes
expected: Each episode in the history list shows an upload status indicator (queued/uploading/uploaded/failed) — not blank/missing.
result: pass

### 5. Upload summary panel visible
expected: A global upload summary panel is visible in the controls sidebar showing queue depth, active upload progress, and status counts. Appears in both home view and task recording view.
result: pass

### 6. Task card progress bar updates after recording
expected: After recording an episode, the task card in the sidebar shows updated progress (e.g., "1 of 50 episodes"). The progress bar increments without needing to refresh or re-select the task.
result: issue
reported: "in the nav it shows Recording episode 9 of 50, 8 completed, 16% which is contradictory. while in the homepage or main page the individual task progress never updates"
severity: major

### 7. Episode counter correct on task re-selection
expected: After selecting a task, recording episodes, going back to home, then re-selecting the same task — the episode counter shows the correct next episode number (not resetting to 0 or showing a stale count).
result: issue
reported: "it doesnt go to 0 however it does not handle the deletion of episodes well. it still acts like all the deleted episodes are still in the database when they have been deleted"
severity: major

### 8. Episodes persist across app restart
expected: After recording episodes and restarting the app, previously recorded episodes appear in the episode history for the selected task (loaded from SQLite on startup).
result: pass

## Summary

total: 8
passed: 5
issues: 3
pending: 0
skipped: 0

## Gaps

- truth: "Episode is auto-accepted quickly after recording stops"
  status: failed
  reason: "User reported: post recording processing of the video takes a long time especially for long videos. either we find a way to speed this process up or we need to find a way to make it async cos it is a big waste"
  severity: major
  test: 1
  root_cause: "session.finalize() in recorder_node.py:307 runs synchronously, blocking the Dora event loop during ffmpeg H.264 encoding. Sequential per-camera encoding with CPU-only JPEG-to-BGR decode in encoder.rs:105-184 is the hot path."
  artifacts:
    - path: "dora/operators/python/recorder_node.py"
      issue: "line 307: synchronous session.finalize() blocks event loop"
    - path: "dora/operators/rust/teleop_recorder/src/lib.rs"
      issue: "lines 368-436: sequential camera finalization loop"
    - path: "dora/operators/rust/teleop_recorder/src/encoder.rs"
      issue: "lines 105-184: JPEG decode + ffmpeg pipe (slow inner loop)"
    - path: "dora/operators/rust/teleop_recorder/src/video_writer.rs"
      issue: "lines 170-201: per-camera ffmpeg subprocess wait"
  missing:
    - "Move session.finalize() to background thread in recorder_node.py"
    - "Parallelize camera encoding via rayon or std::thread in lib.rs"
    - "Consider streaming JPEG directly to ffmpeg (-f image2pipe -c:v mjpeg) to skip decode"
  debug_session: ".planning/debug/slow-video-processing.md"
- truth: "Episode counter reflects actual episode count after deletions on task re-selection"
  status: failed
  reason: "User reported: it doesnt go to 0 however it does not handle the deletion of episodes well. it still acts like all the deleted episodes are still in the database when they have been deleted"
  severity: major
  test: 7
  root_cause: "Three compounding bugs: (1) selectCollection uses max(episode_index)+1 instead of counting actual episodes — deleted middle episodes don't reduce counter; (2) deleteEpisode never recalculates currentEpisodeIndex; (3) API never decrements completed_episodes on episode discard"
  artifacts:
    - path: "station/src/stores/taskStore.ts"
      issue: "lines 145-156: selectCollection uses max(episode_index)+1"
    - path: "station/src/stores/taskStore.ts"
      issue: "lines 275-301: deleteEpisode never updates currentEpisodeIndex"
    - path: "api/routers/episodes.py"
      issue: "lines 55-80: update_episode never decrements collection completed_episodes"
  missing:
    - "Recalculate currentEpisodeIndex in deleteEpisode after refreshing episode list"
    - "Consider using localEpisodes.length for display count vs max(index)+1 for next index"
    - "API: decrement completed_episodes when episode transitions to discarded"
  debug_session: ".planning/debug/episode-counter-after-deletion.md"
- truth: "Task card progress updates after recording an episode"
  status: failed
  reason: "User reported: in the nav it shows Recording episode 9 of 50, 8 completed, 16% which is contradictory. while in the homepage or main page the individual task progress never updates"
  severity: major
  test: 6
  root_cause: "Two compounding bugs: (1) Frontend: completeEpisode optimistically updates selectedCollection but not the collections[] array that TaskCard reads from; (2) Backend: neither create_episode nor sync push increments TaskCollection.completed_episodes — the API always returns stale value"
  artifacts:
    - path: "station/src/stores/taskStore.ts"
      issue: "lines 247-256: optimistic update targets selectedCollection, not collections[] array"
    - path: "api/routers/episodes.py"
      issue: "lines 30-39: create_episode never increments collection completed_episodes"
    - path: "api/routers/sync.py"
      issue: "lines 59-91: _handle_create_episode never increments collection completed_episodes"
    - path: "station/src/components/task-recording-view.tsx"
      issue: "lines 148-166: 'Recording episode N' label is ambiguous"
  missing:
    - "In completeEpisode, also update matching entry in collections[] array"
    - "API: increment completed_episodes on episode creation (or compute via COUNT query)"
    - "Reword nav label to remove ambiguity (e.g. 'Up next: Episode 9 of 50')"
  debug_session: ".planning/debug/task-progress-not-updating.md"
