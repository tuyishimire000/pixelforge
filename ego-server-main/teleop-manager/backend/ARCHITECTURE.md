# Backend Architecture Guide

This document defines the architectural philosophy, layer boundaries, and coding conventions for the teleop-manager backend. Every agent or developer contributing code must follow these rules. When in doubt, read the existing code in the layer you are modifying -- the patterns are consistent and intentional.

---

## 1. The Fundamental Idea

The backend is organized as a **layered, domain-driven monolith** designed to split into independent services later. Code is separated by *what it knows about*, not by technical concern. A database model, its repository, its schema, and its lifecycle rules all live together in the same domain folder because they change for the same reasons.

The layering enforces a strict **dependency direction**:

```
gateway/          -- knows about services, composes them into one app
  |
services/         -- knows about core, orchestrates multi-domain workflows
  |
core/             -- knows about nothing above it, owns all domain logic
  |
  +-- domains/    -- bounded contexts (model + repo + schema + lifecycle)
  +-- rules/      -- pure functions: state machines, compatibility checks
  +-- events/     -- domain event types and in-process bus
  +-- workflows/  -- cross-domain orchestrations (aggregation, background tasks)
  +-- ensemble/   -- VLM annotation pipeline (adapters, consensus, narration)
  +-- infrastructure/  -- database engine, config, S3 clients
  +-- integrations/    -- external APIs (email, crypto verification)
  +-- middleware/      -- exception handlers, rate limiting
  +-- base/       -- BaseRepository and DeclarativeBase (circular-import-safe)

products/         -- future product boundaries (teleop-manager, station, facility)
```

**The rule is simple: arrows only point down.** A service never imports from another service. Core never imports from services or gateway. The `import-linter` tool in `pyproject.toml` enforces this at CI time.

---

## 2. Layer-by-Layer Reference

### 2.1 `core/base/` -- The Circular Import Firewall

**Why it exists:** SQLAlchemy's `DeclarativeBase` and the generic `BaseRepository` must be importable by every domain model and every domain repository. If these lived inside `core/models/` or `core/repository/`, importing them would trigger the barrel `__init__.py` files, which re-import all domains, causing circular imports.

**What lives here:**
- `model.py` -- one class: `Base(DeclarativeBase)`. Nothing else.
- `repository.py` -- one class: `BaseRepository[T]` with generic CRUD (get, list, create, update, delete).

**Rules:**
- Domain models import `from core.base.model import Base`.
- Domain repositories import `from core.base.repository import BaseRepository`.
- Everyone else imports from the barrels: `from core.models import Base` or `from core.repository import EpisodeRepo`.
- Never add business logic here. This is pure infrastructure.

### 2.2 `core/domains/{name}/` -- Bounded Contexts

Each domain is a self-contained folder with up to five files:

| File | Purpose | Required? |
|------|---------|-----------|
| `model.py` | SQLAlchemy ORM class | Yes |
| `repository.py` | Extends `BaseRepository[T]` with domain-specific queries | Yes |
| `schema.py` | Pydantic request/response models | Yes |
| `lifecycle.py` | Complex state transitions, cross-domain cascades | Only when needed |
| `auth.py` / `middleware.py` | Auth primitives or dependency injection | Only for `user` domain |

**How to create a new domain:**

```python
# core/domains/widget/model.py
import uuid
from sqlalchemy import String, Integer, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column
from core.base.model import Base

class Widget(Base):
    __tablename__ = "widgets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("tasks.id"), nullable=False)
    # ... columns
```

```python
# core/domains/widget/repository.py
from core.base.repository import BaseRepository
from core.domains.widget.model import Widget

class WidgetRepo(BaseRepository[Widget]):
    model = Widget

    @classmethod
    async def list_by_task(cls, db, task_id: str):
        result = await db.execute(
            select(Widget).where(Widget.task_id == task_id)
        )
        return result.scalars().all()
```

```python
# core/domains/widget/schema.py
from pydantic import BaseModel

class WidgetCreate(BaseModel):
    name: str
    task_id: str

class WidgetResponse(BaseModel):
    id: str
    name: str
    task_id: str
    model_config = {"from_attributes": True}
```

Then register it in the barrels:
1. Add `from core.domains.widget.model import Widget` to `core/models/__init__.py` (respecting FK ordering).
2. Add `from core.domains.widget.repository import WidgetRepo` to `core/repository/__init__.py`.

