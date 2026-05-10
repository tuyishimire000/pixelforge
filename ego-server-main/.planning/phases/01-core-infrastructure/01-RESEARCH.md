# Phase 1: Core Infrastructure - Research

**Researched:** 2026-02-21
**Domain:** Python modular monolith — SQLAlchemy 2.0 async model registry, Alembic migration relocation, FastAPI shared dependency infrastructure
**Confidence:** HIGH

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|-----------------|
| CORE-01 | All 20 SQLAlchemy models centralized in `core/models/` with single `__init__.py` entry point | Model files confirmed: 20 model files producing 25 model classes and 25 tables. Import order derived from FK graph. See Architecture Patterns and Critical Correction below. |
| CORE-02 | `core/database.py` with shared engine, session factory, and `get_db` dependency | Existing `api/database.py` is a direct move. Engine params confirmed. Pattern verified. |
| CORE-03 | `core/config.py` with shared `Settings` class (pydantic-settings) | Existing `api/config.py` is a direct move. pydantic-settings 2.12.0 confirmed installed. |
| CORE-04 | `core/auth_middleware.py` with `get_current_user` and `require_role` dependencies | Existing `api/middleware/auth.py` is a direct move + import update. All dependency patterns confirmed. |
| CORE-05 | `core/s3.py` with shared S3/MinIO client configuration | S3 config functions confirmed in `api/config.py`. Need extraction to dedicated `core/s3.py` module. boto3 confirmed installed. |
| CORE-06 | `core/state_machines.py` with all lifecycle state definitions | Existing `api/services/state_machines.py` is a direct move. 6 state machines confirmed. |
| CORE-07 | `core/migrations/` with Alembic pointing to new model registry (verified empty diff) | Alembic 1.18.3. Migration relocation requires updating `alembic.ini` script_location + `env.py` import path. 34 existing version files to move. |
| COMPAT-03 | Alembic migrations produce empty diff after refactor | Gate criterion: `alembic revision --autogenerate` must produce empty migration body. Update `env.py` first — highest priority step. |
</phase_requirements>

---

## CRITICAL CORRECTION: Table Count Discrepancy

**The requirements say "20 SQLAlchemy models" and success criterion says `len(Base.metadata.tables) == 20`. This is WRONG based on direct codebase analysis.**

Direct inspection of `api/models/` confirms:
- **20 model import lines** in `__init__.py` (hence "20 models" colloquially)
- **25 SQLAlchemy model classes** across those 20 files (several files define 2 classes each)
- **25 database tables** (`__tablename__` count = 25)

**The 5 files with 2 model classes each:**
- `user.py` → `User` + `Session`
- `station.py` → `Station` + `StationEvent`
- `task.py` → `Task` + `Model`
- `upload.py` → `DatasetUpload` + `QcResult`
- `vocabulary.py` → `Vocabulary` + `TaskVocabulary`

**Planner must use:** `len(Base.metadata.tables) == 25` in the test fixture verification, not 20. The success criterion in the phase description is incorrect. Plan tasks should verify 25 tables.

---

## Summary

Phase 1 establishes the shared `core/` package that all subsequent phases depend on. The work is almost entirely a move-and-rename operation — no new logic, no new libraries. The seven deliverables (CORE-01 through CORE-07 plus COMPAT-03) all have direct source files in the existing `api/` directory.

The highest-risk step is CORE-07 / COMPAT-03: relocating Alembic migrations and updating `env.py` to import `Base` from `core.models` instead of `api.models`. If this step is done incorrectly (or after model files are moved rather than before), autogenerate will produce destructive `DROP TABLE` statements for all 25 tables. The Alembic update must be the absolute first executed step, and `alembic revision --autogenerate` must confirm an empty diff before any other file is touched.

The second risk is `core/models/__init__.py` import order. The current `api/models/__init__.py` already has the correct dependency-ordered sequence for all 20 import lines. Copying that exact order into `core/models/__init__.py` (with `api.models` replaced by `core.models` in each import path) is sufficient. The FK dependency graph has been verified from direct source analysis — no reordering is required beyond what already exists.

**Primary recommendation:** Execute steps in this exact order — (1) update `env.py` import to `core.models`, (2) verify empty diff, (3) move model files to `core/models/`, (4) move infrastructure files, (5) move `state_machines.py`, (6) relocate Alembic directory. Never proceed to a later step without verifying the previous step's gate criterion.

