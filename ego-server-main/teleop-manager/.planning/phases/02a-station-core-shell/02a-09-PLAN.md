---
phase: 02a-station-core-shell
plan: 09
type: execute
wave: 1
depends_on: []
files_modified:
  - station/src/hooks/useDoraConnection.ts
  - station/src-tauri/src/commands.rs
  - station/package.json
  - station/bun.lock
autonomous: true
gap_closure: true

must_haves:
  truths:
    - "App connects to running Dora dataflow via Unix socket without manual path configuration"
    - "Tauri Rust crate and @tauri-apps/api NPM package are on the same major.minor version"
  artifacts:
    - path: "station/src/hooks/useDoraConnection.ts"
      provides: "Correct default socket path"
      contains: "/tmp/dora_teleop_control.sock"
    - path: "station/src-tauri/src/commands.rs"
      provides: "Correct fallback socket path"
      contains: "/tmp/dora_teleop_control.sock"
    - path: "station/package.json"
      provides: "Updated @tauri-apps/api version"
      contains: "@tauri-apps/api"
  key_links:
    - from: "station/src/hooks/useDoraConnection.ts"
      to: "dora/operators/python/control_node.py"
      via: "Matching socket path constant"
      pattern: "dora_teleop_control\\.sock"
    - from: "station/src-tauri/src/commands.rs"
      to: "dora/operators/python/control_node.py"
      via: "Matching fallback socket path"
      pattern: "dora_teleop_control\\.sock"
---

<objective>
Fix two UAT-diagnosed issues preventing successful Dora connection and Tauri version compatibility.

Purpose: Close the remaining gaps from Phase 2a UAT -- socket path mismatch blocks all Dora communication, and Tauri version mismatch causes runtime warnings/errors.
Output: App connects to Dora out of the box; Tauri versions aligned.
</objective>

<execution_context>
@/home/mateoclean/.claude/get-shit-done/workflows/execute-plan.md
@/home/mateoclean/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@.planning/PROJECT.md
@.planning/ROADMAP.md
@.planning/STATE.md
@station/src/hooks/useDoraConnection.ts
@station/src-tauri/src/commands.rs
@station/package.json
@station/src-tauri/Cargo.toml
@dora/dataflows/test_full_stack.yaml
</context>

<tasks>

<task type="auto">
  <name>Task 1: Align socket path to Dora convention</name>
  <files>
    station/src/hooks/useDoraConnection.ts
    station/src-tauri/src/commands.rs
  </files>
  <action>
    The app defaults to `/tmp/teleop_control.sock` in two places, but ALL Dora dataflows
    (test_full_stack.yaml, teleop_recording.yaml, teleop_recording_bimanual.yaml) and the
    control_node.py default use `/tmp/dora_teleop_control.sock`. The app must match the
    Dora-side convention.

    1. In `station/src/hooks/useDoraConnection.ts` line 14:
       Change `const DEFAULT_SOCKET_PATH = "/tmp/teleop_control.sock";`
       to     `const DEFAULT_SOCKET_PATH = "/tmp/dora_teleop_control.sock";`

    2. In `station/src-tauri/src/commands.rs` lines 34 and 41:
       - Update doc comment on line 34 from `/tmp/teleop_control.sock` to `/tmp/dora_teleop_control.sock`
       - Change the fallback string on line 41 from `"/tmp/teleop_control.sock".to_string()`
         to `"/tmp/dora_teleop_control.sock".to_string()`

    Do NOT change any Dora-side files. The Dora convention is correct; the app was wrong.
  </action>
  <verify>
    grep -r "teleop_control\.sock" station/src/ station/src-tauri/src/ | grep -v dora_teleop
    (should return NO results -- all references should now use dora_teleop_control.sock)

    grep -r "dora_teleop_control\.sock" station/src/ station/src-tauri/src/
    (should return exactly 2 results: useDoraConnection.ts and commands.rs)
  </verify>
  <done>
    Both station/src/hooks/useDoraConnection.ts and station/src-tauri/src/commands.rs use
    `/tmp/dora_teleop_control.sock`, matching all Dora dataflow configurations and
    control_node.py default.
  </done>
</task>

<task type="auto">
  <name>Task 2: Update @tauri-apps/api to match Rust crate version</name>
  <files>
    station/package.json
    station/bun.lock
  </files>
  <action>
    The Rust tauri crate resolves to v2.10.0 (via Cargo.lock) but @tauri-apps/api resolves
    to v2.9.1 (via bun.lock). Tauri requires major.minor version alignment between the
    Rust crate and the JS API package.

    1. Run `cd station && bun update @tauri-apps/api @tauri-apps/plugin-opener @tauri-apps/cli`
       to update all Tauri NPM packages to their latest v2.x versions.

    2. After update, verify the resolved @tauri-apps/api version is >= 2.10.0 by checking
       bun.lock for the resolved version string.

    3. Run `cd station && bun run build` to confirm TypeScript compilation succeeds with
       the updated packages (no type breakage from the version bump).

    Note: The package.json specifies `"^2"` which allows any 2.x, so this is just a
    lockfile update. If bun update does not pull 2.10.x, pin explicitly:
    `bun add @tauri-apps/api@~2.10`
  </action>
  <verify>
    cd station && grep '@tauri-apps/api@2.1' bun.lock
    (should show @tauri-apps/api@2.10.x)

    cd station && bun run build
    (should succeed with exit code 0)
  </verify>
  <done>
    @tauri-apps/api resolves to v2.10.x matching the tauri Rust crate v2.10.0.
    TypeScript build passes cleanly.
  </done>
</task>

</tasks>

<verification>
1. Socket path alignment:
   - grep confirms no old path references in station code
   - grep confirms new path present in both TS hook and Rust commands

2. Version alignment:
   - bun.lock shows @tauri-apps/api >= 2.10.0
   - `bun run build` succeeds

3. Full integration (manual, post-execution):
   - Start Dora: `dora start dora/dataflows/test_full_stack.yaml`
   - Launch app: `cd station && bun tauri dev`
   - App should auto-connect (connection status shows "connected")
</verification>

<success_criteria>
- App default socket path matches Dora convention (/tmp/dora_teleop_control.sock) in both TS and Rust
- @tauri-apps/api version >= 2.10.0 in bun.lock, matching tauri Rust crate v2.10.0
- TypeScript build passes with no errors
</success_criteria>

<output>
After completion, create `.planning/phases/02a-station-core-shell/02a-09-SUMMARY.md`
</output>
