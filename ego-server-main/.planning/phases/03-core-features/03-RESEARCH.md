# Phase 3: Core Features - Research

**Researched:** 2026-02-22
**Domain:** Business logic extraction — moving functions from api/services/ into core/features/; schema base classes
**Confidence:** HIGH

## Summary

Phase 3 is a structural refactoring phase that extracts all business logic from `api/services/` into `core/features/`, consolidates cross-domain cascade logic, and creates base schema classes in `core/schemas/`. The codebase is well-prepared for this: Phase 2 completed the repository layer (25 repos, zero `db.add()` or `db.execute()` in routers/services), and all existing service files already accept `AsyncSession` as a parameter. The core challenge is not technical but organizational — mapping 10 existing service modules plus substantial inline router logic into well-structured feature modules, handling cross-domain imports correctly, and ensuring every import path updates atomically so the app never enters a broken state.

The existing `api/services/` directory contains 10 files with clearly separable business logic. Additionally, significant business logic lives inline in routers (auth.py login/register flow, collections.py batch-create, episodes.py state-machine cascades, qc.py recheck pipeline, annotation_assignments.py round-robin distribution, tasks.py QC distribution and aggregation trigger). All of this must move to `core/features/` and the routers must become thin HTTP adapters.

**Primary recommendation:** Move one service module at a time, update all downstream imports at each step, verify the app remains importable. Use the incremental migration strategy from CONTEXT.md decisions. Cross-domain orchestrators live in their primary domain module and import from sibling feature modules.

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- Functions return Pydantic schemas, not ORM model instances — routers pass through directly
- Signal errors by raising typed domain exceptions (NotFoundError, PermissionError, ConflictError) — routers/middleware catch and map to HTTP status codes
- Core/features/ functions own db.commit() — each function is a complete unit of work, simplifying routers
- Use orchestrator functions for multi-domain cascades (e.g., finalize_episode calls complete_episode + check_collection_completion in sequence)
- Atomic failure — if any step in a cascade fails, the whole operation rolls back. No partial states
- Orchestrators live in their primary domain module (e.g., finalize_episode in episode_lifecycle.py), importing from other feature modules as needed
- Orchestrators return structured result objects with primary entity + side effects (e.g., EpisodeResult with episode + qc_assignment fields)
- Offset-based pagination: page/limit/total_count in PaginatedResponse[T]
- ErrorResponse includes machine-readable error codes (e.g., "AUTH_EXPIRED", "VRAM_INSUFFICIENT") alongside human message — frontends match on codes
- TimestampedResponse includes both created_at and updated_at
- snake_case everywhere — keep Python convention in API responses, frontend handles conversion
- Delete api/services/ entirely after migration — no re-exports, no thin wrappers
- Global FastAPI exception handler middleware maps domain exceptions to HTTPException responses (centralized, DRY)
- Incremental migration: move one service module at a time, update router imports at each step. Always-working state
- Call chain: Router → use_cases/ → core/features/ → core/repository/. Three layers. Thin use case layer adapts core features for HTTP context

### Claude's Discretion
- Session parameter pattern (explicit AsyncSession vs context object)
- Exact exception class hierarchy and naming
- Module file organization within core/features/ (flat vs subdirectories)
- How to handle functions that only touch a single model (simple passthrough vs keep in feature module)