---

## Standard Stack

### Core (All already installed — no new dependencies needed)

| Library | Version (installed) | Purpose | Source |
|---------|-------------------|---------|--------|
| FastAPI | 0.128.5 | HTTP framework, `Depends()` injection | `.venv` dist-info |
| SQLAlchemy | 2.0.46 | ORM with async support, `DeclarativeBase`, `AsyncSession` | `.venv` dist-info |
| asyncpg | 0.30.0+ | PostgreSQL async driver (via `postgresql+asyncpg://`) | pyproject.toml |
| pydantic-settings | 2.12.0 | `BaseSettings` for `Settings` class in config | `.venv` dist-info |
| Alembic | 1.18.3 | Migration management — `env.py` and version files | `.venv` dist-info |
| python-jose | 3.3.0+ | JWT encode/decode (`jose.jwt`) for auth_middleware | pyproject.toml |
| passlib + bcrypt | 1.7.4+ | Password hashing (`bcrypt` backend) | pyproject.toml |
| PyNaCl | 1.5.0+ | Ed25519 signature verify (`nacl.signing.VerifyKey`) | pyproject.toml |
| boto3 | 1.42.44+ | S3/MinIO client (sync, used in presigning and object ops) | pyproject.toml |

### No New Dependencies Required

Phase 1 requires zero new library additions. All functionality comes from moving existing code.

### Alternatives Considered

| Instead of | Could Use | Why Standard Is Correct |
|------------|-----------|------------------------|
| `api.models.Base` | New `core.models.Base` | Must be a new definition in `core/models/__init__.py`; cannot re-export old `api.models.Base` or Alembic sees two metadata objects |
| Lazy model imports in `__init__.py` | Dependency-ordered eager imports | Eager imports in correct FK order prevent mapper initialization race conditions; matches existing `api/models/__init__.py` pattern |
| Moving `alembic.ini` to `core/` | Keeping `alembic.ini` at `api/` root, update `script_location` | Less directory churn; `alembic.ini` can stay at `api/` root with updated `script_location = backend/api/core/migrations`; only `env.py` import changes are mandatory |

---

## Architecture Patterns

### Recommended `core/` Package Structure

```
teleop-manager/backend/api/
├── core/                         # NEW: shared infrastructure package
│   ├── __init__.py               # empty
│   ├── models/
│   │   ├── __init__.py           # Base + all 20 import lines (FK-ordered)
│   │   ├── user.py               # User, Session
│   │   ├── invitation.py         # Invitation
│   │   ├── password_reset.py     # PasswordReset
│   │   ├── station.py            # Station, StationEvent
│   │   ├── task.py               # Task, Model
│   │   ├── collection.py         # TaskCollection
│   │   ├── episode.py            # Episode
│   │   ├── trial.py              # Trial
│   │   ├── upload.py             # DatasetUpload, QcResult
│   │   ├── collection_operator.py # CollectionOperator
│   │   ├── task_dataset.py       # TaskDataset
│   │   ├── camera_module.py      # CameraModule
│   │   ├── saved_robot_config.py # SavedRobotConfig
│   │   ├── config_change.py      # ConfigChange
│   │   ├── shift.py              # OperatorShift
│   │   ├── qc_assignment.py      # QcAssignment
│   │   ├── vocabulary.py         # Vocabulary, TaskVocabulary
│   │   ├── annotation.py         # Annotation
│   │   ├── annotation_assignment.py # AnnotationAssignment
│   │   └── ensemble_run.py       # EnsembleRun
│   ├── database.py               # engine, async_session_factory, get_db
│   ├── config.py                 # Settings, get_s3_config, get_s3_presign_config, MINIO_BUCKET
│   ├── auth_middleware.py        # get_current_user, require_role, require_worker_secret
│   ├── station_auth.py           # verify_station_signature, require_approved_station
│   ├── s3.py                     # get_s3_client(), get_s3_presign_client() factory functions
│   ├── state_machines.py         # all 6 transition dicts + validate_transition()
│   └── migrations/               # MOVED from api/migrations/
│       ├── env.py                # updated: imports Base from core.models
│       ├── script.py.mako
│       └── versions/             # all 34 existing version files
└── api/                          # existing api package (untouched during Phase 1)
    ├── alembic.ini               # updated: script_location = backend/api/core/migrations
    ...
```

