---
phase: 06-manager-dashboard
plan: 04
subsystem: ui
tags: [react, shadcn, sidebar, data-table, tanstack-table, layout]

# Dependency graph
requires:
  - phase: 06-02
    provides: Verlet design system, shadcn components, ThemeProvider
provides:
  - App shell with collapsible sidebar (7 nav items) and top bar
  - Reusable DataTable component with sorting, filtering, pagination
  - DashboardLayout wrapper for authenticated pages
affects: [06-05, 06-06, 06-07, 06-08, 06-09, 06-10, 06-11, 06-12]

# Tech tracking
tech-stack:
  added: []
  patterns: ["AppShell pattern: SidebarProvider + Sidebar + SidebarInset", "DataTable generic component with TanStack Table v8", "DashboardLayout wrapper for page-level layout"]

key-files:
  created:
    - webapp/src/components/layout/sidebar.tsx
    - webapp/src/components/layout/top-bar.tsx
    - webapp/src/components/layout/app-shell.tsx
    - webapp/src/components/layout/dashboard-layout.tsx
    - webapp/src/components/data-table/data-table.tsx
    - webapp/src/components/data-table/data-table-toolbar.tsx
    - webapp/src/components/data-table/column-header.tsx
    - webapp/src/components/data-table/data-table-pagination.tsx
    - webapp/src/pages/overview.tsx
  modified:
    - webapp/src/App.tsx

key-decisions:
  - "Used shadcn Sidebar (ui/sidebar.tsx) with collapsible=icon for collapse to icon-only mode"
  - "Active route uses highlight-soft bg + highlight text matching Verlet SidebarItem pattern"
  - "Plain <a> tags for navigation (06-03 parallel plan wires react-router-dom Links)"
  - "DataTable accepts generic TData/TValue for reuse across all list pages"
  - "Loading skeleton renders 8 placeholder rows matching column count"

patterns-established:
  - "AppShell: import from @/components/layout/app-shell, wraps pages in SidebarProvider + Sidebar + SidebarInset"
  - "DashboardLayout: import from @/components/layout/dashboard-layout, use as route layout for authenticated pages"
  - "DataTable: import from @/components/data-table/data-table, pass columns + data + optional filterColumn/onRowClick"
  - "DataTableColumnHeader: import from @/components/data-table/column-header, use in column header for sort indicators"

# Metrics
duration: 2min
completed: 2026-02-09
---

# Phase 6 Plan 04: App Shell & DataTable Summary

**Collapsible sidebar with 7 nav items, top bar with breadcrumbs/theme toggle/user menu, and generic DataTable with sort/filter/pagination using TanStack Table v8**

## Performance

- **Duration:** 2 min
- **Started:** 2026-02-09T02:04:05Z
- **Completed:** 2026-02-09T02:06:28Z
- **Tasks:** 2
- **Files modified:** 10

## Accomplishments
- Built app shell with collapsible sidebar (7 navigation items with lucide icons), top bar with breadcrumbs, theme toggle, and user dropdown
- Created generic DataTable<TData, TValue> component using TanStack Table v8 with sorting, column filtering, pagination, loading skeleton, and empty state
- Established DashboardLayout wrapper pattern for all authenticated dashboard pages

## Task Commits

Each task was committed atomically:

1. **Task 1: App shell with sidebar, top bar, and route layout** - `0e0bbb5` (feat)
2. **Task 2: Reusable DataTable component** - `aff930c` (feat)

## Files Created/Modified
- `webapp/src/components/layout/sidebar.tsx` - Sidebar with 7 nav items, collapsible to icon-only, active route highlighting
- `webapp/src/components/layout/top-bar.tsx` - Top bar with SidebarTrigger, breadcrumbs, theme toggle, user dropdown
- `webapp/src/components/layout/app-shell.tsx` - Combines SidebarProvider + AppSidebar + SidebarInset + TopBar
- `webapp/src/components/layout/dashboard-layout.tsx` - Layout wrapper for authenticated pages
- `webapp/src/components/data-table/data-table.tsx` - Generic DataTable with sorting, filtering, pagination, loading skeleton
- `webapp/src/components/data-table/data-table-toolbar.tsx` - Search input with column filtering
- `webapp/src/components/data-table/column-header.tsx` - Sortable column header with direction indicators
- `webapp/src/components/data-table/data-table-pagination.tsx` - Page navigation and rows-per-page selector
- `webapp/src/pages/overview.tsx` - Placeholder overview page
- `webapp/src/App.tsx` - Updated to use DashboardLayout + OverviewPage

## Decisions Made
- **shadcn Sidebar with collapsible="icon":** Uses the official shadcn sidebar component's icon-collapse mode rather than a custom collapse implementation
- **Active route detection via window.location.pathname:** Simple approach since 06-03 is running in parallel and may or may not have installed react-router-dom yet. Uses plain `<a>` tags for links.
- **DataTable with internal sort/filter state:** Sorting and column filter state managed internally via useState; external control possible via TanStack Table API
- **Loading skeleton pattern:** 8 skeleton rows matching column count provides consistent loading appearance across all list pages

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- App shell ready for all feature pages to render inside DashboardLayout
- DataTable ready for use on Tasks, Collections, Stations, QC, Uploads, and Users pages
- Plans 06-05 through 06-11 can import and use these components directly

## Self-Check: PASSED

---
*Phase: 06-manager-dashboard*
*Completed: 2026-02-09*
