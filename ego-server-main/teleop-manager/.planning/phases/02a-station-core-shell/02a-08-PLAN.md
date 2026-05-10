---
phase: 02a-station-core-shell
plan: 08
type: execute
wave: 4
depends_on: ["02a-05", "02a-06", "02a-07"]
files_modified:
  - station/src-tauri/src/commands.rs
  - station/src-tauri/src/lib.rs
  - station/src/components/disk-usage.tsx
  - station/src/App.tsx
autonomous: false

must_haves:
  truths:
    - "Disk usage bar shows used/total with percentage"
    - "Warning appears at 90% disk usage"
    - "Critical alert appears at 95% disk usage"
    - "Full app compiles and renders with complete layout"
    - "All Phase 2a features integrated: design system, cameras, teleop, recording, disk, shortcuts"
  artifacts:
    - path: "station/src/components/disk-usage.tsx"
      provides: "Disk usage bar with warning/critical thresholds"
  key_links:
    - from: "station/src/components/disk-usage.tsx"
      to: "station/src/lib/tauri.ts"
      via: "invoke get_disk_usage for polling"
      pattern: "commands.getDiskUsage"
---

<objective>
Implement disk usage monitoring with warning/critical thresholds, wire it into the sidebar, and perform a final integration checkpoint verifying the complete Phase 2a station shell.

Purpose: Disk usage monitoring prevents data loss from full-disk scenarios during long recording sessions. The integration checkpoint verifies all features work together.
Output: DiskUsage component with threshold warnings, complete integrated app, human verification of the visual result.
</objective>

<execution_context>
@/home/mateoclean/.claude/get-shit-done/workflows/execute-plan.md
@/home/mateoclean/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@.planning/PROJECT.md
@.planning/ROADMAP.md
@.planning/phases/02a-station-core-shell/02a-RESEARCH.md

@.planning/phases/02a-station-core-shell/02a-01-SUMMARY.md
@.planning/phases/02a-station-core-shell/02a-06-SUMMARY.md
@.planning/phases/02a-station-core-shell/02a-07-SUMMARY.md
</context>

<tasks>

