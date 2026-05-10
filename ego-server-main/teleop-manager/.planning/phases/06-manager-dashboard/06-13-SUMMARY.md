---
phase: 06-manager-dashboard
plan: 13
subsystem: auth, api
tags: [self-registration, approval-workflow, presigned-url, boto3, minio, s3]

# Dependency graph
requires:
  - phase: 02b-station-identity-auth
    provides: User model, JWT auth, login/refresh endpoints
  - phase: 06-01
    provides: QC result CRUD, upload models
provides:
  - POST /api/v1/auth/register (operator self-registration)
  - User approval_status column (pending/approved/rejected)
  - GET /api/v1/qc/{id}/proxy-video-url (presigned S3 URL)
  - get_s3_config() helper for MinIO/S3 access
affects: [06-01, 06-02, 06-03, 06-04]

# Tech tracking
tech-stack:
  added: [boto3]
  patterns: [self-registration with approval workflow, presigned URL generation]

key-files:
  created:
    - api/migrations/versions/745d7b07fe2b_add_user_approval_status.py
  modified:
    - api/models/user.py
    - api/routers/auth.py
    - api/routers/qc.py
    - api/schemas/auth.py
    - api/config.py
    - api/pyproject.toml

key-decisions:
  - "Separate user_approval_status enum type (not shared with station approval_status)"
  - "Self-registered users always get role=operator, is_active=False, approval_status=pending"
  - "Login returns 403 (not 401) for pending/rejected users with specific messages"
  - "MinIO config reads MINIO_* env vars directly via os.environ (not TELEOP_ prefixed) for Docker Compose compatibility"
  - "boto3 sync client for presigned URL generation (signature computation, not I/O)"

patterns-established:
  - "Approval workflow pattern: model has approval_status column, public registration creates pending, admin/manager approves"
  - "S3 config via get_s3_config() helper reading MINIO_* env vars directly"

# Metrics
duration: 4min
completed: 2026-02-09
---

# Phase 06 Plan 13: Self-Registration + QC Presigned URL Summary

**Operator self-registration with pending/approved/rejected approval workflow and presigned S3 URL endpoint for QC proxy video preview**

## Performance

- **Duration:** 4 min
- **Started:** 2026-02-09T01:51:32Z
- **Completed:** 2026-02-09T01:55:47Z
- **Tasks:** 2
- **Files modified:** 7

## Accomplishments
- Operator self-registration endpoint (POST /api/v1/auth/register) with approval workflow matching station approval pattern
- User model extended with approval_status column (pending/approved/rejected) via Alembic migration
- Login provides specific 403 error messages for pending and rejected users
- Presigned URL endpoint for QC proxy video preview with 1-hour expiry
- boto3 added as dependency for S3/MinIO access

## Task Commits

Each task was committed atomically:

1. **Task 1: User approval_status migration and self-registration endpoint** - `090d7fe` (feat)
2. **Task 2: QC proxy video presigned URL endpoint** - `6e7b893` (feat)

## Files Created/Modified
- `api/models/user.py` - Added approval_status column to User model
- `api/routers/auth.py` - Added /register endpoint, improved login error messages for pending/rejected users
- `api/schemas/auth.py` - Added RegisterRequest, RegisterResponse schemas; added approval_status to UserResponse
- `api/migrations/versions/745d7b07fe2b_add_user_approval_status.py` - Alembic migration for user_approval_status enum and column
- `api/routers/qc.py` - Added GET /{qc_id}/proxy-video-url presigned URL endpoint
- `api/config.py` - Added get_s3_config() helper and MINIO_BUCKET for S3/MinIO access
- `api/pyproject.toml` - Added boto3 dependency

## Decisions Made
- Used separate `user_approval_status` enum type to avoid conflict with existing `approval_status` type used by stations
- Self-registered users always get `role="operator"` (hardcoded, not selectable) to prevent privilege escalation
- Login returns HTTP 403 (not 401) for pending/rejected users, with specific messages ("Account pending approval" / "Account registration was rejected")
- MinIO config reads `MINIO_*` env vars directly via `os.environ` rather than through pydantic-settings with `TELEOP_` prefix, since these vars are shared with Docker Compose and the station app
- Used boto3 sync client for presigned URL generation since it is a signature computation, not actual I/O

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
- Alembic CLI required `--project api` flag instead of `--directory api` to keep CWD at project root (script_location = api/migrations resolves relative to CWD)
- Tests initially failed because `uv run --directory api pytest` does not include dev dependencies; used `uv run --project api --extra dev python -m pytest` instead

## User Setup Required

None - no external service configuration required.

## Next Phase Readiness
- Self-registration endpoint ready for dashboard login/register UI
- Approval workflow ready for manager user management panel (approve/reject users)
- Presigned URL endpoint ready for QC review panel video player
- All 95 existing tests pass with new changes

## Self-Check: PASSED

---
*Phase: 06-manager-dashboard*
*Completed: 2026-02-09*