**Note:** `core/` lives inside `api/` to avoid disrupting the `teleop_api` package setup and the existing `uv.lock`. The `pyproject.toml` currently has `packages.find.include = ["api*"]` which will automatically include `api.core.*`. No `pyproject.toml` changes required for Phase 1.

### Pattern 1: Single-Entry-Point Model Registry

**What:** All 25 SQLAlchemy model classes imported through `core/models/__init__.py` in FK dependency order. `Base` is defined here. Services always import from `core.models` (the package), never from `core.models.episode` (the submodule) directly.

**When to use:** Any time a model is imported. Import `from core.models import Episode` not `from core.models.episode import Episode`.

**Why this matters:** If a service imports `from core.models.episode import Episode` before `core/models/__init__.py` has run, `Base` may not have processed `Episode`'s relationships yet. The package import guarantees `__init__.py` runs first.

**The exact `core/models/__init__.py` import order (derived from FK graph):**

```python
# core/models/__init__.py
"""SQLAlchemy declarative base and model imports."""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


# Import order: leaf tables first, tables with FKs after their FK targets
# FK graph (derived from direct source analysis 2026-02-21):
#   users         → no FKs (leaf)
#   camera_module → no FKs (leaf)
#   invitation    → users.id
#   password_reset → users.id
#   sessions      → users.id
#   station       → users.id (approved_by_id); station_events → stations.id
#   task          → models.id (task.model_id); model → users.id
#   vocabulary    → users.id; task_vocabulary → tasks.id + vocabularies.id
#   collection    → tasks.id, users.id, stations.id
#   episode       → task_collections.id, stations.id, users.id
#   trial         → task_collections.id, episodes.id, stations.id, users.id, models.id
#   upload        → episodes.id, stations.id; qc_result → episodes.id, users.id
#   collection_operator → task_collections.id, users.id
#   task_dataset  → tasks.id
#   saved_robot_config → users.id
#   config_change → users.id
#   shift         → users.id
#   qc_assignment → task_collections.id, qc_results.id, users.id
#   annotation    → episodes.id, vocabularies.id, users.id
#   annotation_assignment → episodes.id, tasks.id, users.id
#   ensemble_run  → episodes.id, users.id

from core.models.user import User, Session  # noqa: E402, F401
from core.models.invitation import Invitation  # noqa: E402, F401
from core.models.password_reset import PasswordReset  # noqa: E402, F401
from core.models.station import Station, StationEvent  # noqa: E402, F401
from core.models.task import Task, Model  # noqa: E402, F401
from core.models.collection import TaskCollection  # noqa: E402, F401
from core.models.episode import Episode  # noqa: E402, F401
from core.models.trial import Trial  # noqa: E402, F401
from core.models.upload import DatasetUpload, QcResult  # noqa: E402, F401
from core.models.collection_operator import CollectionOperator  # noqa: E402, F401
from core.models.task_dataset import TaskDataset  # noqa: E402, F401
from core.models.camera_module import CameraModule  # noqa: E402, F401
from core.models.saved_robot_config import SavedRobotConfig  # noqa: E402, F401
from core.models.config_change import ConfigChange  # noqa: E402, F401
from core.models.shift import OperatorShift  # noqa: E402, F401
from core.models.qc_assignment import QcAssignment  # noqa: E402, F401
from core.models.vocabulary import Vocabulary, TaskVocabulary  # noqa: E402, F401
from core.models.annotation import Annotation  # noqa: E402, F401
from core.models.annotation_assignment import AnnotationAssignment  # noqa: E402, F401
from core.models.ensemble_run import EnsembleRun  # noqa: E402, F401
```

This is exactly the existing `api/models/__init__.py` order with `api.models` replaced by `core.models`. The existing order is already FK-correct.

### Pattern 2: Alembic `env.py` Update (MUST BE FIRST STEP)

**What:** Update the single import in `env.py` from `api.models` to `core.models`. This is the gate criterion for all subsequent work.

**Step sequence:**
1. Update `env.py` import
2. Update `alembic.ini` `script_location`
3. Run `alembic revision --autogenerate -m "verify-registry"` — must produce empty body
4. Delete the generated verify file (it served only as confirmation)
5. Proceed to model file moves

**Existing `env.py` (confirmed from source):**
```python
# BEFORE (api/migrations/env.py)
from api.config import settings
from api.models import Base
```

