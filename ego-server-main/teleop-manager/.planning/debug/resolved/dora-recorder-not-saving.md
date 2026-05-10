---
status: fixing
trigger: "dora-recorder-not-saving — When recording an episode, nothing saves to tmp/recordings. The Dora recorder node does not appear to produce any output files."
created: 2026-02-08T00:00:00Z
updated: 2026-02-08T19:50:00Z
---

## Current Focus

hypothesis: TWO issues: (1) cameras=[] sent via task recording path (fixed), (2) recorder sessions start but finalize produces zero files — likely frames are not being pushed during recording, causing finalize to error with "No frames recorded"
test: Added diagnostic logging to recorder_node.py — restart dataflow and test recording to see exact frame counts and errors
expecting: Diagnostics will reveal whether frames arrive at recorder, whether push_frame succeeds, and what error finalize throws
next_action: User must restart Dora dataflow to pick up diagnostic logging changes, then test a recording cycle

## Symptoms

expected: When a user starts and stops a recording via the UI, the Dora recorder node should save recorded data (camera frames, etc.) to tmp/recordings/. Episodes should be created and saved.
actual: Nothing saves to tmp/recordings at all. The recorder node appears to not work at all. No files are created.
errors: "[TAURI] Couldn't find callback id 3669413817. This might happen when the app is reloaded while Rust is running an asynchronous operation." — no errors in Dora or API logs.
reproduction: Start Dora dataflow -> Select task -> Start recording -> Stop recording -> Check tmp/recordings (nothing there)
started: NEVER worked in this setup. Not a regression.

## Eliminated

- hypothesis: Wrong dataflow running (test_teleop.yaml without recorder)
  evidence: Coordinator log lines 45-79 show Feb 8 16:31+ dataflows all use test_full_stack.yaml with 7 nodes including recorder. Most recent dataflow (019c3e3e, 17:13) confirmed with recorder node. Process ps shows recorder_node.py PID 87230 running.
  timestamp: 2026-02-08T19:45:00Z

- hypothesis: Mock recorder in use (Rust library not built)
  evidence: teleop_recorder.cpython-312-x86_64-linux-gnu.so exists (4.8MB, built Feb 8). Direct test of Rust library produced .mp4 and .parquet files successfully.
  timestamp: 2026-02-08T00:00:30Z

- hypothesis: ffmpeg not available
  evidence: /usr/bin/ffmpeg version 6.1.1 is available. Direct Rust library test used ffmpeg successfully to encode H.264.
  timestamp: 2026-02-08T00:00:35Z

## Evidence

- timestamp: 2026-02-08T00:00:30Z
  checked: Rust recorder .so library existence
  found: teleop_recorder.cpython-312-x86_64-linux-gnu.so exists (4.8MB, built Feb 8)
  implication: RUST_RECORDER_AVAILABLE=True, NOT using mock. Mock mode is not the issue.

- timestamp: 2026-02-08T00:00:30Z
  checked: test_full_stack.yaml dataflow config
  found: Recorder has RECORDER_DATASET_ROOT="/tmp/teleop_test_datasets" (NOT tmp/recordings as user expected). Camera inputs are camera_wrist and camera_env1.
  implication: User may be looking in wrong directory, but files should still be created somewhere under /tmp/teleop_test_datasets

- timestamp: 2026-02-08T00:00:45Z
  checked: taskStore.ts selectCollection() cameras parameter
  found: cameras is hardcoded to [] (empty array) on line 137 with comment "cameras selected later from available_cameras in Dora status" — but no code ever populates it
  implication: CONFIRMED BUG — empty cameras array flows through to recorder_node via task recording path

- timestamp: 2026-02-08T00:00:45Z
  checked: recorder_node.py camera frame handling (line 358)
  found: camera frames are only pushed if "camera_name in camera_names" — BUT line 258 has fallback "camera_names = cmd.camera_names or ["wrist"]" so empty list falls back to ["wrist"]
  implication: The cameras=[] issue is partially mitigated by recorder_node.py fallback, but only records wrist not env1

