---
status: diagnosed
trigger: "Investigate: Date formatting across the webapp shows 'Invalid Date' in multiple places (collections table, task list, etc.)."
created: 2026-02-10T00:00:00Z
updated: 2026-02-10T00:25:00Z
symptoms_prefilled: true
goal: find_root_cause_only
---

## Current Focus

hypothesis: CONFIRMED - API response schemas missing created_at field
test: verified database models have field, schemas exclude it
expecting: root cause identified
next_action: return diagnosis

## Symptoms

expected: Dates should display in human-readable format (e.g., "2 hours ago", "Jan 15, 2025")
actual: "Invalid Date" appears in collections table, task list, and other date displays
errors: No JavaScript errors, but invalid date rendering
reproduction: Navigate to collections page or tasks page and observe date columns
started: Unknown, appears to be existing issue

## Eliminated

## Evidence

- timestamp: 2026-02-10T00:05:00Z
  checked: Frontend date formatting code in collection-columns.tsx and task-columns.tsx
  found: Both files use `new Date(row.original.created_at)` or `new Date(row.getValue("created_at"))`
  implication: Frontend expects created_at to be present in API response

- timestamp: 2026-02-10T00:10:00Z
  checked: TypeScript types in webapp/src/lib/types.ts
  found: Collection interface defines `created_at: string`, Task interface defines `created_at: string`
  implication: Frontend TypeScript types expect created_at field

- timestamp: 2026-02-10T00:15:00Z
  checked: Backend database models (api/models/collection.py, api/models/task.py)
  found: Both models have `created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())`
  implication: Database has created_at field with timezone-aware datetime

- timestamp: 2026-02-10T00:20:00Z
  checked: Backend Pydantic schemas (api/schemas/collection.py, api/schemas/task.py)
  found: CollectionResponse and TaskResponse schemas do NOT include created_at field
  implication: API responses exclude created_at, causing undefined in frontend

- timestamp: 2026-02-10T00:22:00Z
  checked: Other response schemas (user.py, station.py)
  found: UserListResponse includes `created_at: datetime`, StationEventResponse includes `created_at: datetime`, but StationResponse is also missing created_at
  implication: Inconsistent schema definitions - some include created_at, others don't

## Resolution

root_cause: API response schemas (CollectionResponse, TaskResponse, and StationResponse) are missing the `created_at` field, even though the database models have this field and the frontend expects it. When FastAPI serializes the database objects to JSON, it only includes fields defined in the response schema. The frontend receives `undefined` for `created_at`, and when passed to `new Date(undefined)`, it produces "Invalid Date".
fix:
verification:
files_changed: []