**After update:**
```python
# AFTER (core/migrations/env.py, or api/migrations/env.py if keeping in place)
from core.config import settings   # update after config.py is moved
from core.models import Base       # THIS IS THE CRITICAL CHANGE
```

**`alembic.ini` update:**
```ini
# BEFORE
script_location = backend/api/migrations

# AFTER (if moving migrations to core/)
script_location = backend/api/core/migrations
```

**Alembic is run from:** `teleop-manager/` project root using `uv run --project api alembic -c api/alembic.ini`. The `script_location` path is relative to where `alembic.ini` lives (the `api/` directory when run with `-c api/alembic.ini` from project root). Adjust path accordingly.

### Pattern 3: `core/s3.py` — Factory Function Extraction

**What:** Extract S3 client creation out of `api/config.py` into a dedicated `core/s3.py`. The config functions `get_s3_config()` and `get_s3_presign_config()` currently return dicts; `core/s3.py` wraps these as factory functions.

**Why:** CORE-05 requires `from core.s3 import get_s3_client` to resolve. Currently S3 client creation is inline in routers (`boto3.client("s3", **get_s3_config())`). The `core/s3.py` module encapsulates this.

**Pattern:**
```python
# core/s3.py
import boto3
from core.config import get_s3_config, get_s3_presign_config


def get_s3_client():
    """Return a boto3 S3 client for internal MinIO/S3 access."""
    return boto3.client("s3", **get_s3_config())


def get_s3_presign_client():
    """Return a boto3 S3 client configured for presigned URL generation."""
    return boto3.client("s3", **get_s3_presign_config())
```

This is a thin wrapper — no logic, no caching (boto3 clients are cheap to create). Routers/features call `get_s3_client()` at call time, not at import time.

### Pattern 4: `core/state_machines.py` — Direct Move

**What:** `api/services/state_machines.py` moves to `core/state_machines.py` unchanged. Six state machine dicts + `validate_transition()`.

**State machines confirmed (from source):**
- `COLLECTION_TRANSITIONS` — draft → assigned → in_progress → paused/completed/cancelled
- `EPISODE_TRANSITIONS` — recording → finalizing → completed/discarded/flagged
- `UPLOAD_TRANSITIONS` — pending → uploading → completed/failed/verified
- `QC_TRANSITIONS` — pending → needs_review/flagged/discarded → approved/rejected
- `ANNOTATION_TRANSITIONS` — draft → submitted → verified/rejected/exported
- `ASSIGNMENT_TRANSITIONS` — assigned → in_progress → submitted → verified/rejected

**Requirement:** `from core.state_machines import EpisodeState, StationState` per the phase success criterion. However, the current `state_machines.py` does NOT define `EpisodeState` or `StationState` as named exports — it defines `EPISODE_TRANSITIONS` and `COLLECTION_TRANSITIONS` as dicts. The success criterion names may refer to string state values or enum aliases, not actual Python classes. **Planner must clarify:** does CORE-06 require converting transition dicts to formal `Enum` classes (e.g., `class EpisodeState(str, Enum): recording = "recording"`), or is the success criterion's mention of `EpisodeState` / `StationState` a documentation error that should be `EPISODE_TRANSITIONS` / `COLLECTION_TRANSITIONS`? The research recommendation is to add `Enum` aliases alongside the dicts (zero behavior change, enables import by the exact names stated in the criterion).

**Recommended approach for CORE-06 compliance:**
```python
# core/state_machines.py
from enum import Enum

class EpisodeState(str, Enum):
    recording = "recording"
    finalizing = "finalizing"
    completed = "completed"
    discarded = "discarded"
    flagged = "flagged"

class StationState(str, Enum):
    # Station approval states (from Station model confirmed)
    pending = "pending"
    approved = "approved"
    rejected = "rejected"

# Retain existing dicts unchanged for backward compat
EPISODE_TRANSITIONS: dict[str, list[str]] = { ... }
# ... remaining dicts ...
```

### Anti-Patterns to Avoid

- **Importing `Base` from two places:** Never `from api.models import Base` and `from core.models import Base` in the same process. After the move, `api.models` must not redefine `Base` — either make `api/models/__init__.py` re-export from `core.models`, or leave it empty.
- **Moving model files before `env.py` is updated:** Running autogenerate after models move but before `env.py` points to `core.models` will generate DROP TABLE statements.
- **Creating `core/database.py` with a new `create_async_engine()` call:** `core/database.py` is a direct move of `api/database.py`. The engine configuration (pool_size=10, max_overflow=20, pool_pre_ping=True, pool_recycle=3600) must be preserved exactly.
- **Moving `alembic.ini` to `core/`:** Keep `alembic.ini` at `api/` root. Only update `script_location` inside it. Moving `alembic.ini` changes the working directory context for path resolution.

