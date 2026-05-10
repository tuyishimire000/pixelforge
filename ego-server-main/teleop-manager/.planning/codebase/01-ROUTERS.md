# API Routers — Complete Endpoint Documentation

**Generated:** 2026-02-21
**Purpose:** Exhaustive documentation of every HTTP/WebSocket endpoint for LLM context during code restructuring.

---

## Table of Contents

1. [Auth Router](#1-auth-router)
2. [Users Router](#2-users-router)
3. [Stations Router](#3-stations-router)
4. [Tasks Router](#4-tasks-router)
5. [Collections Router](#5-collections-router)
6. [Episodes Router](#6-episodes-router)
7. [Uploads Router](#7-uploads-router)
8. [QC Router](#8-qc-router)
9. [Annotations Router](#9-annotations-router)
10. [Annotation Assignments Router](#10-annotation-assignments-router)
11. [Vocabularies Router](#11-vocabularies-router)
12. [Models Router](#12-models-router)
13. [Invitations Router](#13-invitations-router)
14. [Me (Operator Self-Service) Router](#14-me-operator-self-service-router)
15. [Dashboard Router](#15-dashboard-router)
16. [Trials Router](#16-trials-router)
17. [Camera Modules Router](#17-camera-modules-router)
18. [Saved Robot Configs Router](#18-saved-robot-configs-router)
19. [Sync Router](#19-sync-router)
20. [Ensemble Runs Router](#20-ensemble-runs-router)
21. [WebSocket Router](#21-websocket-router)

---

## 1. Auth Router

**File:** `api/routers/auth.py`
**Prefix:** `/api/v1/auth`
**Tags:** `["auth"]`

---

### POST /api/v1/auth/register

**Response:** `RegisterResponse` | **Status:** 201 | **Rate:** `10/min` | **Auth:** None

**Body (`RegisterRequest`):** `email: str`, `display_name: str`, `password: str`

**Logic:**
1. Query `User` where `email = body.email`
2. If exists → **409** `"Email already registered"`
3. Create `User(email, display_name, password_hash=hash_password(password), role="operator", is_active=False, approval_status="pending")`
4. Commit, return `RegisterResponse(message="Registration submitted. Awaiting manager approval.", user_id=user.id)`

**Side effects:** New user row with `is_active=False`, `approval_status="pending"`. No email sent.

---

### POST /api/v1/auth/login

**Response:** `TokenResponse` | **Status:** 200 | **Rate:** `10/min` | **Auth:** None

**Body (`LoginRequest`):** `email: str`, `password: str`

**Logic:**
1. Query `User` by email
2. If not found OR `verify_password()` fails → **401** `"Invalid credentials"`
3. If `user.is_active == False`:
   - `approval_status == "pending"` → **403** `"Account pending approval"`
   - `approval_status == "rejected"` → **403** `"Account registration was rejected"`
   - Else → **401** `"Account disabled"`
4. `access_token = create_access_token(user.id, user.role)`
5. `refresh_token, expires = create_refresh_token()`
6. Create `Session(user_id=user.id, refresh_token, expires_at=expires)`
7. Return `TokenResponse(access_token, refresh_token)`

**Side effects:** New `Session` row.

---

### POST /api/v1/auth/refresh

**Response:** `TokenResponse` | **Status:** 200 | **Rate:** `10/min` | **Auth:** None

**Body (`RefreshRequest`):** `refresh_token: str`

**Logic:**
1. Query `Session` by refresh_token → **401** if not found
2. If expired → delete session, **401** `"Refresh token expired"`
3. Query user → **401** if not found or inactive
4. Delete old session, create new access + refresh tokens, create new Session
5. Return `TokenResponse`

**Side effects:** Token rotation — old session deleted, new session created.

---

### GET /api/v1/auth/me

**Response:** `UserResponse` | **Rate:** `200/min` | **Auth:** `get_current_user`

Returns the authenticated user object.

---

### POST /api/v1/auth/accept-invite

**Response:** `TokenResponse` | **Rate:** `10/min` | **Auth:** None

**Body (`AcceptInviteRequest`):** `token: str`, `display_name: str`, `password: str`

**Logic:**
1. Query `Invitation` by token → **404** if not found
2. If expired → **410** `"Invitation has expired"`
3. If already accepted → **410** `"Invitation has already been accepted"`
4. Check email uniqueness → **409** if exists
5. Create `User(email=invitation.email, role=invitation.role, is_active=True, approval_status="approved")`
6. Mark `invitation.accepted_at = now`
7. Create access+refresh tokens, create Session
8. Return `TokenResponse`

**Side effects:** User created (active, approved). Invitation marked accepted. Session created (auto-login).

---

### POST /api/v1/auth/forgot-password

**Response:** `dict` | **Status:** 200 | **Rate:** `5/min` | **Auth:** None

**Body (`ForgotPasswordRequest`):** `email: EmailStr`

**Logic:**
1. Query user by email
2. If found and active → create `PasswordReset`, send email (failure logged, not raised)
3. **Always** return `{"message": "If your email is registered, you will receive password reset instructions."}` (prevents enumeration)

---

### POST /api/v1/auth/reset-password

**Response:** `dict` | **Rate:** `10/min` | **Auth:** None

**Body (`ResetPasswordRequest`):** `token: str`, `password: str (min_length=8)`

**Logic:**
1. Query `PasswordReset` where `token = body.token AND used_at IS NULL AND expires_at > now` → **404**
2. Load user → **404** if not found/inactive
3. `user.password_hash = hash_password(body.password)`
4. `password_reset.used_at = now`
5. Return `{"message": "Password has been reset successfully"}`

---

### PATCH /api/v1/auth/me

**Response:** `UserResponse` | **Rate:** `50/min` | **Auth:** `get_current_user`

**Body (`UpdateProfileRequest`):** `display_name?: str`, `email?: EmailStr`, `password?: str`, `current_password?: str`

**Logic:**
1. If changing email or password → require `current_password` (**400**) and verify it (**401**)
2. If changing email → check uniqueness (**409**)
3. Apply updates, commit

---

## 2. Users Router

**File:** `api/routers/users.py`
**Prefix:** `/api/v1/users`
**Tags:** `["users"]`

---

### GET /api/v1/users

**Response:** `list[UserListResponse]` | **Auth:** `require_role("manager", "admin")`

**Query:** `role?: str`, `approval_status?: str`

**Logic:** `SELECT * FROM users` with optional filters, `ORDER BY created_at DESC`

---

### POST /api/v1/users

**Response:** `UserListResponse` | **Status:** 201 | **Auth:** `require_role("manager", "admin")`

**Body (`UserCreate`):** `email, display_name, password (min_length=8), role`

**Logic:** Check email uniqueness → **409**. Create User with `is_active=True, approval_status="approved"`.

---

### GET /api/v1/users/{user_id}

**Auth:** `require_role("manager", "admin")` | Lookup → **404**

---

### PATCH /api/v1/users/{user_id}

**Response:** `UserListResponse` | **Auth:** `require_role("manager", "admin")`

**Body (`UserUpdate`):** Partial user fields

**Logic:**
1. Lookup → **404**
2. If `approval_status` in updates:
   - `"approved"` → also set `is_active = True`
   - `"rejected"` → also set `is_active = False`
3. Apply updates, commit
4. If approval changed → send email (`send_approval_email` or `send_rejection_email`, logged on failure)

---

## 3. Stations Router

**File:** `api/routers/stations.py`
**Prefix:** `/api/v1/stations`
**Tags:** `["stations"]`

---

### GET /api/v1/stations

**Response:** `list[StationResponse]` | **Rate:** `200/min` | **Auth:** `get_current_user`

Returns all stations.

---

### POST /api/v1/stations

**Response:** `StationResponse` | **Status:** 201 | **Auth:** `require_role("admin")`

**Body (`StationCreate`):** `name, station_type?, description?`

---

### GET /api/v1/stations/{station_id}

**Auth:** `get_current_user` | Lookup → **404**

---

### PATCH /api/v1/stations/{station_id}

**Response:** `StationResponse` | **Auth:** `require_role("admin")`

**Body (`StationUpdate`):** Partial fields

**Logic:**
1. Lookup → **404**
2. If `hardware_config` changed → `log_config_change(db, "station", station_id, old, new, changed_by=user.id)` creates `ConfigChange` audit row
3. Commit

---

### GET /api/v1/stations/{station_id}/config-history

**Auth:** `get_current_user`

`SELECT * FROM config_changes WHERE entity_type='station' AND entity_id=:id ORDER BY created_at DESC LIMIT 50`

---

### PATCH /api/v1/stations/{station_id}/approve

**Response:** `StationResponse` | **Auth:** `require_role("admin")`

**Body (`StationApprovalUpdate`):** `approval_status: str`

Calls `approve_station(db, station, body.approval_status)` service.

---

### POST /api/v1/stations/register

**Response:** `StationResponse` | **Status:** 201 | **Rate:** `5/min` | **Auth:** None (TOFU)

**Body (`StationRegister`):** `name, public_key_ed25519, hardware_fingerprint, station_type?`

Calls `register_station()` service. Creates station with `status="offline"`, `approval_status="pending"`.

---

### POST /api/v1/stations/{station_id}/heartbeat

**Rate:** `120/min` (station_limiter) | **Auth:** `verify_station_signature`

Parses raw JSON body, calls `process_heartbeat(db, station, payload)`. Returns `{"ok": True, "event_id": event.id}`.

---

### POST /api/v1/stations/{station_id}/events

**Auth:** `verify_station_signature`

Parses raw JSON, extracts `event_type` + `payload`, calls `log_station_event()`.

---

### GET /api/v1/stations/{station_id}/events

**Response:** `list[StationEventResponse]` | **Auth:** `get_current_user`

**Query:** `limit (1-200, default=50)`, `offset (>=0)`, `event_type?`

---

### GET /api/v1/stations/{station_id}/approval-status

**Auth:** `verify_station_signature`

Returns `{"approval_status": station.approval_status}`.

---

### POST /api/v1/stations/{station_id}/rotate-key

**Response:** `StationResponse` | **Auth:** `verify_station_signature`

Parses raw JSON, extracts `new_public_key`, calls `rotate_station_key()`.

---

## 4. Tasks Router

**File:** `api/routers/tasks.py`
**Prefix:** `/api/v1/tasks`
**Tags:** `["tasks"]`

---

### GET /api/v1/tasks

**Response:** `list[TaskResponse]` | **Auth:** `get_current_user`

**Query:** `include_archived: bool (default=False)`

If `not include_archived` → `WHERE is_archived IS FALSE`.

---

### POST /api/v1/tasks

**Response:** `TaskResponse` | **Status:** 201 | **Auth:** `require_role("manager", "admin")`

**Body (`TaskCreate`):** Task fields. Validators: `robot_config` validated against `RobotConfig` when `schema_version==1`, `qc_config` validated against `QcConfig` when `task_type=="qc_review"`, `eval_criteria` validated against `EvalCriteria` when `task_type=="model_eval"`.

---

### GET /api/v1/tasks/{task_id}

**Auth:** `get_current_user` | Lookup → **404**

---

### GET /api/v1/tasks/{task_id}/compatibility/{station_id}

**Response:** `list[dict]` | **Auth:** `get_current_user`

**Logic:**
1. Load task + station → **404**
2. If configs missing or `schema_version != 1` → return `[]`
3. Validate into `RobotConfig` / `StationHardwareConfig` → `[]` on failure
4. `check_compatibility(task_cfg, station_cfg)` → list of warning dicts

---

### GET /api/v1/tasks/{task_id}/stats

**Response:** `TaskStatsResponse` | **Auth:** `get_current_user`

**Complex aggregation:**
- Collection stats: count by status
- Episode stats: target, completed count, discarded count, total duration
- QC stats: count by status, pass_rate = (needs_review + approved) / total (excluding discarded)
- Unique operators from `collection_operators`
- Unique stations from `episodes`

---

### DELETE /api/v1/tasks/{task_id}

**Status:** 204 | **Auth:** `require_role("manager", "admin")`

Soft archive: `task.is_archived = True`.

---

### POST /api/v1/tasks/{task_id}/restore

**Status:** 204 | **Auth:** `require_role("manager", "admin")`

If not archived → **409**. Sets `is_archived = False`.

---

### PATCH /api/v1/tasks/{task_id}

**Response:** `TaskResponse` | **Auth:** `get_current_user`

If archived → **422**. If `robot_config` changed → audit log via `log_config_change`.

---

### GET /api/v1/tasks/{task_id}/config-history

Same pattern as station config-history.

---

### POST /api/v1/tasks/{task_id}/aggregate

**Response:** `TaskDatasetResponse` | **Status:** 201 | **Auth:** `require_role("manager", "admin")`

**Body (`AggregateRequest`, optional):** `collection_ids?: list[str]`, `qc_filter?: str`

**Logic:**
1. Check for existing `TaskDataset` with `status="building"` → **409**
2. Resolve collection_ids (explicit or auto from task)
3. Create `TaskDataset(status="building")`
4. If `AGGREGATION_MODE == "inline"` → `asyncio.create_task(run_aggregation(td.id))`
5. Else → set `status="queued"` for external worker

---

### GET /api/v1/tasks/{task_id}/dataset

Latest `TaskDataset` for task → **404** if none.

---

### GET /api/v1/tasks/{task_id}/dataset/{dataset_id}

Specific dataset by ID and task_id → **404**.

---

### POST /api/v1/tasks/{task_id}/distribute-qc

**Auth:** `require_role("manager", "admin")`

**Complex QC distribution logic:**
1. Validate task_type is `"qc_review"` → **400**
2. Get reviewer IDs from sentinel collection `__qc_reviewers__` → **400** if none
3. Get unassigned QC results matching `qc_config` filters
4. Round-robin distribution with self-review exclusion (operators can't review own episodes)
5. Create `QcAssignment` rows, commit
6. Return `{total_distributed, total_unassignable, reviewers: [{reviewer_id, reviewer_name, assigned_count}]}`

---

### GET /api/v1/tasks/{task_id}/reviewers

**Auth:** `get_current_user`

Returns reviewer list with per-reviewer assignment stats (assigned_count, reviewed_count).

---

### PUT /api/v1/tasks/{task_id}/reviewers

**Auth:** `require_role("manager", "admin")`

**Body:** `{"reviewer_ids": [...]}`

Idempotent set — deletes all existing, inserts new `CollectionOperator` rows for sentinel collection.

---

### DELETE /api/v1/tasks/{task_id}/reviewers/{user_id}

**Status:** 204 | **Auth:** `require_role("manager", "admin")`

Remove single reviewer from sentinel → **404** if not found.

---

### GET /api/v1/tasks/internal/aggregation-jobs

**Auth:** `require_worker_secret` (X-Worker-Secret header)

**Query:** `status_filter (default="queued")`, `limit (default=5)`

Returns queued TaskDataset jobs for external worker.

---

### PATCH /api/v1/tasks/internal/aggregation-jobs/{td_id}

**Auth:** `require_worker_secret`

Allowed fields: `{status, error_message, progress, total_episodes, total_frames, total_duration_secs, total_bytes, s3_bucket, s3_prefix, skipped_episodes}`. Auto-sets `completed_at` when `status="completed"`.

---

## 5. Collections Router

**File:** `api/routers/collections.py`
**Prefix:** `/api/v1`
**Tags:** `["collections"]`

---

### GET /api/v1/collections

**Response:** `list[CollectionResponse]` | **Auth:** `get_current_user`

**Query:** `include_archived: bool (default=False)`

Excludes `__qc_reviewers__` sentinel. Annotates with actual completed episode counts (subquery) and operator IDs from junction table.

---

### POST /api/v1/collections

**Response:** `CollectionResponse` | **Status:** 201 | **Auth:** `require_role("manager", "admin")`

**Body (`CollectionCreate`):** `task_id, name?, target_episodes, ...`

Verifies task exists and not archived.

---

### POST /api/v1/collections/batch

**Response:** `list[CollectionResponse]` | **Status:** 201 | **Auth:** `require_role("manager", "admin")`

**Body (`BatchCollectionCreate`):** `task_id, operator_ids, target_episodes, target_trials, priority, due_date`

Creates one collection per operator with `name = f"{task.name} — {op_name}"`, `status = "assigned"`. Also creates `CollectionOperator` junction rows.

---

### GET /api/v1/collections/{collection_id}

Annotated lookup → **404**.

---

### DELETE /api/v1/collections/{collection_id}

**Status:** 204 | Soft archive. Rejects `__qc_reviewers__` sentinel (**422**).

---

### POST /api/v1/collections/{collection_id}/restore

If not archived → **409**. Sets `is_archived = False`.

---

### DELETE /api/v1/collections/{collection_id}/permanent

**Status:** 204 | **Auth:** `require_role("manager", "admin")`

Rejects sentinel. Checks zero episodes (**409**) and zero trials (**409**). Hard deletes (CollectionOperator rows cascade).

---

### PATCH /api/v1/collections/{collection_id}

If archived → **422**. If `status` in updates → validates state machine transition via `COLLECTION_TRANSITIONS` → **409** if invalid. **If new status is "completed" → calls `trigger_collection_qc(db, collection.id)`.**

---

### GET /api/v1/my/collections

Current user's collections via `assigned_operator_id` match.

---

### POST /api/v1/collections/{collection_id}/operators

**Auth:** `require_role("manager", "admin")`

**Body (`AssignOperatorsRequest`):** `operator_ids: list[str]`

Replaces all CollectionOperator rows. Updates legacy `assigned_operator_id`.

---

### GET /api/v1/collections/{collection_id}/operators

Returns `{"operator_ids": [...]}`.

---

## 6. Episodes Router

**File:** `api/routers/episodes.py`
**Prefix:** `/api/v1/episodes`
**Tags:** `["episodes"]`

---

### GET /api/v1/episodes

**Query:** `collection_id?` | Returns episodes with optional collection filter.

---

### POST /api/v1/episodes

**Response:** `EpisodeResponse` | **Status:** 201 | **Auth:** `get_current_user`

**Body (`EpisodeCreate`):** `collection_id, station_id?, operator_id?, episode_index, status?, task_description?, dataset_path?`

**Logic:**
1. Check collection not archived → **422**
2. Create Episode, flush
3. Call `ensure_qc_result(db, episode)`
4. **Auto-transition:** If collection status is `"assigned"` → set to `"in_progress"`
5. Commit

---

### GET /api/v1/episodes/{episode_id}

Lookup → **404**.

---

### GET /api/v1/episodes/{episode_id}/camera-videos

**Logic:**
1. Find completed/verified upload with `s3_prefix`
2. Compute S3 video prefix: `{upload.s3_prefix}/videos/chunk-{chunk:03d}/observation.images.`
3. List S3 objects matching `episode_{index:06d}.mp4`
4. Generate presigned URLs (1h expiry)
5. Return `{"cameras": [{name, key, url, expires_in}]}`

---

### PATCH /api/v1/episodes/{episode_id}

**Logic:**
1. Lookup → **404**
2. Validate status transition via `EPISODE_TRANSITIONS` → **409**
3. Whitelist: `{status, quality_score, review_notes, frame_count, duration_secs, parquet_path, video_paths}` → **422** for others
4. If status changed:
   - `"discarded"` → `cascade_episode_discard(db, episode)` (marks QcResult discarded, deletes QcAssignments)
   - Other → `ensure_qc_result(db, episode)` + `sync_completed_count(db, collection_id)`
   - **Auto-complete:** If `"completed"` and collection `"in_progress"` and `completed_count >= target` → set collection `"completed"` + `trigger_collection_qc()`

---

## 7. Uploads Router

**File:** `api/routers/uploads.py`
**Prefix:** `/api/v1/dataset-uploads`
**Tags:** `["dataset-uploads"]`

---

### POST /api/v1/dataset-uploads

Create upload record.

---

### GET /api/v1/dataset-uploads

**Query:** `station_id?`, `status_filter?`

---

### GET /api/v1/dataset-uploads/summary

`SELECT status, COUNT(*) ... GROUP BY status` → `UploadSummary(counts={...})`

---

### GET /api/v1/dataset-uploads/{upload_id}

Lookup → **404**.

---

### PATCH /api/v1/dataset-uploads/{upload_id}

Validates `UPLOAD_TRANSITIONS`. **When upload transitions to completed/verified → loads episode, calls `ensure_qc_result(db, episode)` to trigger QC analysis.**

---

### DELETE /api/v1/dataset-uploads/{upload_id}

Only `"failed"` uploads can be deleted → **409** otherwise. Hard delete.

---

### POST /api/v1/dataset-uploads/{upload_id}/retry

Only `"failed"` → **409**. Validates `failed → pending` transition. Sets `status="pending"`, clears error, increments `attempt_count`.

---

### GET /api/v1/dataset-uploads/{upload_id}/presign

**Query:** `path: str` (required, relative)

Path traversal guard (`..` or starts with `/` → **400**). Generates presigned URL for `{upload.s3_prefix}/{path}` (1h expiry).

---

### GET /api/v1/dataset-uploads/{upload_id}/files

**Query:** `prefix: str (default="")`

Lists S3 objects under `{upload.s3_prefix}/{prefix}` using paginator. Returns `{"files": [{key, size, last_modified}], "count": N}`. S3 errors → **502**.

---

## 8. QC Router

**File:** `api/routers/qc.py`
**Prefix:** `/api/v1/qc`
**Tags:** `["qc"]`

---

### GET /api/v1/qc/tasks/summary

Multi-table join: `QcResult → Episode → TaskCollection → Task`. Excludes discarded QC and archived tasks. Grouped by task. Returns per-task: pending, flagged, needs_review, approved, rejected counts + derived pass_rate and needs_attention.

---

### POST /api/v1/qc

Create QC result.

---

### GET /api/v1/qc/queue

**Query:** `status?, collection_id?, task_id?, assigned_to_me: bool`

Complex join query. When `assigned_to_me` → joins QcAssignment. Operators can't see own episodes. Default filter excludes `pending` and `discarded`. Enriches with collection/task context.

---

### GET /api/v1/qc/my-assignments

Current user's QC assignments with full context.

---

### GET /api/v1/qc/collection/{collection_id}/stats

**Response:** `QcCollectionStatsResponse`

Uses numpy to compute `mean, std, min, max, p5, p95` for each metric: `hz_variance, alignment_score, dropped_frames, frozen_frame_count, mean_jerk, max_jerk, mean_action_norm, max_action_norm, idle_frame_count, duration_secs`. Also computes `mean_start_state` and `mean_end_state`.

---

### GET /api/v1/qc/{qc_id}

Enriched lookup with episode/collection/task context → **404**.

---

### GET /api/v1/qc/{qc_id}/proxy-video-url

**(Deprecated)** Presigned URL for `proxy_video_key`.

---

### GET /api/v1/qc/{qc_id}/camera-videos

Same S3 video discovery as episodes `camera-videos`, starting from QC result → episode → upload.

---

### PATCH /api/v1/qc/{qc_id}

**Self-review guard:** If `episode.operator_id == current_user.id` → **403** `"You cannot review your own episodes"`.

Validates `QC_TRANSITIONS`. Whitelist: `{status, reviewer_id, notes, reviewed_at}`. **When approved/rejected → auto-updates QcAssignment to "reviewed".**

---

### POST /api/v1/qc/{qc_id}/recheck

**Auth:** `require_role("manager", "admin")`

Only for `pending/flagged/needs_review` status → **409** otherwise. Re-runs full `run_qc_analysis()` with S3 data, applies z-score flags, updates all metric fields.

---

## 9. Annotations Router

**File:** `api/routers/annotations.py`
**Prefix:** `/api/v1/annotations`
**Tags:** `["annotations"]`

---

### POST /api/v1/annotations

**Status:** 201 | Check for existing draft → **409**. Gets merged labels from task vocabularies. Validates segment labels → **422**. Creates with `version=1, status="draft"`.

---

### GET /api/v1/annotations/episode/{episode_id}

All versions ordered by `version DESC`.

---

### GET /api/v1/annotations/episode/{episode_id}/latest

Latest version → **404** if none.

---

### GET /api/v1/annotations/{annotation_id}

Lookup → **404**.

---

### PUT /api/v1/annotations/episode/{episode_id}

**Immutable versioning with optimistic locking:**

**Body (`AnnotationUpdate`):** `expected_version: int, segments?, status?, metadata?`

1. Get `max_version` → **404** if no annotations
2. If `max_version != expected_version` → **409** `"Version mismatch"`
3. Validate segment labels
4. Create NEW annotation row with `version = max_version + 1`, carrying forward previous values for unset fields

---

### PATCH /api/v1/annotations/{annotation_id}/status

Validates `ANNOTATION_TRANSITIONS` → **400** if invalid.

---

### POST /api/v1/annotations/{annotation_id}/segments/{segment_id}/regenerate

Finds segment in JSONB array. Imports `GPT4oAdapter`, calls `regenerate_segment_narration()`. Returns `{"narration": ..., "source": "ai_regenerated"}`. **503** if adapter unavailable.

---

## 10. Annotation Assignments Router

**File:** `api/routers/annotation_assignments.py`
**Prefix:** `/api/v1/annotation-assignments`
**Tags:** `["annotation-assignments"]`

---

### POST /api/v1/annotation-assignments/distribute

**Auth:** `require_role("manager", "admin")`

**Body (`DistributeRequest`):** `episode_ids, annotator_ids`

Round-robin distribution with min-count balancing. Skips episodes with existing active assignments.

---

### POST /api/v1/annotation-assignments

Single assignment. Checks for existing active → **409**.

---

### GET /api/v1/annotation-assignments

Paginated, filterable (`task_id?, annotator_id?, status?, page, per_page`). Enriched with episode_index, task_name, annotator_name.

---

### GET /api/v1/annotation-assignments/my/queue

Annotator's queue grouped by task. Returns `list[AnnotatorQueueGroup(task_id, task_name, total, done, items)]`. Sorted: most in-progress first.

---

### GET /api/v1/annotation-assignments/my/next/{task_id}

Next assignment in task where `status IN ('assigned', 'in_progress', 'rejected')` → **404** if none.

---

### PATCH /api/v1/annotation-assignments/{assignment_id}

Validates `ASSIGNMENT_TRANSITIONS` → **400**. Role-based permission:
- Manager-only: `submitted→verified`, `submitted→rejected` → **403** if not manager/admin
- Annotator: `assigned→in_progress`, `in_progress→submitted`, `rejected→in_progress` → **403** if not the assigned annotator (unless manager)

Auto-timestamps: `in_progress→started_at`, `submitted→submitted_at`, `verified→verified_at`.

---

### PATCH /api/v1/annotation-assignments/{assignment_id}/reassign

**Auth:** `require_role("manager", "admin")`

Can't reassign `submitted` or `verified` → **409**.

---

### DELETE /api/v1/annotation-assignments/{assignment_id}

Can't delete `submitted` or `verified` → **409**. Hard delete.

---

### GET /api/v1/annotation-assignments/stats/annotators

Per-annotator: completion_count, rejection_count, in_progress_count, total, avg_turnaround_hours.

---

### GET /api/v1/annotation-assignments/review/queue

Manager view: submitted assignments with latest annotation, annotator name, segments_count.

---

## 11. Vocabularies Router

**File:** `api/routers/vocabularies.py`
**Prefix:** `/api/v1/vocabularies`
**Tags:** `["vocabularies"]`

---

### POST /api/v1/vocabularies

Auto-assigns colors from `LABEL_COLOR_PALETTE` (16 colors, cycling). Creates with `created_by=user.id`.

---

### GET /api/v1/vocabularies

**Query:** `include_archived (default=False)`.

---

### GET/PATCH/DELETE /api/v1/vocabularies/{vocabulary_id}

PATCH increments `vocab.version`. DELETE is soft-archive.

---

### POST /api/v1/vocabularies/tasks/{task_id}/vocabularies

Links vocabulary to task. Checks duplicate → **409**.

---

### GET /api/v1/vocabularies/tasks/{task_id}/vocabularies

Task's linked vocabularies with full vocabulary data.

---

### DELETE /api/v1/vocabularies/tasks/{task_id}/vocabularies/{vocabulary_id}

Unlink → **404** if not found. Hard delete of `TaskVocabulary` row.

---

### GET /api/v1/vocabularies/tasks/{task_id}/labels

Merged label set: all vocabulary labels + extra_labels, deduplicated by label `id`.

---

## 12. Models Router

**File:** `api/routers/models.py`
**Prefix:** `/api/v1/models`
**Tags:** `["models"]`

---

### GET /api/v1/models

**Query:** `include_inactive (default=False)`. Default: `WHERE is_active IS TRUE`.

---

### POST /api/v1/models

Creates with `created_by=user.id`.

---

### GET /api/v1/models/for-station/{station_id}

Filters active models by GPU compatibility: `min_vram_mb IS NULL OR (station.has_gpu AND min_vram_mb <= station.vram_total_mb)`.

---

### GET/PATCH/DELETE /api/v1/models/{model_id}

PATCH requires `require_role("manager", "admin")`. DELETE is soft-delete: `is_active = False`.

---

## 13. Invitations Router

**File:** `api/routers/invitations.py`
**Prefix:** `/api/v1/invitations`
**Tags:** `["invitations"]`

---

### POST /api/v1/invitations

**Rate:** `10/min` | Checks email not registered → **409**. Checks no pending unexpired invitation → **409**. Sends email.

---

### POST /api/v1/invitations/bulk

**Rate:** `5/min` | **Body:** `emails (1-50), role`. Skips existing users/invitations with warnings. Sends emails for successful creates.

---

### GET /api/v1/invitations

All invitations ordered by `created_at DESC`.

---

### POST /api/v1/invitations/{invitation_id}/resend

Rejects if already accepted → **400**. Resets token + expiry, resends email.

---

### DELETE /api/v1/invitations/{invitation_id}

Hard delete.

---

### GET /api/v1/invitations/{token}/validate

**Auth:** None (public). Validates token exists, not expired, not accepted. Returns `{email, role, expires_at}`.

---

## 14. Me (Operator Self-Service) Router

**File:** `api/routers/me.py`
**Prefix:** `/api/v1/me`
**Tags:** `["me"]`

---

### GET /api/v1/me/stats

**Complex aggregation:** episodes (total, today, this_week, discarded), duration (average, total), QC (total, passed, pass_rate), assignment count. Uses `collection_operators` junction for user's collections.

---

### GET /api/v1/me/assignments

User's collections with task info, completed/discarded counts, priority, due_date.

---

### GET /api/v1/me/episodes

**Query:** `limit, offset, collection_id?` | Paginated episodes with nested QC data.

---

### GET /api/v1/me/episodes/{episode_id}/qc

Verifies ownership → **404**. Returns QC metrics.

---

### POST /api/v1/me/assignments/{collection_id}/start|pause|resume|complete

Collection status transitions:
- **start:** `assigned → in_progress`
- **pause:** `in_progress → paused`
- **resume:** `paused|completed → in_progress`
- **complete:** `in_progress → completed` + `trigger_collection_qc()`

All verify operator ownership, collection exists, not archived.

---

### POST /api/v1/me/shifts/clock-in

Check no open shift → **409**. Create `OperatorShift(clock_in=now)`.

---

### POST /api/v1/me/shifts/clock-out

Find open shift → **404**. Set `clock_out=now`, compute `duration_secs`.

---

### GET /api/v1/me/shifts/current

Open shift or null.

---

### GET /api/v1/me/shifts

**Query:** `limit (1-100), offset` | Returns shifts + summary (hours_today, hours_this_week).

---

### GET /api/v1/me/qc-assignments

QC assignments grouped by collection. Uses task name for `__qc_reviewers__` sentinel.

---

### GET /api/v1/me/qc-feedback

Rejected/flagged episodes with feedback. Summary includes pass_rate. Feedback items include metrics + reviewer info.

---

## 15. Dashboard Router

**File:** `api/routers/dashboard.py`
**Prefix:** `/api/v1/dashboard`
**Tags:** `["dashboard"]`

---

### GET /api/v1/dashboard/overview

Multiple COUNT queries: stations (total, active), tasks, collections (total, in_progress), episodes (total, completed, today), uploads (pending, failed), users (pending).

---

### GET /api/v1/dashboard/activity

Cross-entity activity feed merging: recent episodes, collections, uploads, station registrations, pending users. Sorted by `created_at DESC`, sliced.

---

### GET /api/v1/dashboard/admin-summary

Comprehensive admin dashboard:
- QC summary with pass_rate
- Top 5 in-progress collections with progress %
- Station health classification (online/idle/error/offline/pending_approval) using 15s staleness
- Episodes this week
- Operator leaderboard (top 5 with QC pass rates)
- Alerts (pending users, failed uploads, flagged episodes, pending stations, recently completed collections)
- Recently completed collections (10)

---

## 16. Trials Router

**File:** `api/routers/trials.py`
**Prefix:** `/api/v1/trials`
**Tags:** `["trials"]`

---

### GET /api/v1/trials

**Query:** `collection_id?`

---

### POST /api/v1/trials

Creates with `operator_id=user.id`.

---

### PATCH /api/v1/trials/{trial_id}

If `metrics` updated with `conditions` key → loads eval_criteria from task, calls `derive_trial_result(eval_criteria, conditions)` to auto-derive `result` and `progress`.

---

## 17. Camera Modules Router

**File:** `api/routers/camera_modules.py`
**Prefix:** `/api/v1/camera-modules`

---

### GET /api/v1/camera-modules

Active modules ordered by `manufacturer, name`.

---

### POST /api/v1/camera-modules

Slug uniqueness check → **409**.

---

### DELETE /api/v1/camera-modules/{module_id}

**Hard delete** (not soft).

---

## 18. Saved Robot Configs Router

**File:** `api/routers/saved_robot_configs.py`
**Prefix:** `/api/v1/robot-configs`

---

All CRUD with soft-delete on DELETE (`is_active = False`). Config validated against `RobotConfig`. Manual `updated_at` setting on PATCH/DELETE.

---

## 19. Sync Router

**File:** `api/routers/sync.py`
**Prefix:** `/api/v1/sync`
**Tags:** `["sync"]`

---

### POST /api/v1/sync/push

**Rate:** `60/min` (sync_limiter) | **Auth:** `require_approved_station` (Ed25519 signature + approval check)

**Body (`SyncPushRequest`):** `station_id, operations: list[SyncOperation]`

Each `SyncOperation`: `op ("create_episode"|"update_episode"|"create_upload"), idempotency_key, payload, queued_at`

**Processing (per operation, each in DB savepoint):**

**`create_episode`:** Checks collection not archived. Idempotency via natural key `(collection_id, episode_index, station_id)` excluding discarded. Uses savepoint for IntegrityError. Calls `ensure_qc_result`.

**`update_episode`:** Requires `episode_id`. Updatable: `{frame_count, duration_secs, status, task_description, dataset_path, parquet_path, video_paths}`. Validates status transitions. Handles discard cascade.

**`create_upload`:** Idempotency via `idempotency_key` unique constraint. If status already completed/verified → triggers QC.

Returns `SyncPushResponse(applied=N, skipped=N, errors=[...])`. Each operation failure is caught individually.

---

## 20. Ensemble Runs Router

**File:** `api/routers/ensemble_runs.py`
**Prefix:** `/api/v1/ensemble-runs`
**Tags:** `["ensemble-runs"]`

---

### POST /api/v1/ensemble-runs/batch

**Status:** 202 | **Auth:** `require_role("manager", "admin")`

**Body (`EnsembleRunCreate`):** `episode_ids, config?: PipelineConfig`

Validates all episodes exist and are `"completed"`. Requires >= 3 VLM adapters enabled → **503**. Creates one `EnsembleRun` per episode. Dispatches via `process_batch_task.kiq()`.

---

### POST /api/v1/ensemble-runs/{episode_id}/retry

Finds most recent failed run → **404**. Resets to `"pending"`, increments `retry_count`. Dispatches.

---

### GET /api/v1/ensemble-runs

**Query:** `status?, episode_id?, limit, offset` | Ordered by `created_at DESC`.

---

### GET /api/v1/ensemble-runs/cost-summary

**Query:** `since?: datetime, status (default="completed")`

Sums `total_cost` and per-adapter costs from `adapter_results` JSONB.

---

### GET /api/v1/ensemble-runs/status-summary

`SELECT status, COUNT(*) GROUP BY status` → `{pending, running, completed, failed, total}`.

---

### GET /api/v1/ensemble-runs/episode/{episode_id}

All runs for episode.

---

### GET /api/v1/ensemble-runs/{run_id}

Full details including `adapter_results`, boundaries, segments → **404**.

---

## 21. WebSocket Router

**File:** `api/routers/ws.py`

---

### WS /api/v1/ws

**Auth:** JWT via query param `token` OR first JSON message `{"type": "auth", "token": "..."}`

**Protocol:**
1. Accept connection
2. Authenticate (10s timeout for auth message)
3. Push loop: every 2s sends `{"type": "station_update", "stations": [{id, name, status, last_heartbeat}, ...]}`
4. Server-push only — no client messages after auth

Invalid/expired token → close with code `4001`.