### Deferred Ideas (OUT OF SCOPE)
None — discussion stayed within phase scope.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|-----------------|
| FEAT-01 | Existing `api/services/` functions moved to `core/features/` | Inventory of all 10 service files completed; function-by-function mapping to target feature modules documented in Architecture Patterns section |
| FEAT-02 | Cross-domain business logic (cascade effects, lifecycle triggers) lives in `core/features/`, not in services | Episode lifecycle cascade functions (`cascade_episode_discard`, `trigger_collection_qc`, `sync_completed_count`) identified; collection auto-completion logic in episodes router identified; QC distribution logic in tasks router identified |
| FEAT-03 | Each core feature function accepts `AsyncSession` as parameter, returns domain objects | All existing service functions already accept `AsyncSession`; user decision to return Pydantic schemas instead of ORM instances; domain exception pattern documented |
| QUAL-03 | Core schema base classes: `TimestampedResponse`, `PaginatedResponse[T]`, `ErrorResponse` | Existing `api/schemas/common.py` has a basic `PaginatedResponse[T]`; needs expansion with `total_count` field and addition of `TimestampedResponse` and `ErrorResponse`; full pattern documented in Code Examples |
</phase_requirements>

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| pydantic | 2.x (existing) | Schema base classes, structured results, domain validation | Already in use throughout codebase for request/response schemas |
| SQLAlchemy | 2.x (existing) | AsyncSession parameter type, ORM model access via repos | Already in use; repos handle all data access |
| FastAPI | 0.100+ (existing) | Exception handler middleware for domain exceptions | Already in use; exception_handler decorator is the standard pattern |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| bcrypt | (existing) | Password hashing in auth features | Already imported by auth_service.py |
| python-jose | (existing) | JWT encode/decode in auth features | Already imported by auth_service.py |
| PyNaCl | (existing) | Ed25519 signature verification in crypto features | Already imported by crypto.py |
| resend | (existing) | Email sending in email features | Already imported by email_service.py |
| boto3 | (existing) | S3 access in episode lifecycle and dataset aggregation | Already imported by episode_lifecycle.py and dataset_aggregation.py |
| numpy | (existing) | QC analysis computation | Already imported by qc_analysis.py |
| pyarrow | (existing) | Parquet processing in QC and aggregation | Already imported by qc_analysis.py and dataset_aggregation.py |

### Alternatives Considered
No alternatives needed — this phase moves existing code, it does not introduce new libraries.

## Architecture Patterns

### Recommended Project Structure
```
backend/
├── core/
│   ├── features/                    # NEW — all business logic lives here
│   │   ├── __init__.py              # Re-exports for convenience
│   │   ├── auth.py                  # hash_password, verify_password, create_access_token, decode_access_token, create_refresh_token
│   │   ├── crypto.py                # verify_ed25519_signature
│   │   ├── email.py                 # EmailService class (send_invite, send_reset, send_approval, send_rejection)
│   │   ├── station_lifecycle.py     # register_station, approve_station, process_heartbeat, log_station_event, rotate_station_key
│   │   ├── episode_lifecycle.py     # ensure_qc_result, trigger_collection_qc, sync_completed_count, cascade_episode_discard, + create_episode, complete_episode orchestrators
│   │   ├── config_audit.py          # log_config_change, _summarize_diff
│   │   ├── compatibility.py         # check_compatibility
│   │   ├── qc_analysis.py           # run_qc_analysis, apply_zscore_flags, QcMetrics, + all individual check functions
│   │   ├── dataset_aggregation.py   # run_aggregation, EpisodeMapping, AggregationProgress, + all S3/parquet helpers
│   │   └── exceptions.py            # NotFoundError, PermissionError, ConflictError, ValidationError, DomainError base
│   ├── schemas/                     # NEW — base schema classes
│   │   ├── __init__.py              # Re-exports TimestampedResponse, PaginatedResponse, ErrorResponse
│   │   └── base.py                  # TimestampedResponse, PaginatedResponse[T], ErrorResponse
│   ├── repository/                  # Existing from Phase 2
│   ├── models/                      # Existing from Phase 1
│   ├── config.py                    # Existing from Phase 1
│   ├── database.py                  # Existing from Phase 1
│   ├── state_machines.py            # Existing from Phase 1
│   └── s3.py                        # Existing from Phase 1
├── api/
│   ├── services/                    # DELETED after migration
│   ├── routers/                     # Existing — becomes thin HTTP adapters
│   └── schemas/                     # Existing — service-specific schemas stay here
```