---

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Import ordering for SQLAlchemy models | Custom registry or lazy-load mechanism | FK-ordered eager imports in `__init__.py` | SQLAlchemy's `DeclarativeBase` handles mapper init automatically when all subclasses are imported before any query runs |
| JWT decode | Custom token parsing | `jose.jwt.decode()` (already in `auth_service.py`) | Handles expiry, algorithm verification, error cases |
| Password hashing | Custom bcrypt wrapper | `bcrypt.hashpw/checkpw` via passlib (already in `auth_service.py`) | Salt generation, timing-safe comparison handled |
| Ed25519 verification | Custom signature logic | `nacl.signing.VerifyKey` (already in `crypto.py`) | Constant-time comparison, proper exception handling |
| S3 client configuration | Custom boto3 wrapper class | Simple factory functions in `core/s3.py` | boto3 clients are stateless config containers; factory functions are sufficient |
| State machine enforcement | Custom state graph library | Plain dicts + `validate_transition()` (already in `state_machines.py`) | The existing implementation is correct and complete for this use case |

**Key insight:** Phase 1 is a move-not-build phase. Every problem this phase solves already has a correct solution in the existing codebase. The only new file that requires original code is `core/s3.py` (a 10-line wrapper), and optionally the `Enum` aliases in `core/state_machines.py`.

---

## Common Pitfalls

### Pitfall 1: Alembic Autogenerate Generates DROP TABLE Statements
**What goes wrong:** Running `alembic revision --autogenerate` after moving model files but before `env.py` is updated produces a migration that drops all 25 tables.
**Why it happens:** `env.py` still imports from `api.models`; if Python's module cache has `api.models.Base` from the old location while the models are now in `core/models/`, the metadata seen by Alembic may be empty or stale.
**How to avoid:** Update `env.py` first (before moving any model file). Verify autogenerate produces empty migration. Only then move model files.
**Warning signs:** Generated migration file contains `op.drop_table(...)` or `op.drop_index(...)` calls.

### Pitfall 2: `len(Base.metadata.tables) == 20` Test Will Fail
**What goes wrong:** The phase success criterion states `len(Base.metadata.tables) == 20` but the actual table count is 25. A test asserting `== 20` will always fail.
**Why it happens:** Requirements counted import lines (20), not model classes (25).
**How to avoid:** Write the verification test fixture with `== 25`, not `== 20`.
**Warning signs:** Test passes when checking `len(Base.metadata.tables) >= 20` but fails on `== 20`; individual table listing shows 25 entries.

### Pitfall 3: `auth_middleware.py` Imports Break Chain
**What goes wrong:** `api/middleware/auth.py` imports from `api.database` and `api.services.auth_service`. When moved to `core/auth_middleware.py`, it must import from `core.database` and `core.auth_middleware` implies `core.features.auth` (or `core.auth_service` if Phase 1 keeps it flat).
**Why it happens:** The auth middleware's dependency chain is: `get_current_user` → `decode_access_token` (from `auth_service.py`) → `jwt.decode`. `decode_access_token` is NOT being moved to `core/` in Phase 1 (it belongs in `core/features/auth.py` in Phase 3). During Phase 1, either (a) move the relevant decode function into `core/auth_middleware.py` directly, or (b) create a minimal `core/auth.py` stub with `decode_access_token`.
**How to avoid:** During Phase 1, inline `decode_access_token` into `core/auth_middleware.py` or copy it to a sibling `core/_auth_helpers.py`. Do not leave a dangling import to `api.services.auth_service`.
**Warning signs:** `ImportError: cannot import name 'decode_access_token' from 'core.auth_middleware'` during import.

### Pitfall 4: `station_auth.py` Imports `api.models.station`
**What goes wrong:** `api/middleware/station_auth.py` imports `from api.models.station import Station`. After model files move to `core/models/`, this import path breaks.
**Why it happens:** Both `station_auth.py` and the model files are being moved in Phase 1, but if `station_auth.py` is moved before the model is moved, it imports from the old path. Or if moved after the model, the import still references `api.models.station` until updated.
**How to avoid:** Move model files first (after Alembic is confirmed), then move infrastructure files, updating imports as you go. Each move = update all internal imports within that file.
**Warning signs:** `ModuleNotFoundError: No module named 'api.models.station'`.