**Lifecycle files** are only needed when a state change in one domain triggers side effects in another. Example: completing an episode triggers QC creation, collection counter sync, and potential collection auto-completion. This logic lives in `core/domains/episode/lifecycle.py`, not in the episodes service route.

### 2.3 `core/models/__init__.py` -- The Model Barrel

This file re-exports `Base` and every ORM model class. It serves two purposes:

1. **Single import point:** All code outside domain folders imports models from here: `from core.models import Episode, User, Base`.
2. **FK-ordered initialization:** Models are imported in foreign-key dependency order (leaf tables first, tables with FKs after their targets). This prevents SQLAlchemy mapper race conditions.

**Rules:**
- Never import a model directly from `core.domains.{name}.model` outside of that domain's own files (repo, schema, lifecycle). Always go through `core.models`.
- When adding a model, insert its import line after all of its FK target models are already imported.

### 2.4 `core/repository/__init__.py` -- The Repository Barrel

Re-exports all `*Repo` classes. Single import point: `from core.repository import WidgetRepo, EpisodeRepo`.

### 2.5 `core/rules/` -- Pure Business Rules

Stateless, framework-independent functions. No database access, no I/O, no imports from services.

- **`state_machines.py`**: Transition dictionaries (`EPISODE_TRANSITIONS`, `COLLECTION_TRANSITIONS`, etc.) and the `validate_transition()` function. Every state change in the system must pass through `validate_transition` before mutating the model.
- **`compatibility.py`**: Hardware compatibility checking between task robot configs and station hardware configs.

**When to add code here:** When you have a pure function that answers a yes/no question about domain data. If it needs the database, it belongs in a repository or lifecycle file instead.

### 2.6 `core/events/` -- Domain Events

Decoupled notification system. A domain emits an event; other code reacts without the emitter knowing who listens.

- **`types.py`**: Frozen dataclasses inheriting from `DomainEvent`. Each event carries the minimum data needed (IDs, not full objects).
- **`bus.py`**: In-process async `EventBus` singleton. Handlers are awaited sequentially; a failing handler logs but does not block others.

```python
# Emitting:
from core.events.bus import event_bus
from core.events.types import EpisodeCompleted
await event_bus.emit(EpisodeCompleted(episode_id=ep.id, collection_id=ep.collection_id))

# Subscribing:
event_bus.subscribe(EpisodeCompleted, my_handler)
```

This is a stepping-stone toward Redis Streams. The API surface will not change when we switch.

### 2.7 `core/workflows/` -- Cross-Domain Orchestrations

Long-running or multi-step operations that span domains but are not triggered by a single HTTP request.

- **`dataset_aggregation.py`**: Aggregates S3 datasets across episodes.
- **`tasks.py`**: Background task definitions for the taskiq queue.

**When to add code here:** When the operation is domain-agnostic, touches 3+ repositories, and might run asynchronously or in the background. If it is triggered by a specific HTTP endpoint and touches only 1-2 domains, it belongs in a service's `workflows.py` instead.

### 2.8 `core/ensemble/` -- VLM Annotation Pipeline

Self-contained subsystem for multi-model video annotation.

```
ensemble/
  adapters/         -- LLM API wrappers (claude, gemini, gpt4o) + registry
  pipeline.py       -- orchestrates the full annotation flow
  broker.py         -- taskiq + Redis async task execution
  consensus.py      -- majority vote across adapter outputs
  cost.py           -- per-adapter cost tracking
  frame_sampler.py  -- key frame extraction
  narration.py      -- episode summary generation
  proprioception.py -- arm/gripper kinematics extraction
  prompt_builder.py -- prompt template assembly
  embedding.py      -- sentence-transformer embeddings
  boundary.py       -- action change point detection
  schemas.py        -- pipeline-internal Pydantic models
```

**Rules:**
- Adapters are lazy-imported (loaded only when called) to avoid cold-start issues and missing API key errors during import.
- The registry returns only adapters whose API keys are configured.
- Pipeline requires 3+ adapters for consensus; fewer returns an error to the caller.

### 2.9 `core/infrastructure/` -- Technical Foundation

- **`config.py`**: `pydantic-settings` `Settings` class. All config via `TELEOP_` env vars. S3/MinIO config via `MINIO_*` env vars (shared with Docker Compose).
- **`database.py`**: Async SQLAlchemy engine factory with connection pooling. Exposes `get_db` (FastAPI `Depends` for session injection).
- **`s3.py`**: boto3 client factories. Separate `get_s3_config()` (internal ops) and `get_s3_presign_config()` (client-facing URLs) for split-plane deployments.

