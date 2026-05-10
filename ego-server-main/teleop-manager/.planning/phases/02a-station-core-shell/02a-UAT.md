---
status: complete
phase: 02a-station-core-shell
source: [02a-01-SUMMARY.md, 02a-02-SUMMARY.md, 02a-03-SUMMARY.md, 02a-04-SUMMARY.md, 02a-05-SUMMARY.md, 02a-06-SUMMARY.md, 02a-07-SUMMARY.md, 02a-08-SUMMARY.md]
started: 2026-02-06T17:00:00Z
updated: 2026-02-06T17:15:00Z
---

## Current Test

[testing complete]

## Tests

### 1. App Launch and Design System
expected: The Tauri app launches to a window (~1280x800). You see a frosted-glass header bar at the top with "Teleop Station" title text (DM Serif Display font), a connection status indicator, and a theme switcher button on the right side of the header. The background has a subtle pink gradient. Text uses DM Sans font.
result: pass

### 2. Theme Switcher (Light / Dark / System)
expected: Clicking the theme button cycles through Light, Dark, and System modes. The icon changes to reflect the current mode (Sun, Moon, Monitor). Closing and reopening the app preserves your last theme choice.
result: pass

### 3. Connection Status Indicator
expected: In the header, you see a colored dot badge showing connection state. Without a running Dora dataflow, it should show a red dot with "Disconnected" text. If Dora is running and the app connects, the dot turns green with "Connected".
result: pass

### 4. Camera Grid Layout
expected: The main content area shows a 2x2 grid of camera panels. Each panel has a camera label (e.g. "Wrist Left", "Wrist Right", "Environment 1", "Environment 2"). Without a Dora dataflow running, panels show a "No Signal" placeholder with the camera name.
result: pass

### 5. Teleop Toggle in Sidebar
expected: On the right side, there's a sidebar panel titled "Teleoperation" with an ON/OFF badge, an enable/disable toggle button, leader/follower status dots (red when disconnected), a tracking error display, and a "Ctrl+E" keyboard hint. The toggle button should be disabled when disconnected or no lease is held.
result: issue
reported: "running the dora dataflow and I do not see a way to connect the app, tried restarting and that did not work either"
severity: major

### 6. Emergency Stop Button
expected: A large red circular button is always visible in the bottom-right corner of the window, fixed position. It shows "E-STOP" or a stop icon and has a title tooltip saying "Emergency Stop (F1)". It is always rendered regardless of connection state.
result: pass

### 7. Recording Controls in Sidebar
expected: Below the teleop panel in the sidebar, there's a recording controls section with a "Start Recording" button and a "Space" keyboard hint. The button should be disabled when disconnected or no lease is held. No live stats are shown when idle.
result: pass

### 8. Disk Usage Monitor in Sidebar
expected: Below recording controls in the sidebar, there's a disk usage section showing a hard drive icon, a color-coded progress bar showing disk usage percentage, usage text like "XX GB / YY GB (ZZ.Z%)", and available space. The bar is green if usage is below 70%.
result: pass

### 9. Lease Banner (No Lease Conflict)
expected: When there is no lease conflict (no other client holding the lease), no warning banner appears below the header. The main content area shows directly below the header.
result: pass

### 10. Keyboard Shortcuts (F1 E-Stop)
expected: Pressing F1 anywhere in the app triggers emergency stop (same as clicking the red button). The shortcut should NOT fire when typing in a text input field.
result: skipped
reason: Can't test without Dora connection

### 11. App Build Succeeds
expected: Running `bun run build` in the station directory completes without TypeScript or Vite errors. Running `cargo check` in station/src-tauri completes without errors (warnings are acceptable).
result: pass

## Summary

total: 11
passed: 9
issues: 1
pending: 0
skipped: 1

## Gaps

- truth: "App connects to running Dora dataflow via Unix socket and reconnects automatically"
  status: failed
  reason: "User reported: running the dora dataflow and I do not see a way to connect the app, tried restarting and that did not work either"
  severity: major
  test: 5
  root_cause: "Socket path mismatch: app defaults to /tmp/teleop_control.sock but test_full_stack.yaml uses /tmp/dora_teleop_control.sock"
  artifacts:
    - path: "station/src/hooks/useDoraConnection.ts"
      issue: "DEFAULT_SOCKET_PATH = /tmp/teleop_control.sock"
    - path: "station/src-tauri/src/commands.rs"
      issue: "Fallback path /tmp/teleop_control.sock on line 41"
    - path: "dora/dataflows/test_full_stack.yaml"
      issue: "CONTROL_SOCKET_PATH: /tmp/dora_teleop_control.sock"
  missing:
    - "Align default socket path across app and dataflow"
  debug_session: ""

- truth: "Tauri NPM and Rust crate versions must match major/minor"
  status: failed
  reason: "User reported: tauri (v2.10.0) : @tauri-apps/api (v2.9.1) version mismatch error"
  severity: major
  test: 11
  root_cause: "tauri Rust crate at v2.10.0 but @tauri-apps/api NPM package at v2.9.1"
  artifacts:
    - path: "station/src-tauri/Cargo.toml"
      issue: "tauri crate version"
    - path: "station/package.json"
      issue: "@tauri-apps/api version needs updating to match"
  missing:
    - "Update @tauri-apps/api to v2.10.x to match Rust crate"
  debug_session: ""