### Pattern 1: Feature Function Signature
**What:** Every feature function accepts `AsyncSession` explicitly, uses repos for data access, owns the commit, raises domain exceptions, returns Pydantic schemas.
**When to use:** Every feature function in `core/features/`.
**Example:**
```python
# core/features/station_lifecycle.py
from sqlalchemy.ext.asyncio import AsyncSession
from core.features.exceptions import NotFoundError, ConflictError
from core.repository import StationRepo, StationEventRepo

async def approve_station(
    db: AsyncSession,
    station_id: str,
    approval_status: str,
) -> StationResponse:
    """Set a station's approval status (approved or rejected)."""
    station = await StationRepo.get(db, station_id)
    if station is None:
        raise NotFoundError("Station", station_id)
    if approval_status not in ("approved", "rejected"):
        raise ConflictError(f"Invalid approval_status: {approval_status}")

    station.approval_status = approval_status
    await StationEventRepo.create(
        db,
        station_id=station.id,
        event_type=f"approval_{approval_status}",
        payload={"approval_status": approval_status},
    )
    await db.commit()
    await db.refresh(station)
    return StationResponse.model_validate(station)
```

### Pattern 2: Cross-Domain Orchestrator
**What:** Orchestrator function in primary domain module imports from sibling feature modules. Returns structured result with primary entity and side effects.
**When to use:** When a function touches more than one domain model or triggers cascading effects.
**Example:**
```python
# core/features/episode_lifecycle.py
from pydantic import BaseModel
from core.features.exceptions import NotFoundError, ConflictError
from core.repository import EpisodeRepo, CollectionRepo, QcResultRepo

class EpisodeCompleteResult(BaseModel):
    episode: EpisodeResponse
    collection_auto_completed: bool = False
    qc_triggered: int = 0

async def complete_episode(
    db: AsyncSession,
    episode_id: str,
) -> EpisodeCompleteResult:
    """Complete an episode and handle cross-domain cascades."""
    episode = await EpisodeRepo.get(db, episode_id)
    if episode is None:
        raise NotFoundError("Episode", episode_id)

    validate_transition(episode.status, "completed", EPISODE_TRANSITIONS)
    episode.status = "completed"
    await db.flush()

    # Cross-domain: sync collection counter
    count = await sync_completed_count(db, episode.collection_id)

    # Cross-domain: auto-complete collection if target met
    collection_completed = False
    collection = await CollectionRepo.get(db, episode.collection_id)
    if collection and collection.status == "in_progress" and collection.target_episodes > 0:
        if count >= collection.target_episodes:
            collection.status = "completed"
            collection_completed = True
            qc_count = await trigger_collection_qc(db, collection.id)

    await db.commit()
    await db.refresh(episode)
    return EpisodeCompleteResult(
        episode=EpisodeResponse.model_validate(episode),
        collection_auto_completed=collection_completed,
        qc_triggered=qc_count if collection_completed else 0,
    )
```

### Pattern 3: Domain Exception Hierarchy
**What:** Base exception class with subclasses that carry structured data. Global FastAPI exception handler maps them to HTTP responses.
**When to use:** All error cases in feature functions.
**Example:**
```python
# core/features/exceptions.py
class DomainError(Exception):
    """Base for all domain exceptions."""
    def __init__(self, message: str, code: str = "DOMAIN_ERROR"):
        self.message = message
        self.code = code
        super().__init__(message)

class NotFoundError(DomainError):
    def __init__(self, entity: str, entity_id: str | None = None):
        msg = f"{entity} not found" + (f": {entity_id}" if entity_id else "")
        super().__init__(msg, code=f"{entity.upper()}_NOT_FOUND")

class ConflictError(DomainError):
    def __init__(self, message: str, code: str = "CONFLICT"):
        super().__init__(message, code)

class PermissionError(DomainError):
    def __init__(self, message: str = "Insufficient permissions", code: str = "FORBIDDEN"):
        super().__init__(message, code)

class ValidationError(DomainError):
    def __init__(self, message: str, code: str = "VALIDATION_ERROR"):
        super().__init__(message, code)
```

