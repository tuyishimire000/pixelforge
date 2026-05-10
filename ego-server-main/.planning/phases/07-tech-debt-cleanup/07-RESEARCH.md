# Phase 7: Tech Debt Cleanup - Research

**Researched:** 2026-02-22
**Domain:** Repository layer compliance, package discovery, import hygiene
**Confidence:** HIGH

## Summary

Phase 7 closes the last v1.0 gap: the REPO-02 requirement that every model is accessed exclusively through its repository. The investigation found two `session.add()` / `db_session.add()` calls in core that bypass the repo layer (one in `core/tasks.py`, one in `core/ensemble/pipeline.py`), plus one `session.get()` call in `core/tasks.py` that bypasses `EnsembleRunRepo.get()`. The `api.ensemble.schemas` import violation has already been fixed in the working tree (changed to `core.ensemble.schemas`), so criterion 2 is satisfied by the unstaged changes. The `pyproject.toml` package discovery issue requires adding `services*` and `gateway*` to the `packages.find.include` list in `api/pyproject.toml`.

All three fixes are mechanical substitutions with well-defined patterns already used elsewhere in the codebase. The existing 178 tests do not directly test `core/tasks.py` or `core/ensemble/pipeline.py` (taskiq tasks and VLM pipeline are integration-level), so the risk of regression is low as long as the function signatures and commit semantics are preserved.

**Primary recommendation:** Replace all direct `session.add()`, `session.get()`, and `db_session.add()` calls outside repositories in `core/` with their `Repo.create()`, `Repo.get()`, and `Repo.create()` equivalents. Fix `pyproject.toml` package discovery. Stage and commit the already-applied `core.ensemble` import rewiring.

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|-----------------|
| REPO-02 | One exhaustive CRUD repository per model (20 repos) in `core/repository/` | Repos exist for all 20 models. Two call sites bypass them: `core/tasks.py:103` (`session.add(EnsembleRun(...))`) and `core/ensemble/pipeline.py:266` (`db_session.add(annotation)`). Both have drop-in replacements via `EnsembleRunRepo.create()` and `AnnotationRepo.create()`. Additionally, `core/tasks.py:55` uses `session.get(EnsembleRun, run_id)` which should use `EnsembleRunRepo.get()`. |
</phase_requirements>

## Standard Stack

### Core

No new libraries needed. All changes use existing project infrastructure.

| Component | Location | Purpose | Status |
|-----------|----------|---------|--------|
| BaseRepository[T] | `core/repository/base.py` | Generic CRUD with `create()`, `get()`, `update()`, `delete()` | Exists, tested |
| EnsembleRunRepo | `core/repository/ensemble_run.py` | EnsembleRun-specific queries + inherited CRUD | Exists, tested |
| AnnotationRepo | `core/repository/annotation.py` | Annotation-specific queries + inherited CRUD | Exists, tested |
| setuptools | `api/pyproject.toml` | Package discovery via `[tool.setuptools.packages.find]` | Needs update |

## Architecture Patterns

### Pattern 1: Repository Create (Replace session.add)

**What:** Replace `session.add(Model(...))` + `commit` + `refresh` with `Repo.create(session, **kwargs)` + `commit`.

**When to use:** Every time a new model instance is created outside a repository.

**Current violation (`core/tasks.py:97-105`):**
```python
# VIOLATION: Direct session.add bypasses EnsembleRunRepo
run = EnsembleRun(
    episode_id=episode_id,
    status="pending",
    config=config.model_dump(),
    triggered_by=triggered_by,
)
session.add(run)
await session.commit()
await session.refresh(run)
```

**Correct pattern (from `core/features/ensemble_pipeline.py:64-71`):**
```python
# CORRECT: Uses EnsembleRunRepo.create()
run = await EnsembleRunRepo.create(
    db,
    episode_id=episode_id,
    status="pending",
    config=config_snapshot,
    triggered_by=triggered_by,
)
# Repo.create() does flush+refresh internally; caller still owns commit
await db.commit()
```

**Key semantic difference:** `BaseRepository.create()` calls `flush()` + `refresh()` but does NOT commit. The caller must still `await session.commit()` after. In `core/tasks.py`, the existing code does `session.add()` + `session.commit()` + `session.refresh()`, so the replacement would be `EnsembleRunRepo.create(session, ...)` + `session.commit()`. The `refresh()` is already handled by the repo.

### Pattern 2: Repository Get (Replace session.get)

**What:** Replace `session.get(Model, id)` with `Repo.get(session, id)`.

