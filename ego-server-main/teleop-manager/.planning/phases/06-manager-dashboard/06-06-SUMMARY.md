---
phase: 06-manager-dashboard
plan: 06
subsystem: ui
tags: [react, tanstack-query, shadcn, dialog, sheet, datatable, wizard]

# Dependency graph
requires:
  - phase: 06-03
    provides: "Auth layer, apiClient singleton, TanStack Query setup"
  - phase: 06-04
    provides: "DataTable component, DataTableColumnHeader, app shell layout"
provides:
  - "Tasks page with sortable DataTable listing all tasks"
  - "Task detail slide-over panel (Sheet)"
  - "4-step task creation wizard (Dialog)"
  - "Task API hooks: useTasks, useTask, useCreateTask, useUpdateTask"
affects: ["06-07", "06-10"]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "API hooks pattern: query keys object + typed hooks per entity"
    - "Wizard pattern: step state + per-step validation + review step"
    - "Detail panel pattern: Sheet slide-over triggered by row click"

key-files:
  created:
    - webapp/src/lib/api/tasks.ts
    - webapp/src/pages/tasks.tsx
    - webapp/src/components/tasks/task-columns.tsx
    - webapp/src/components/tasks/task-detail-panel.tsx
    - webapp/src/components/tasks/task-wizard.tsx
  modified:
    - webapp/src/pages/tasks.tsx

key-decisions:
  - "Task API hooks use query key factory pattern (taskKeys object) for consistent invalidation"
  - "Wizard uses local state (not form library) for simplicity -- 4 small steps don't warrant react-hook-form"
  - "Robot config textarea with JSON.parse validation on step transition"

patterns-established:
  - "Entity page pattern: DataTable + detail Sheet + creation Dialog"
  - "API hook module pattern: query key factory + CRUD hooks in single file"

# Metrics
duration: 5min
completed: 2026-02-09
---

# Phase 6 Plan 06: Task Management Page Summary

**Task list page with sortable DataTable, detail slide-over panel, and 4-step creation wizard dialog**

## Performance

- **Duration:** 5 min
- **Started:** 2026-02-09T02:10:25Z
- **Completed:** 2026-02-09T02:15:33Z
- **Tasks:** 2
- **Files modified:** 5

## Accomplishments
- Task list page with sortable DataTable (name, type, objects count, created date)
- Task detail slide-over showing all fields: description, type badge, objects list, setup notes, robot config JSON
- 4-step task creation wizard: Name+Description, Objects+Setup, Robot Config, Review+Create
- Full CRUD API hooks using TanStack Query with query key factory pattern

## Task Commits

Each task was committed atomically:

1. **Task 1: Task list page with API hooks and detail panel** - `49fdfc8` (feat) -- committed by parallel 06-05 agent with identical code
2. **Task 2: Task creation wizard wired into tasks page** - `7c1878c` (feat)

## Files Created/Modified
- `webapp/src/lib/api/tasks.ts` - TanStack Query hooks for task CRUD (useTasks, useTask, useCreateTask, useUpdateTask)
- `webapp/src/pages/tasks.tsx` - Task management page with DataTable, detail panel, and wizard
- `webapp/src/components/tasks/task-columns.tsx` - Column definitions with sortable headers and type/object badges
- `webapp/src/components/tasks/task-detail-panel.tsx` - Sheet slide-over displaying all task fields
- `webapp/src/components/tasks/task-wizard.tsx` - 4-step Dialog wizard with step indicator, validation, and sonner toast

## Decisions Made
- Task API hooks use query key factory pattern (`taskKeys` object) for consistent cache invalidation across list and detail queries
- Wizard uses local `useState` instead of react-hook-form -- 4 simple steps with minimal validation don't warrant a form library
- Robot config validated with `JSON.parse` on step transition, with error message display
- Objects list supports Enter key to add, deduplication, and individual removal
- Step indicator uses numbered circles connected by lines, with check marks for completed steps

## Deviations from Plan

### Parallel Agent Conflict

Task 1 files (tasks.ts, task-columns.tsx, task-detail-panel.tsx, tasks.tsx placeholder, task-wizard.tsx) were already committed by the parallel 06-05 agent in commit `49fdfc8`. The code was identical to what this plan specified, so no duplicate commit was created. Task 2 adds the wizard wiring (replacing the placeholder) as the only new commit from this plan.

**Total deviations:** 1 (parallel agent overlap, no impact)
**Impact on plan:** No scope creep. All files exist and function correctly.

## Issues Encountered
- Parallel 06-05 agent committed files from this plan's scope (task list page, detail panel, API hooks, wizard). Since the generated code was identical, no merge conflict occurred. Only the wizard wiring into tasks.tsx required a new commit.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- Task page fully functional with list, detail, and creation wizard
- Collection page (06-07) can link tasks via task_id
- API hooks pattern established for reuse in other entity pages

## Self-Check: PASSED

---
*Phase: 06-manager-dashboard*
*Completed: 2026-02-09*