```python
# api/middleware/exception_handler.py (or in main.py)
from fastapi import Request
from fastapi.responses import JSONResponse
from core.features.exceptions import DomainError, NotFoundError, ConflictError, PermissionError

async def domain_exception_handler(request: Request, exc: DomainError) -> JSONResponse:
    status_map = {
        NotFoundError: 404,
        ConflictError: 409,
        PermissionError: 403,
        ValidationError: 422,
    }
    status_code = status_map.get(type(exc), 500)
    return JSONResponse(
        status_code=status_code,
        content={"detail": exc.message, "code": exc.code},
    )

# In app setup:
# app.add_exception_handler(DomainError, domain_exception_handler)
```

### Pattern 4: Schema Base Classes
**What:** Shared base schemas in `core/schemas/` that any service can inherit from.
**When to use:** All API responses that need timestamps, pagination, or error structures.
**Example:**
```python
# core/schemas/base.py
from datetime import datetime
from typing import Generic, TypeVar
from pydantic import BaseModel

T = TypeVar("T")

class TimestampedResponse(BaseModel):
    created_at: datetime | None = None
    updated_at: datetime | None = None

class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total_count: int
    page: int = 1
    limit: int = 50

class ErrorResponse(BaseModel):
    detail: str
    code: str  # Machine-readable: "AUTH_EXPIRED", "VRAM_INSUFFICIENT"
```

### Anti-Patterns to Avoid
- **Circular imports between feature modules:** Feature modules may import from sibling feature modules (e.g., episode_lifecycle imports from qc_analysis). Keep these unidirectional. If two modules need each other, factor the shared logic into a third module or use late import.
- **Feature functions importing from routers or api/:** The dependency arrow is strictly `router -> features -> repository`. Never import from `api/` inside `core/`.
- **Leaving re-exports in api/services/:** The user decision is to delete api/services/ entirely, not leave thin wrappers. After all imports are updated, the directory gets deleted.
- **Committing inside a repository method:** Repos flush only. Feature functions own commit. This is the Phase 2 convention and must be preserved.
- **Returning ORM instances from feature functions:** User decision is to return Pydantic schemas. Feature functions call `.model_validate()` before returning.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| HTTP exception mapping | Per-route try/except with HTTPException | Global exception handler for DomainError | DRY, consistent error format, less code in routers |
| Schema-to-ORM conversion | Manual dict building in features | Pydantic `model_validate()` with `from_attributes=True` | Pydantic v2 has native ORM mode; handles nested relationships |
| State machine validation | Inline if/else in feature functions | Existing `validate_transition()` from `core/state_machines.py` | Already built in Phase 1, battle-tested, centralized |

**Key insight:** This phase is purely structural. No new business logic is being written. The risk is in incorrect import path updates and accidental behavior changes during the move.

## Common Pitfalls

### Pitfall 1: Circular Imports Between Feature Modules
**What goes wrong:** `episode_lifecycle.py` imports from `qc_analysis.py`, and `qc_analysis.py` might need something from `episode_lifecycle.py`.
**Why it happens:** Cross-domain cascade functions create bidirectional dependencies.
**How to avoid:** In the existing code, `episode_lifecycle.py` imports `run_qc_analysis` and `apply_zscore_flags` from `qc_analysis.py`. The reverse direction does not exist. Maintain this one-way dependency. If needed, use late imports (already used in the codebase: `cascade_episode_discard` uses a lazy import for `QC_TRANSITIONS`).
**Warning signs:** `ImportError` when starting the app, or `AttributeError: module has no attribute`.

