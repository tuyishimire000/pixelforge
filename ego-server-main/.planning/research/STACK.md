# Technology Stack

**Project:** Verlet Teleop Backend — Modular Monolith Refactor
**Researched:** 2026-02-21
**Scope:** Additional libraries, patterns, and tooling needed on top of the validated existing stack to implement a modular monolith with pluggable FastAPI services, a core repository/feature layer, and gateway-based composition.

---

## Context: What Already Exists (Do Not Re-Research)

The following stack is validated and in production. Versions are from the actual installed venv (`.venv/lib/python3.14/site-packages/`) — some differ from what was originally stated:

| Library | Installed Version | Notes |
|---------|------------------|-------|
| FastAPI | 0.128.5 | Newer than stated 0.115.0 |
| Alembic | 1.18.3 | |
| asyncpg | 0.31.0 | |
| uvicorn | 0.40.0 | |
| taskiq | 0.12.1 | |
| taskiq-fastapi | 0.4.0 | |
| PyNaCl | 1.6.2 | ed25519 |
| python-jose | 3.5.0 | JWT |
| passlib | 1.7.4 | |
| bcrypt | 5.0.0 | |
| boto3 | 1.42.44 | S3/MinIO |
| resend | 2.21.0 | Email |
| tenacity | 9.1.4 | Retry logic |
| python-dotenv | 1.2.1 | Config loading |
| aiohttp | 3.13.3 | Async HTTP |
| httpx | 0.28.1 | HTTP client |
| anyio | 4.12.1 | Async primitives |

Confidence: HIGH — sourced from actual installed dist-info files in the project venv.

---

## Recommended Stack for the Refactor

### Service Composition and Gateway Pattern

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| FastAPI (existing) | 0.128.5 | Each service exposes a `FastAPI()` app; gateway mounts with `app.mount()` | Native ASGI sub-application mounting. No additional library needed. `app.mount("/auth", auth_service.app)` gives complete URL isolation per service. Already in the stack. |
| FastAPI `APIRouter` (existing) | — | Internal route grouping within each service | Every service's `routes.py` uses `APIRouter`; the service `app.py` creates a `FastAPI()` instance and calls `app.include_router()`. This is the established FastAPI pattern. |

**Decision:** Use FastAPI's built-in `app.mount()` for service composition in the gateway. No third-party plugin/composition framework is needed or warranted. The gateway `main.py` simply instantiates each service's `FastAPI()` app and mounts it at a prefix.

```python
# gateway/main.py
from fastapi import FastAPI
from services.auth.app import app as auth_app
from services.users.app import app as users_app
# ...

gateway = FastAPI(title="Verlet Teleop Gateway")
gateway.mount("/auth", auth_app)
gateway.mount("/users", users_app)
# ...
```

Confidence: HIGH — FastAPI `mount()` for sub-applications is documented official API.

---

### Dependency Injection — Use FastAPI's Built-In System

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| FastAPI `Depends` (existing) | — | Inject repositories, current user, DB session | FastAPI's `Depends()` is the idiomatic, zero-dependency way to do DI in this stack. Already used in the existing codebase for auth middleware. |

**Do NOT use:** `dependency-injector`, `lagom`, `python-inject`, or any IoC container framework. They add configuration overhead and fight FastAPI's own DI model. For a structural refactor (not a new feature), the existing `Depends()` pattern is exactly right.

The repository pattern is implemented as plain Python classes — no IoC container needed:

```python
# core/repository/user_repo.py
class UserRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, user_id: UUID) -> User | None: ...
    async def get_by_email(self, email: str) -> User | None: ...
    async def create(self, data: UserCreate) -> User: ...
    # ... exhaustive CRUD

# Injected via Depends in routes
async def get_user_repo(session: AsyncSession = Depends(get_session)) -> UserRepository:
    return UserRepository(session)
```

Confidence: HIGH — FastAPI DI is mature, well-documented, and already used in this project.

---

### Repository Layer — Pure Python, No ORM Extension Libraries

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| SQLAlchemy 2.0 async (existing) | pinned in project | All data access in `core/repository/` | SQLAlchemy 2.0's async session (`AsyncSession`) with `select()` / `execute()` is fully sufficient. No additional repository framework adds value here. |

**Pattern to follow:** Each repository is a plain class wrapping `AsyncSession`. It is instantiated per-request via `Depends`. It does not inherit from a base ORM framework class.

```python
# core/repository/base.py
class BaseRepository(Generic[T]):
    model: type[T]

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, id: UUID) -> T | None:
        result = await self.session.execute(select(self.model).where(self.model.id == id))
        return result.scalar_one_or_none()

    async def list(self, limit: int = 100, offset: int = 0) -> list[T]:
        result = await self.session.execute(select(self.model).limit(limit).offset(offset))
        return list(result.scalars().all())
```

**Do NOT use:** `fastapi-crudrouter`, `SQLModel`, `sqlalchemy-utils` (for this refactor). They impose schema conventions that would require changing 20 existing models — which is explicitly out of scope.