### 2.10 `core/integrations/` -- External Service Adapters

Wrappers around third-party APIs:
- **`email.py`**: HTML email sending via Resend API (invitations, password resets).
- **`crypto.py`**: Ed25519 signature verification via PyNaCl (station TOFU registration).

**When to add code here:** When integrating a new external service (Slack notifications, monitoring webhooks, etc.). Keep the wrapper thin and mockable.

### 2.11 `core/middleware/` -- HTTP Cross-Cutting Concerns

- **`exception_handlers.py`**: Maps `DomainError` subclasses to HTTP status codes (404, 409, 403, 422). Global catch-all sanitizes errors in production mode.
- **`rate_limit.py`**: slowapi `Limiter` instances (IP-based and station-ID-based).

### 2.12 `core/exceptions.py` -- Domain Error Hierarchy

```
DomainError (base)
  +-- NotFoundError     -> 404
  +-- ConflictError     -> 409
  +-- PermissionError   -> 403
  +-- ValidationError   -> 422
```

**Rules:**
- Lifecycle and workflow functions raise `DomainError` subclasses, never `HTTPException`.
- Only routes translate domain errors to HTTP responses (automatically via middleware, or manually via try/except + `HTTPException`).
- The `code` field carries machine-readable error codes (`"EPISODE_NOT_FOUND"`, `"CONFLICT"`).

---

## 3. The Services Layer

### 3.1 Structure

Each of the 17 services follows the same four-file pattern:

```
services/{name}/
  app.py                -- FastAPI sub-application (health endpoint, exception handlers)
  routes.py             -- APIRouter with HTTP endpoints
  workflows.py          -- multi-domain business logic (optional, only when needed)
  schema_{name}.py      -- service-specific Pydantic schemas (optional, extends domain schemas)
```

**Current services:** auth, users, invitations, stations, tasks, collections, episodes, trials, uploads, sync, qc, annotations, assignments, ensemble, vocabularies, hardware, dashboard.

### 3.2 What Goes Where

**`routes.py`** -- HTTP interface only:
- Endpoint definitions with FastAPI decorators
- Request validation via Pydantic (type annotations on parameters)
- Dependency injection: `db: AsyncSession = Depends(get_db)`, `user: User = Depends(get_current_user)`
- Role checking: `_: None = Depends(require_role("manager"))`
- Calls repositories for simple CRUD, or workflows for complex operations
- Owns the `await db.commit()` call -- this is where transactions end
- Translates domain errors to HTTP responses

```python
@router.post("/", status_code=201)
async def create_widget(
    body: WidgetCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    widget = await WidgetRepo.create(db, **body.model_dump())
    await db.commit()
    return widget
```

**`workflows.py`** -- multi-domain orchestration:
- Called by routes when the operation touches 2+ domains
- Accepts `AsyncSession` as first parameter (never creates its own)
- Calls repositories and lifecycle functions
- May validate state machine transitions
- Never calls `db.commit()` -- the route does that
- Never raises `HTTPException` -- raises `DomainError` subclasses or `ValueError`

```python
async def complete_collection_with_cascade(db: AsyncSession, collection: TaskCollection):
    validate_transition(collection.status, "completed", COLLECTION_TRANSITIONS)
    collection.status = "completed"
    await db.flush()
    await trigger_collection_qc(db, collection.id)
    # caller (route) commits
```

**`app.py`** -- boilerplate, always the same shape:
```python
from fastapi import FastAPI
from core.middleware.exception_handlers import register_domain_handlers
from services.{name}.routes import router

app = FastAPI()
register_domain_handlers(app)

@app.get("/health")
async def health():
    return {"status": "ok"}

app.include_router(router)
```

### 3.3 The Independence Rule

**Services never import from other services.** This is the most important structural rule. It is enforced by `import-linter` in `pyproject.toml`.

If service A needs data that service B also uses, both import from `core/`. If you find yourself wanting to import from another service, you need one of:
1. A shared repository method in `core/domains/`
2. A shared workflow in `core/workflows/`
3. A domain event (service A emits, service B subscribes)

---

## 4. The Gateway

`gateway/main.py` is the single entry point. It composes all 17 service routers behind one FastAPI app:

```python
SERVICE_REGISTRY = [
    ("auth",        "/api/v1/auth",           auth_router),
    ("episodes",    "/api/v1/episodes",       episodes_router),
    # ... all 17+ services
]
```

