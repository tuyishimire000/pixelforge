# Phase 2: Repository Layer - Research

**Researched:** 2026-02-21
**Domain:** Python / SQLAlchemy async repository pattern / FastAPI dependency injection
**Confidence:** HIGH

## Summary

This phase introduces a repository layer (`core/repository/`) that centralizes all database access behind per-model repository classes. Currently, the codebase has **258 `db.execute()` calls** spread across 21 router files and 2 service files, with queries built inline using raw SQLAlchemy `select()`, `func.*`, and `delete()`. There is no existing repository pattern -- routers and services directly construct and execute queries against the `AsyncSession`.

The codebase has **25 SQLAlchemy model classes** across 15 model files in `core/models/`. Each model class needs a corresponding repository that exposes at minimum `get`, `list`, `create`, `update`, and `delete` operations. Some models (like `Episode`, `QcResult`, `TaskCollection`) have significantly more complex query patterns (filtering, aggregation, cross-table joins) that need additional repository methods.

**Primary recommendation:** Build a thin `BaseRepository[T]` generic class that provides the five standard CRUD operations, then subclass it for each model with custom query methods. Every repository method accepts `AsyncSession` as its first parameter and never creates its own engine or session. Migrate all `db.execute()` calls from routers and services into repositories incrementally, one domain at a time.

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|-----------------|
| REPO-01 | Every model has an exhaustive CRUD repository in `core/repository/` | 25 model classes identified; BaseRepository pattern with per-model subclasses; Architecture section provides structure |
| REPO-02 | Every repository method accepts `AsyncSession` as first parameter and never creates its own engine or session | BaseRepository pattern enforces this; session-as-parameter is the standard SQLAlchemy async pattern; Code Examples section shows implementation |
| REPO-03 | All `db.execute()` calls in `services/` and `api/routers/` are moved to repositories | 258 calls across 23 files cataloged; Domain grouping section maps each router/service to target repositories; Migration strategy in Architecture Patterns |
</phase_requirements>

## Standard Stack

### Core
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| SQLAlchemy | >=2.0.35 (already installed) | ORM + async session | Already the project's ORM; repository wraps its query API |
| asyncpg | >=0.30.0 (already installed) | PostgreSQL async driver | Already installed; no new deps needed |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| pytest | >=8.0 (already installed) | Repository unit tests | Test each repo method with mocked/real session |
| pytest-asyncio | >=0.24 (already installed) | Async test support | All repo methods are async |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| Generic BaseRepository | Standalone functions per model | Classes group related queries; IDE autocomplete; consistent interface |
| Thin wrapper (pass-through) | Full query-builder abstraction | Thin wrapper preserves SQLAlchemy flexibility; heavy abstraction adds complexity without benefit |
| Repository as class instances | Repository as module-level functions | Classes enable inheritance (BaseRepository); functions are simpler but duplicate CRUD boilerplate |

**Installation:**
No new dependencies. All required libraries are already in `pyproject.toml`.

## Architecture Patterns

### Recommended Project Structure
```
backend/core/repository/
    __init__.py              # Re-exports all repos: from core.repository import UserRepo, ...
    base.py                  # BaseRepository[T] generic class
    user.py                  # UserRepo, SessionRepo
    station.py               # StationRepo, StationEventRepo
    task.py                  # TaskRepo, ModelRepo
    collection.py            # CollectionRepo, CollectionOperatorRepo
    episode.py               # EpisodeRepo
    trial.py                 # TrialRepo
    upload.py                # DatasetUploadRepo, QcResultRepo
    invitation.py            # InvitationRepo
    password_reset.py        # PasswordResetRepo
    qc_assignment.py         # QcAssignmentRepo
    annotation.py            # AnnotationRepo, AnnotationAssignmentRepo
    vocabulary.py            # VocabularyRepo, TaskVocabularyRepo
    ensemble_run.py          # EnsembleRunRepo
    task_dataset.py          # TaskDatasetRepo
    camera_module.py         # CameraModuleRepo
    saved_robot_config.py    # SavedRobotConfigRepo
    config_change.py         # ConfigChangeRepo
    shift.py                 # OperatorShiftRepo
```

