---
phase: 14-gpu-detection-model-delivery
plan: 05
subsystem: ui
tags: [react, tanstack-query, shadcn, lucide, models, vla, webapp]

# Dependency graph
requires:
  - phase: 14-01
    provides: Model CRUD API endpoints and VRAM-filtered listing
provides:
  - Models list page with table (name, version, type, source, VRAM, date)
  - Model registration dialog with all rich metadata fields on one page
  - Model detail page with checkpoint info, metadata, shapes, config JSON
  - TanStack Query hooks for model CRUD + VRAM-filtered listing
  - Models sidebar nav item (admin/manager only)
  - Model TypeScript interface with ModelType and CheckpointSource unions
affects:
  - 14-06 (model download UI may reference model detail page)
  - future task-creation (model_id selector can use useModels hook)

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Model registration as single-page form in Dialog (not wizard)"
    - "Conditional form fields based on checkpoint_source selection"
    - "Soft-delete confirmation via AlertDialog"

key-files:
  created:
    - webapp/src/pages/models.tsx
    - webapp/src/pages/model-detail.tsx
    - webapp/src/lib/api/models.ts
  modified:
    - webapp/src/lib/types.ts
    - webapp/src/components/layout/sidebar.tsx
    - webapp/src/App.tsx

key-decisions:
  - "Registration form is a Dialog (not sheet/page) -- consistent with task creation UX but as form, not wizard per user decision"
  - "Brain icon for Models nav item -- semantically appropriate for ML models"
  - "Deactivate button on detail page (not list) -- prevents accidental bulk deactivation"

patterns-established:
  - "Model type labels as const Record mapping -- reusable for future model-type display"
  - "Conditional form sections based on checkpoint_source -- MinIO path vs HuggingFace repo"

# Metrics
duration: 4min
completed: 2026-02-15
---

# Phase 14 Plan 05: Models Webapp Page Summary

**Models list page with registration dialog, model detail with checkpoint/metadata display, TanStack Query hooks, and sidebar navigation**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-14T23:59:24Z
- **Completed:** 2026-02-15T00:03:30Z
- **Tasks:** 2
- **Files modified:** 6

## Accomplishments
- Models page accessible from sidebar as first-class entity (admin/manager only)
- Registration dialog with all fields on one page: name, type, source, checkpoint path/HF repo, VRAM, size, SHA, tags, input/output shapes
- Conditional checkpoint fields based on source selection (MinIO vs HuggingFace)
- Model detail page shows full metadata with checkpoint info, tags as badges, input/output shapes and config as formatted JSON
- Deactivate button with confirmation dialog for soft-delete
- TanStack Query hooks for full model CRUD plus VRAM-filtered station listing

## Task Commits

Each task was committed atomically:

1. **Task 1: Model types, API hooks, sidebar nav, and router** - `60f8ff0` (feat)
2. **Task 2: Models list page with create form and model detail page** - `2bb716a` (feat)

## Files Created/Modified
- `webapp/src/lib/types.ts` - Added Model interface, ModelType and CheckpointSource union types
- `webapp/src/lib/api/models.ts` - TanStack Query hooks: useModels, useModel, useModelsForStation, useCreateModel, useUpdateModel, useDeleteModel
- `webapp/src/components/layout/sidebar.tsx` - Added Models nav item with Brain icon after Stations
- `webapp/src/App.tsx` - Added /models and /models/:modelId routes with RoleGuard
- `webapp/src/pages/models.tsx` - Models list page with table, empty state, and CreateModelDialog
- `webapp/src/pages/model-detail.tsx` - Model detail page with checkpoint info, metadata, shapes, config, deactivate

## Decisions Made
- Registration form in a Dialog rather than a separate page -- keeps models page as the anchor, consistent with codebase pattern
- Brain icon chosen for sidebar (semantically appropriate for ML models vs Box or Cpu)
- Deactivate action only on detail page, not in list rows -- prevents accidental deactivation
- Form stores numeric fields as strings, parses to int on submit -- avoids controlled input issues with number type

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
- Pre-existing type errors in build.ts, my-assignments.tsx, and station-detail.tsx -- unrelated to our changes, did not block execution

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- All model management UI complete, ready for use with existing model API
- useModelsForStation hook available for future task assignment VRAM gating UI
- Model detail page ready to be extended with download status/progress (plan 14-06)

## Self-Check: PASSED
