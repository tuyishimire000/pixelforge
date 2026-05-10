# Phase 1: API Cleanup - Research

**Researched:** 2026-02-06
**Domain:** FastAPI + async SQLAlchemy + Alembic migrations, CRUD routers, batch sync
**Confidence:** HIGH

## Summary

Phase 1 is a brownfield cleanup phase on an existing, well-structured FastAPI + async SQLAlchemy codebase. The API already has 12 SQLAlchemy models, core CRUD routers (tasks, collections, episodes, stations, models, trials), JWT auth, Ed25519 station auth, state machines, and 67 passing tests. What remains is: (1) generating the initial Alembic migration, (2) adding two missing CRUD routers (dataset_uploads, qc_results), (3) adding a PATCH endpoint to trials, and (4) building a batch sync endpoint.

The codebase follows consistent patterns -- Pydantic schemas with `from_attributes=True`, `model_dump(exclude_unset=True)` for partial updates, state machine enforcement via `validate_transition()`, and `get_current_user` / `require_role()` auth dependencies. New code should follow these exact patterns. The existing env.py for Alembic is already configured for async operation using `create_async_engine` and `connection.run_sync`, which is the correct approach.

Key technical concerns are: (a) Alembic autogenerate handling of PostgreSQL-dialect types (JSONB, ARRAY, Enum with `create_constraint=False`), (b) needing `render_as_batch=True` for SQLite test compatibility, (c) the sync/push endpoint needing idempotency guarantees and atomic transaction semantics. All of these have well-understood solutions documented below.

**Primary recommendation:** Follow existing codebase patterns exactly. The new routers are structurally identical to the episodes/collections routers. The sync endpoint wraps multiple operations in a single database transaction with idempotency_key deduplication.

## Standard Stack

The established libraries/tools for this domain -- all already installed and in use:

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| FastAPI | 0.128.2 | Web framework | Already in use, async-native |
| SQLAlchemy | 2.0.46 | Async ORM | Already in use with `mapped_column` style |
| Alembic | 1.18.3 | Database migrations | Already configured with async env.py |
| Pydantic | 2.12.5 | Request/response schemas | Already in use with `from_attributes=True` |
| asyncpg | 0.30.0+ | PostgreSQL async driver | Already in use |
| aiosqlite | 0.20.0+ | SQLite async driver | Used in tests |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| pydantic-settings | 2.6.0+ | Config management | Already used for `Settings` |
| PyNaCl | 1.5.0+ | Ed25519 crypto | Station auth verification |
| httpx | 0.27.0+ | Async HTTP test client | Test fixtures |
| pytest-asyncio | 0.24.0+ | Async test support | All tests |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| alembic-postgresql-enum | Manual enum handling | Project uses `create_constraint=False` which sidesteps most enum issues; library not needed |

**Installation:** No new packages needed. All dependencies already in `api/requirements.txt`.

## Architecture Patterns

### Existing Project Structure (DO NOT CHANGE)
```
api/
  main.py              # create_app() factory with router registration
  config.py            # Pydantic Settings
  database.py          # async engine + sessionmaker + get_db dependency
  alembic.ini          # Alembic config (script_location = api/migrations)
  models/
    __init__.py        # Base + all model imports (12 models)
    user.py            # User, Session
    station.py         # Station, StationEvent
    task.py            # Task, Model
    collection.py      # TaskCollection
    episode.py         # Episode
    trial.py           # Trial
    upload.py          # DatasetUpload, QcResult
  schemas/
    common.py          # PaginatedResponse, StatusTransitionError
    episode.py         # EpisodeCreate, EpisodeUpdate, EpisodeResponse
    trial.py           # TrialCreate, TrialResponse
    station.py         # StationRegister, StationCreate, etc.
    ...                # One schema file per domain
  routers/
    episodes.py        # /api/v1/episodes (GET, POST, GET/:id, PATCH/:id)
    trials.py          # /api/v1/trials (GET, POST, GET/:id) -- MISSING PATCH
    stations.py        # /api/v1/stations + register, heartbeat, events, rotate-key
    collections.py     # /api/v1/collections + /my/collections
    ...                # NO router for dataset_uploads or qc_results yet
  services/
    state_machines.py  # Transition dicts + validate_transition()
    station_service.py # register_station, process_heartbeat, etc.
    auth_service.py    # JWT encode/decode
    crypto.py          # Ed25519 verification
  middleware/
    auth.py            # get_current_user, require_role()
    station_auth.py    # verify_station_signature()
  migrations/
    env.py             # Async Alembic env (already configured)
    versions/          # EMPTY -- no migration files yet
  tests/
    conftest.py        # PostgreSQL test DB, seeded users, AsyncClient
    test_episodes.py   # Episode CRUD + state transition tests
    ...                # 67 passing tests total
```