### Pattern 1: BaseRepository Generic Class
**What:** A generic base class that provides standard CRUD for any SQLAlchemy model.
**When to use:** Every repository inherits from this.
**Example:**
```python
# backend/core/repository/base.py
from typing import Generic, TypeVar, Type, Sequence
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")


class BaseRepository(Generic[T]):
    """Generic async CRUD repository.

    Every method accepts `db: AsyncSession` as its first parameter.
    The repository NEVER creates its own engine or session.
    """

    model: Type[T]

    @classmethod
    async def get(cls, db: AsyncSession, id: str) -> T | None:
        result = await db.execute(select(cls.model).where(cls.model.id == id))
        return result.scalar_one_or_none()

    @classmethod
    async def list(cls, db: AsyncSession, **filters) -> Sequence[T]:
        query = select(cls.model)
        for field, value in filters.items():
            if value is not None and hasattr(cls.model, field):
                query = query.where(getattr(cls.model, field) == value)
        result = await db.execute(query)
        return result.scalars().all()

    @classmethod
    async def create(cls, db: AsyncSession, **kwargs) -> T:
        instance = cls.model(**kwargs)
        db.add(instance)
        await db.flush()
        await db.refresh(instance)
        return instance

    @classmethod
    async def update(cls, db: AsyncSession, id: str, **kwargs) -> T | None:
        instance = await cls.get(db, id)
        if instance is None:
            return None
        for field, value in kwargs.items():
            if hasattr(instance, field):
                setattr(instance, field, value)
        await db.flush()
        await db.refresh(instance)
        return instance

    @classmethod
    async def delete(cls, db: AsyncSession, id: str) -> bool:
        instance = await cls.get(db, id)
        if instance is None:
            return False
        await db.delete(instance)
        await db.flush()
        return True
```

### Pattern 2: Model-Specific Repository Subclass
**What:** Each model gets a repository subclass that inherits BaseRepository CRUD and adds domain-specific queries.
**When to use:** When a model has queries beyond basic CRUD (filtering, aggregation, joins).
**Example:**
```python
# backend/core/repository/episode.py
from typing import Sequence
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.episode import Episode
from core.repository.base import BaseRepository


class EpisodeRepo(BaseRepository[Episode]):
    model = Episode

    @classmethod
    async def list_by_collection(
        cls, db: AsyncSession, collection_id: str
    ) -> Sequence[Episode]:
        result = await db.execute(
            select(Episode).where(Episode.collection_id == collection_id)
        )
        return result.scalars().all()

    @classmethod
    async def count_completed(cls, db: AsyncSession, collection_id: str) -> int:
        result = await db.execute(
            select(func.count(Episode.id))
            .where(Episode.collection_id == collection_id)
            .where(Episode.status == "completed")
        )
        return result.scalar() or 0
```