### Pitfall 2: Dual api.config vs core.config
**What goes wrong:** Service files import from `api.config` but feature modules should import from `core.config`. The files are currently identical duplicates.
**Why it happens:** Phase 1 created `core.config` but never eliminated `api.config`. Both exist with identical content.
**How to avoid:** When moving services to `core/features/`, update all `from api.config import ...` to `from core.config import ...`. The feature functions must only depend on `core.*`, never on `api.*`.
**Warning signs:** Feature functions that import from `api.config` — violates the dependency rule.

### Pitfall 3: Forgetting Inline Router Business Logic
**What goes wrong:** Only the explicit `api/services/` files get moved, but substantial business logic remains inline in routers.
**Why it happens:** Not all business logic was in service files. Several routers contain significant logic (auth.py login flow, collections.py batch-create, episodes.py auto-completion, qc.py recheck, tasks.py QC distribution).
**How to avoid:** The inventory below lists ALL business logic locations, not just `api/services/` files. Router inline logic must also move.
**Warning signs:** A grep of router files showing logic beyond HTTP parameter extraction, permission checks, and response formatting.

### Pitfall 4: Breaking the state_machines Import Path
**What goes wrong:** `api/services/state_machines.py` and `core/state_machines.py` both exist. 9 files import from `api.services.state_machines`. Moving to `core/features/` doesn't mean duplicating state_machines — it already lives in `core/`.
**Why it happens:** Confusion about which state_machines module to reference.
**How to avoid:** Feature functions import from `core.state_machines` (already exists, already has enums). Router files also update their imports to `core.state_machines`. The `api/services/state_machines.py` gets deleted with the rest of `api/services/`.
**Warning signs:** Two copies of state machine dicts, or imports from deleted `api/services/state_machines`.

### Pitfall 5: EmailService Singleton Pattern
**What goes wrong:** `email_service.py` uses a module-level singleton `email_service = EmailService()` that reads `settings` at import time.
**Why it happens:** The singleton pattern creates implicit coupling to configuration load order.
**How to avoid:** Move EmailService to `core/features/email.py`, keep the singleton pattern but import `settings` from `core.config`. The singleton is fine for this use case since the Resend API key doesn't change at runtime.
**Warning signs:** Import-time errors if `core.config.settings` isn't available when the module loads.

### Pitfall 6: Returning Pydantic Schemas When ORM Instances Are Expected
**What goes wrong:** Changing return types from ORM model instances to Pydantic schemas breaks downstream code that mutates the returned object or accesses SQLAlchemy relationships.
**Why it happens:** User decision to return Pydantic schemas. But existing routers access ORM attributes on the returned objects (e.g., `station.approval_status` after calling `approve_station()`).
**How to avoid:** This is a significant interface change. When moving each function, trace ALL callers and verify they work with Pydantic instances. For Phase 3, consider keeping ORM returns for functions called by other feature functions (internal), and Pydantic returns only for functions called by routers (external). Alternatively, return the ORM instance and let the router do `model_validate()`.
**Warning signs:** `AttributeError` on lazy-loaded relationships, or mutations on detached Pydantic objects having no effect.

## Code Examples

### Moving auth_service.py to core/features/auth.py
```python
# core/features/auth.py
"""JWT creation/verification and password hashing."""
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
from jose import JWTError, jwt

from core.config import settings  # Changed from api.config


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def create_access_token(user_id: str, role: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {"sub": user_id, "role": role, "exp": expire}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_refresh_token() -> tuple[str, datetime]:
    token = uuid.uuid4().hex
    expires = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    return token, expires


def decode_access_token(token: str) -> dict | None:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        return payload
    except JWTError:
        return None
```

### Router Slimming Pattern (auth.py login endpoint)
```python
# After Phase 3: router is thin HTTP adapter
@router.post("/login", response_model=TokenResponse)
@limiter.limit("10/minute")
async def login(request: Request, body: LoginRequest, db: AsyncSession = Depends(get_db)):
    # Feature function handles all business logic, raises DomainError on failure
    result = await authenticate_user(db, body.email, body.password)
    return TokenResponse(access_token=result.access_token, refresh_token=result.refresh_token)
```