Confidence: HIGH — SQLAlchemy 2.0 async session is the correct primitive. BaseRepository generic pattern is standard Python idiom.

---

### Configuration Management

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| pydantic-settings | 2.x | Single `Settings` class shared across all services via core | The project already uses `python-dotenv` + `pydantic` for config (the existing `config.py`). `pydantic-settings` is the Pydantic v2 successor for settings management — environment variables map to typed fields, with `.env` file support built in. It replaces the manual `os.getenv()` pattern and makes config injectable. |

The existing `config.py` likely uses `BaseSettings`. This is already the right tool — confirm the existing `config.py` uses `pydantic_settings.BaseSettings` and ensure all services import from `core.config`, not their own config modules.

```python
# core/config.py
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str
    jwt_secret: str
    s3_bucket: str
    # ...
    model_config = SettingsConfig(env_file=".env")

settings = Settings()
```

**Version:** pydantic-settings `2.x` ships with Pydantic v2 and is already a transitive dependency.

Confidence: HIGH — pydantic-settings is the standard Pydantic v2 settings library.

---

### Shared Session and Lifespan Management

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| FastAPI `lifespan` context manager (existing) | 0.128.5 | Startup/shutdown for DB pool, taskiq broker, S3 client | FastAPI's `lifespan` parameter (replacing deprecated `on_startup`/`on_shutdown`) is the current idiom. Each service app can have its own lifespan, OR the gateway can own all lifespan logic and services rely on shared resources. |

**Recommendation:** Gateway owns the lifespan. The shared DB engine and asyncpg pool are initialized once in gateway startup, not per-service. Services receive the session via `Depends(get_session)` which reads from the shared engine.

```python
# core/database.py
engine: AsyncEngine | None = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global engine
    engine = create_async_engine(settings.database_url, ...)
    yield
    await engine.dispose()

async def get_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSession(engine) as session:
        yield session
```

Confidence: HIGH — FastAPI lifespan is current official API. Global engine pattern is standard for async SQLAlchemy.

---

### State Machine Implementation

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| transitions | 0.9.2 | Explicit state machine definitions in `core/state_machines.py` | The project already has state machines (station lifecycle: register→pending→approved; episode lifecycle: created→recording→completed). `transitions` is the standard Python state machine library. It models states and valid transitions declaratively, preventing invalid state changes without ad-hoc if/else guards throughout service code. |

**Alternative considered:** Plain Python enums + guard methods. Viable for simple cases, but with 5+ distinct lifecycles (stations, episodes, collections, uploads, assignments), a dedicated library prevents repeated guard logic.

**Do NOT use:** `python-statemachine` (heavier, less Pythonic API), `pytransitions` (same as transitions, just the package name). `transitions` at 0.9.x is the de facto standard.

```python
# core/state_machines.py
from transitions import Machine

class EpisodeMachine:
    states = ["created", "recording", "completed", "failed"]
    transitions = [
        {"trigger": "start_recording", "source": "created", "dest": "recording"},
        {"trigger": "complete", "source": "recording", "dest": "completed"},
        {"trigger": "fail", "source": ["recording", "created"], "dest": "failed"},
    ]
```

Confidence: MEDIUM — `transitions` is the dominant library for this (confirmed in training data through mid-2025), but verify version on PyPI as the project does not currently list it explicitly. If the existing codebase implements state machines manually (as if/else checks), the refactor should consolidate them here.

---

### Testing Infrastructure

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| pytest | 8.x | Test runner — existing | Already in use per PROJECT.md ("all existing tests pass against new structure"). |
| pytest-asyncio | 0.24+ | Async test support | Required for testing async FastAPI endpoints and SQLAlchemy async sessions. The existing tests already use this. |
| httpx | 0.28.1 (existing) | `AsyncClient` for endpoint tests | httpx's `AsyncClient` with `ASGITransport` is the standard way to test FastAPI apps without a running server. Already installed. |

**Pattern for testing sub-applications:** Each service app is independently testable because it is a self-contained `FastAPI()` instance. Tests for `services/auth/` create an `AsyncClient(app=auth_app, ...)` without mounting the gateway. This is a direct benefit of the pluggable architecture.

```python
# tests/services/auth/test_login.py
import pytest
from httpx import AsyncClient, ASGITransport
from services.auth.app import app

@pytest.mark.asyncio
async def test_login():
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test"
    ) as client:
        response = await client.post("/login", json={...})
    assert response.status_code == 200
```

Confidence: HIGH — httpx + ASGITransport for FastAPI testing is documented official approach.

---

### Import Isolation and Circular Dependency Prevention

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| Python `__init__.py` (stdlib) | — | Explicit public API per module | Each `core/` and `services/{name}/` package uses `__init__.py` to expose only its public API. Services import from `core`, never from sibling services. This is enforced by convention, not tooling. |
| import-linter | 1.x | Optional: enforce layering rules via CI | `import-linter` can codify the "services only depend downward on core" rule as a failing CI check. Prevents accidental cross-service imports during migration. Worth adding to the CI pipeline. |

