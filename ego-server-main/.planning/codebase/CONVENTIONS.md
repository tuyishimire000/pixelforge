# Coding Conventions

**Analysis Date:** 2026-02-22

## Languages

This project has two major codebases with distinct conventions:
- **Backend**: Python (FastAPI, SQLAlchemy, Pydantic)
- **Frontend**: TypeScript (React, TanStack Query, Zustand)

---

## Backend (Python) Conventions

### Naming Patterns

**Files:**
- `snake_case` throughout: `annotation_lifecycle.py`, `task_dataset.py`, `qc_assignment.py`
- Feature modules are verb-noun compounds: `annotation_lifecycle.py`, `station_lifecycle.py`, `qc_lifecycle.py`, `episode_lifecycle.py`
- Repository files match their model name: `user.py`, `collection.py`, `task.py`

**Classes:**
- `PascalCase`: `UserRepo`, `BaseRepository`, `TaskCreate`, `TaskResponse`, `DomainError`
- SQLAlchemy models: `PascalCase` matching table noun: `User`, `Session`, `TaskCollection`, `EpisodeMapping`
- Pydantic schemas: suffix by purpose — `TaskCreate`, `TaskUpdate`, `TaskResponse`
- Repository classes: suffix `Repo` — `UserRepo`, `EpisodeRepo`, `CollectionRepo`
- Custom exceptions: meaningful class name ending in `Error` — `NotFoundError`, `ConflictError`, `DomainError`

**Functions/Methods:**
- `snake_case` always: `get_by_email`, `create_access_token`, `distribute_qc`, `hash_password`
- Private helpers: prefixed with underscore: `_get_qc_task`, `_validate_robot_config`, `_cache_episode_stats`
- Async functions declared with `async def`; all DB-touching functions are async

**Variables:**
- `snake_case`: `access_token`, `refresh_token`, `task_id`, `collection_id`
- Unused injected dependencies named with leading underscore: `_user`, `_auth`

**Constants:**
- `SCREAMING_SNAKE_CASE`: `QC_SENTINEL_NAME`, `SERVICE_NAMES`, `SERVICE_REGISTRY`

### Module Docstrings

Every module starts with a one-line or short-paragraph docstring explaining purpose:
```python
"""Auth service routes: login, refresh, register, me, password reset, accept invite."""
```
```python
"""Generic async CRUD repository.

Every method accepts ``db: AsyncSession`` as its first parameter.
The repository NEVER creates its own engine or session.
Repositories FLUSH only -- the caller (router / service) owns the commit.
"""
```

### Type Annotations

Full type annotations are used throughout. Python 3.10+ union syntax `X | Y` is preferred over `Optional[X]`:
```python
async def get(cls, db: AsyncSession, id: str) -> T | None:
async def login(db: AsyncSession, email: str, password: str) -> dict:
```

Return types always declared on functions. `Sequence[T]` used for list returns from DB queries.

### Import Organization

**Order (top to bottom):**
1. Standard library (`logging`, `uuid`, `datetime`, `os`)
2. Third-party packages (`fastapi`, `sqlalchemy`, `pydantic`, `bcrypt`, `jose`)
3. Internal project imports (`core.config`, `core.database`, `core.models`, `core.features`, `core.repository`)

Internal imports use absolute paths from the package root — no relative imports:
```python
from core.database import get_db
from core.auth_middleware import get_current_user, require_role
from core.features.auth import login as auth_login
from core.repository import UserRepo, TaskRepo
```

Aliasing to avoid name collisions:
```python
from core.features.exceptions import PermissionError as DomainPermissionError
from core.features.auth import login as auth_login, reset_password as auth_reset_password
```

### Error Handling Strategy

**Domain exceptions** (`core/features/exceptions.py`) are the primary error vocabulary:
- `NotFoundError(entity, entity_id)` — 404
- `ConflictError(message, code)` — 409
- `PermissionError(message, code)` — 403
- `ValidationError(message, code)` — 422

Feature modules raise domain exceptions. Routers catch `ValueError` from older feature functions and convert to `HTTPException`. New code raises domain exceptions directly.

Route handlers that catch `ValueError`:
```python
try:
    tokens = await auth_login(db, body.email, body.password)
except ValueError as e:
    detail = str(e)
    if "pending" in detail.lower():
        raise HTTPException(status_code=403, detail=detail)
    raise HTTPException(status_code=401, detail=detail)
```

The global exception handler in `core/exception_handlers.py` maps domain exceptions to HTTP codes automatically. Routers that raise domain exceptions directly do NOT need try/except.

**Never swallow exceptions silently.** Use `logger.error()` or `logger.exception()` before suppression:
```python
try:
    await email_service.send_password_reset_email(user.email, token)
except Exception as e:
    logger.error(f"Failed to send password reset email to {user.email}: {e}")
```

### Logging

Module-level logger created as:
```python
logger = logging.getLogger(__name__)
```

Used in feature modules and routers. Not used in repository layer (repositories are pure data access).

Standard log calls: `logger.info(...)`, `logger.warning(...)`, `logger.error(...)`, `logger.exception(...)` for unhandled exceptions.

Format uses `%s`-style string formatting (not f-strings) to avoid eager evaluation:
```python
logger.info("Mounted service: %s at %s", name, prefix)
logger.warning("Taskiq broker startup failed: %s", e)
```