### Exception Handler Registration
```python
# In api/main.py or wherever the FastAPI app is created
from core.features.exceptions import DomainError

@app.exception_handler(DomainError)
async def handle_domain_error(request: Request, exc: DomainError):
    status_map = {
        "NOT_FOUND": 404,
        "CONFLICT": 409,
        "FORBIDDEN": 403,
        "VALIDATION_ERROR": 422,
        "AUTH_EXPIRED": 401,
    }
    # Match on code suffix for flexibility
    status_code = 500
    for suffix, code in status_map.items():
        if exc.code.endswith(suffix) or exc.code == suffix:
            status_code = code
            break
    return JSONResponse(
        status_code=status_code,
        content={"detail": exc.message, "code": exc.code},
    )
```

### PaginatedResponse Usage
```python
# core/schemas/base.py
from typing import Generic, TypeVar
from pydantic import BaseModel

T = TypeVar("T")

class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total_count: int
    page: int = 1
    limit: int = 50

# Usage in a feature function:
async def list_episodes(
    db: AsyncSession,
    collection_id: str | None = None,
    page: int = 1,
    limit: int = 50,
) -> PaginatedResponse[EpisodeResponse]:
    episodes = await EpisodeRepo.list_paginated(db, collection_id=collection_id, page=page, limit=limit)
    total = await EpisodeRepo.count(db, collection_id=collection_id)
    return PaginatedResponse(
        items=[EpisodeResponse.model_validate(e) for e in episodes],
        total_count=total,
        page=page,
        limit=limit,
    )
```

## Existing Business Logic Inventory

### Files in api/services/ (to be moved verbatim then adapted)

| Source File | Target Module | Functions | Lines | Complexity |
|-------------|--------------|-----------|-------|------------|
| `auth_service.py` | `core/features/auth.py` | hash_password, verify_password, create_access_token, create_refresh_token, decode_access_token | 37 | Low — pure functions, no DB |
| `crypto.py` | `core/features/crypto.py` | verify_ed25519_signature | 27 | Low — pure function, no DB |
| `email_service.py` | `core/features/email.py` | EmailService class (4 send methods), _email_shell, _button, _paragraph, _small | 168 | Low — external API call, no DB |
| `station_service.py` | `core/features/station_lifecycle.py` | register_station, process_heartbeat, log_station_event, approve_station, rotate_station_key | 126 | Medium — multi-repo orchestration with commit |
| `episode_lifecycle.py` | `core/features/episode_lifecycle.py` | ensure_qc_result, trigger_collection_qc, sync_completed_count, cascade_episode_discard, _get_s3_client, _read_dataset_fps, _get_collection_zscore_stats | 234 | High — cross-domain cascades, S3 I/O, savepoints |
| `config_audit.py` | `core/features/config_audit.py` | log_config_change, _summarize_diff | 57 | Low — single repo call |
| `qc_analysis.py` | `core/features/qc_analysis.py` | run_qc_analysis, QcMetrics, check_manifest, check_parquet_structure, compute_hz_and_dropped, compute_frozen_frames, compute_alignment, compute_jerk, compute_action_magnitude, apply_zscore_flags, extract_start_end_state, check_video_frame_alignment + helpers | 706 | High — complex math, S3 I/O, but no DB (pure computation) |
| `dataset_aggregation.py` | `core/features/dataset_aggregation.py` | run_aggregation + 15 internal functions | 745 | High — parallel S3 I/O, parquet processing, thread pool |
| `compatibility.py` | `core/features/compatibility.py` | check_compatibility | 83 | Low — pure function, schema comparison |
| `state_machines.py` | ALREADY IN `core/state_machines.py` | validate_transition + transition dicts | 64 | Already done — just update imports |

### Inline Router Logic (must also move to core/features/)