### Pattern 3: Repository __init__.py Re-export
**What:** Single import point so consumers write `from core.repository import UserRepo`.
**When to use:** Always -- this is a success criterion.
**Example:**
```python
# backend/core/repository/__init__.py
from core.repository.user import UserRepo, SessionRepo
from core.repository.station import StationRepo, StationEventRepo
from core.repository.task import TaskRepo, ModelRepo
from core.repository.collection import CollectionRepo, CollectionOperatorRepo
from core.repository.episode import EpisodeRepo
from core.repository.trial import TrialRepo
from core.repository.upload import DatasetUploadRepo, QcResultRepo
from core.repository.invitation import InvitationRepo
from core.repository.password_reset import PasswordResetRepo
from core.repository.qc_assignment import QcAssignmentRepo
from core.repository.annotation import AnnotationRepo, AnnotationAssignmentRepo
from core.repository.vocabulary import VocabularyRepo, TaskVocabularyRepo
from core.repository.ensemble_run import EnsembleRunRepo
from core.repository.task_dataset import TaskDatasetRepo
from core.repository.camera_module import CameraModuleRepo
from core.repository.saved_robot_config import SavedRobotConfigRepo
from core.repository.config_change import ConfigChangeRepo
from core.repository.shift import OperatorShiftRepo

__all__ = [
    "UserRepo", "SessionRepo",
    "StationRepo", "StationEventRepo",
    "TaskRepo", "ModelRepo",
    "CollectionRepo", "CollectionOperatorRepo",
    "EpisodeRepo",
    "TrialRepo",
    "DatasetUploadRepo", "QcResultRepo",
    "InvitationRepo",
    "PasswordResetRepo",
    "QcAssignmentRepo",
    "AnnotationRepo", "AnnotationAssignmentRepo",
    "VocabularyRepo", "TaskVocabularyRepo",
    "EnsembleRunRepo",
    "TaskDatasetRepo",
    "CameraModuleRepo",
    "SavedRobotConfigRepo",
    "ConfigChangeRepo",
    "OperatorShiftRepo",
]
```

### Pattern 4: Router Migration (Before/After)
**What:** How a router endpoint changes when using the repository.
**When to use:** When migrating existing endpoints.
**Example:**
```python
# BEFORE (inline query in router):
@router.get("/{episode_id}", response_model=EpisodeResponse)
async def get_episode(
    episode_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    result = await db.execute(select(Episode).where(Episode.id == episode_id))
    episode = result.scalar_one_or_none()
    if episode is None:
        raise HTTPException(status_code=404, detail="Episode not found")
    return episode

# AFTER (repository call):
@router.get("/{episode_id}", response_model=EpisodeResponse)
async def get_episode(
    episode_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    episode = await EpisodeRepo.get(db, episode_id)
    if episode is None:
        raise HTTPException(status_code=404, detail="Episode not found")
    return episode
```

### Pattern 5: Commit/Flush Responsibility
**What:** Repositories FLUSH but do NOT COMMIT. Routers own the commit.
**When to use:** Always. This preserves the existing transaction boundary pattern where routers call `await db.commit()` after all operations complete.
**Why:** The existing codebase has routers that do multi-step operations (e.g., create episode + ensure QC result + update collection status) within a single commit. Repositories that auto-commit would break transactional integrity.
**Example:**
```python
# Repository: flush only (makes changes visible within the session)
@classmethod
async def create(cls, db: AsyncSession, **kwargs) -> T:
    instance = cls.model(**kwargs)
    db.add(instance)
    await db.flush()       # Visible within session, but NOT committed
    await db.refresh(instance)
    return instance

# Router: commits the transaction
async def create_episode(...):
    episode = await EpisodeRepo.create(db, **body.model_dump())
    await ensure_qc_result(db, episode)  # also uses repos
    await db.commit()                     # Single commit point
    return episode
```

### Anti-Patterns to Avoid
- **Repository creates its own session:** Repositories must NEVER call `async_session_factory()` or `create_async_engine()`. Session is always injected.
- **Repository commits:** Repositories flush, not commit. The caller (router/service) owns the transaction boundary.
- **Fat repository methods that return HTTP responses:** Repositories return model instances or None. HTTP concerns (status codes, error formatting) belong in routers.
- **One giant repository file:** Split by model domain. One file per model group (some files have 2 related models like User+Session).
- **Skipping the BaseRepository:** Every repo must inherit BaseRepository to ensure consistent CRUD interface. Custom methods are additions, not replacements.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Generic CRUD queries | Individual select/insert/update/delete per model | BaseRepository[T] with inheritance | 25 models x 5 operations = 125 methods; most are identical |
| Pagination | Custom offset/limit in each list method | BaseRepository.list with optional offset/limit params | Consistent pagination interface across all entities |
| Soft-delete patterns | Custom is_archived/is_active filtering per model | BaseRepository.list with filter support + model-specific `list_active` | Already multiple models use soft-delete (Task, TaskCollection, Model, Vocabulary) |