### Pitfall 5: `Episode` Partial Unique Index Lost During Move
**What goes wrong:** `episode.py` has `__table_args__` with a partial unique index (`postgresql_where=text("status != 'discarded'")`). If the file is copy-pasted and `__table_args__` is accidentally omitted, Alembic autogenerate will produce a migration that drops and recreates this index.
**Why it happens:** `__table_args__` appears at the bottom of model class definitions and is easy to miss during copy-paste.
**How to avoid:** After moving each model file, run `alembic revision --autogenerate -m "post-move-{model}"` and verify empty output. For `episode.py` specifically, also verify `uq_episodes_collection_index_station` index in the autogenerate diff is absent.
**Warning signs:** Autogenerate migration contains `op.drop_index('uq_episodes_collection_index_station')` or `op.create_index('uq_episodes_collection_index_station', ...)`.

### Pitfall 6: `EpisodeState` / `StationState` Import Fails
**What goes wrong:** The success criterion requires `from core.state_machines import EpisodeState, StationState`. The existing `state_machines.py` has no classes named `EpisodeState` or `StationState` — only dict variables.
**Why it happens:** The success criterion was written assuming enum classes, but the existing code uses plain dicts.
**How to avoid:** Add `class EpisodeState(str, Enum)` and `class StationState(str, Enum)` to `core/state_machines.py` alongside the existing dicts. The dicts remain unchanged; the enums are additive.
**Warning signs:** `ImportError: cannot import name 'EpisodeState' from 'core.state_machines'`.

---

## Code Examples

### `core/database.py` (direct move of `api/database.py`)
```python
# core/database.py
"""Async SQLAlchemy engine, session factory, and FastAPI dependency."""
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from core.config import settings  # updated import

engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
    pool_recycle=3600,
)
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session
```

### `core/config.py` (direct move of `api/config.py`)
```python
# core/config.py
"""Application configuration via pydantic-settings."""
import os

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/teleop"
    test_database_url: str = "sqlite+aiosqlite:///./test.db"
    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:1420"]
    debug: bool = True
    rate_limit_enabled: bool = True
    resend_api_key: str = ""
    app_url: str = "http://localhost:3000"
    invite_token_expire_hours: int = 72
    reset_token_expire_hours: int = 24
    model_config = {"env_prefix": "TELEOP_", "env_file": ".env", "extra": "ignore"}


settings = Settings()


def get_s3_config() -> dict:
    return {
        "endpoint_url": os.environ.get("MINIO_INTERNAL_ENDPOINT", os.environ.get("MINIO_ENDPOINT", "http://localhost:9000")),
        "aws_access_key_id": os.environ.get("MINIO_ACCESS_KEY", "teleop-admin"),
        "aws_secret_access_key": os.environ.get("MINIO_SECRET_KEY", "changeme-in-production"),
        "region_name": os.environ.get("MINIO_REGION", "us-east-1"),
    }


def get_s3_presign_config() -> dict:
    return {
        "endpoint_url": os.environ.get("MINIO_EXTERNAL_ENDPOINT", os.environ.get("MINIO_ENDPOINT", "http://localhost:9000")),
        "aws_access_key_id": os.environ.get("MINIO_ACCESS_KEY", "teleop-admin"),
        "aws_secret_access_key": os.environ.get("MINIO_SECRET_KEY", "changeme-in-production"),
        "region_name": os.environ.get("MINIO_REGION", "us-east-1"),
    }


MINIO_BUCKET = os.environ.get("MINIO_BUCKET", "teleop-staging")
```

### `core/s3.py` (new file, thin wrapper)
```python
# core/s3.py
"""Shared S3/MinIO client factory functions."""
import boto3

from core.config import get_s3_config, get_s3_presign_config


def get_s3_client():
    """Return a boto3 S3 client for internal MinIO/S3 access."""
    return boto3.client("s3", **get_s3_config())


def get_s3_presign_client():
    """Return a boto3 S3 client configured for presigned URL generation."""
    return boto3.client("s3", **get_s3_presign_config())
```