| Router File | Logic | Target Module | Description |
|-------------|-------|--------------|-------------|
| `auth.py` | Lines 43-97 (register, login), 100-121 (refresh), 130-186 (accept-invite), 189-239 (forgot/reset password), 242-284 (update profile) | `core/features/auth.py` | Full auth workflows: email uniqueness check, session management, token rotation, invitation acceptance, password reset |
| `collections.py` | Lines 29-63 (_annotate helpers), 94-141 (batch_create), 224-259 (update with QC trigger) | `core/features/collection_lifecycle.py` | Batch collection creation with auto-naming, collection completion cascade |
| `episodes.py` | Lines 34-57 (create with auto-transition), 131-183 (update with cascade) | `core/features/episode_lifecycle.py` | Episode creation guards, status change cascades, auto-collection-completion |
| `qc.py` | Lines 39-67 (task summary computation), 82-91 (_enrich_qc_response), 147-215 (collection stats), 317-368 (update with assignment auto-update), 371-453 (recheck pipeline) | `core/features/qc_lifecycle.py` | QC task summary aggregation, collection stats computation, QC recheck pipeline |
| `tasks.py` | Lines 108-165 (get_task_stats), 248-308 (aggregate_dataset trigger), 397-486 (distribute_qc), 504-515 (_get_or_create_sentinel) | `core/features/task_lifecycle.py` | Task stats aggregation, dataset aggregation trigger, QC distribution |
| `annotation_assignments.py` | Lines 39-111 (distribute_episodes round-robin), 189-248 (my_queue grouping), 275-344 (status update with role checks), 350-385 (reassign), 415-453 (annotator_stats), 459-493 (review_queue) | `core/features/annotation_workflow.py` | Round-robin distribution, annotator queue management, stats |
| `annotations.py` | Lines 28-56 (_get_merged_labels), 59-71 (_validate_segment_labels), 73-111 (create), 156-208 (create_new_version with locking), 244-319 (regenerate_narration) | `core/features/annotation_lifecycle.py` | Label validation, immutable versioning with optimistic locking |
| `uploads.py` | Lines 72-105 (update with QC trigger), 129-158 (retry) | `core/features/upload_lifecycle.py` | Upload state transitions with QC cascade |
| `sync.py` | Lines 60-177 (operation handlers) | `core/features/sync.py` | Batch sync handlers (create/update episode, create upload) |
| `dashboard.py` | Lines 23-139 (overview + activity feed), 142-297 (admin-summary) | `core/features/dashboard.py` | Dashboard aggregation — read-only, imports only from repos |
| `ensemble_runs.py` | Lines 24-114 (trigger_batch), 117-151 (retry) | `core/features/ensemble_pipeline.py` | Ensemble batch trigger, retry logic |

### Import Dependencies That Must Update

| Current Import | Updated Import | Files Affected |
|----------------|---------------|----------------|
| `from api.services.auth_service import ...` | `from core.features.auth import ...` | auth.py, invitations.py, users.py, me.py, ws.py, middleware/auth.py, tests/conftest.py |
| `from api.services.crypto import ...` | `from core.features.crypto import ...` | middleware/station_auth.py, core/station_auth.py |
| `from api.services.email_service import email_service` | `from core.features.email import email_service` | auth.py, invitations.py, users.py |
| `from api.services.station_service import ...` | `from core.features.station_lifecycle import ...` | stations.py |
| `from api.services.episode_lifecycle import ...` | `from core.features.episode_lifecycle import ...` | episodes.py, uploads.py, collections.py, sync.py, me.py, scripts/seed_aloha_towel.py |
| `from api.services.config_audit import ...` | `from core.features.config_audit import ...` | stations.py, tasks.py |
| `from api.services.qc_analysis import ...` | `from core.features.qc_analysis import ...` | episode_lifecycle.py (internal), qc.py |
| `from api.services.dataset_aggregation import ...` | `from core.features.dataset_aggregation import ...` | tasks.py, worker/main.py |
| `from api.services.compatibility import ...` | `from core.features.compatibility import ...` | tasks.py |
| `from api.services.state_machines import ...` | `from core.state_machines import ...` | 8 router files, episode_lifecycle.py, 1 test file |

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Business logic scattered across routers and services | Centralized in core/features/ | Phase 3 (this phase) | Enables independent service mounting in Phase 4+ |
| Direct HTTPException raising in business logic | Typed domain exceptions with global handler | Phase 3 (this phase) | Business logic decoupled from HTTP layer |
| api.config as canonical config | core.config as canonical config | Phase 1 (established), Phase 3 (enforce) | core/ has no dependency on api/ |
| api/services/state_machines.py | core/state_machines.py | Phase 1 (created), Phase 3 (cleanup) | Eliminate duplicate; all imports point to core/ |