**Key insight:** The BaseRepository eliminates ~80% of boilerplate. The remaining 20% is domain-specific queries that MUST be hand-written because they involve joins, aggregations, or business-specific filtering.

## Common Pitfalls

### Pitfall 1: Breaking Transaction Boundaries
**What goes wrong:** If repositories call `db.commit()`, multi-step operations in routers lose atomicity. For example, creating an episode + updating collection status must happen in one transaction.
**Why it happens:** Natural instinct is to make each CRUD operation self-contained.
**How to avoid:** Repositories ONLY call `db.flush()` (to get IDs for subsequent operations). The router/service calls `db.commit()` once at the end.
**Warning signs:** `await db.commit()` appearing inside repository methods.

### Pitfall 2: N+1 Query Explosion in Repository Layer
**What goes wrong:** Splitting inline joined queries into separate repository calls creates N+1 patterns. For example, the dashboard router does complex multi-table aggregations in single queries.
**Why it happens:** Naive refactoring splits one complex query into multiple simple ones.
**How to avoid:** For complex aggregation queries (dashboard, stats, QC summary), create purpose-built repository methods that preserve the original join structure. Not every query maps to a single model's repository.
**Warning signs:** A router that previously had 1 query now makes 5+ separate repo calls for the same data.

### Pitfall 3: Circular Import Between Repositories
**What goes wrong:** `EpisodeRepo` needs to query `TaskCollection`, and `CollectionRepo` needs to query `Episode`. Direct cross-imports between repository modules cause circular imports.
**Why it happens:** Domain boundaries don't align perfectly with model boundaries.
**How to avoid:** Import the MODEL class directly (from `core.models.X import X`), not the repository class. Cross-repository calls should go through the service layer, not between repos. A repository can reference other models in its queries but should not call other repository classes.
**Warning signs:** `from core.repository.collection import CollectionRepo` inside `core/repository/episode.py`.

### Pitfall 4: Over-Abstracting Complex Queries
**What goes wrong:** Trying to make the dashboard aggregation queries or QC stats queries fit into the BaseRepository pattern creates unreadable, over-parameterized methods.
**Why it happens:** Desire for consistency overrides practicality.
**How to avoid:** Complex analytical queries get their own dedicated methods on the relevant repository. The `dashboard.py` router queries are particularly complex (multi-join, multi-aggregate) -- these should become methods like `StationRepo.get_health_summary(db)` or `EpisodeRepo.get_weekly_stats(db)`, not forced through generic `list()`.
**Warning signs:** Repository methods with 8+ parameters or methods that build query fragments conditionally.

### Pitfall 5: Forgetting to Migrate Service Files
**What goes wrong:** Services like `episode_lifecycle.py` and `station_service.py` also contain `db.execute()` calls. Only migrating routers leaves an inconsistent codebase.
**Why it happens:** The success criterion mentions `services/` but it is easy to focus only on routers.
**How to avoid:** The success criterion explicitly says: "A grep of `services/` and `api/routers/` for `db.execute(` returns zero results." Both must be migrated.
**Warning signs:** Passing the router grep check but failing the services grep check.

### Pitfall 6: Breaking Existing Tests
**What goes wrong:** Existing 22 test files test the API through HTTP endpoints. Router refactoring must not change API behavior.
**Why it happens:** Changing how queries are executed internally could subtly change behavior (e.g., different eager/lazy loading, different column selection).
**How to avoid:** Run the full test suite after each migration batch. Repository changes should be purely internal -- same HTTP responses, same status codes, same error messages.
**Warning signs:** Tests that passed before migration start failing with different response bodies.

## Model-to-Repository Mapping

### Complete Model Inventory (25 models -> 25 repos)

