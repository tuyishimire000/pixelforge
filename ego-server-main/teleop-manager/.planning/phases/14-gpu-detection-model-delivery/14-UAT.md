---
status: diagnosed
phase: 14-gpu-detection-model-delivery
source: 14-01-SUMMARY.md, 14-02-SUMMARY.md, 14-03-SUMMARY.md, 14-04-SUMMARY.md, 14-05-SUMMARY.md, 14-06-SUMMARY.md
started: 2026-02-15T15:00:00Z
updated: 2026-02-15T15:15:00Z
---

## Current Test

[testing complete]

## Tests

### 1. Models sidebar navigation
expected: In the webapp sidebar, "Models" appears (with a Brain icon) after "Stations" for admin/manager users. Clicking it navigates to /models.
result: pass

### 2. Models list page renders
expected: The /models page shows a table with columns: Name, Version, Type, Checkpoint Source, Min VRAM, and Created date. If no models exist, an empty state message is shown.
result: issue
reported: "yes, except there is a weird bug where a brain is overlayed over an upload icon on the empty state"
severity: cosmetic

### 3. Register model via dialog
expected: Clicking "Register Model" opens a dialog form with all fields on one page (not a wizard). Required fields: name, model_type (select), checkpoint_source (radio). Conditional fields appear based on source: MinIO shows checkpoint_path, HuggingFace shows hf_repo_id + hf_revision. Submitting creates the model and it appears in the list.
result: issue
reported: "Yes, except that it is weird the model path is optional isnt it"
severity: minor

### 4. Model detail page
expected: Clicking a model row navigates to /models/{id}. The detail page shows: name, version badge, type badge, description, checkpoint source + path/repo, min VRAM, checkpoint size, SHA-256, tags as badges, created date, and config/shapes as formatted JSON blocks.
result: pass

### 5. Deactivate model from detail page
expected: On the model detail page, a "Deactivate" button exists. Clicking it shows a confirmation dialog. Confirming soft-deletes the model (removes from list, but doesn't hard-delete from DB).
result: pass

### 6. Station detail GPU info card
expected: On a station detail page for a station that has reported GPU info (via heartbeat), a GPU card appears in the Overview tab showing GPU name, Total VRAM, CUDA Version, and Driver. If the station has no GPU, no GPU card is shown (not an error message, just absent).
result: pass

### 7. API model CRUD endpoints
expected: The API serves model endpoints: GET /api/v1/models (list), POST /api/v1/models (create), GET /api/v1/models/{id} (detail), PATCH /api/v1/models/{id} (update), DELETE /api/v1/models/{id} (soft-delete). Responses include all extended metadata fields (checkpoint_source, hf_repo_id, tags, input_shape, etc.).
result: pass

### 8. API VRAM-filtered model listing
expected: GET /api/v1/models/for-station/{station_id} returns only models whose min_vram_mb is within the station's available VRAM. If station has no GPU, models requiring VRAM are excluded.
result: pass

### 9. Station GPU detection code compiles
expected: The station Tauri app compiles with the new gpu_detect.rs module and model_cache.rs module (cargo check passes from station/src-tauri/).
result: pass

### 10. Webapp builds successfully
expected: The webapp builds without TypeScript errors (bun run build or bunx tsc --noEmit from webapp/).
result: pass

## Summary

total: 10
passed: 8
issues: 2
pending: 0
skipped: 0

## Gaps

- truth: "Models empty state shows clean icon and message"
  status: failed
  reason: "User reported: yes, except there is a weird bug where a brain is overlayed over an upload icon on the empty state"
  severity: cosmetic
  test: 2
  root_cause: "CardContent in models.tsx empty state uses text-center without flex layout, causing Brain icon to overlap. Missing flex flex-col items-center pattern used by other empty states."
  artifacts:
    - path: "webapp/src/pages/models.tsx"
      issue: "Empty state CardContent missing flexbox centering classes (line ~456)"
  missing:
    - "Add flex flex-col items-center justify-center to CardContent className"
  debug_session: ""

- truth: "Model checkpoint path/repo_id should be required based on selected checkpoint source"
  status: failed
  reason: "User reported: Yes, except that it is weird the model path is optional isnt it"
  severity: minor
  test: 3
  root_cause: "Frontend form has no validation for checkpoint_path (MinIO) or hf_repo_id (HuggingFace) — fields are conditionally added to payload only if non-empty, with no error if empty. API schema also makes them optional (str | None = None) with no conditional validation."
  artifacts:
    - path: "webapp/src/pages/models.tsx"
      issue: "No validation requiring checkpoint_path or hf_repo_id based on checkpoint_source (lines 172-177)"
    - path: "api/schemas/model.py"
      issue: "checkpoint_path and hf_repo_id are optional with no conditional validation"
  missing:
    - "Add frontend validation: require checkpoint_path when source=minio, hf_repo_id when source=huggingface"
    - "Add required field indicators (*) to form labels"
    - "Add Pydantic model_validator to enforce conditional requirement in API schema"
  debug_session: ""