```ini
# .importlinter
[importlinter]
root_packages = core, services, gateway

[importlinter:contract:layers]
name = Three-layer architecture
type = layers
layers =
    gateway
    services
    core
```

Confidence: MEDIUM — `import-linter` is an established tool (PyPI, actively maintained). The layering rule is the correct architecture constraint to enforce.

---

### Code Quality and Refactor Safety

| Technology | Version | Purpose | Why |
|------------|---------|---------|-----|
| mypy | 1.x | Static type checking during refactor | With 21 routers being split into 17 services, mypy catches signature mismatches and missing return types at edit time, not runtime. Critical for a structural refactor where the blast radius of a missed import is high. |
| ruff | 0.8+ | Linting and formatting | Replaces flake8 + isort + black in one tool. Fast. The existing codebase likely already has linting; confirm ruff is configured and applied to the new `core/` and `services/` directories. |

Confidence: HIGH for both — mypy and ruff are the current standard Python toolchain as of 2025.

---

## Alternatives Considered and Rejected

| Category | Rejected | Why Rejected | What to Use Instead |
|----------|----------|-------------|---------------------|
| Service composition | `starlette-plugin`, custom plugin registry | Overengineered. FastAPI `app.mount()` does exactly what's needed without abstraction overhead. | FastAPI `app.mount()` |
| DI framework | `dependency-injector`, `lagom` | Fights FastAPI's `Depends()` model. Adds XML/YAML config or decorator soup. Overkill for co-located code in one process. | FastAPI `Depends()` |
| Repository framework | `SQLModel`, `fastapi-crudrouter` | SQLModel changes model declaration (breaks existing 20 models). `fastapi-crudrouter` auto-generates routes (wrong layer for this architecture). | Plain `BaseRepository` generic class |
| ORM extension | `sqlalchemy-utils`, `sqlalchemy-mixins` | Not needed. SQLAlchemy 2.0 async is complete. Additional ORM layers obscure intent. | SQLAlchemy 2.0 async directly |
| Service registry | `consul`, `etcd` client, `python-registry` | Premature. All services are in one process; discovery is Python import. | Direct module imports in gateway |
| Event bus | `kafka-python`, `aio-pika`, `celery` | Out of scope. Inter-service communication is direct function calls (same process). `taskiq` already handles async tasks. | Direct calls + existing taskiq |
| Config per service | Each service has its own `.env` | Creates config drift across 17 services. One `core/config.py` settings instance, shared. | Single `pydantic-settings` `Settings` in `core/` |

---

## Installation

No new top-level dependencies are needed for the core architectural patterns. The refactor uses:

- FastAPI `app.mount()` — already installed
- FastAPI `Depends()` — already installed
- SQLAlchemy 2.0 async session — already installed
- pydantic-settings — already installed (transitive of Pydantic v2)

Optional additions to consider:

```bash
# If state machines are currently ad-hoc if/else (verify first)
pip install transitions==0.9.2

# If import layering enforcement is desired in CI
pip install import-linter==1.12.0

# Type checking (if not already configured)
pip install mypy==1.11.0

# Linting (if not already configured)
pip install ruff==0.8.0
```

---

## Summary: What This Refactor Actually Needs

The critical insight is that this refactor requires **architectural pattern changes, not new library additions**. The existing stack is sufficient. What changes is:

1. **Where code lives** — models/repos move to `core/`, business logic moves to `core/features/`, thin HTTP layer lives in `services/*/api/routes.py`
2. **How services compose** — each service is a `FastAPI()` app, gateway uses `app.mount()`
3. **How DI works** — repos injected via `Depends()`, one session per request, session shared across the request lifecycle
4. **How config flows** — one `Settings` instance from `core/config.py`, not re-instantiated per service

The risk in this refactor is not "missing a library" — it is import ordering, circular dependencies, and SQLAlchemy session scope during mount composition. See PITFALLS.md for those.

---

## Sources

- FastAPI official docs: sub-applications mounting — https://fastapi.tiangolo.com/advanced/sub-applications/
- FastAPI official docs: lifespan events — https://fastapi.tiangolo.com/advanced/events/
- SQLAlchemy 2.0 async docs — https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html
- pydantic-settings docs — https://docs.pydantic.dev/latest/concepts/pydantic_settings/
- transitions library — https://github.com/pytransitions/transitions
- import-linter — https://import-linter.readthedocs.io/
- Actual installed versions: `.venv/lib/python3.14/site-packages/` dist-info files (HIGH confidence — project venv)
- FastAPI version from venv: `fastapi-0.128.5.dist-info` (HIGH confidence)
- taskiq versions from venv: `taskiq-0.12.1.dist-info`, `taskiq_fastapi-0.4.0.dist-info` (HIGH confidence)