| Model Class | Repository Class | File | db.execute Hotspots |
|-------------|-----------------|------|---------------------|
| User | UserRepo | user.py | auth.py(10), users.py(4), me.py(32), dashboard.py(8) |
| Session | SessionRepo | user.py | auth.py(3) |
| Station | StationRepo | station.py | stations.py(7), dashboard.py(4), models.py(2) |
| StationEvent | StationEventRepo | station.py | stations.py(3), station_service.py(4) |
| Task | TaskRepo | task.py | tasks.py(35), collections.py(3) |
| Model (ML) | ModelRepo | task.py | models.py(6) |
| TaskCollection | CollectionRepo | collection.py | collections.py(17), me.py(8) |
| CollectionOperator | CollectionOperatorRepo | collection.py | collections.py(4), tasks.py(3), me.py(4) |
| Episode | EpisodeRepo | episode.py | episodes.py(7), sync.py(4), qc.py(6), me.py(8), dashboard.py(4) |
| Trial | TrialRepo | trial.py | trials.py(4), collections.py(2) |
| DatasetUpload | DatasetUploadRepo | upload.py | uploads.py(9), episode_lifecycle.py(3) |
| QcResult | QcResultRepo | upload.py | qc.py(14), episode_lifecycle.py(6), me.py(6), dashboard.py(4) |
| Invitation | InvitationRepo | invitation.py | invitations.py(8), auth.py(2) |
| PasswordReset | PasswordResetRepo | password_reset.py | auth.py(2) |
| QcAssignment | QcAssignmentRepo | qc_assignment.py | tasks.py(6), qc.py(3), me.py(2) |
| Annotation | AnnotationRepo | annotation.py | annotations.py(12) |
| AnnotationAssignment | AnnotationAssignmentRepo | annotation.py | annotation_assignments.py(23) |
| Vocabulary | VocabularyRepo | vocabulary.py | vocabularies.py(6) |
| TaskVocabulary | TaskVocabularyRepo | vocabulary.py | vocabularies.py(3), annotations.py(2) |
| EnsembleRun | EnsembleRunRepo | ensemble_run.py | ensemble_runs.py(7) |
| TaskDataset | TaskDatasetRepo | task_dataset.py | tasks.py(6) |
| CameraModule | CameraModuleRepo | camera_module.py | camera_modules.py(4) |
| SavedRobotConfig | SavedRobotConfigRepo | saved_robot_config.py | saved_robot_configs.py(3) |
| ConfigChange | ConfigChangeRepo | config_change.py | tasks.py(2), stations.py(2) |
| OperatorShift | OperatorShiftRepo | shift.py | me.py(6) |

### Complexity Tiers

**Tier 1 - Simple CRUD only (BaseRepository sufficient):**
Session, CollectionOperator, PasswordReset, CameraModule, SavedRobotConfig, ConfigChange, OperatorShift, TaskVocabulary

**Tier 2 - CRUD + filtering/listing:**
User, Station, StationEvent, Task, Model, TaskCollection, Invitation, Trial, DatasetUpload, Vocabulary, TaskDataset

**Tier 3 - Complex queries (aggregation, joins, analytics):**
Episode, QcResult, QcAssignment, Annotation, AnnotationAssignment, EnsembleRun

### Custom Methods Needed (Beyond CRUD)

**EpisodeRepo:**
- `list_by_collection(db, collection_id)` -- filtered list
- `count_completed(db, collection_id)` -- count for progress tracking
- `count_by_status(db, collection_ids)` -- status breakdown for stats
- `get_weekly_count(db)` -- dashboard stat
- `check_natural_key_exists(db, collection_id, episode_index, station_id)` -- idempotency check for sync

**QcResultRepo:**
- `get_by_episode(db, episode_id)` -- lookup by FK
- `get_with_context(db, qc_id)` -- join Episode+Collection+Task for enriched response
- `list_queue(db, status, collection_id, task_id, user_id, assigned_to_me)` -- complex filtered queue
- `count_by_status(db)` -- dashboard stats
- `get_collection_metrics(db, collection_id)` -- aggregated QC metrics for stats endpoint
- `get_zscore_stats(db, collection_id)` -- z-score computation (from episode_lifecycle)

