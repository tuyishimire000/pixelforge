---
phase: 06-manager-dashboard
plan: 10
subsystem: ui
tags: [react, tanstack-query, uploads, monitoring, data-table]

# Dependency graph
requires:
  - phase: 06-01
    provides: Upload API endpoints (GET /dataset-uploads, POST /retry)
  - phase: 06-03
    provides: ApiClient singleton, TanStack Query setup, auth context
  - phase: 06-04
    provides: DataTable component, layout shell, shadcn UI components
provides:
  - Upload monitoring page with per-station summary cards
  - Upload detail table with retry capability
  - Byte formatting utilities (formatBytes, formatSpeed)
  - Upload API hooks (useUploads, useUploadSummary, useRetryUpload)
affects: [06-12]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Two-level drill-down pattern: summary cards -> detail table"
    - "Client-side grouping of flat API data by station_id"

key-files:
  created:
    - webapp/src/lib/api/uploads.ts
    - webapp/src/lib/format.ts
    - webapp/src/components/uploads/station-upload-cards.tsx
    - webapp/src/components/uploads/upload-detail-table.tsx
    - webapp/src/pages/uploads.tsx
  modified: []

key-decisions:
  - "Client-side grouping by station_id rather than per-station API calls (fewer requests, simpler API)"
  - "Reused existing useStations hook from api/stations.ts instead of inline stub"
  - "Status filter buttons only shown in detail view (summary cards show all statuses)"

patterns-established:
  - "Two-level drill-down: state-based selectedId toggles between summary and detail views"
  - "formatBytes/formatSpeed in lib/format.ts for reuse across upload and storage displays"

# Metrics
duration: 3min
completed: 2026-02-09
---

# Phase 6 Plan 10: Upload Monitoring Summary

**Per-station upload summary cards with drill-down to episode detail table and retry capability using TanStack Query hooks**

## Performance

- **Duration:** 3 min
- **Started:** 2026-02-09T02:12:13Z
- **Completed:** 2026-02-09T02:14:54Z
- **Tasks:** 1
- **Files created:** 5

## Accomplishments

- Upload API hooks with 10s auto-refresh for real-time monitoring
- Station summary cards grouped by station with status breakdown and failure highlighting
- Upload detail table with episode ID, status badges, progress bytes, speed, attempts, error tooltips
- Retry button on failed uploads with toast feedback via sonner
- Two-level navigation with breadcrumbs and status filter buttons

## Task Commits

Each task was committed atomically:

1. **Task 1: Upload monitoring page with station cards and drill-down** - `91e35ac` (feat)

Note: Files were committed as part of commit 91e35ac due to parallel plan execution staging overlap. The code is correct and verified.

## Files Created/Modified

- `webapp/src/lib/api/uploads.ts` - TanStack Query hooks: useUploads, useUploadSummary, useRetryUpload
- `webapp/src/lib/format.ts` - Byte formatting utilities: formatBytes, formatSpeed
- `webapp/src/components/uploads/station-upload-cards.tsx` - Per-station upload summary cards with status breakdown
- `webapp/src/components/uploads/upload-detail-table.tsx` - Episode upload detail table with retry button
- `webapp/src/pages/uploads.tsx` - Two-level upload monitoring page with drill-down navigation

## Decisions Made

- Reused existing `useStations` hook from `lib/api/stations.ts` instead of creating inline stub (DRY, already has 10s refresh)
- Client-side grouping of uploads by `station_id` rather than per-station API calls (simpler, fewer network requests)
- Status filter buttons only shown in detail view since summary cards already show all statuses per station
- Sorting stations with failures first in card grid for immediate attention visibility
- Badge `chip` variant with status-specific color classes for upload status indicators

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered

- Parallel plan execution caused file staging overlap: commit 91e35ac (06-05 docs commit) inadvertently staged and committed the uploads files created by this plan. Files are correct and verified; no rework needed.

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness

- Upload monitoring page ready for routing integration in plan 06-12
- UploadsPage exported for import by router configuration
- Format utilities available for reuse by other pages needing byte display

## Self-Check: PASSED

---
*Phase: 06-manager-dashboard*
*Completed: 2026-02-09*
