---
status: diagnosed
phase: 06-manager-dashboard
source: [06-01-SUMMARY.md, 06-02-SUMMARY.md, 06-03-SUMMARY.md, 06-04-SUMMARY.md, 06-05-SUMMARY.md, 06-06-SUMMARY.md, 06-07-SUMMARY.md, 06-08-SUMMARY.md, 06-09-SUMMARY.md, 06-10-SUMMARY.md, 06-11-SUMMARY.md, 06-12-SUMMARY.md, 06-13-SUMMARY.md]
started: 2026-02-10T01:55:00Z
updated: 2026-02-10T02:15:00Z
---

## Current Test

[testing complete]

## Tests

### 1. Manager login success
expected: User enters valid manager credentials, clicks "Sign In" button, is redirected to dashboard overview page showing stats cards.
result: pass

### 2. Login shows pending approval
expected: User with pending approval_status attempts login, sees 403 error message "Account pending approval" and remains on login page.
result: pass

### 3. Login shows rejected account
expected: User with rejected approval_status attempts login, sees 403 error message "Account registration was rejected" and remains on login page.
result: pass

### 4. Session persists across refresh
expected: Authenticated manager refreshes browser page, remains logged in without seeing login page, session restored from localStorage token.
result: pass

### 5. Logout clears session
expected: Manager clicks user dropdown in top bar, selects "Logout", is redirected to login page, subsequent page refresh shows login page not dashboard.
result: pass

### 6. Dashboard stats display
expected: Overview page shows 4 stat cards with numbers: Stations Online, Active Collections, Episodes Today, Uploads Pending.
result: pass

### 7. Activity feed shows events
expected: Overview page shows chronological activity feed with per-event icons, relative timestamps, scrollable area.
result: issue
reported: "it overflows the container, doesn't scroll, looks bad"
severity: major

### 8. Empty activity feed state
expected: When no recent activity exists, feed shows centered "No recent activity." with icon in muted text.
result: pass

### 9. Task list displays
expected: Tasks page shows sortable DataTable with columns: name, type badge, object count, created date. Clicking column headers sorts data.
result: pass

### 10. Task detail panel opens
expected: Clicking any task row opens right-side Sheet panel showing description, type badge, objects list, setup notes, and robot config JSON.
result: pass

### 11. Task creation wizard flow
expected: Clicking "Create Task" opens 4-step wizard. Steps: Name+Description, Objects+Setup, Robot Config (JSON validated), Review. Clicking "Create" shows success toast and adds task to table.
result: pass

### 12. Collection status transitions
expected: In collections table, clicking status badge opens dropdown showing only valid next states. Selecting new status updates cell immediately with new badge color.
result: pass

### 13. Collection detail assignment
expected: Clicking collection row opens Sheet panel with operator dropdown. Selecting operator and clicking save updates collection.
result: pass

### 14. Bulk assignment multi-select
expected: Clicking "Bulk Assign" button switches to card grid with checkboxes. Selecting multiple draft/assigned collections enables operator/station selectors. Clicking "Assign" applies changes.
result: issue
reported: "the bulk assign UI isnt great. the episode cards should honestly be tables and then we should have many to many assignment. So many tasks to one operator as well as many operators to one task"
severity: major

### 15. Station list with status dots
expected: Stations page shows table with color-coded status dots (green=active, yellow=idle, red=error, gray=offline) based on heartbeat freshness. Auto-refreshes every 10 seconds.
result: pass

### 16. Station approval workflow
expected: Pending station shows amber badge. Clicking row opens Sheet with Approve and Reject buttons. Clicking Approve changes badge to green.
result: pass

### 17. Station detail tabs
expected: In station detail Sheet, clicking Events tab shows log of station events. Clicking Hardware tab shows hardware info.
result: pass

### 18. QC review panel opens
expected: Clicking QC queue row opens Dialog showing auto-check metrics (Hz variance, alignment, dropped frames) and video player with proxy video URL.
result: pass

### 19. QC approve/reject actions
expected: Review panel shows Approve and Reject buttons. Clicking Approve updates status to "Passed" and closes dialog. Reject sets to "Failed".
result: pass
note: Required state machine fix — auto_passed now allows rejection (manager override)

### 20. QC batch mode
expected: "Batch Mode" adds checkboxes to rows. Selecting multiple pending items shows batch toolbar. "Approve Selected" updates all selected rows.
result: pass

### 21. QC filter tabs with counts
expected: QC page header shows tabs: All, Pending, Flagged, Auto Passed. Pending tab shows badge count. Clicking tab filters table.
result: pass

### 22. Upload station cards
expected: Uploads page shows grid of cards per station with name, total uploads, and status breakdown. Cards with failures sorted first.
result: issue
reported: "nope, it is empty even tho I have uploaded a fair amount"
severity: major

### 23. Upload drill-down table
expected: Clicking station card shows detailed episode table with status badge, progress bytes, upload speed, attempt count, error tooltip for failures.
result: skipped
reason: Depends on test 22 — uploads page shows empty