**Current violation (`core/tasks.py:55`):**
```python
# VIOLATION: Direct session.get bypasses EnsembleRunRepo
run = await session.get(EnsembleRun, run_id)
```

**Correct pattern:**
```python
from core.repository import EnsembleRunRepo
run = await EnsembleRunRepo.get(session, run_id)
```

**Note:** `BaseRepository.get()` uses `select().where(model.id == id)` which is functionally equivalent to `session.get()` but goes through the repo layer.

### Pattern 3: Pipeline Annotation Create (Replace db_session.add)

**What:** Replace `db_session.add(Annotation(...))` with `AnnotationRepo.create()`.

**Current violation (`core/ensemble/pipeline.py:251-266`):**
```python
# VIOLATION: Direct db_session.add bypasses AnnotationRepo
annotation = Annotation(
    episode_id=episode_id,
    vocabulary_id=vocabulary_id,
    version=1,
    status="draft",
    segments=segments,
    source="ai_ensemble",
    created_by=run.triggered_by,
)
annotation.metadata_ = {"ensemble_run_id": run_id, ...}
db_session.add(annotation)
```

**Correct pattern:**
```python
from core.repository import AnnotationRepo
annotation = await AnnotationRepo.create(
    db_session,
    episode_id=episode_id,
    vocabulary_id=vocabulary_id,
    version=1,
    status="draft",
    segments=segments,
    source="ai_ensemble",
    created_by=run.triggered_by,
)
annotation.metadata_ = {"ensemble_run_id": run_id, ...}
```

**Caveat:** The `metadata_` column is defined as `Column("metadata", JSONB)` (not `mapped_column`), so setting it after `create()` is valid -- the repo creates the row with kwargs, then the subsequent `annotation.metadata_ = {...}` modifies the already-flushed instance. The next `db_session.commit()` at line 279 persists the change. This is safe because `flush()` in `create()` writes the row, and `metadata_` is set before the commit.

### Pattern 4: pyproject.toml Package Discovery

**What:** Add `services*` and `gateway*` to the `packages.find.include` list so `pip install -e .` discovers all three layers.

**Current (`api/pyproject.toml`):**
```toml
[tool.setuptools.packages.find]
where = [".", ".."]
include = ["api*", "core*"]
```

**Correct:**
```toml
[tool.setuptools.packages.find]
where = [".", ".."]
include = ["api*", "core*", "services*", "gateway*"]
```

### Anti-Patterns to Avoid

- **Removing commit after EnsembleRunRepo.create():** The repo only flushes. The commit on line 104 must remain. Without it, the run ID would be available (flush assigned it) but not durable.
- **Passing `metadata_` to AnnotationRepo.create():** The column is named `metadata` in the DB but the Python attribute is `metadata_`. `BaseRepository.create()` uses `cls.model(**kwargs)`, so `metadata_=value` would work as a constructor kwarg. However, the existing pattern sets it after construction. Either approach works, but changing to kwargs requires verifying the `Column("metadata")` alias behavior with SQLAlchemy 2.0 constructor.
- **Removing the error handler in process_episode_task:** The `session.get(EnsembleRun, run_id)` on line 55 is inside an exception handler. Replacing with `EnsembleRunRepo.get()` is safe and straightforward.

## Don't Hand-Roll

Not applicable for this phase -- all changes use existing repo infrastructure.

## Common Pitfalls

### Pitfall 1: Commit Semantics Mismatch

**What goes wrong:** `BaseRepository.create()` does `flush()` + `refresh()` but NOT `commit()`. If the caller previously relied on `session.add()` + `session.commit()` as a pair, removing the `commit()` would leave data unflushed.

**Why it happens:** Misunderstanding the repo contract. The repo flushes (writes to DB buffer) but the caller owns the commit (writes to durable storage).

**How to avoid:** After replacing `session.add(x); await session.commit(); await session.refresh(x)` with `x = await Repo.create(session, ...)`, keep the `await session.commit()` call. Remove the `session.refresh()` call (repo already refreshed).

**Warning signs:** Data appears in the same transaction but is lost after connection close.

### Pitfall 2: Annotation metadata_ Column Alias

**What goes wrong:** The `Annotation.metadata_` attribute maps to a DB column named `metadata` (not `metadata_`). Using `metadata_=value` in `AnnotationRepo.create(**kwargs)` depends on SQLAlchemy's `__init__` accepting the Python attribute name.

**Why it happens:** The column is defined as `Column("metadata", JSONB)` -- a classic Column with a different Python attribute name than DB column name.