<task type="auto">
  <name>Task 1: Add disk usage Rust command and create DiskUsage component</name>
  <files>
    station/src-tauri/src/commands.rs
    station/src-tauri/src/lib.rs
    station/src/components/disk-usage.tsx
    station/src/App.tsx
  </files>
  <action>
    1. Add `get_disk_usage` command to `station/src-tauri/src/commands.rs`:
       Use the sysinfo crate pattern from research (Pattern 7):

       ```rust
       #[derive(serde::Serialize)]
       pub struct DiskStatus {
           pub total_bytes: u64,
           pub available_bytes: u64,
           pub used_percent: f64,
           pub warning: bool,   // >= 90%
           pub critical: bool,  // >= 95%
       }

       #[tauri::command]
       fn get_disk_usage(recording_path: String) -> Result<DiskStatus, CommandError> {
           let disks = sysinfo::Disks::new_with_refreshed_list();
           let target = std::path::Path::new(&recording_path);

           let disk = disks.iter()
               .filter(|d| target.starts_with(d.mount_point()))
               .max_by_key(|d| d.mount_point().as_os_str().len())
               .ok_or_else(|| CommandError::from("No disk found for recording path"))?;

           let total = disk.total_space();
           let available = disk.available_space();
           let used = total.saturating_sub(available);
           let used_percent = if total > 0 { (used as f64 / total as f64) * 100.0 } else { 0.0 };

           Ok(DiskStatus {
               total_bytes: total,
               available_bytes: available,
               used_percent,
               warning: used_percent >= 90.0,
               critical: used_percent >= 95.0,
           })
       }
       ```

       Register in `generate_handler![]` in lib.rs.

    2. Create `station/src/components/disk-usage.tsx`:
       - Polls disk usage every 30 seconds via `setInterval`
       - Calls `commands.getDiskUsage('/tmp/recordings')` (default path; Phase 3 will make this configurable)
       - State: `DiskStatus | null` (null before first fetch)
       - Layout (compact card in sidebar):
         a. Header: "Disk Usage" with hard drive icon (lucide-react HardDrive)
         b. Progress bar:
            - Color: green (< 70%), yellow (70-89%), orange (90-94%), red (>= 95%)
            - Use a div with percentage width and appropriate background color
            - Or use a simple HTML progress element styled with Tailwind
         c. Text below bar: "XXX GB / YYY GB (ZZ.Z%)" in font-mono
         d. Available space: "XX.X GB available" in muted text
         e. Warning badge: shows "Warning: Low disk space" at >= 90% (warning color)
         f. Critical alert: shows "CRITICAL: Disk nearly full!" at >= 95% (destructive color, bold)

       - Format bytes helper:
         ```
         function formatBytes(bytes: number): string {
           if (bytes >= 1e12) return `${(bytes / 1e12).toFixed(1)} TB`;
           if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
           if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
           return `${bytes} B`;
         }
         ```

       - On initial mount: fetch immediately, then every 30 seconds
       - Cleanup interval on unmount
       - Handle invoke errors gracefully (show "Unable to read disk" message)

    3. Update `station/src/App.tsx`:
       - Add DiskUsage to the sidebar, below RecordingControls:
         ```
         <aside className="w-72 flex-shrink-0 flex flex-col gap-4 overflow-y-auto">
           <TeleopToggle />
           <RecordingControls />
           <DiskUsage />
         </aside>
         ```

    4. Final integration check -- verify ALL imports are clean:
       - App.tsx imports: ThemeProvider usage removed (it's in main.tsx), useDoraConnection, useKeyboardShortcuts, ConnectionStatus, LeaseBanner, CameraGrid, TeleopToggle, RecordingControls, DiskUsage, ModeToggle, EStopButton
       - No unused imports, no missing imports
       - Run full build: `cd station && bun run build` AND `cd station/src-tauri && cargo check`
  </action>
  <verify>
    - `cd station/src-tauri && cargo check` passes
    - `cd station && bun run build` passes
    - `grep "get_disk_usage" station/src-tauri/src/commands.rs` confirms command
    - `grep "get_disk_usage" station/src-tauri/src/lib.rs` confirms registered
    - `grep "DiskUsage" station/src/App.tsx` confirms wired into sidebar
    - `grep "setInterval" station/src/components/disk-usage.tsx` confirms polling
    - `grep "warning.*critical" station/src/components/disk-usage.tsx` confirms thresholds
    - ALL commands registered in lib.rs: connect_dora, disconnect_dora, get_dora_status, acquire_lease, release_lease, enable_teleop, disable_teleop, emergency_stop, start_recording, stop_recording, discard_recording, get_camera_frames, get_disk_usage (13 total)
  </verify>
  <done>
    Disk usage monitoring active: sysinfo-based Rust command, React component with 30s polling, progress bar with color-coded thresholds (green/yellow/orange/red), warning at 90%, critical at 95%, formatted byte display. Complete app layout assembled with all Phase 2a components. Both Rust and TypeScript build pass.
  </done>
</task>

<task type="checkpoint:human-verify" gate="blocking">
  <what-built>
    Complete Phase 2a station core shell including:
    - Verlet design system with frosted-glass aesthetic, DM Sans/Serif/Mono fonts, light/dark theme toggle
    - Zustand stores (doraStore + cameraStore) with type-safe Tauri command bridge
    - Rust IPC client with Unix socket, dual wire format, auto-reconnect, request/response correlation
    - Connection UI with status indicator and lease-aware read-only banner
    - 2x2 camera grid with pull-based frame delivery and ref-based DOM updates
    - Teleop toggle with leader/follower status and tracking error
    - Emergency stop button (always visible, fixed position, maximally resilient)
    - Recording controls with start/stop/discard and live status (frames, duration, memory, encoding)
    - Keyboard shortcuts: Space (recording), Escape (discard), Ctrl+E (teleop), F1 (e-stop)
    - Disk usage monitor with 90%/95% warning thresholds
  </what-built>
  <how-to-verify>
    1. Build the app: `cd station && bun run build`
    2. Build Rust: `cd station/src-tauri && cargo build`
    3. Launch in dev mode: `cd station && bun run tauri dev`
    4. Verify visuals:
       a. App opens with 1280x800 window titled "Teleop Station"
       b. Frosted-glass header bar with "Teleop Station" title, connection status (should show "Disconnected"), and theme toggle
       c. Click theme toggle -- switch between Light/Dark/System -- verify theme persists on reload
       d. Verify DM Sans font on body text, DM Serif Display on title (if used), JetBrains Mono on numbers
       e. Verify pink radial gradient glow in background
       f. 2x2 camera grid showing "No signal" placeholders
       g. Right sidebar with Teleop Toggle (disabled -- not connected), Recording Controls (disabled), Disk Usage
       h. E-Stop button always visible in bottom-right corner
    5. Verify keyboard shortcuts (press keys outside input fields):
       a. Space -- should attempt to toggle recording (may show error if not connected)
       b. F1 -- should attempt e-stop
    6. Verify disk usage shows current disk stats with progress bar
    7. Check that no console errors appear in the webview dev tools

    Note: Without a running Dora dataflow, the app will show "Disconnected" status. Camera feeds, teleop, and recording will not function without the IPC server -- this is expected. The visual layout, theme system, keyboard shortcuts, and disk monitoring should all work.
  </how-to-verify>
  <resume-signal>Type "approved" if the app renders correctly with Verlet design system, or describe any visual/functional issues to fix.</resume-signal>
</task>

</tasks>

<verification>
1. Full build: `cd station && bun run build` AND `cd station/src-tauri && cargo build`
2. 13 Rust commands registered in generate_handler
3. Disk usage: sysinfo-based, 30s polling, 90%/95% thresholds
4. Complete layout: header + cameras + sidebar (teleop + recording + disk) + e-stop overlay
5. Human verified: visual rendering, theme toggle, keyboard shortcuts, disk monitoring
</verification>

<success_criteria>
- Both Rust build and TypeScript build pass
- All 13 Tauri commands registered
- DiskUsage polls every 30s with warning at 90% and critical at 95%
- Complete Phase 2a layout assembled
- Human verification passed: Verlet design renders, theme toggles, keyboard shortcuts work, disk usage displays
</success_criteria>

<output>
After completion, create `.planning/phases/02a-station-core-shell/02a-08-SUMMARY.md`
</output>
