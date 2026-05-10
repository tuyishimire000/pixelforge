---
status: resolved
trigger: "Two related bugs: (1) Every recording saves as episode 0, overwriting the previous episode instead of incrementing. (2) All recordings go to the same dataset path (/tmp/recordings) regardless of which task is selected."
created: 2026-02-08T00:00:00Z
updated: 2026-02-08T00:05:00Z
---

## Current Focus

hypothesis: CONFIRMED and FIXED
test: N/A
expecting: N/A
next_action: Archive

## Symptoms

expected:
1. Each new recording within a task should increment the episode number (0, 1, 2, etc.)
2. Each task should have its own independent dataset directory
3. When switching tasks, episode counter should reflect existing episodes in that task's dataset

actual:
1. Every recording saves as "episode 0", overwriting previous episodes
2. All recordings go to /tmp/recordings regardless of selected task
3. Logs show "dataset=/tmp/recordings" with "Task: default"

errors: No errors -- recorder completes successfully but always uses episode 0 and same dataset path

reproduction:
1. Start Dora dataflow
2. Select a task in the UI
3. Record episode -> logs show "episode 0 saved"
4. Record another episode -> logs show "episode 0 saved" again (overwritten)
5. Check /tmp/recordings -- only one episode exists

started: Never worked correctly. Recorder was just verified functional for first time.

## Eliminated

## Evidence

- timestamp: 2026-02-08T00:00:30Z
  checked: Full data flow from frontend to recorder
  found: |
    The frontend sends dataset_name (a plain name like "my-collection") and
    episode_index (from taskStore.currentEpisodeIndex) to the recorder via:
    taskStore.ts -> Tauri commands.rs -> IPC -> control_node.py -> recorder_node.py.

    recorder_node.py line 256 used `cmd.dataset_path or fallback` which treated
    the dataset_name as a full path. Since dataset_name is just a name string
    (not an absolute path), it was used directly as the dataset path instead of
    being joined with dataset_root.

    recorder_node.py line 295 used `cmd.episode_index` from the frontend,
    but the frontend's counter was not reliably synchronized with what was
    actually on disk.
  implication: Both bugs stem from recorder_node.py trusting frontend values without validation

- timestamp: 2026-02-08T00:00:45Z
  checked: Rust RecordingSession (lib.rs) and DatasetManager (dataset.rs)
  found: |
    RecordingSession.finalize(episode_index) uses the passed index for file naming.
    DatasetManager.get_next_episode_index() exists and correctly scans parquet
    files on disk, but was NEVER CALLED by the Python orchestration layer.
  implication: The infrastructure for auto-detection exists but was unused

- timestamp: 2026-02-08T00:01:00Z
  checked: task-recording-view.tsx episode lifecycle
  found: |
    The component detects recording->idle transitions and calls completeEpisode.
    It was passing currentEpisodeIndex from taskStore (the frontend counter)
    rather than the recorder's actual episode index from doraStore.
  implication: Even when the lifecycle worked, it could desync from the recorder

## Resolution

root_cause: |
  TWO ROOT CAUSES in recorder_node.py:

  1. **Episode counter always 0:** The recorder used the frontend's episode_index
     (cmd.episode_index) which could be 0 if the frontend lifecycle didn't complete.
     The Rust DatasetManager had get_next_episode_index() for scanning existing
     parquet files on disk, but this was never called from Python.

  2. **All recordings to same path:** The recorder treated cmd.dataset_path as a
     full path. The frontend sends a dataset_name string (e.g. "my-collection"),
     not a full path. The recorder should join dataset_root + dataset_name to
     create per-task directories like ./datasets/my-collection/.

fix: |
  1. **recorder_node.py** -- Added _get_next_episode_index() helper that scans
     data/chunk-000/ for existing episode_*.parquet files and returns next index.
     This is now called on every "start" command, making the recorder the
     authoritative source of episode numbering (ignores frontend value).

  2. **recorder_node.py** -- Changed dataset path logic: if cmd.dataset_path is
     not an absolute path, it's joined with dataset_root. Absolute paths are
     used as-is. Empty/missing falls back to dataset_root/default_dataset.

  3. **task-recording-view.tsx** -- Now captures the recorder's episode index
     from doraStore (which comes from recorder status broadcasts) and passes it
     to completeEpisode instead of the frontend's counter.

  4. **taskStore.ts** -- acceptEpisode now uses lastEpisodeSummary.episodeIndex + 1
     (the recorder's actual index) rather than blindly incrementing the counter.

verification: |
  - Python syntax check passes
  - TypeScript type check passes (no new errors; pre-existing badge variant
    errors are unrelated)
  - Logic verified by tracing the full data flow:
    * Frontend sends dataset_name "my-collection" -> recorder joins with
      dataset_root to get "./datasets/my-collection"
    * Recorder scans ./datasets/my-collection/data/chunk-000/ for existing
      episode parquet files -> returns 0 for empty dir, N+1 for existing episodes
    * Episode saved with auto-detected index -> no overwrites
    * Recorder broadcasts actual index -> frontend picks it up for display

files_changed:
  - dora/operators/python/recorder_node.py
  - station/src/components/task-recording-view.tsx
  - station/src/stores/taskStore.ts