**How to avoid:** Set `annotation.metadata_` after `AnnotationRepo.create()` returns, matching the existing pattern. This avoids any ambiguity about constructor kwarg naming.

**Warning signs:** `TypeError: __init__() got an unexpected keyword argument 'metadata_'` or data silently not persisted.

### Pitfall 3: process_episode_task Error Handler Session State

**What goes wrong:** In the error handler (lines 54-59), the session may be in a rolled-back state after the exception from `run_ensemble_pipeline`. Calling `EnsembleRunRepo.get()` or `EnsembleRunRepo.update()` might fail if the session is invalidated.

**Why it happens:** SQLAlchemy's `AsyncSession` auto-rolls-back on exception in some configurations.

**How to avoid:** The current code uses `session.get()` which works on a fresh query. `EnsembleRunRepo.get()` uses `select()` which also works. The direct attribute assignment (`run.status = "failed"`) followed by `session.commit()` is fine because the session auto-begins a new transaction. Keep the same pattern but route through the repo.

**Warning signs:** `sqlalchemy.exc.PendingRollbackError` in the error handler.

### Pitfall 4: pyproject.toml Where Clause

**What goes wrong:** The `where = [".", ".."]` in `packages.find` means setuptools searches both the current directory and the parent. If `services/` and `gateway/` are at the same level as `api/` and `core/` (under `backend/`), they need to be discoverable from the `where` paths.

**Why it happens:** The `api/pyproject.toml` is inside the `api/` directory. `where = ["."]` means `api/` itself, and `where = [".."]` means `backend/`. So `core*`, `services*`, and `gateway*` are found via `..` (parent = `backend/`), and `api*` is found via `.` (current = `api/`).

**How to avoid:** Adding `services*` and `gateway*` to the `include` list is sufficient -- they're already on the search path via `..`.

**Warning signs:** `ModuleNotFoundError: No module named 'services'` when running from a clean venv with `pip install -e .`.

## Code Examples

### Fix 1: core/tasks.py process_batch_task (session.add -> EnsembleRunRepo.create)

```python
# Before (lines 88-105):
from core.database import async_session_factory
from core.ensemble.schemas import PipelineConfig
from core.models.ensemble_run import EnsembleRun

config = PipelineConfig(**(config_override or {}))
run_ids: list[str] = []

async with async_session_factory() as session:
    for episode_id in episode_ids:
        run = EnsembleRun(
            episode_id=episode_id,
            status="pending",
            config=config.model_dump(),
            triggered_by=triggered_by,
        )
        session.add(run)
        await session.commit()
        await session.refresh(run)
        run_ids.append(run.id)
        ...

# After:
from core.database import async_session_factory
from core.ensemble.schemas import PipelineConfig
from core.repository import EnsembleRunRepo

config = PipelineConfig(**(config_override or {}))
run_ids: list[str] = []

async with async_session_factory() as session:
    for episode_id in episode_ids:
        run = await EnsembleRunRepo.create(
            session,
            episode_id=episode_id,
            status="pending",
            config=config.model_dump(),
            triggered_by=triggered_by,
        )
        await session.commit()
        run_ids.append(run.id)
        ...
```

**Key changes:** (a) `EnsembleRun(...)` + `session.add()` replaced by `EnsembleRunRepo.create()`, (b) `session.refresh(run)` removed (repo already refreshes), (c) `from core.models.ensemble_run import EnsembleRun` replaced by `from core.repository import EnsembleRunRepo`.

### Fix 2: core/tasks.py process_episode_task error handler (session.get -> EnsembleRunRepo.get)

```python
# Before (lines 42-59):
from core.models.ensemble_run import EnsembleRun
...
run = await session.get(EnsembleRun, run_id)
if run and run.status != "failed":
    run.status = "failed"
    run.error_message = str(e)
    await session.commit()

# After:
from core.repository import EnsembleRunRepo
...
run = await EnsembleRunRepo.get(session, run_id)
if run and run.status != "failed":
    await EnsembleRunRepo.update(session, run_id, status="failed", error_message=str(e))
    await session.commit()
```

**Note:** Using `EnsembleRunRepo.update()` instead of direct attribute assignment keeps all mutations going through the repo. The `update()` method does `flush()` + `refresh()` internally, so the subsequent `commit()` is sufficient.

### Fix 3: core/ensemble/pipeline.py annotation creation (db_session.add -> AnnotationRepo.create)