### Pattern 1: CRUD Router (follow episodes.py exactly)
**What:** Standard GET list, POST create, GET by id, PATCH update pattern
**When to use:** All new routers (dataset_uploads, qc_results)
**Example:**
```python
# Source: api/routers/episodes.py (existing codebase)
router = APIRouter(prefix="/api/v1/dataset-uploads", tags=["dataset-uploads"])

@router.get("", response_model=list[UploadResponse])
async def list_uploads(
    station_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    query = select(DatasetUpload)
    if station_id:
        query = query.where(DatasetUpload.station_id == station_id)
    result = await db.execute(query)
    return result.scalars().all()
```

### Pattern 2: State Machine Enforcement (follow episodes.py PATCH)
**What:** Validate status transitions before applying update
**When to use:** Any PATCH that can change `status` field
**Example:**
```python
# Source: api/routers/episodes.py (existing codebase)
updates = body.model_dump(exclude_unset=True)
if "status" in updates:
    try:
        validate_transition(upload.status, updates["status"], UPLOAD_TRANSITIONS)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
for field, value in updates.items():
    setattr(upload, field, value)
```

### Pattern 3: Station-Authenticated Endpoints (follow stations.py heartbeat)
**What:** Endpoints that verify X-Station-Signature header
**When to use:** Endpoints called by station app (uploads, sync)
**Example:**
```python
# Source: api/routers/stations.py (existing codebase)
@router.post("/{station_id}/heartbeat")
async def heartbeat(
    station_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    station = await verify_station_signature(station_id, request, db)
    body = await request.body()
    payload = json.loads(body) if body else {}
    # ... process
```

### Pattern 4: Pydantic Schema Convention
**What:** Separate Create, Update (optional fields), and Response schemas
**When to use:** Every new domain entity
**Example:**
```python
# Source: api/schemas/episode.py (existing codebase)
class UploadCreate(BaseModel):
    episode_id: str
    station_id: str | None = None
    # ... required + optional fields

class UploadUpdate(BaseModel):
    status: str | None = None
    transferred_bytes: int | None = None
    # ... all optional for partial PATCH

class UploadResponse(BaseModel):
    id: str
    episode_id: str
    # ... all readable fields
    model_config = {"from_attributes": True}
```

### Anti-Patterns to Avoid
- **Do NOT create a service layer for simple CRUD:** The existing routers do CRUD directly in the route handler. Only complex operations (station registration, heartbeat processing) use a service layer. Follow the same pattern for uploads and QC.
- **Do NOT add new auth patterns:** Use `get_current_user` for standard endpoints and `verify_station_signature` for station-initiated endpoints. Do not invent new patterns.
- **Do NOT change model file structure:** All 12 models are imported in `models/__init__.py`. This is required for Alembic to see them. New schemas go in `schemas/`, not models.

## Don't Hand-Roll

Problems that look simple but have existing solutions in the codebase:

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Status transitions | Custom if/else chains | `validate_transition()` from `state_machines.py` | Already handles all edge cases, consistent error messages |
| Partial updates | Manual field checking | `body.model_dump(exclude_unset=True)` + `setattr` loop | Pydantic handles None vs unset correctly |
| Auth dependencies | Raw JWT parsing | `get_current_user` / `require_role()` | Already tested, consistent 401/403 responses |
| Station verification | Manual signature code | `verify_station_signature()` | Already handles missing header, unknown station, bad sig |
| UUID generation | Custom ID logic | Model `default=lambda: str(uuid.uuid4())` | Already on all models |
| Idempotency | Custom dedup logic | `idempotency_key` UNIQUE constraint on DatasetUpload | Database enforces uniqueness; catch IntegrityError |

**Key insight:** This codebase has established patterns for every operation the new code needs. Copy, don't invent.

## Common Pitfalls