**CollectionRepo:**
- `list_active(db, include_archived)` -- filtered with sentinel exclusion
- `list_for_operator(db, operator_id, include_archived)` -- operator's collections
- `annotate_completed_episodes(db, collections)` -- count overlay (existing helper)
- `get_top_in_progress(db, limit)` -- dashboard widget

**TaskRepo:**
- `get_stats(db, task_id)` -- complex multi-join aggregation (currently 90+ lines in router)
- `list_active(db, include_archived)` -- soft-delete aware

**StationRepo:**
- `get_health_summary(db)` -- dashboard station health
- `get_by_public_key(db, fingerprint)` -- station auth lookup

**ModelRepo:**
- `list_for_station(db, station_id)` -- VRAM-filtered listing
- `list_active(db, include_inactive)` -- soft-delete aware

**UserRepo:**
- `get_by_email(db, email)` -- auth lookup
- `get_operators_pending(db)` -- dashboard alert

**InvitationRepo:**
- `get_by_token(db, token)` -- token validation
- `get_pending_for_email(db, email)` -- duplicate check

**TrialRepo:**
- `list_by_collection(db, collection_id)` -- filtered list
- `count_by_collection(db, collection_id)` -- guard for permanent delete

**DatasetUploadRepo:**
- `get_completed_for_episode(db, episode_id)` -- QC trigger lookup
- `get_summary_counts(db, station_id)` -- upload summary stats

## Migration Strategy

### Recommended Order (by dependency and risk)

**Batch 1 - Foundation + simple models:**
BaseRepository, UserRepo, SessionRepo, InvitationRepo, PasswordResetRepo, CameraModuleRepo, SavedRobotConfigRepo, ConfigChangeRepo, OperatorShiftRepo

**Batch 2 - Core domain models:**
StationRepo, StationEventRepo, TaskRepo, ModelRepo, CollectionRepo, CollectionOperatorRepo

**Batch 3 - Data models with complex queries:**
EpisodeRepo, TrialRepo, DatasetUploadRepo, QcResultRepo, QcAssignmentRepo, TaskDatasetRepo

**Batch 4 - Annotation domain:**
VocabularyRepo, TaskVocabularyRepo, AnnotationRepo, AnnotationAssignmentRepo, EnsembleRunRepo

**Batch 5 - Router and service migration:**
Replace all `db.execute()` calls in routers and services with repository calls.

### Verification Strategy

After each batch:
1. Run `pytest backend/api/tests/` -- all existing tests must pass
2. Run `grep -r "db.execute(" backend/api/routers/ backend/api/services/ | wc -l` -- count should decrease
3. Final check: `grep -r "db.execute(" backend/api/routers/ backend/api/services/` returns zero results

## Testing Strategy

### Repository Unit Tests
Each repository needs tests for at minimum `get`, `list`, `create`, `update`, `delete`. Tests should use the existing test infrastructure (conftest.py with real async Postgres test DB).

**Test pattern:**
```python
# backend/api/tests/test_repository_user.py
import pytest
from core.repository import UserRepo

pytestmark = pytest.mark.asyncio


async def test_user_create(db_session):
    user = await UserRepo.create(
        db_session,
        email="test@example.com",
        display_name="Test User",
        password_hash="hashed",
        role="operator",
    )
    assert user.id is not None
    assert user.email == "test@example.com"


async def test_user_get(db_session):
    user = await UserRepo.create(db_session, email="get@test.com", ...)
    await db_session.commit()
    fetched = await UserRepo.get(db_session, user.id)
    assert fetched is not None
    assert fetched.email == "get@test.com"


async def test_user_get_not_found(db_session):
    result = await UserRepo.get(db_session, "nonexistent-id")
    assert result is None


async def test_user_list(db_session):
    await UserRepo.create(db_session, email="a@test.com", ...)
    await UserRepo.create(db_session, email="b@test.com", ...)
    await db_session.commit()
    users = await UserRepo.list(db_session)
    assert len(users) >= 2


async def test_user_update(db_session):
    user = await UserRepo.create(db_session, email="upd@test.com", ...)
    await db_session.commit()
    updated = await UserRepo.update(db_session, user.id, display_name="New Name")
    assert updated.display_name == "New Name"


async def test_user_delete(db_session):
    user = await UserRepo.create(db_session, email="del@test.com", ...)
    await db_session.commit()
    deleted = await UserRepo.delete(db_session, user.id)
    assert deleted is True
    assert await UserRepo.get(db_session, user.id) is None
```