```python
# Before (lines 249-266):
from core.models.annotation import Annotation

annotation = Annotation(
    episode_id=episode_id,
    vocabulary_id=vocabulary_id,
    version=1,
    status="draft",
    segments=segments,
    source="ai_ensemble",
    created_by=run.triggered_by,
)
annotation.metadata_ = {
    "ensemble_run_id": run_id,
    "ai_generated": True,
    "boundaries": boundaries,
    "agreement": agreement,
}
db_session.add(annotation)

# After:
from core.repository import AnnotationRepo

annotation = await AnnotationRepo.create(
    db_session,
    episode_id=episode_id,
    vocabulary_id=vocabulary_id,
    version=1,
    status="draft",
    segments=segments,
    source="ai_ensemble",
    created_by=run.triggered_by,
)
annotation.metadata_ = {
    "ensemble_run_id": run_id,
    "ai_generated": True,
    "boundaries": boundaries,
    "agreement": agreement,
}
```

**Note:** The `metadata_` assignment happens after `create()` returns. The repo's `flush()` has already written the initial row. The `metadata_` field is set on the returned ORM instance and will be persisted by the next `db_session.commit()` on line 279.

### Fix 4: api/pyproject.toml package include

```toml
# Before:
[tool.setuptools.packages.find]
where = [".", ".."]
include = ["api*", "core*"]

# After:
[tool.setuptools.packages.find]
where = [".", ".."]
include = ["api*", "core*", "services*", "gateway*"]
```

## State of the Art

Not applicable -- no library upgrades or paradigm shifts needed.

## Open Questions

1. **pipeline.py direct DB access scope**
   - What we know: `core/ensemble/pipeline.py` has 8 `db_session.get()` calls and many direct attribute mutations on `run` (e.g., `run.status = "running"`). The success criterion says "zero `session.add()` calls remain in `core/`" but does not mention `session.get()` or direct attribute mutations in `pipeline.py`.
   - What's unclear: Whether the `session.get()` and `setattr` patterns in `pipeline.py` should also be converted to repo calls in this phase.
   - Recommendation: For Phase 7, fix only what the success criteria mandate: the two `session.add()` / `db_session.add()` calls and the one `session.get()` in `core/tasks.py`. The `pipeline.py` refactoring is a larger effort best deferred to a future phase. The audit classified the pipeline's direct DB access as tech debt from Phase 3, not a REPO-02 violation.

2. **Unstaged working tree changes**
   - What we know: The working tree already has `core.ensemble.broker` and `core.ensemble.schemas` import rewiring in `core/tasks.py` (replacing `api.ensemble.*` imports). These changes are unstaged.
   - What's unclear: Whether these changes should be committed as part of Phase 7 or are already part of an in-progress branch operation.
   - Recommendation: Include the import rewiring in the Phase 7 commit. They directly satisfy success criterion 2.

3. **api/pyproject.toml deletion**
   - What we know: `api/pyproject.toml` is deleted from the working tree (unstaged deletion) but exists in git HEAD. It contains `[tool.setuptools.packages.find]`, `[tool.importlinter]`, `[tool.pytest.ini_options]`, and project dependencies.
   - What's unclear: Whether the deletion is intentional (part of the modular-implementation-unification branch) or accidental. If intentional, the `packages.find` fix needs to go in a different `pyproject.toml`.
   - Recommendation: If `api/pyproject.toml` is being deleted, the `[tool.setuptools.packages.find]` section should move to `backend/pyproject.toml` (which currently only has pytest config). The import-linter config should also be preserved somewhere. Investigate this during planning.

## Sources

### Primary (HIGH confidence)
- Direct codebase inspection of `core/tasks.py`, `core/ensemble/pipeline.py`, `core/repository/base.py`, `core/repository/ensemble_run.py`, `core/repository/annotation.py`
- `api/pyproject.toml` from git HEAD (committed version)
- `.planning/v1.0-MILESTONE-AUDIT.md` for gap identification
- `.planning/ROADMAP.md` for success criteria and phase scope
- `.planning/REQUIREMENTS.md` for REPO-02 definition

### Secondary (MEDIUM confidence)
- None needed -- all findings from direct code inspection

### Tertiary (LOW confidence)
- None

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH - No new dependencies; all changes use existing repo infrastructure verified by inspection
- Architecture: HIGH - Exact replacement patterns found in codebase (`ensemble_pipeline.py:64` shows correct `EnsembleRunRepo.create()` usage)
- Pitfalls: HIGH - All pitfalls derived from reading the actual `BaseRepository` implementation and understanding flush/commit semantics

**Research date:** 2026-02-22
**Valid until:** No expiration -- codebase-specific findings, no external dependency drift risk