It also wires up:
- Exception handlers (domain errors + global catch-all)
- Rate limiting (slowapi)
- CORS middleware
- Taskiq broker lifespan (startup/shutdown)
- Aggregated `/health` endpoint

**Rules:**
- Gateway code is pure composition. No business logic.
- When adding a new service, add its router import and a `SERVICE_REGISTRY` entry.
- Product routers (see below) get their own prefix: `/api/teleop-manager/v1/`, `/api/station/v1/`.

---

## 5. The Products Layer

`products/` prepares for splitting the monolith into independently deployable products. Each product aggregates service routers under a product-specific API prefix.

```
products/
  teleop_manager/
    routes.py          -- /api/teleop-manager/v1/*
  station/
    routes.py          -- /api/station/v1/*
    dora/              -- Dora dataflow operators (camera, robot, teleop control)
  facility_manager/
    worker/            -- background worker for multi-facility deployments
```

**Rules:**
- Product code never contains business logic. It only mounts service routers.
- Product-specific hardware code (Dora operators, robot interfaces) lives under the product that owns the hardware.
- The current gateway mounts both the legacy `/api/v1/*` prefixes and the new product prefixes. The legacy prefixes will be deprecated once the frontend migrates.

---

## 6. Transaction Ownership

This is a critical convention that prevents data corruption:

1. **Repositories FLUSH only, never COMMIT.** `BaseRepository.create()`, `.update()`, `.delete()` all call `await db.flush()`. This writes changes to the database transaction buffer but does not make them permanent.

2. **Routes own the COMMIT.** After all repository calls and lifecycle hooks have run, the route calls `await db.commit()`. If any step fails, the entire operation rolls back.

3. **Lifecycle and workflow functions never commit.** They flush intermediate state (so subsequent queries in the same transaction see updated data) but leave the final commit to the caller.

4. **Savepoints for race safety.** When creating records that might conflict (e.g., QC results with unique constraints on `episode_id`), use `async with db.begin_nested()` to isolate the insert. An `IntegrityError` rolls back only the savepoint, not the entire transaction.

```python
# In a route:
episode = await EpisodeRepo.update(db, episode_id, status="completed")  # flushes
await complete_episode(db, episode)  # lifecycle: may flush internally
await db.commit()  # makes everything permanent
```

---

## 7. State Machines

Every entity with a lifecycle (episodes, collections, uploads, QC results, annotations, assignments) has a transition dictionary in `core/rules/state_machines.py`:

```python
EPISODE_TRANSITIONS = {
    "recording":  ["finalizing", "discarded"],
    "finalizing": ["completed", "discarded"],
    "completed":  ["flagged", "discarded"],
    "discarded":  [],
    "flagged":    ["completed", "discarded"],
}
```

**Rules:**
- Before changing a status field, always call `validate_transition(current, target, TRANSITIONS)`.
- `validate_transition` raises `ValueError` on invalid transitions. Routes catch this and return 409 Conflict.
- Never bypass the state machine by setting `model.status = "completed"` directly without validation.
- If you add a new state or transition, update both the dictionary and the `Enum` class (if one exists).

---

## 8. Async-First, Thread-Aware

- All database operations use `AsyncSession` via SQLAlchemy's async engine.
- All HTTP endpoints are `async def`.
- All S3 operations use boto3 (synchronous) -- offload to `asyncio.to_thread()` when called from async context.
- The event bus is async (`await event_bus.emit(...)`).
- Background tasks run via taskiq + Redis (async workers).

---

## 9. How to Add a New Feature

### Adding a new entity (e.g., "Widget"):

1. **Domain files:** Create `core/domains/widget/model.py`, `repository.py`, `schema.py`.
2. **Register in barrels:** Add to `core/models/__init__.py` (FK-ordered) and `core/repository/__init__.py`.
3. **Migration:** `alembic revision --autogenerate -m "add widgets table"`.
4. **Service:** Create `services/widgets/app.py`, `routes.py`. Optionally `workflows.py` if multi-domain.
5. **Gateway:** Import the router in `gateway/main.py`, add to `SERVICE_REGISTRY`.
6. **Tests:** Add test file in `testing-new/api-tests/test_widgets.py`.

### Adding a new endpoint to an existing service:

1. Add the route function to `services/{name}/routes.py`.
2. If it needs multi-domain logic, add a function to `services/{name}/workflows.py`.
3. If it needs a new query, add a classmethod to the relevant repository in `core/domains/{name}/repository.py`.
4. Add tests.

