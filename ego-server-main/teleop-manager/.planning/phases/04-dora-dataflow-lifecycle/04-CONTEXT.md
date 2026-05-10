# Phase 4: Dora Dataflow Lifecycle - Context

**Gathered:** 2026-02-09
**Status:** Ready for planning

<domain>
## Phase Boundary

The Tauri station app becomes the active orchestrator of the Dora dataflow: it discovers connected hardware (CAN interfaces for robot arms, USB/CSI cameras), generates the correct dataflow YAML, manages the Dora process lifecycle (start/stop/health), and surfaces recording metadata. The operator goes from app launch to a working robot session without touching the terminal.

</domain>

<decisions>
## Implementation Decisions

### Session Startup UX
- Step-by-step checklist showing all steps (CAN setup, camera discovery, Dora launch, IPC connect) visible at once with checkmarks/spinners
- Full-screen takeover during startup — operator can't interact with anything else until session is running
- If a step fails: show error inline with a retry button on the failed step (no auto-retry, no abort-all)
- CAN setup (pkexec password prompt) happens automatically as part of the startup flow — no separate "Setup Hardware" pre-step

### Camera Role Assignment
- Manual picker for each camera — operator sees list of detected cameras and assigns a role to each from a dropdown
- Live preview thumbnail for each detected camera so the operator can visually identify which camera is which
- Camera roles come from the task spec (not a fixed list) — different tasks may define arbitrary role names beyond wrist/env
- Camera assignments persist between sessions — saved to local storage and pre-filled if the same cameras are detected next time. Operator can still change them.
- Manual "Re-detect Hardware" button (no auto-polling) for when operator plugs in hardware after initial scan

### Hardware Mismatch Handling
- CAN mismatch (e.g. task needs bimanual/4 CAN but only 2 detected): warn but allow override — operator can proceed
- Camera mismatch (e.g. task needs 4 cameras but only 3 detected): warn but allow override — consistent with CAN behavior
- Zero CAN interfaces detected: hard block — no robot means no session, period
- All mismatches show clear messages explaining what was expected vs what was found

### Session Lifecycle
- "Stop Session" button lives in the header bar, always visible during an active session
- If operator clicks Stop while recording is in progress: block the stop — show "Stop recording first before ending session"
- Dora crash mid-session: no auto-restart. Show crash notification immediately, operator manually restarts when ready
- App crash/close with session running: always clean start on next launch. Kill any orphaned Dora processes, start fresh at hardware config screen (no reconnect-to-orphan flow)

### Claude's Discretion
- Exact layout/spacing of the startup checklist steps
- pkexec prompt timing relative to other startup steps
- How camera preview thumbnails are fetched (v4l2 grab vs Tauri invoke)
- Stop Session button styling (ghost, outline, destructive variant)
- Error message wording and formatting
- Camera assignment persistence mechanism (SQLite vs JSON file vs Tauri store)

</decisions>

<specifics>
## Specific Ideas

- Camera roles are defined by the task spec, not hardcoded. A task spec could have roles like "wrist_left", "wrist_right", "overhead", "side_view", "close_up" — the UI must support whatever the task defines.
- The full-screen startup takeover should feel like a pre-flight checklist — the operator confirms hardware is ready, then launches.
- Warn-but-allow-override for hardware mismatches reflects real-world flexibility: operators may know the task can run with fewer cameras, or may be intentionally testing.

</specifics>

<deferred>
## Deferred Ideas

None — discussion stayed within phase scope.

</deferred>

---

*Phase: 04-dora-dataflow-lifecycle*
*Context gathered: 2026-02-09*