### Pitfall 1: Alembic autogenerate renders PostgreSQL-dialect types incorrectly
**What goes wrong:** When running `alembic revision --autogenerate`, the generated migration file may reference `postgresql.JSONB`, `postgresql.ARRAY(sa.Text())`, and `sa.Enum(...)` types. If imports are missing, the migration fails to apply.
**Why it happens:** Alembic auto-imports `sqlalchemy` as `sa` but does NOT auto-import `sqlalchemy.dialects.postgresql`. The models use `JSONB` (6 columns across models), `ARRAY(Text)` (1 column: `tasks.objects_list`), and `Enum(... create_constraint=False)` (7 columns).
**How to avoid:** After autogenerate, manually verify the migration file has `from sqlalchemy.dialects import postgresql` at the top. Add it if missing. Also verify all Enum columns render with `create_constraint=False`.
**Warning signs:** Migration file has bare `JSONB()` or `ARRAY()` without a `postgresql.` prefix, or `sa.Enum(...)` without `create_constraint=False`.

### Pitfall 2: Alembic env.py missing render_as_batch for SQLite tests
**What goes wrong:** Tests use SQLite via `Base.metadata.create_all` so migrations are not run against SQLite currently. But if migrations are ever tested against SQLite (pytest-alembic), ALTER TABLE operations fail.
**Why it happens:** SQLite has limited ALTER TABLE support. Alembic's batch mode recreates tables behind the scenes.
**How to avoid:** Add `render_as_batch=True` to `context.configure()` in env.py. This is a no-op on PostgreSQL but enables SQLite compatibility. Safe in all cases per official docs.
**Warning signs:** `OperationalError: near "ALTER"` when running migrations against SQLite.

### Pitfall 3: env.py uses asyncio.run() which conflicts with existing event loops
**What goes wrong:** The current `env.py` calls `asyncio.run(run_migrations_online())` at module level. This works for CLI `alembic` commands but fails if called from within an already-running async context (e.g., during tests or app startup).
**Why it happens:** `asyncio.run()` creates a new event loop and cannot be called inside an existing one.
**How to avoid:** Keep the current approach for CLI usage (it works). Do NOT try to run Alembic migrations from within the FastAPI app lifespan. Tests should continue using `Base.metadata.create_all` (as they already do).
**Warning signs:** `RuntimeError: This event loop is already running`.

### Pitfall 4: Forgetting to register new router in main.py
**What goes wrong:** New endpoints return 404 even though the router code is correct.
**Why it happens:** FastAPI requires explicit `app.include_router(...)` in `create_app()`.
**How to avoid:** After creating new router files (uploads.py, qc.py, sync.py), immediately add them to `main.py` imports and `include_router` calls.
**Warning signs:** 404 on new endpoints, router tags don't appear in /docs.

