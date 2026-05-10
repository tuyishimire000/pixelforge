# Phase 2a: Station Core Shell - Context

**Gathered:** 2026-02-06
**Status:** Ready for planning

<domain>
## Phase Boundary

An operator can launch the Tauri app, connect to a running Dora dataflow, see live camera feeds, control teleoperation, and record episodes — all locally without API dependency. Dora is assumed to be already running externally; in-app Dora startup is deferred.

</domain>

<decisions>
## Implementation Decisions

### App layout & navigation
- Cameras dominate the screen (~70%+ of space), controls are compact
- Fixed layout — no resizable or draggable panels
- Emergency stop button always visible in the top bar, never hidden
- Claude's discretion on single-page vs tabbed structure

### Camera feed behavior
- Fixed 2x2 grid with fixed camera positions (wrist_left always top-left, etc.)
- Double-click or hotkey to enlarge one camera full-size, Esc returns to 2x2 grid
- Camera name + fps indicator overlaid in corner of each feed
- Disconnected camera shows gray placeholder with camera name and "No Signal" label

### Recording workflow
- 3-2-1 countdown after pressing Space before recording starts (operator can prepare posture/grip)
- Discard confirmation only if recording is longer than 5 seconds; short recordings discard instantly
- After stopping a recording, show persistent status card in sidebar with episode stats (duration, frames) until next recording starts
- Claude's discretion on how prominent the recording state indicator is (red dot vs border vs pulsing)

### Connection & error states
- Full-screen "Connect" page on launch when Dora isn't running — can't interact until connected
- If connection drops during active recording: auto-stop and discard (incomplete recordings are useless)
- Claude's discretion on mid-session disconnect notification (modal vs banner + disabled controls)

### Claude's Discretion
- Overall page structure (single page with panels vs tabbed navigation)
- Recording state visual prominence (subtle indicator vs bold/unmissable)
- Mid-session disconnect UX (blocking modal vs non-blocking banner)
- Exact spacing, typography, and animation choices within Verlet design system

</decisions>

<specifics>
## Specific Ideas

- Emergency stop must be accessible in one click from any state — operator safety is paramount
- The 3-2-1 countdown is important because operators need to position their hands on the leader robot before teleoperation recording begins
- Camera grid positions should be deterministic and consistent across sessions — operators build spatial memory of which quadrant is which camera

</specifics>

<deferred>
## Deferred Ideas

- **Dynamic Dora dataflow startup in-app** — Generate YAML, start/stop Dora, cleanup stale processes. Already captured as a todo. Would change Phase 2a from "connect to running Dora" to "manage Dora lifecycle." Significant scope expansion.
- **CAN bus setup and camera connection in-app** — Pre-Dora hardware initialization. Already captured as a todo.
- **Configurable camera positions** — Drag cameras to rearrange quadrants. Low value for fixed 4-camera setups.

</deferred>

---

*Phase: 02a-station-core-shell*
*Context gathered: 2026-02-06*