- timestamp: 2026-02-08T00:00:50Z
  checked: Full data flow from UI to recorder
  found: startTaskRecording() -> commands.startRecording({cameras: taskContext.cameras}) -> IPC start_recording -> control_node -> recorder control cmd with camera_names=[]
  implication: The empty cameras array propagates all the way from frontend to recorder_node

- timestamp: 2026-02-08T00:00:55Z
  checked: doraStore.ts availableCameras field
  found: availableCameras is populated from status broadcasts (line 141-143) and is available in the store, but is never used to populate TaskContext.cameras
  implication: The camera information IS available in the system, it's just never wired into the recording start command

- timestamp: 2026-02-08T19:40:00Z
  checked: Coordinator log full timeline on Feb 8
  found: Lines 22-29 (16:17-16:20) are 3-node test_teleop dataflows on stale session. Lines 45+ (16:31 onward) are ALL 7-node test_full_stack with recorder. Most recent (line 77, 17:13) is dataflow 019c3e3e with recorder.
  implication: Recorder node IS running in current dataflow. The "wrong dataflow" hypothesis is ELIMINATED.

- timestamp: 2026-02-08T19:42:00Z
  checked: /tmp/teleop_test_datasets/ existence
  found: Directory does NOT exist at all
  implication: Recorder has NEVER successfully created a session via the task recording path (which uses dataset_name from task context)

- timestamp: 2026-02-08T19:42:00Z
  checked: /tmp/recordings/ directory structure
  found: Exists with meta/, data/chunk-000/, videos/.../images/wrist/, videos/.../images/env1/ — full LeRobot v2.1 structure BUT zero files
  implication: DatasetManager::new() and start_episode() were called via the direct recording path (recording-controls.tsx) with cameras=["wrist","env1"]. But finalize() either failed or was never reached.

- timestamp: 2026-02-08T19:43:00Z
  checked: Successful recording test files
  found: /tmp/test_space_path/ and /tmp/recorder_test_*/ have valid .mp4 and .parquet files from direct Rust library test
  implication: Rust library works correctly in isolation. The issue is in the Dora pipeline integration.

- timestamp: 2026-02-08T19:45:00Z
  checked: BufferedVideoWriter::finalize() zero-frame behavior
  found: If chunk_paths.is_empty() (zero frames pushed), finalize returns Err("No frames recorded for {camera}"). This error is caught by recorder_node.py and printed to stdout.
  implication: Zero files are consistent with zero frames being pushed during recording, causing finalize to error

- timestamp: 2026-02-08T19:46:00Z
  checked: recorder_node.py frame push logic
  found: Line 358: "if jpeg_data and camera_name in camera_names" — both conditions must pass. If camera_names=["wrist"] (fallback) and camera_name="wrist", this should pass.
  implication: Frame push SHOULD work if session is in RECORDING state. Need diagnostics to confirm frames actually arrive.

## Resolution

root_cause: Two issues confirmed: (1) taskStore.ts sends cameras=[] via the task recording path, never populating from availableCameras. (2) Even via the direct recording path (which sends correct cameras), recording sessions start but finalize produces zero files — most likely because frames fail to push during the session, causing "No frames recorded" error at finalize. Root cause of zero frames pending diagnostics from added logging.
fix: (1) Fixed taskStore.ts to fall back to useDoraStore.getState().availableCameras when taskContext.cameras is empty. (2) Added comprehensive diagnostic logging to recorder_node.py to identify why frames are not being pushed.
verification: Requires dataflow restart to pick up recorder_node.py changes, then test recording cycle and check diagnostic output
files_changed:
  - station/src/stores/taskStore.ts (cameras fallback fix)
  - dora/operators/python/recorder_node.py (diagnostic logging + error handling)