### Test Fixture Enhancement
The existing conftest.py uses a session-scoped DB setup. Repository tests need a function-scoped `db_session` fixture:

```python
@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    async with _session_factory() as session:
        yield session
        await session.rollback()  # Clean up after each test
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Raw SQL in routes | SQLAlchemy ORM queries in routes | v1.0 (current) | Queries are type-safe but scattered |
| No repository pattern | Repository pattern (this phase) | v1.0 -> v1.0+ | Centralizes data access, enables testing |

**Current state:**
- The project already uses async SQLAlchemy 2.0 with `mapped_column` and `Mapped` type annotations -- modern best practices.
- The `get_db()` dependency injection via FastAPI is already correct -- repositories will receive the same `AsyncSession` through this mechanism.
- No ORM relationship definitions exist (no `relationship()` on models) -- repositories use explicit `select().where(FK == value)` joins rather than lazy-loaded attributes. This is the correct pattern for async SQLAlchemy.

## Open Questions

1. **Should the BaseRepository use `@classmethod` or instance methods?**
   - What we know: `@classmethod` avoids instantiation overhead and matches the stateless nature of repos
   - What's unclear: Some projects prefer instance methods for dependency injection flexibility
   - Recommendation: Use `@classmethod` -- consistent with the stateless, session-as-parameter pattern. No DI framework in this project.

2. **Should dashboard aggregation queries live in a DashboardRepo or on individual model repos?**
   - What we know: Dashboard queries join 4-5 tables and aggregate across multiple models
   - What's unclear: Whether to colocate with the primary model or create a dedicated analytics layer
   - Recommendation: Put aggregation methods on the primary model's repo (e.g., `EpisodeRepo.get_weekly_stats()`, `QcResultRepo.get_summary_counts()`). This keeps repos as the single source of truth for their model's data access. The dashboard router composes from multiple repo calls. For extremely complex multi-model queries, add a thin `DashboardRepo` or keep as-is in the dashboard router since they are read-only analytics.

3. **How to handle the sync router's savepoint pattern?**
   - What we know: `sync.py` uses `db.begin_nested()` (savepoints) for per-operation isolation within a batch
   - What's unclear: Whether the savepoint logic belongs in the repository or the caller
   - Recommendation: Savepoint management stays in the sync router. Repositories do simple flush operations. The sync router wraps each repo call in its own `begin_nested()` block.

## Sources

### Primary (HIGH confidence)
- Direct code analysis of 21 router files, 2 service files, 25 model classes in the current codebase
- SQLAlchemy 2.0 documentation on AsyncSession patterns (verified against existing codebase usage)
- Existing test infrastructure in `backend/api/tests/conftest.py`

### Secondary (MEDIUM confidence)
- Repository pattern is a well-established enterprise pattern (Fowler's Patterns of Enterprise Application Architecture)
- Python generic class pattern with TypeVar is standard library (typing module)

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH - No new dependencies; using existing SQLAlchemy + asyncpg
- Architecture: HIGH - Pattern is well-established; codebase already uses the constituent parts (AsyncSession, select, model classes)
- Pitfalls: HIGH - Derived from direct analysis of the 258 existing db.execute calls and their transaction patterns
- Migration scope: HIGH - Complete inventory of all 25 models and all 258 query call sites

**Research date:** 2026-02-21
**Valid until:** Indefinite (no external dependencies or version-sensitive findings)