### `core/auth_middleware.py` (move of `api/middleware/auth.py`, inline `decode_access_token`)
```python
# core/auth_middleware.py
"""Auth middleware: get_current_user and require_role dependencies."""
import hmac
import os
from collections.abc import Callable

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.database import get_db
from core.models.user import User  # OK: direct model import within core package

_bearer_scheme = HTTPBearer()


def decode_access_token(token: str) -> dict | None:
    """Inlined from auth_service.py for Phase 1. Will be refactored in Phase 3."""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        return payload
    except JWTError:
        return None


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    token = credentials.credentials
    payload = decode_access_token(token)
    if payload is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload")
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    return user


async def require_worker_secret(
    x_worker_secret: str = Header(..., alias="X-Worker-Secret"),
) -> None:
    expected = os.environ.get("WORKER_API_SECRET", "")
    if not expected:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Worker auth not configured")
    if not hmac.compare_digest(x_worker_secret, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid worker secret")


def require_role(*roles: str) -> Callable:
    async def _check_role(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' not authorized. Required: {roles}",
            )
        return user
    return _check_role
```

### Test Fixture: Verify Model Registry
```python
# Verification test (to be added to conftest or a dedicated test_core_models.py)
import pytest
from core.models import Base

def test_model_registry_complete():
    """Verify all 25 model classes are registered with Base.metadata."""
    # NOTE: The phase requirement says 20, but actual count is 25 (25 tables from 20 model files)
    assert len(Base.metadata.tables) == 25, (
        f"Expected 25 tables, got {len(Base.metadata.tables)}. "
        f"Tables: {sorted(Base.metadata.tables.keys())}"
    )

def test_all_core_imports_resolve():
    """Verify all required core.* imports resolve without error."""
    from core.models import User, Station, Episode  # spot-check
    from core.database import get_db
    from core.auth_middleware import get_current_user
    from core.s3 import get_s3_client
    from core.config import settings
    from core.state_machines import EpisodeState, StationState
    assert True  # If imports pass, test passes
```

### `alembic.ini` Update (script_location only)
```ini
# api/alembic.ini — only this line changes
[alembic]
script_location = backend/api/core/migrations   # was: backend/api/migrations
sqlalchemy.url = postgresql+asyncpg://postgres:postgres@localhost:5432/teleop
```

### `core/migrations/env.py` (updated imports only)
```python
# core/migrations/env.py — only the import lines change
from core.config import settings   # was: from api.config import settings
from core.models import Base       # was: from api.models import Base
# ... rest of env.py is identical ...
```

---

## State of the Art

| Old Approach | Current Approach | Notes |
|--------------|------------------|-------|
| `api/models/__init__.py` as model registry | `core/models/__init__.py` as model registry | Same pattern, new package path |
| `from sqlalchemy.orm import declarative_base` | `from sqlalchemy.orm import DeclarativeBase` (class-based) | SQLAlchemy 2.0 style — already used in codebase |
| Per-router `Base.metadata.create_all()` | Alembic-managed schema | Already in place; Phase 1 just relocates it |

**No deprecated patterns in use.** The existing codebase already uses SQLAlchemy 2.0 async, pydantic-settings v2, and FastAPI lifespan. No migration from deprecated APIs is required.

---

## Open Questions

1. **Table count discrepancy in success criteria**
   - What we know: The phase goal says `len(Base.metadata.tables) == 20`. The actual codebase has 25 tables from 25 model classes across 20 model files.
   - What's unclear: Whether the success criterion should be 20 (model files) or 25 (actual tables).
   - Recommendation: Use 25. The purpose of the criterion is to verify no models were lost during the move. 25 is the correct sentinel value. The planner should update the criterion to 25.

2. **`EpisodeState` / `StationState` class requirement**
   - What we know: `from core.state_machines import EpisodeState, StationState` is in the success criteria. The existing `state_machines.py` has no such classes — only dict variables.
   - What's unclear: Whether enum classes should be added, or if this is a documentation error.
   - Recommendation: Add `str, Enum` aliases alongside the existing dicts. This satisfies the import requirement, enables type checking, adds zero behavioral change, and preserves full backward compatibility with dict-based callers.

