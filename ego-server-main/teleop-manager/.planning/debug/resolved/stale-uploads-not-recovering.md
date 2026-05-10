---
status: resolved
trigger: "Investigate why stale uploads don't recover on app restart in the Teleop Manager station app. This was found during UAT of Phase 3.1."
created: 2026-02-09T00:00:00Z
updated: 2026-02-09T00:10:00Z
---

## Current Focus

hypothesis: reconcile_upload_queue only resets status from in_progress→pending, but NOT attempt_count; uploads that hit MAX_RETRIES=10 stay as "failed" permanently
test: Checking if reconcile resets attempt_count and if get_pending_uploads excludes "failed" uploads
expecting: Reconcile doesn't reset attempt_count, and failed uploads aren't retried
next_action: Verify get_pending_uploads query and reconcile SQL statements

## Symptoms

expected: Stale in_progress uploads should reset to pending on app restart and retry
actual: Uploads show "11 attempts and failed" instead of recovering
errors: None reported
reproduction:
1. Leave uploads in progress state
2. Restart app
3. Uploads remain failed with "11 attempts"
started: Found during UAT Phase 3.1, Test 12

## Eliminated

## Evidence

- timestamp: 2026-02-09T00:01:00Z
  checked: station/src-tauri/src/lib.rs lines 63-71
  found: reconcile_upload_queue IS called on startup
  implication: Reconciliation logic exists and runs - problem is elsewhere

- timestamp: 2026-02-09T00:02:00Z
  checked: station/src-tauri/src/offline_queue.rs lines 495-533
  found: reconcile_upload_queue resets in_progress to pending, attempt_count NOT reset
  implication: After reconciliation, uploads still have their previous attempt_count

- timestamp: 2026-02-09T00:03:00Z
  checked: station/src-tauri/src/s3_pusher.rs lines 415-417, 666-684
  found: MAX_RETRIES = 10, uploads with attempt_count >= 10 are marked "failed" permanently
  implication: If uploads hit 10 attempts before crash, they won't retry after reconciliation

- timestamp: 2026-02-09T00:04:00Z
  checked: station/src-tauri/src/offline_queue.rs lines 505-509
  found: reconcile_upload_queue SQL: "UPDATE upload_queue SET status = 'pending', transferred_bytes = 0 WHERE status = 'in_progress'"
  implication: Only resets in_progress uploads, does NOT touch "failed" uploads or reset attempt_count

- timestamp: 2026-02-09T00:05:00Z
  checked: station/src-tauri/src/offline_queue.rs lines 234-240
  found: get_pending_uploads query: "WHERE status IN ('pending', 'in_progress')"
  implication: Does NOT include status='failed', so failed uploads are never retried

- timestamp: 2026-02-09T00:06:00Z
  checked: station/src-tauri/src/offline_queue.rs lines 289-311
  found: update_upload_status increments attempt_count: "attempt_count = attempt_count + 1"
  implication: Every retry increments the counter, and it's never reset

- timestamp: 2026-02-09T00:07:00Z
  checked: station/src-tauri/src/s3_pusher.rs lines 706-729
  found: On upload error, status set to "failed" for 4xx errors, "pending" for 5xx/network
  implication: Failed uploads with status="failed" won't be picked up by get_pending_uploads

- timestamp: 2026-02-09T00:08:00Z
  checked: Full upload loop flow in s3_pusher.rs
  found: Scenario for "11 attempts and failed":
    1. Upload fails 10 times with retryable error (status="pending", attempt_count increments 0→10)
    2. On 11th poll cycle, check at line 667 (attempt_count >= MAX_RETRIES where MAX_RETRIES=10) triggers
    3. Upload marked as status="failed" with error message "Permanently failed after 10 attempts"
    4. Future calls to get_pending_uploads exclude it (line 239: WHERE status IN ('pending', 'in_progress'))
    5. App restart: reconcile_upload_queue only touches status='in_progress', not 'failed'
    6. Upload stays failed forever
  implication: ROOT CAUSE CONFIRMED - Once attempt_count reaches 10, upload is permanently failed

- timestamp: 2026-02-09T00:09:00Z
  checked: User symptom alignment
  found: User said "11 attempts and failed" matches attempt_count=10 after 11th cycle
  implication: Confirms diagnosis - uploads hit retry limit and are abandoned

## Resolution

root_cause: |
  Uploads that reach MAX_RETRIES (10 attempts) are permanently marked as "failed" and never recover.

  The issue has three interacting problems:

  1. **No attempt_count reset on reconciliation**: reconcile_upload_queue() resets status from
     'in_progress'→'pending' but does NOT reset attempt_count (offline_queue.rs:505-509)

  2. **Failed uploads excluded from retry**: get_pending_uploads() only queries WHERE status IN
     ('pending', 'in_progress'), so status='failed' uploads are never picked up (offline_queue.rs:239)

  3. **Hard limit enforced before retry**: The upload loop checks attempt_count >= MAX_RETRIES
     BEFORE attempting upload and immediately marks as permanently failed (s3_pusher.rs:667-682)

  Scenario: Upload fails 10 times due to network issues → attempt_count=10, status='pending' →
  Next poll, check at line 667 sees attempt_count >= 10 → marks status='failed' → get_pending_uploads
  excludes it → upload stuck forever → app restart doesn't help because reconcile only touches
  'in_progress', not 'failed'

fix:
verification:
files_changed: []
