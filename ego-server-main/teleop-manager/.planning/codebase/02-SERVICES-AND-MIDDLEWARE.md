# Services, Middleware & Utilities — Complete Logic Documentation

**Generated:** 2026-02-21
**Purpose:** Exhaustive documentation of all business logic, middleware, and utilities for LLM context during code restructuring.

---

## Table of Contents

1. [Configuration (`config.py`)](#1-configuration)
2. [Database (`database.py`)](#2-database)
3. [Application Factory (`main.py`)](#3-application-factory)
4. [Auth Service](#4-auth-service)
5. [Crypto Service](#5-crypto-service)
6. [Station Service](#6-station-service)
7. [State Machines](#7-state-machines)
8. [Episode Lifecycle](#8-episode-lifecycle)
9. [QC Analysis](#9-qc-analysis)
10. [Dataset Aggregation](#10-dataset-aggregation)
11. [Compatibility Service](#11-compatibility-service)
12. [Config Audit Service](#12-config-audit-service)
13. [Email Service](#13-email-service)
14. [Auth Middleware](#14-auth-middleware)
15. [Station Auth Middleware](#15-station-auth-middleware)
16. [Rate Limiting](#16-rate-limiting)
17. [Error Handling](#17-error-handling)

---

## 1. Configuration

**File:** `api/config.py`

### Settings (Pydantic BaseSettings)

Env prefix: `TELEOP_`. Reads `.env` file. `extra="ignore"`.

| Field | Type | Default |
|---|---|---|
| `database_url` | `str` | `"postgresql+asyncpg://postgres:postgres@localhost:5432/teleop"` |
| `test_database_url` | `str` | `"sqlite+aiosqlite:///./test.db"` |
| `jwt_secret` | `str` | `"change-me-in-production"` |
| `jwt_algorithm` | `str` | `"HS256"` |
| `access_token_expire_minutes` | `int` | `30` |
| `refresh_token_expire_days` | `int` | `7` |
| `cors_origins` | `list[str]` | `["http://localhost:3000", "http://localhost:1420"]` |
| `debug` | `bool` | `True` |
| `rate_limit_enabled` | `bool` | `True` |
| `resend_api_key` | `str` | `""` |
| `app_url` | `str` | `"http://localhost:3000"` |
| `invite_token_expire_hours` | `int` | `72` |
| `reset_token_expire_hours` | `int` | `24` |

### S3 Config Functions

**`get_s3_config()`** — Internal/server-side S3: `MINIO_INTERNAL_ENDPOINT → MINIO_ENDPOINT → "http://localhost:9000"`

**`get_s3_presign_config()`** — External/presigned URLs: `MINIO_EXTERNAL_ENDPOINT → MINIO_ENDPOINT → "http://localhost:9000"`

Both: `aws_access_key_id` = `MINIO_ACCESS_KEY → "teleop-admin"`, `aws_secret_access_key` = `MINIO_SECRET_KEY → "changeme-in-production"`, `region_name` = `MINIO_REGION → "us-east-1"`.

**`MINIO_BUCKET`** = `os.environ.get("MINIO_BUCKET", "teleop-staging")`

---

## 2. Database

**File:** `api/database.py`

- **Engine:** `create_async_engine(settings.database_url, echo=False, pool_size=10, max_overflow=20, pool_pre_ping=True, pool_recycle=3600)`
- **Session factory:** `async_sessionmaker(engine, expire_on_commit=False)`
- **`get_db()`** — FastAPI dependency yielding async session.

---

## 3. Application Factory

**File:** `api/main.py`

### Heartbeat Log Filter

`_HeartbeatAccessFilter` — drops uvicorn access log records containing both `"/heartbeat"` and `"\" 200"`.

### Lifespan

Startup: imports and starts Taskiq broker (logged on failure). Shutdown: stops broker.

### `create_app()`

1. Creates FastAPI with `title="Teleop Manager API"`, `version="0.1.0"`
2. Registers `global_exception_handler` for all `Exception`
3. Attaches rate limiter to `app.state.limiter`
4. Registers rate limit exceeded handler
5. Defines `GET /health` (200/min) → `{"status": "ok"}`
6. Adds CORS middleware
7. Includes 20 routers + WS router

---

## 4. Auth Service

**File:** `api/services/auth_service.py`

### `hash_password(password: str) -> str`
- Uses `bcrypt.hashpw()` with `bcrypt.gensalt()` (12 rounds default)
- Returns bcrypt hash string

### `verify_password(plain: str, hashed: str) -> bool`
- `bcrypt.checkpw(plain.encode(), hashed.encode())`

### `create_access_token(user_id: str, role: str) -> str`
- Payload: `{"sub": user_id, "role": role, "exp": now + access_token_expire_minutes}`
- Signing: `jwt.encode(payload, jwt_secret, algorithm=jwt_algorithm)` (HS256)

### `create_refresh_token() -> tuple[str, datetime]`
- Token: `uuid.uuid4().hex` (32-char hex, 128-bit random)
- Expiry: `now + refresh_token_expire_days`

### `decode_access_token(token: str) -> dict | None`
- `jwt.decode(token, jwt_secret, algorithms=[jwt_algorithm])`
- Returns payload dict or `None` on `JWTError`

---

## 5. Crypto Service

**File:** `api/services/crypto.py`

### `verify_ed25519_signature(public_key_b64: str, message: bytes, signature_b64: str) -> bool`
- Library: PyNaCl (`nacl.signing.VerifyKey`)
- Base64-decodes both key (32 bytes) and signature (64 bytes)
- Returns `True` on valid, `False` on `BadSignatureError` or any other exception

---

## 6. Station Service

**File:** `api/services/station_service.py`

### `register_station(db, name, public_key_ed25519, hardware_fingerprint, station_type="single_arm") -> Station`
- Creates Station with `id=uuid4(), status="offline", approval_status="pending"`, `registered_at=now`
- Creates StationEvent with `event_type="registered"`
- Commits

### `process_heartbeat(db, station, payload) -> StationEvent`
- Sets `station.last_heartbeat = now`
- Sets `station.status = payload.get("status", "active")`
- If `payload.gpu_status.static` exists → `station.gpu_info = gpu_status["static"]`
- Creates heartbeat event

### `log_station_event(db, station_id, event_type, payload=None, operator_id=None) -> StationEvent`
- Creates and commits event

### `approve_station(db, station, approval_status) -> Station`
- Validates `approval_status in ("approved", "rejected")` → ValueError
- Creates event `"approval_approved"` or `"approval_rejected"`

### `rotate_station_key(db, station, new_public_key) -> Station`
- Updates `public_key_ed25519`
- Creates `"key_rotated"` event

---

## 7. State Machines

**File:** `api/services/state_machines.py`

### COLLECTION_TRANSITIONS
| From | Allowed Targets |
|---|---|
| `draft` | `assigned`, `cancelled` |
| `assigned` | `in_progress`, `cancelled` |
| `in_progress` | `paused`, `completed`, `cancelled` |
| `paused` | `in_progress`, `cancelled` |
| `completed` | `in_progress` |
| `cancelled` | *(terminal)* |

### EPISODE_TRANSITIONS
| From | Allowed Targets |
|---|---|
| `recording` | `finalizing`, `discarded` |
| `finalizing` | `completed`, `discarded` |
| `completed` | `flagged`, `discarded` |
| `discarded` | *(terminal)* |
| `flagged` | `completed`, `discarded` |

### UPLOAD_TRANSITIONS
| From | Allowed Targets |
|---|---|
| `pending` | `uploading`, `failed` |
| `uploading` | `completed`, `failed` |
| `completed` | `verified` |
| `failed` | `pending` (retry) |
| `verified` | *(terminal)* |

### QC_TRANSITIONS
| From | Allowed Targets |
|---|---|
| `pending` | `needs_review`, `flagged`, `discarded` |
| `needs_review` | `approved`, `rejected`, `discarded` |
| `flagged` | `approved`, `rejected`, `discarded` |
| `rejected` | `discarded` |
| `approved` | `discarded` |
| `discarded` | *(terminal)* |

### ANNOTATION_TRANSITIONS
| From | Allowed Targets |
|---|---|
| `draft` | `submitted` |
| `submitted` | `verified`, `rejected` |
| `rejected` | `draft` |
| `verified` | `exported` |
| `exported` | *(terminal)* |

### ASSIGNMENT_TRANSITIONS
| From | Allowed Targets |
|---|---|
| `assigned` | `in_progress` |
| `in_progress` | `submitted` |
| `submitted` | `verified`, `rejected` |
| `rejected` | `in_progress` |
| `verified` | *(terminal)* |

### `validate_transition(current, target, transitions)`
- Raises `ValueError("Unknown state: {current}")` or `ValueError("Invalid transition from '{current}' to '{target}'. Allowed: {allowed}")`

---

## 8. Episode Lifecycle

**File:** `api/services/episode_lifecycle.py`

### `ensure_qc_result(db, episode) -> None`

The central QC trigger. Called when episodes are created, updated, or uploads complete.

**Logic:**
1. **Guard:** Only processes `completed` or `discarded` episodes
2. **Collection gate:** For completed episodes, skips unless collection `status == "completed"` (QC deferred until collection completes)
3. **Duplicate check:** Skips if QcResult already exists
4. **Discarded path:** Creates `QcResult(status="discarded")` — no analysis
5. **Completed path:**
   - Finds completed/verified upload with `s3_prefix`
   - If no upload → returns (QC deferred)
   - Reads target FPS from S3 `info.json`
   - Runs `run_qc_analysis()` in thread via `asyncio.to_thread()`
   - Applies z-score flags from collection stats (non-fatal on failure)
   - Calls `metrics.finalize()`
   - Creates QcResult with all metrics
6. **Crash fallback:** Creates `QcResult(status="flagged", notes="qc_error: ...")`
7. **Race-safe insert:** Uses savepoint — IntegrityError (duplicate) is silently caught

### `trigger_collection_qc(db, collection_id) -> int`
- Queries all completed episodes in collection
- Calls `ensure_qc_result()` for each sequentially
- Returns count

### `sync_completed_count(db, collection_id) -> int`
- Counts completed episodes, updates `collection.completed_episodes`

### `cascade_episode_discard(db, episode) -> None`
- Sets QcResult to `"discarded"` (validates transition)
- Deletes all QcAssignment rows for this QcResult
- If no QcResult exists → creates discarded one via `ensure_qc_result()`
- Syncs completed count

---

## 9. QC Analysis

**File:** `api/services/qc_analysis.py`

### Constants (Thresholds)

| Constant | Value | Purpose |
|---|---|---|
| `MIN_FPS` | 15.0 | Flag if fps below |
| `MAX_FPS` | 120.0 | Flag if fps above |
| `DROPPED_FRAMES_PCT` | 0.05 | Flag if >5% dropped |
| `FROZEN_THRESHOLD` | 1e-4 | Max abs diff for "frozen" |
| `FROZEN_MIN_RUN` | 15 | Min consecutive frozen frames |
| `FROZEN_FLAG_TOTAL` | 30 | Total frozen to flag |
| `FROZEN_TRIM_FRAMES` | 10 | Ignore first/last N frames |
| `ALIGNMENT_FLAG` | 0.5 | Flag if alignment < 0.5 |
| `MIN_DURATION_SECS` | 1.0 | Flag if < 1s |
| `MIN_FRAMES` | 10 | Flag if < 10 frames |
| `ALIGNMENT_LAG_RANGE` | range(1, 4) | Test lags 1, 2, 3 |
| `IDLE_THRESHOLD` | 0.01 | L2 norm below = idle |
| `IDLE_FLAG_PCT` | 0.30 | Flag if >30% idle |
| `VIDEO_FRAME_TOLERANCE` | 2 | Allow +/-2 frame mismatch |
| `ZSCORE_FLAG_THRESHOLD` | 1.6 | Flag if abs(z) > 1.6 |
| `ZSCORE_MIN_SAMPLES` | 5 | Min episodes for z-score |
| `REQUIRED_COLUMNS` | `{"observation.state", "action"}` | Required parquet columns |

### `run_qc_analysis(s3_client, bucket, s3_prefix, episode_index, frame_count, duration_secs, target_fps=None) -> QcMetrics`

**Orchestrator — each check wrapped in try/except:**

1. **Duration sanity**: Flag if `< 1.0s`
2. **Manifest verification**: `check_manifest()` — downloads manifest JSON, HEAD checks each file size
3. **Parquet read**: Downloads episode parquet from `data/chunk-{chunk}/episode_{idx}.parquet`, extracts `observation.state` and `action` as numpy arrays
4. **Hz & dropped frames**: `actual_fps = frames / duration`, `dropped = expected - actual`
5. **Frozen frame detection**: Trims first/last 10 frames, checks consecutive runs where BOTH state diff AND action diff < 1e-4, minimum run length 15
6. **Alignment**: Tries both position-control and velocity-control alignment across lags 1-3, returns best score. Position: correlates commanded displacement with actual displacement. Velocity: correlates actions with state deltas.
7. **Jerk analysis**: 3rd order finite difference of states, normalized by `(1/fps)^3`, L2 norms
8. **Action magnitude**: L2 norms, idle count where norm < 0.01
9. **Start/end state**: First and last state vectors
10. **Video-parquet alignment**: Downloads first matching MP4, counts frames via PyAV, checks within tolerance of parquet row count

**Does NOT call `finalize()` — caller must apply z-scores then finalize.**

### `apply_zscore_flags(metrics, collection_stats) -> None`
- Checks `mean_jerk` and `mean_action_norm` against collection stats
- Requires `count >= 5` and `std > 1e-10`
- Flags if `abs(z) > 1.6`

### `QcMetrics` (dataclass)
- `finalize()`: If flags non-empty → `status = "flagged"`, joins flags with `"; "`, prepends to notes

---

## 10. Dataset Aggregation

**File:** `api/services/dataset_aggregation.py`

### `run_aggregation(task_dataset_id: str) -> None`

Background coroutine entry point. On any exception: marks TaskDataset as `"failed"`.

### `_do_aggregation(db, task_dataset_id) -> None`

**Full pipeline:**
1. Load TaskDataset + Task
2. Build episode mappings with sequential re-indexing (query: completed episodes with completed/verified uploads, optional QC filter)
3. Compute S3 destination prefix: `datasets/{slugified_task_name}-{YYYYMMDD-HHMMSS}`
4. Process in thread:
   - **Parallel parquet processing** (12 workers): download, re-index columns (`index`, `episode_index`, `task_index`), rewrite video paths, write to temp
   - **Server-side copy videos** (12 workers): S3 `copy_object` per episode × camera
   - **Write metadata**: `tasks.jsonl`, `episodes.jsonl`, `episodes_stats.jsonl`, `info.json`
   - **Parallel upload** parquet + metadata (excluding already-copied videos)
   - **Archive sources**: copy to `archive/` prefix, delete originals
5. Update TaskDataset with results (`status="ready"`, totals, S3 info)

### Key Implementation Details

- **Parquet re-indexing**: `index` column accumulates across episodes (global frame offset), `episode_index` renumbered 0..N, `task_index` always 0
- **Video path rewriting**: Vectorized regex via PyArrow compute — replaces `episode_\d{6}` and `chunk-\d{3}` patterns
- **Thread pool**: `_MAX_S3_WORKERS = 12` for all parallel S3 operations
- **Episode stats**: Cached per unique source prefix, re-indexed for merged dataset

---

## 11. Compatibility Service

**File:** `api/services/compatibility.py`

### `check_compatibility(task_config: RobotConfig, station_config: StationHardwareConfig) -> list[CompatibilityWarning]`

**Checks (in order):**
1. **Robot type mismatch** (critical): `task.robot_type != station.robot_type`
2. **Arm platform mismatch** (warning): When task specifies platform and differs
3. **DOF mismatch** (warning): When task specifies DOF and differs
4. **Missing cameras** (warning): Per-camera — checks `cam.name` exists in station cameras
5. **Camera resolution/fps exceeds station** (info): Per matching camera — checks width, height, fps

---

## 12. Config Audit Service

**File:** `api/services/config_audit.py`

### `log_config_change(db, entity_type, entity_id, previous_config, new_config, changed_by=None) -> ConfigChange | None`

- Returns `None` if configs equal
- Creates `ConfigChange` with human-readable `change_summary`
- **Does NOT commit** — caller commits

### `_summarize_diff(old, new) -> str`

Produces strings like `"robot_type: single_arm → bimanual; cameras: 2 → 3"`. Special handling for `cameras` key (count-based).

---

## 13. Email Service

**File:** `api/services/email_service.py`

Uses **Resend** API. Sender: `"Verlet TeleOp <noreply@mail.verlet.co>"`.

### Emails Sent

| Method | Subject | When |
|---|---|---|
| `send_invite_email` | `"You're invited to join Teleop Manager as a {Role}"` | Invitation created |
| `send_password_reset_email` | `"Reset Your Teleop Manager Password"` | Password reset requested |
| `send_approval_email` | `"Welcome to Teleop Manager — Account Approved"` | User approved |
| `send_rejection_email` | `"Teleop Manager — Registration Update"` | User rejected |

All emails use branded HTML template with Verlet logo SVG and pink accent (#d64d7a).

---

## 14. Auth Middleware

**File:** `api/middleware/auth.py`

### `get_current_user(credentials, db) -> User`

FastAPI dependency. Extracts `Authorization: Bearer <token>`, decodes JWT, loads User from DB. Returns User or raises:
- **401**: Invalid/expired token, no `sub` claim, user not found, user inactive

### `require_role(*roles: str) -> Callable`

Returns a FastAPI dependency that calls `get_current_user` then checks `user.role in roles`. Raises:
- **403**: `"Role '{role}' not authorized. Required: {roles}"`

### `require_worker_secret(x_worker_secret: str) -> None`

Validates `X-Worker-Secret` header against `WORKER_API_SECRET` env var using `hmac.compare_digest`. Raises:
- **503**: Worker auth not configured
- **401**: Invalid secret

---

## 15. Station Auth Middleware

**File:** `api/middleware/station_auth.py`

### `verify_station_signature(station_id, request, db) -> Station`

**Not a FastAPI Depends** — plain async function to avoid duplicate DB sessions.

1. Extracts `X-Station-Signature` header → **403** if missing
2. Loads Station by ID → **404** if not found
3. Checks `public_key_ed25519` exists → **403** if not
4. Reads raw request body
5. `verify_ed25519_signature(key, body, signature)` → **403** if invalid

### `require_approved_station(station_id, request, db) -> Station`

Calls `verify_station_signature()` then checks `approval_status == "approved"` → **403** if not.

---

## 16. Rate Limiting

**File:** `api/utils/rate_limit.py`

- **`limiter`**: IP-based (`get_remote_address`), enabled by `settings.rate_limit_enabled`
- **`station_limiter`**: Station-ID-based (from `station_id` path param, fallback to IP)
- **`sync_limiter`**: Station-ID-based (from `request.state.station_id`, fallback to IP)

---

## 17. Error Handling

**File:** `api/utils/error_handling.py`

### `sanitize_error_message(exc, max_len=200) -> str`
- Debug: `str(exc)[:max_len]`
- Production: `"Internal error occurred"`

### `global_exception_handler(request, exc) -> JSONResponse`
- Always logs full traceback
- Debug: HTTP 500 with error details
- Production: HTTP 500 with `"Internal server error"`

### `safe_http_exception(message, status_code=500) -> HTTPException`
- Debug: uses message as-is
- Production 500: `"Internal server error"`
- Production other: `"An error occurred"`