### 24. Upload retry failed
expected: Failed upload row shows "Retry" button. Clicking shows loading then success toast, status changes to "pending".
result: skipped
reason: Depends on test 22 — uploads page shows empty

### 25. User list filter tabs
expected: Users page shows tabs: All, Pending Approval (with count badge), Operators, Managers, Admins. Clicking tab filters DataTable.
result: pass

### 26. User approval from detail
expected: Clicking pending user opens Sheet with Approve and Reject buttons. Clicking Approve changes badge from amber "Pending" to green "Active".
result: pass

### 27. User reject confirmation
expected: Clicking Reject shows inline confirmation (red border, Confirm/Cancel buttons). Clicking Confirm sets status to rejected with red badge.
result: pass

### 28. User creation dialog
expected: "Create User" opens dialog with email, password, display name, role fields. Invalid email shows error. Valid submission creates user with success toast.
result: pass

### 29. Sidebar navigation
expected: Clicking sidebar items navigates without full page reload, breadcrumbs update, active item shows highlight background.
result: pass

### 30. Theme toggle persists
expected: Sun/moon icon switches light/dark mode. All pages use Verlet tokens (pink accent, glass cards). Refresh maintains theme.
result: pass

### 31. WebSocket live updates
expected: When station sends heartbeat, stations list and dashboard overview auto-update without manual refresh.
result: pass

### 32. Empty state consistency
expected: Tables with no data show centered "No results found." with muted text.
result: pass

## Summary

total: 32
passed: 27
issues: 3
pending: 0
skipped: 2

## Gaps

- truth: "Activity feed shows chronological events with per-event icons, relative timestamps, scrollable area"
  status: failed
  reason: "User reported: it overflows the container, doesn't scroll, looks bad"
  severity: major
  test: 7
  root_cause: "ScrollArea uses max-h-[480px] instead of h-[480px] — Radix ScrollArea needs explicit height, not max-height, to trigger scrolling"
  artifacts:
    - path: "webapp/src/components/dashboard/activity-feed.tsx"
      issue: "Line 105: max-h-[480px] should be h-[480px]"
  missing:
    - "Change ScrollArea className from max-h-[480px] to h-[480px]"
  debug_session: ".planning/debug/activity-feed-overflow.md"

- truth: "Bulk assign UI shows card grid with checkboxes, supports many-to-many assignment"
  status: failed
  reason: "User reported: the bulk assign UI isnt great. the episode cards should honestly be tables and then we should have many to many assignment. So many tasks to one operator as well as many operators to one task"
  severity: major
  test: 14
  root_cause: "UX/design issue — current card grid layout is not optimal, and assignment model is 1:1 instead of many-to-many. Requires schema changes (junction table) and UI redesign."
  artifacts:
    - path: "webapp/src/pages/collections.tsx"
      issue: "Bulk assign uses card grid instead of table"
  missing:
    - "Redesign bulk assign to use DataTable layout"
    - "Add many-to-many assignment support (schema + UI)"
  debug_session: ""

- truth: "Uploads page shows grid of cards per station with upload status breakdown"
  status: failed
  reason: "User reported: nope, it is empty even tho I have uploaded a fair amount"
  severity: major
  test: 22
  root_cause: "Station app never creates dataset_uploads records in PostgreSQL. finalize_episode() creates Episode and SQLite upload queue item but never calls api_client.create_upload(). The UploadCreate struct and create_upload() method exist but are never used."
  artifacts:
    - path: "station/src-tauri/src/commands.rs"
      issue: "finalize_episode (lines 1119-1283) missing create_upload API call"
    - path: "station/src-tauri/src/api_client/client.rs"
      issue: "create_upload() method exists but never called"
  missing:
    - "Add api_client.create_upload() call in finalize_episode() after episode creation"
  debug_session: ".planning/debug/uploads-page-empty.md"

- truth: "Date formatting displays correctly across all pages"
  status: failed
  reason: "User reported: date formatting across the app shows 'invalid'"
  severity: major
  test: 12
  root_cause: "API response schemas (CollectionResponse, TaskResponse) are missing created_at field. Frontend receives undefined, new Date(undefined) produces 'Invalid Date'."
  artifacts:
    - path: "api/schemas/collection.py"
      issue: "CollectionResponse missing created_at: datetime field"
    - path: "api/schemas/task.py"
      issue: "TaskResponse missing created_at: datetime field"
  missing:
    - "Add created_at: datetime to CollectionResponse and TaskResponse schemas"
  debug_session: ".planning/debug/invalid-date-formatting.md"

## Notes

- Robot config JSON field in task wizard could use better placeholder/example — UX polish (future)
- Operators can log into manager dashboard and see same content as managers — role-based view restrictions needed (future)
- Bulk assign many-to-many is a substantial feature change (schema + UI) — may warrant its own phase rather than gap closure