### Pitfall 5: Sync endpoint not handling partial failures atomically
**What goes wrong:** A batch of offline changes partially applies -- some succeed, some fail -- leaving the database in an inconsistent state.
**Why it happens:** Each operation is committed independently instead of using a single transaction.
**How to avoid:** The sync endpoint must wrap all operations in a single `async with db.begin()` block (or use the session's implicit transaction and only commit at the end). On any failure, the entire batch rolls back.
**Warning signs:** Some items from a sync batch are created while others are not.

### Pitfall 6: PATCH on Trial missing intervention_count and intervention_events
**What goes wrong:** The existing TrialCreate schema accepts `result`, `duration_secs`, `metrics`, and `notes`, but the Trial model also has `intervention_count` and `intervention_events` JSONB fields that need updating during DAgger workflows.
**Why it happens:** The initial TrialCreate schema was minimal; the PATCH (TrialUpdate) schema needs to include all mutable fields.
**How to avoid:** Create a TrialUpdate schema that includes all fields the station or evaluation workflow might update: `result`, `duration_secs`, `metrics`, `intervention_count`, `intervention_events`, `notes`.
**Warning signs:** 422 Validation Error when trying to PATCH intervention data.

## Code Examples

Verified patterns from the existing codebase:

### Alembic Migration Generation Command
```bash
# From project root (where alembic.ini lives)
cd /home/mateoclean/Documents/GitHub/teleop-manager
alembic revision --autogenerate -m "initial schema: all 12 tables"

# Then manually review the generated file in api/migrations/versions/
# Verify:
# 1. import sqlalchemy.dialects.postgresql is present
# 2. JSONB columns reference postgresql.JSONB()
# 3. ARRAY columns reference postgresql.ARRAY(sa.Text())
# 4. Enum columns have create_constraint=False
# 5. All 12 tables are present (users, sessions, stations, station_events,
#    tasks, models, task_collections, episodes, trials, dataset_uploads, qc_results)
#    Note: That's 11 table names for 12 model classes (Task+Model share task.py file)

# Verify migration applies cleanly
alembic upgrade head

# Verify downgrade works
alembic downgrade base
```

### Dataset Uploads Router Structure
```python
# New file: api/routers/uploads.py
# Follows exact pattern of api/routers/episodes.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.database import get_db
from api.middleware.auth import get_current_user
from api.models.upload import DatasetUpload
from api.models.user import User
from api.schemas.upload import UploadCreate, UploadUpdate, UploadResponse
from api.services.state_machines import UPLOAD_TRANSITIONS, validate_transition

router = APIRouter(prefix="/api/v1/dataset-uploads", tags=["dataset-uploads"])

@router.post("", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
async def create_upload(
    body: UploadCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    upload = DatasetUpload(**body.model_dump())
    db.add(upload)
    await db.commit()
    await db.refresh(upload)
    return upload

# GET list with station_id filter
# GET /{id}
# PATCH /{id} with upload state machine enforcement
# GET /summary — aggregate counts by status
```

### QC Results Router Structure
```python
# New file: api/routers/qc.py
# Follows exact pattern of episodes.py
from api.models.upload import QcResult
from api.services.state_machines import QC_TRANSITIONS, validate_transition

router = APIRouter(prefix="/api/v1/qc", tags=["qc"])

# POST create
# PATCH /{id} — update status (with QC_TRANSITIONS enforcement)
# GET /queue — list pending reviews (status in ['pending', 'flagged'])
```

### Trial PATCH Endpoint Addition
```python
# Added to existing api/routers/trials.py
# New schema needed: TrialUpdate

@router.patch("/{trial_id}", response_model=TrialResponse)
async def update_trial(
    trial_id: str,
    body: TrialUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    result = await db.execute(select(Trial).where(Trial.id == trial_id))
    trial = result.scalar_one_or_none()
    if trial is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trial not found")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(trial, field, value)
    await db.commit()
    await db.refresh(trial)
    return trial
```

### Batch Sync Endpoint Design
```python
# New file: api/routers/sync.py
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from api.database import get_db
from api.middleware.station_auth import verify_station_signature

router = APIRouter(prefix="/api/v1/sync", tags=["sync"])


class SyncOperation(BaseModel):
    """A single offline-queued change to apply."""
    op: Literal["create_episode", "update_episode", "heartbeat", "create_upload"]
    idempotency_key: str  # Client-generated, prevents duplicate application
    payload: dict
    queued_at: datetime


class SyncPushRequest(BaseModel):
    station_id: str
    operations: list[SyncOperation]


class SyncPushResponse(BaseModel):
    applied: int
    skipped: int  # Already-applied operations (idempotent)
    errors: list[dict]


@router.post("/push", response_model=SyncPushResponse)
async def sync_push(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    # Parse body and verify station signature
    body_bytes = await request.body()
    import json
    body_data = json.loads(body_bytes)
    station_id = body_data.get("station_id")
    if not station_id:
        raise HTTPException(status_code=400, detail="station_id required")

    station = await verify_station_signature(station_id, request, db)

    # Parse and validate
    sync_request = SyncPushRequest(**body_data)

    applied = 0
    skipped = 0
    errors = []

    # Process all operations in a single transaction
    for op in sync_request.operations:
        try:
            # Check idempotency_key — skip if already processed
            # Each op handler checks its own dedup logic
            was_applied = await _apply_operation(db, station, op)
            if was_applied:
                applied += 1
            else:
                skipped += 1
        except Exception as e:
            errors.append({
                "idempotency_key": op.idempotency_key,
                "error": str(e),
            })

    await db.commit()
    return SyncPushResponse(applied=applied, skipped=skipped, errors=errors)
```

### Updated env.py with render_as_batch
```python
# api/migrations/env.py — add render_as_batch=True to both online and offline
def run_migrations_offline() -> None:
    url = settings.database_url
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,  # ADD THIS
    )
    with context.begin_transaction():
        context.run_migrations()

def do_run_migrations(connection):
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,  # ADD THIS
    )
    with context.begin_transaction():
        context.run_migrations()
```

### Test Pattern (follow test_episodes.py)
```python
# api/tests/test_uploads.py
import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

async def _create_upload_prereqs(client: AsyncClient, token: str) -> tuple[str, str]:
    """Create task -> collection -> episode, return (episode_id, station_id or None)."""
    # Follow test_episodes.py _create_prereqs pattern
    ...

async def test_create_upload(client: AsyncClient, seeded_users: dict):
    token = seeded_users["manager"]["token"]
    episode_id = ...
    resp = await client.post(
        "/api/v1/dataset-uploads",
        json={"episode_id": episode_id, "s3_bucket": "teleop-staging"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "pending"
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| `Column(JSONB)` declarative | `Mapped[dict \| None] = mapped_column(JSONB)` | SQLAlchemy 2.0 | Already using new style |
| `Session()` sync | `async_sessionmaker` + `AsyncSession` | SQLAlchemy 2.0 | Already using async |
| `asyncio.get_event_loop()` | `asyncio.run()` | Python 3.10+ | env.py already uses this |
| Pydantic v1 `class Config` | Pydantic v2 `model_config = {"from_attributes": True}` | Pydantic 2.0 | Already using v2 |

**Deprecated/outdated:**
- `declarative_base()` function: Replaced by `DeclarativeBase` class (project already uses the new style)
- Pydantic `orm_mode = True`: Replaced by `from_attributes = True` (project already uses v2 style)

## Open Questions

1. **Should the sync endpoint require both station signature AND operator JWT?**
   - What we know: Station-only endpoints (heartbeat, events) use `verify_station_signature`. User-facing endpoints use `get_current_user`. The sync endpoint is called by the station app on behalf of a logged-in operator.
   - What's unclear: Whether dual auth (station + user) is needed for the sync push, or station auth alone is sufficient since the station app already authenticated the operator locally.
   - Recommendation: Use station auth only for sync/push (matching heartbeat pattern). The station is a trusted agent after TOFU registration. Include `operator_id` in the payload for audit trail. This avoids the complexity of passing both headers.

2. **Should the upload summary endpoint aggregate by status, by station, or both?**
   - What we know: PLATFORM_DESIGN.md mentions `GET /api/v1/dataset-uploads/summary` for aggregate counts, and `GET /api/v1/dataset-uploads?station_id=X` for per-station listing.
   - What's unclear: Exact shape of the summary response.
   - Recommendation: Return counts grouped by status: `{"pending": 5, "uploading": 2, "completed": 10, "failed": 1, "verified": 8}`. Optionally accept `station_id` query param to scope the summary.

3. **Transaction semantics for sync/push -- all-or-nothing vs best-effort?**
   - What we know: The design doc says "applied atomically" for sync/push. But partial failures on individual operations could prevent the entire batch from applying.
   - What's unclear: Whether one bad operation should roll back all operations.
   - Recommendation: Best-effort within a single transaction. Process all operations, track errors per-operation, commit at the end. If a critical error occurs (DB connection lost), the entire transaction naturally rolls back. Individual validation errors are returned in the response without aborting the batch.

## Sources

### Primary (HIGH confidence)
- **Existing codebase** -- all 12 models, 9 routers, middleware, services, tests read directly
- [Alembic 1.18.3 Autogenerate Docs](https://alembic.sqlalchemy.org/en/latest/autogenerate.html) -- detection capabilities, limitations
- [Alembic 1.18.3 Batch Migrations](https://alembic.sqlalchemy.org/en/latest/batch.html) -- render_as_batch safe for all backends
- [Alembic 1.18.3 Cookbook](https://alembic.sqlalchemy.org/en/latest/cookbook.html) -- async patterns, brownfield setup

### Secondary (MEDIUM confidence)
- [Alembic GitHub Issue #796](https://github.com/sqlalchemy/alembic/issues/796) -- `create_type=False` not propagated in autogenerate
- [Alembic GitHub Issue #411](https://github.com/sqlalchemy/alembic/issues/411) -- JSONB autogenerate rendering
- [Alembic GitHub Discussion #1009](https://github.com/sqlalchemy/alembic/discussions/1009) -- dual SQLite/PostgreSQL migration strategy
- [FastAPI idempotency discussion #3555](https://github.com/fastapi/fastapi/discussions/3555) -- idempotency key patterns

### Tertiary (LOW confidence)
- Web search results for offline-first sync patterns -- limited specific guidance found; the pattern described above is based on standard distributed systems practices (idempotency keys, batch processing, partial failure reporting)

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH -- directly read installed package versions and existing codebase
- Architecture: HIGH -- all patterns documented from existing code, not hypothetical
- Pitfalls: HIGH (Alembic type rendering), MEDIUM (sync endpoint atomicity) -- Alembic issues verified via official docs and GitHub issues; sync endpoint design based on standard patterns
- Code examples: HIGH -- derived from existing codebase patterns

**Research date:** 2026-02-06
**Valid until:** 2026-03-06 (stable; all libraries at current versions, no breaking changes expected)