### Adding a new lifecycle cascade:

1. Add the function to `core/domains/{name}/lifecycle.py`.
2. The function accepts `AsyncSession`, calls repositories, flushes but never commits.
3. Call it from the relevant route or workflow.

### Adding a cross-domain rule:

1. If it is a pure function (no I/O): add to `core/rules/`.
2. If it needs database access: add to `core/workflows/` or the relevant domain's lifecycle.
3. If it reacts to events: subscribe a handler in `core/events/`.

---

## 10. Import Rules Summary

| You are writing code in... | You may import from... | You must NOT import from... |
|---|---|---|
| `core/domains/{x}/model.py` | `core.base.model` | `core.models`, other domains |
| `core/domains/{x}/repository.py` | `core.base.repository`, `core.domains.{x}.model` | `core.repository`, other domains |
| `core/domains/{x}/lifecycle.py` | `core.repository`, `core.models`, `core.rules`, `core.infrastructure` | services, gateway |
| `core/rules/` | nothing (pure functions), or `core.domains.*.schema` for types | services, gateway, infrastructure |
| `core/workflows/` | `core.repository`, `core.models`, `core.integrations` | services, gateway |
| `services/{x}/routes.py` | `core.*` (any subpackage) | other services |
| `services/{x}/workflows.py` | `core.*` (any subpackage) | other services |
| `gateway/main.py` | `services.*.routes`, `core.middleware`, `core.exceptions` | `core.domains.*` directly |

**Lazy imports** are used when:
- Importing would cause a circular dependency (e.g., `lifecycle.py` importing from `core.rules.state_machines` inside a function)
- The import is expensive and only needed in rare code paths (e.g., VLM adapters)

---

## 11. Testing Conventions

```
testing-new/
  api-tests/           -- HTTP integration tests (hit real endpoints via httpx AsyncClient)
    conftest.py        -- DB setup, fixtures (seeded_users, episode_factory), safety mocks
    test_{service}.py  -- one file per service/feature
  dora-operator-tests/ -- unit tests for Dora dataflow operators (no hardware, no Dora runtime)
    conftest.py        -- sys.modules mocks for dora, cv2, realsense, i2rt
  seed/
    eval_templates.json -- evaluation criteria templates for task seeding
```

**Test rules:**
- Tests use SQLite (`:memory:`) via `test_database_url`, not production Postgres.
- All external services are mocked: email (Resend), S3 (boto3), VLM adapters, task queue.
- The `conftest.py` provides `client` (httpx AsyncClient with `follow_redirects=True`), `seeded_users` (admin/manager/operator with tokens), and factory fixtures.
- `patch()` string paths must target where the function is *used*, not where it is *defined*, unless it is a lazy import (then patch at the source module).

---

## 12. Key Anti-Patterns to Avoid

1. **Importing between services.** Never `from services.auth.routes import ...` in another service. Use core.
2. **Committing in repositories or workflows.** Only routes commit.
3. **Raising HTTPException in core code.** Raise DomainError subclasses. Let middleware or routes translate.
4. **Importing models from domain files outside the domain.** Use `from core.models import Episode`.
5. **Skipping state machine validation.** Always call `validate_transition()` before changing status fields.
6. **Adding business logic to gateway.** Gateway is pure composition.
7. **Creating God workflows.** If a workflow file grows past 200 lines, split by operation type.
8. **Direct ORM session calls in core.** Use repository methods. `db.execute(select(...))` belongs in repositories, not in lifecycle or workflow files.

## 13. Migration Safety (Expand-Contract)

Staging and production may run different code versions simultaneously during deploys.
All database migrations must be backward-compatible using the expand-contract pattern:

1. **Expand:** Add new columns as nullable or with a default. Never add `NOT NULL` without a default in the same migration.
2. **Deploy code:** Ship code that handles both the old and new schema (reads the new column if present, falls back gracefully).
3. **Contract:** In a separate, follow-up migration (after all instances run the new code), drop the old column or add constraints.

**Rules:**
- Never rename a column in one step. Add the new column, migrate data, update code, then drop the old column.
- Never drop a column that running code still references. Wait until the code deploy that removes all references is fully rolled out.
- Migrations run at deploy time (`start.sh api` runs `alembic upgrade head`). If a migration fails, the deploy fails — production stays on the old version.
- Test migrations against the staging Neon branch before promoting to production.