### Repository Pattern

All DB access goes through `core/repository/` classes. The critical rules:
- Repositories **flush only** — callers (routers) own `await db.commit()`
- Repositories never create their own sessions or engines
- Every repo method accepts `db: AsyncSession` as first parameter
- `BaseRepository` provides `get`, `list`, `create`, `update`, `delete` — subclasses add custom queries

```python
# Correct pattern in a router:
task = await TaskRepo.create(db, **body.model_dump(), created_by=user.id)
await db.commit()
await db.refresh(task)
return task
```

### FastAPI Router Patterns

- Each service has one `router = APIRouter(tags=["service-name"])`
- Dependency injection for auth: `_user: User = Depends(get_current_user)` (underscore prefix = not used in body) or `user: User = Depends(require_role("manager", "admin"))` (named when role matters)
- `db: AsyncSession = Depends(get_db)` in all DB-accessing endpoints
- Status codes declared on decorator: `status_code=status.HTTP_201_CREATED`, `status_code=status.HTTP_204_NO_CONTENT`
- `response_model=` declared for all GET and POST endpoints returning data

### Configuration

Application config via `pydantic-settings` in `core/config.py`. All settings use `TELEOP_` env prefix. Accessed as singleton `from core.config import settings`.

### Pydantic Schema Patterns

- Separate `Create`, `Update`, `Response` schemas per entity
- `model_config = {"from_attributes": True}` on Response schemas (ORM mode)
- `model_dump(exclude_unset=True)` for partial PATCH operations
- `@field_validator` and `@model_validator` for cross-field validation

---

## Frontend (TypeScript) Conventions

### Naming Patterns

**Files:**
- `kebab-case`: `auth-provider.tsx`, `station-detail-panel.tsx`, `api-client.ts`
- Feature-grouped directories: `components/stations/`, `components/ui/`, `pages/`, `hooks/`, `lib/api/`

**Components:**
- `PascalCase` function declarations, named exports: `export function AuthProvider`, `export function useRole`
- Default export for page components: `export default App`

**Hooks:**
- Always prefixed `use-`: `use-role.ts`, `use-websocket.ts`, `use-auto-save.ts`
- Export function name matches: `export function useRole()`

**Variables and Functions:**
- `camelCase`: `accessToken`, `refreshToken`, `queryClient`, `stationKeys`
- Constants: either `SCREAMING_SNAKE_CASE` for true module-level constants (`API_BASE`, `REQUEST_TIMEOUT_MS`) or `camelCase` for object literals (`stationKeys`)

**Types and Interfaces:**
- `PascalCase`: `AuthContextValue`, `Station`, `StationEvent`, `ApiError`

### TypeScript Usage

TypeScript strict mode enabled. Key `tsconfig.json` settings:
- `"strict": true` — full strict mode
- `"noUncheckedIndexedAccess": true` — safe array/object indexing
- `"noImplicitOverride": true`
- Path alias `@/*` maps to `./src/*` — use `@/lib/api-client` not relative paths

Type imports use `type` keyword: `import type { User } from "@/lib/types"`.

### Import Organization (Frontend)

1. Third-party libraries (`react`, `@tanstack/react-query`)
2. Internal path-aliased modules (`@/lib/api-client`, `@/providers/auth-provider`)
3. Relative imports for same-directory items (rare)
4. CSS imports last: `import "./index.css"`

### API Layer Pattern

All API calls go through `apiClient` singleton from `@/lib/api-client.ts`. Domain API functions live in `src/lib/api/` (one file per domain: `stations.ts`, `tasks.ts`, etc.).

TanStack Query hooks are the standard data fetching pattern — no raw `useEffect` for server state:
```typescript
export function useStations() {
  return useQuery<Station[]>({
    queryKey: stationKeys.all,
    queryFn: () => apiClient.get<Station[]>("/api/v1/stations"),
    refetchInterval: 10_000,
  });
}

export function useUpdateStation() {
  const queryClient = useQueryClient();
  return useMutation<Station, Error, { id: string; data: Record<string, unknown> }>({
    mutationFn: ({ id, data }) => apiClient.patch<Station>(`/api/v1/stations/${id}`, data),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: stationKeys.all });
      queryClient.invalidateQueries({ queryKey: stationKeys.detail(variables.id) });
    },
  });
}
```

Query keys are defined as typed objects per domain using `as const`:
```typescript
const stationKeys = {
  all: ["stations"] as const,
  detail: (id: string) => ["stations", id] as const,
};
```

### Error Handling (Frontend)

`ApiError` class from `@/lib/api-client.ts` is thrown for non-OK HTTP responses. Catch with `err instanceof ApiError`. Use `err.status` for status-specific handling.

### State Management

- **Server state**: TanStack Query (all API data)
- **UI/client state**: Zustand stores in `src/stores/` (e.g., `timeline-store.ts`)
- **Auth state**: React Context via `AuthProvider`

### Utility Functions

`cn()` from `@/lib/utils.ts` for conditional classnames (clsx + tailwind-merge):
```typescript
import { cn } from "@/lib/utils";
// usage: cn("base-class", isActive && "active-class", className)
```

---

*Convention analysis: 2026-02-22*
