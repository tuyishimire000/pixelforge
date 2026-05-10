---
phase: 06-manager-dashboard
plan: 07
subsystem: ui
tags: [react, tanstack-query, collections, state-machine, bulk-assignment, shadcn]

# Dependency graph
requires:
  - phase: 06-03
    provides: "Auth layer, ApiClient, react-query setup"
  - phase: 06-04
    provides: "DataTable, column-header, sidebar layout, shadcn components"
provides:
  - "Collections page with sortable/filterable DataTable"
  - "Inline status transitions via COLLECTION_TRANSITIONS state machine"
  - "Collection detail panel (Sheet) with operator/station assignment"
  - "Collection creation dialog"
  - "Bulk assignment view with multi-select and batch PATCH"
  - "API hooks: useCollections, useCollection, useCreateCollection, useUpdateCollection"
  - "Stub hooks: useTasks, useUsers, useStations (may be superseded)"
affects: [06-08, 06-10, 06-11, 06-12]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "StatusDropdown: clickable Badge -> DropdownMenu with state machine enforcement"
    - "Bulk assignment: Promise.all parallel PATCH calls for batch operations"
    - "Detail panel: Sheet slide-over for entity details and inline editing"

key-files:
  created:
    - "webapp/src/lib/api/collections.ts"
    - "webapp/src/pages/collections.tsx"
    - "webapp/src/components/collections/collection-columns.tsx"
    - "webapp/src/components/collections/collection-detail-panel.tsx"
    - "webapp/src/components/collections/collection-create-dialog.tsx"
    - "webapp/src/components/collections/bulk-assign-view.tsx"
    - "webapp/src/components/collections/status-dropdown.tsx"
  modified: []

key-decisions:
  - "StatusDropdown uses Badge+DropdownMenu (not Select) for inline table status transitions"
  - "Bulk assign filters to draft/assigned collections only (others cannot be reassigned)"
  - "Stub hooks for useTasks/useUsers/useStations in collections API file (may be superseded by dedicated API modules from parallel plans)"
  - "Custom checkbox UI in bulk assign (no shadcn Checkbox component installed)"

patterns-established:
  - "StatusDropdown pattern: clickable Badge with ChevronDown -> DropdownMenu filtered by state machine transitions"
  - "Detail panel pattern: Sheet at 540px with sections (status, progress, assignment, metadata)"
  - "Bulk operation pattern: multi-select cards with Promise.all PATCH calls and progress feedback"

# Metrics
duration: 3min
completed: 2026-02-09
---

# Phase 6 Plan 7: Collection Management Summary

**Collection list page with inline status transitions, detail panel with operator/station assignment, creation dialog, and bulk assignment view using COLLECTION_TRANSITIONS state machine**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-09T02:11:47Z
- **Completed:** 2026-02-09T02:14:31Z
- **Tasks:** 2
- **Files created:** 7

## Accomplishments
- Collections page with sortable DataTable showing name, status, progress fraction, operator, station, priority, and relative dates
- Inline status dropdown enforcing COLLECTION_TRANSITIONS state machine (only valid next states shown)
- Detail panel (Sheet) with operator/station assignment dropdowns and metadata display
- Creation dialog with task selector, target episodes, priority, and due date
- Bulk assignment view with filterable multi-select cards, operator/station selectors, and parallel batch PATCH

## Task Commits

Each task was committed atomically:

1. **Task 1: Collection list page with status dropdown and detail panel** - `b3cf5a2` (feat)
2. **Task 2: Collection creation dialog and bulk assignment view** - `c758e9f` (feat)

## Files Created/Modified
- `webapp/src/lib/api/collections.ts` - TanStack Query hooks for collections CRUD + stub hooks for tasks/users/stations
- `webapp/src/pages/collections.tsx` - Main collections page with DataTable, bulk assign toggle, detail panel, and create dialog
- `webapp/src/components/collections/collection-columns.tsx` - Column definitions for collection DataTable
- `webapp/src/components/collections/collection-detail-panel.tsx` - Sheet slide-over with status, progress, assignment, and metadata
- `webapp/src/components/collections/status-dropdown.tsx` - Clickable Badge + DropdownMenu with state machine enforcement
- `webapp/src/components/collections/collection-create-dialog.tsx` - Dialog form for creating new collections
- `webapp/src/components/collections/bulk-assign-view.tsx` - Two-panel bulk assignment view with multi-select and batch PATCH

## Decisions Made
- StatusDropdown uses Badge+DropdownMenu rather than Select for inline table transitions -- matches the plan's "clickable badge" pattern and keeps the table compact
- Bulk assign view only shows draft/assigned collections -- other statuses cannot meaningfully be reassigned
- Created stub hooks for useTasks/useUsers/useStations directly in the collections API file -- these may be superseded by dedicated API modules from plans 06-08, 06-10, etc.
- Used custom checkbox UI (div with Check icon) in bulk assign since no shadcn Checkbox component is installed -- avoids adding new dependencies during parallel execution
- Terminal states (completed, cancelled) render as static badges with no dropdown -- no valid transitions available

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

None.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Collections page fully functional, ready for routing integration
- Stub hooks (useTasks, useUsers, useStations) may need to be replaced when dedicated API modules are created by parallel plans
- StatusDropdown and STATUS_STYLES/STATUS_LABELS are exported for reuse by other components

## Self-Check: PASSED

---
*Phase: 06-manager-dashboard*
*Completed: 2026-02-09*