3. **Whether `core/` should be a sibling of `api/` or nested inside `api/`**
   - What we know: The `pyproject.toml` uses `packages.find.include = ["api*"]` which would not include a sibling `core/` package. Nesting `core/` inside `api/` makes it `api.core` module path.
   - What's unclear: Whether the target import path is `from core.xxx import` (sibling) or `from api.core.xxx import` (nested).
   - Recommendation: The success criteria use `from core.models import ...` (bare `core`, not `api.core`). Therefore `core/` must be a sibling of `api/`, at `teleop-manager/backend/api/core/`... but wait — if it's inside the `api/` directory, the module path would be `api.core`. Alternatively, `core/` can live at `teleop-manager/backend/core/` as a peer to `api/`. The `pyproject.toml` would need updating to include `core*` packages. **This open question must be resolved before creating any files.** The planner should pick: (a) `core/` at `backend/core/` with updated `pyproject.toml`, or (b) restructure to a flat layout.

4. **`decode_access_token` placement in Phase 1**
   - What we know: `core/auth_middleware.py` needs `decode_access_token`. That function lives in `api/services/auth_service.py` which is NOT moved in Phase 1.
   - What's unclear: Whether to (a) inline the function in `core/auth_middleware.py`, (b) move only `decode_access_token` into a `core/_auth_helpers.py`, or (c) create a partial `core/features/auth.py` in Phase 1.
   - Recommendation: Inline in `core/auth_middleware.py` for Phase 1. Phase 3 will extract it properly to `core/features/auth.py`. The inline version is 6 lines and avoids premature Phase 3 work.

---

## Sources

### Primary (HIGH confidence)
- Direct file inspection: `teleop-manager/backend/api/models/__init__.py` — 20 import lines, 25 model classes confirmed
- Direct file inspection: `teleop-manager/backend/api/migrations/env.py` — current Alembic env.py structure confirmed
- Direct file inspection: `teleop-manager/backend/api/database.py` — engine configuration confirmed
- Direct file inspection: `teleop-manager/backend/api/config.py` — Settings class, S3 config functions confirmed
- Direct file inspection: `teleop-manager/backend/api/middleware/auth.py` — dependency chain confirmed
- Direct file inspection: `teleop-manager/backend/api/middleware/station_auth.py` — function signatures confirmed
- Direct file inspection: `teleop-manager/backend/api/services/state_machines.py` — 6 dicts + `validate_transition()` confirmed
- Direct file inspection: `teleop-manager/backend/api/services/crypto.py` — `verify_ed25519_signature()` confirmed
- Direct file inspection: `teleop-manager/backend/api/services/auth_service.py` — `decode_access_token()` confirmed
- Direct file inspection: `teleop-manager/backend/api/dev.sh` line 289 — Alembic invocation: `uv run --project $API_DIR alembic -c api/alembic.ini` from project root
- Direct file inspection: `teleop-manager/backend/api/alembic.ini` — `script_location = backend/api/migrations` confirmed
- Direct grep: 25 `__tablename__` definitions confirmed (not 20)
- `.venv` inspection: FastAPI 0.128.5, SQLAlchemy 2.0.46, pydantic-settings 2.12.0, Alembic 1.18.3 confirmed
- `.planning/research/PITFALLS.md` — Pitfalls 1, 3, 8 directly apply to Phase 1
- `.planning/research/ARCHITECTURE.md` — Build order, component boundaries, migration source map

### Secondary (MEDIUM confidence)
- `.planning/research/SUMMARY.md` — Stack recommendations cross-referenced with direct venv inspection
- SQLAlchemy 2.0 docs: `DeclarativeBase` class-based API — https://docs.sqlalchemy.org/en/20/orm/declarative_tables.html
- Alembic docs: `target_metadata` autogenerate — https://alembic.sqlalchemy.org/en/latest/autogenerate.html

---

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH — all versions sourced from `.venv` dist-info and `pyproject.toml`
- Architecture: HIGH — all patterns derived from direct source file analysis, not inferred
- Pitfalls: HIGH — Pitfall 1 (circular imports) and Pitfall 3 (Alembic destructive migration) sourced from existing PITFALLS.md which was derived from direct codebase analysis; Pitfalls 2, 4, 5, 6 derived from direct source inspection in this research session

**Research date:** 2026-02-21
**Valid until:** 2026-03-21 (stable stack, low churn domain)

**Key flags for planner:**
- Table count is 25, not 20 — update success criterion
- `EpisodeState`/`StationState` enums do not exist yet — must be created
- `decode_access_token` placement must be decided (see Open Question 4)
- `core/` package location must be resolved (see Open Question 3)
- Alembic `env.py` update is the mandatory first step — all other tasks depend on it succeeding
