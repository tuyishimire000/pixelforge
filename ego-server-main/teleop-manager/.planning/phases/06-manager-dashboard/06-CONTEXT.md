# Phase 6: Manager Dashboard - Context

**Gathered:** 2026-02-09
**Status:** Ready for planning

<domain>
## Phase Boundary

Deliver a Next.js web dashboard for managers to create tasks, assign collections to operators/stations, monitor data collection progress, approve stations, review QC results, and track uploads across the fleet. Uses the Verlet design system for visual consistency with the Tauri station app. The dashboard is manager-facing only — operator self-service views are a separate phase.

</domain>

<decisions>
## Implementation Decisions

### Navigation & layout
- Sidebar + top bar combo layout
- Sidebar: persistent left sidebar with icons + labels for each section (Overview, Tasks, Collections, Stations, QC, Uploads, Users), collapsible to icon-only mode
- Top bar: Claude's discretion — design based on available features (search, breadcrumbs, user menu, etc.)
- Desktop-only — optimize for 1280px+ screens, no mobile/tablet layouts
- Dark + light theme from day one, matching the station app's Verlet theme toggle
- Reference feel: Linear — clean, fast, minimal chrome, slide-over detail panels

### Dashboard overview
- Stats cards at top (stations online, active collections, episodes today, uploads pending)
- Chronological activity feed below the stats cards showing recent events across the system

### List views (collections, episodes, uploads, stations, users)
- Hybrid approach: sortable/filterable data tables for lists, clicking a row opens a slide-over detail panel (Linear-style)

### Task creation
- Multi-step wizard form: 1) Name + description, 2) Objects list + setup notes, 3) Robot config, 4) Review & create
- Task list page shows all tasks with linked collection counts

### Collection assignment
- Dedicated bulk assignment view: select multiple collections on the left, pick operator + station on the right, assign in batch
- Also available: individual assignment via dropdowns when creating/editing a single collection

### Collection status transitions
- Inline status dropdown on table rows for quick transitions (badge is clickable, shows valid next states)
- Action buttons in the detail slide-over for context-heavy transitions (e.g., cancelling with a reason)

### Collection progress display
- Fraction only: "12/50 episodes" text — no progress bars or ring charts

### Station fleet
- Sortable table with status dot indicators (green=active, yellow=idle, red=error, gray=offline)
- Columns: name, type, status, current operator, last heartbeat
- Filterable by status

### Station approval
- Click pending station in table → slide-over detail panel shows full details (fingerprint, hardware config, registration time)
- Approve/reject buttons in the detail panel

### Station detail
- Tabbed slide-over panel: Overview | Events | Hardware
- Events tab shows chronological event log (heartbeat changes, operator login/logout, errors)

### Heartbeat staleness threshold
- Claude's discretion — pick a reasonable threshold based on the 5s heartbeat interval

### QC review
- Side-by-side layout: left shows auto-check metrics (Hz variance, alignment score, dropped frames, frozen frames), right shows proxy video preview
- Approve/reject buttons at bottom
- Individual review by default; batch mode (checkbox + bulk action) available as toggle for experienced reviewers

### Upload monitoring
- Two-level view: station summary cards on overview page, click station to drill down to individual episode upload list
- Columns per upload: episode, status, transferred/total bytes, speed, attempt count, error message
- Manual retry button on failed uploads (not just auto-retry)

### Operator management
- Self-registration + approval flow (similar to station approval)
- New API endpoints needed: GET /users, POST /users, PATCH /users/{id}, plus self-registration endpoint
- Operator list table with activity summary: name, email, role, status (active/inactive/pending), assigned collections count, total episodes recorded, last active
- Manager can toggle operators active/inactive (disable login without deleting, preserves historical data)
- Tabbed detail panel: Profile (name, email, role, status) | Activity (assigned collections, episode counts, recent recordings)

### Operator stats (visible to managers)
- Throughput + quality metrics: episodes recorded (total + per day/week), QC rejection rate, average episode duration, active collections count
- Shown in operator detail panel Activity tab and as summary columns in operator list table

### Claude's Discretion
- Top bar contents and layout
- Heartbeat staleness threshold
- Loading skeletons and empty states
- Exact spacing, typography, and component choices within Verlet
- Activity feed event types and formatting
- Error state handling across all views

</decisions>

<specifics>
## Specific Ideas

- "I want it to feel like Linear" — clean, fast, keyboard-driven, minimal chrome, slide-over detail panels
- Verlet design system must match the Tauri station app exactly: frosted-glass aesthetic, pink accent, DM Sans/DM Serif Display/JetBrains Mono fonts, same @verlet shadcn registry
- Operator stats should include rejection rates and throughput so managers can gauge productivity and quality
- Bulk assignment is important — managers will create many collections at once and need to assign them efficiently

</specifics>

<deferred>
## Deferred Ideas

- **Operator self-service webapp** — operators logging into the webapp to view their assigned collections, upcoming tasks, and personal stats (episode count, rejection rate, throughput). Same app with role-filtered view, but scoped as a separate phase.
- **Invite-based user onboarding** — manager sends invite link/email, operator sets own password. Requires email infrastructure. Current approach: self-registration + approval.

</deferred>

---

*Phase: 06-manager-dashboard*
*Context gathered: 2026-02-09*
