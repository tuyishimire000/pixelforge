---
phase: 06-manager-dashboard
plan: 16
subsystem: collections
tags: [many-to-many, junction-table, bulk-assign, datatable, multi-operator]
depends_on: [06-07]
provides: [collection-operator-junction, multi-operator-assignment, datatable-bulk-assign]
affects: [station-collection-sync]
tech-stack:
  added: []
  patterns: [junction-table, idempotent-put-style-assignment, factory-columns]
key-files:
  created:
    - api/models/collection_operator.py
    - api/migrations/versions/8d4c80e1bfe6_add_collection_operators_junction.py
  modified:
    - api/models/__init__.py
    - api/schemas/collection.py
    - api/routers/collections.py
    - webapp/src/lib/types.ts
    - webapp/src/lib/api/collections.ts
    - webapp/src/components/collections/bulk-assign-view.tsx
    - webapp/src/components/collections/collection-detail-panel.tsx
    - webapp/src/components/collections/collection-columns.tsx
    - webapp/src/pages/collections.tsx
decisions:
  - id: 06-16-01
    title: "PUT-style assignment endpoint (replace all, not append)"
    context: "POST /collections/{id}/operators replaces all assignments idempotently"
    choice: "Delete existing + insert new in single transaction"
    reason: "Simpler than differential add/remove; frontend always knows full desired state"
  - id: 06-16-02
    title: "Backward-compatible assigned_operator_id kept"
    context: "Station app still reads single assigned_operator_id"
    choice: "Junction endpoint also updates legacy field to first operator_id"
    reason: "Avoids breaking station until it migrates to new field"
  - id: 06-16-03
    title: "createCollectionColumns factory pattern"
    context: "Column definitions need runtime data (user names) for operator display"
    choice: "Export factory function + static default export for backward compat"
    reason: "Collections page passes userNameMap; other consumers use static default"
metrics:
  duration: 5min
  completed: 2026-02-10
---

# Phase 6 Plan 16: Many-to-Many Collection-Operator Assignment Summary

Junction table for many-to-many collection-operator relationships with DataTable-based bulk assign UI supporting multi-operator selection.

## What Was Done

### Task 1: Junction Table Model, Migration, and API

- Created `CollectionOperator` model with unique constraint on (collection_id, operator_id)
- Generated and ran Alembic migration `8d4c80e1bfe6` creating `collection_operators` table with indexes
- Added `assigned_operator_ids: list[str]` to `CollectionResponse` schema
- Added `AssignOperatorsRequest` schema for the assignment endpoint
- Created helper functions `_annotate_operator_ids` and `_build_responses` for batch operator ID resolution
- Updated all collection endpoints (list, get, update, my) to return `assigned_operator_ids`
- Added `POST /collections/{id}/operators` for idempotent operator assignment (replaces all)
- Added `GET /collections/{id}/operators` to list assigned operator IDs

### Task 2: Frontend Redesign

- Added `assigned_operator_ids: string[]` to Collection TypeScript interface
- Added `useAssignOperators` mutation hook for the new endpoint
- Replaced card grid in BulkAssignView with inline `useReactTable` + checkbox selection column
- Added multi-operator checkbox picker (from single Select dropdown to checkbox list with badges)
- Updated CollectionDetailPanel to show all assigned operators as badges (replacing single Select)
- Updated collection columns to show operator name + "+N" count format
- Added `createCollectionColumns` factory for runtime user name resolution
- Updated CollectionsPage to use `useMemo` columns with userNameMap

## Task Commits

| Task | Name | Commit | Key Files |
|------|------|--------|-----------|
| 1 | Junction table model and API | 578c912 | collection_operator.py, collections.py router, migration |
| 2 | Frontend DataTable bulk assign | e073ac0 | bulk-assign-view.tsx, collection-columns.tsx, types.ts |

## Decisions Made

1. **PUT-style assignment endpoint** -- POST /collections/{id}/operators deletes existing and inserts new assignments in one transaction (idempotent, simpler than diff-based add/remove)
2. **Backward-compatible assigned_operator_id** -- Junction endpoint updates legacy single field to first operator for station compatibility
3. **createCollectionColumns factory** -- Columns need runtime user name data; factory function + static default export preserves backward compat

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Collections page needed dynamic columns**
- **Found during:** Task 2
- **Issue:** The collections page imported `collectionColumns` as a static constant, but the new "Operators" column needs runtime user name resolution
- **Fix:** Created `createCollectionColumns(userNameMap)` factory; updated CollectionsPage to use `useMemo` with `useUsers` data
- **Files modified:** collection-columns.tsx, collections.tsx
- **Commit:** e073ac0

## Verification

- [x] Alembic migration creates `collection_operators` table with unique constraint
- [x] `bun run build` passes without TypeScript errors
- [x] API returns `assigned_operator_ids` in collection responses
- [x] Bulk assign UI uses DataTable with checkbox selection (not cards)
- [x] Multiple operators can be selected per collection
- [x] Collection detail panel shows all assigned operators as badges

## Self-Check: PASSED
