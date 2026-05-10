# Phase 3: Data Collection Workflow - Context

**Gathered:** 2026-02-08
**Status:** Ready for planning

<domain>
## Phase Boundary

An operator can see assigned tasks, record task-driven episodes with auto-filled parameters, and have completed episodes uploaded to MinIO -- including when offline. Task assignment, MinIO infrastructure, and Dora dataflow lifecycle are handled elsewhere.

</domain>

<decisions>
## Implementation Decisions

### Task queue & selection
- Task list grouped by priority (e.g., "High priority" / "Normal" sections)
- Selecting a task opens a dedicated full-screen task/recording view with setup instructions, camera preview, and controls
- Free recording allowed without a task assignment (preserves Phase 2a behavior for unassigned episodes)

### Recording experience
- After finishing an episode, show a review screen with episode summary (duration, frames, etc.) and a discard option before advancing to next episode
- Task pre-selects cameras but operator can toggle/rearrange within the session
- Hard readiness gate when starting a task (cameras live, robot connected, task loaded) -- but individual episodes within a task don't re-check
- Episode counter shows total: "Episode 12 of 50" so operator sees progress toward task completion

### Episode history & status
- Both task-scoped and global history: task screen shows recent episodes for that task; separate tab/view shows all episodes across all tasks
- Operators can delete episodes and re-record specific episode indices (before upload)
- Failed metadata push shown as subtle indicator ("N pending syncs" badge), not alarming notifications

### Upload & offline behavior
- Both per-episode upload indicators in history AND a global upload summary panel visible somewhere in the app
- Offline state shown as status bar icon/badge -- visible but not disruptive to the recording workflow
- Upload queue auto-drains when connectivity returns (no operator confirmation needed)

### Claude's Discretion
- Task card information density (what info per task at a glance)
- Episode state granularity (how many states to expose vs. simplify)
- Upload bandwidth throttling strategy (whether to throttle during recording)
- Loading/empty states for task list and history views

</decisions>

<specifics>
## Specific Ideas

- Review screen between episodes is a key friction point -- operator wants to verify quality before committing, with discard as an easy escape hatch
- Hard gate only at task start, not per-episode -- once the operator passes setup, don't slow them down with repeated checks
- Free recording is important for ad-hoc work that doesn't fit a formal task assignment

</specifics>

<deferred>
## Deferred Ideas

None -- discussion stayed within phase scope

</deferred>

---

*Phase: 03-data-collection-workflow*
*Context gathered: 2026-02-08*