**Deprecated/outdated:**
- `api/services/state_machines.py`: Duplicate of `core/state_machines.py` — delete after updating all 9 import sites
- `api/services/` directory: Entire directory deleted after Phase 3 is complete

## Open Questions

1. **Return type transition: ORM vs Pydantic**
   - What we know: User decided functions should return Pydantic schemas. Existing functions return ORM instances.
   - What's unclear: Some internal feature-to-feature calls may need the ORM instance for further mutations (e.g., `cascade_episode_discard` reads `episode.collection_id` on the passed-in ORM object). Returning Pydantic schemas breaks this.
   - Recommendation: Use a two-layer approach. Internal feature functions (called by other features) return ORM instances. Functions that are the top-level entry point from routers return Pydantic schemas. This is consistent with the "orchestrator returns structured result" pattern. Alternatively, defer the Pydantic return conversion to Phase 4 when routers are rewritten as thin adapters. For Phase 3, focus on moving the code and keep ORM returns to minimize risk, then add schema conversion as a separate step.

2. **use_cases/ layer mentioned in CONTEXT.md**
   - What we know: User described call chain as "Router -> use_cases/ -> core/features/ -> core/repository/".
   - What's unclear: This implies a `use_cases/` layer that doesn't currently exist. This is likely a Phase 4+ concern (service extraction), not Phase 3.
   - Recommendation: For Phase 3, move business logic to `core/features/`. The `use_cases/` layer is not in scope — it will be introduced when individual services are extracted in Phases 4-6. Routers call `core/features/` directly until then.

3. **api.config vs core.config duplication**
   - What we know: `api/config.py` and `core/config.py` are byte-for-byte identical. Both exist.
   - What's unclear: Whether api.config should be deleted or kept as a re-export for backward compat during migration.
   - Recommendation: Feature functions in `core/features/` import from `core.config`. Leave `api/config.py` in place until Phase 4+ (service extraction) when `api/` is restructured. Changing it now would require touching every router file which is not Phase 3's scope.

## Sources

### Primary (HIGH confidence)
- Direct codebase inspection of all 10 files in `api/services/`, all 22 router files, `core/config.py`, `core/state_machines.py`, `core/repository/`, and `core/s3.py`
- Phase 2 verification report (`02-VERIFICATION.md`) confirming repo layer completeness
- `REQUIREMENTS.md` for requirement definitions FEAT-01, FEAT-02, FEAT-03, QUAL-03
- `03-CONTEXT.md` for user decisions and constraints
- `STATE.md` for project history and accumulated decisions

### Secondary (MEDIUM confidence)
- Pydantic v2 documentation for `model_validate()` with `from_attributes=True` (verified by existing usage in codebase schemas)
- FastAPI documentation for `app.add_exception_handler()` (well-established pattern)

### Tertiary (LOW confidence)
- None — all findings verified against actual codebase

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH — no new libraries, all existing dependencies
- Architecture: HIGH — direct codebase inspection of all source and target locations; function-by-function inventory completed
- Pitfalls: HIGH — identified from actual code patterns (circular imports, dual config, inline router logic, state_machines duplication)

**Research date:** 2026-02-22
**Valid until:** 2026-03-22 (stable — structural refactor, no external dependency changes)
