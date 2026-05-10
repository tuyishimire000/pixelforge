---
phase: 04-service-extraction
verified: 2026-02-22T05:00:00Z
status: passed
score: 15/15 must-haves verified
re_verification: true
  previous_status: gaps_found
  previous_score: 13/15
  gaps_closed:
    - "Route handlers are thin delegators to core.features.* — no inline business logic (all 9 services with setattr+db.commit() patterns now delegate to XRepo.update())"
    - "core/tasks.py task bodies are delegated to core.features.ensemble_pipeline (import path corrected; re-export added to core.features.ensemble_pipeline)"
  gaps_remaining: []
  regressions: []
human_verification:
  - test: "Start any service with uvicorn and hit GET /health"
    expected: "Returns HTTP 200 with {\"status\": \"ok\"} body"
    why_human: "Import-time check cannot confirm the HTTP response — FastAPI routing is verified structurally but not at runtime"
  - test: "Submit an ensemble batch trigger and verify a taskiq task is dispatched to the broker"
    expected: "process_batch_task is picked up by a worker, individual process_episode_task entries dispatched per episode"
    why_human: "Requires a running broker (Redis/RabbitMQ) and worker — cannot verify dispatch end-to-end from static analysis"
---

# Phase 4: Service Extraction — Verification Report

**Phase Goal:** All 17 services exist as independent FastAPI sub-applications under `services/`; each has its own `app.py`, `routes.py`, and `GET /health` endpoint; route handlers are thin delegators to `core.features.*`; no service imports from any sibling service; the `api/routers/` directory is deleted after all routers are migrated; the ensemble service's taskiq task definitions exist in `core` (not in the sub-app's lifespan)
**Verified:** 2026-02-22
**Status:** passed
**Re-verification:** Yes — after gap closure (Plans 04-05 and 04-06)

---

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | All 17 services exist under `services/` as packages | VERIFIED | `ls services/` shows all 17 directories; `wc` confirms exactly 17 |
| 2 | Each service has its own standalone `app = FastAPI()` instance | VERIFIED | All 17 `app.py` files contain `app = FastAPI()` |
| 3 | Each service has `GET /health` returning `{"status": "ok"}` | VERIFIED | All 17 `app.py` files contain `@app.get("/health")` — confirmed by grep count = 17 |
| 4 | Each service registers domain exception handlers | VERIFIED | All 17 `app.py` files call `register_domain_handlers(app)` |
| 5 | Route handlers have no direct `db.execute()` calls | VERIFIED | Global grep of `services/` for `db.execute(` returns zero results |
| 6 | Route handlers have no inline business logic (setattr/mutation on ORM models) | VERIFIED | Global grep of `services/` for `setattr` returns zero results in `.py` source files; all PATCH/update/archive/restore handlers now delegate to `XRepo.update()` across all 9 previously-flagged services (auth, users, hardware, trials, collections, stations, tasks, vocabularies, episodes). The only remaining `setattr` is in `qc/routes.py` on a Pydantic response object — response shaping, not ORM mutation. |
| 7 | No service imports from any sibling service | VERIFIED | grep for `from services.` in `routes.py` files returns zero results; `app.py` self-imports (`from services.X.routes import router`) are not cross-service violations |
| 8 | No `api.middleware.*`, `api.database`, or `api.models` imports in services | VERIFIED | grep returns zero results |
| 9 | No `api.config` imports in services (S3 config from `core.config`) | VERIFIED | episodes, uploads, qc all import from `core.config` |
| 10 | `api/routers/` directory is deleted | VERIFIED | `ls api/routers/` returns "No such file or directory" |
| 11 | No `api.routers` references anywhere in codebase | VERIFIED | grep of backend for `from api.routers` returns zero results |
| 12 | `api/main.py` imports routers from `services/*/routes.py` | VERIFIED | All 17 `include_router` calls source from `services.{name}.routes`; comment confirms "api/routers/ deleted" |
| 13 | `core/tasks.py` exists with `@broker.task` decorated task definitions | VERIFIED | `process_episode_task` and `process_batch_task` with `@broker.task` exist in `core/tasks.py` |
| 14 | `core/tasks.py` imports `run_ensemble_pipeline` from `core.features.ensemble_pipeline` | VERIFIED | Line 41: `from core.features.ensemble_pipeline import run_ensemble_pipeline` (lazy, inside task body). `core/features/ensemble_pipeline.py` re-exports it via `from api.ensemble.pipeline import run_ensemble_pipeline  # noqa: F401`. No `from api.ensemble.pipeline import` remains in `core/tasks.py`. |
| 15 | Route paths are relative — no `/api/v1/` prefixes in route decorators | VERIFIED | grep for `"/api/` in services returns zero results |

**Score:** 15/15 truths verified

---

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `teleop-manager/backend/core/rate_limit.py` | `limiter`, `station_limiter`, `sync_limiter` from `core.config` | VERIFIED | All 3 limiter instances present |
| `teleop-manager/backend/core/exception_handlers.py` | `register_domain_handlers(app)` factory | VERIFIED | Factory registers DomainError + Exception handlers; maps NotFoundError→404, ConflictError→409, DomainPermissionError→403, DomainValidationError→422 |
| `teleop-manager/backend/core/tasks.py` | `@broker.task` decorated task wrappers importing from `core.features.ensemble_pipeline` | VERIFIED | `process_episode_task` lazy-imports `run_ensemble_pipeline` from `core.features.ensemble_pipeline` (line 41). Commit bef28c4 closed gap. |
| `teleop-manager/backend/core/features/ensemble_pipeline.py` | Re-exports `run_ensemble_pipeline` from `api.ensemble.pipeline` | VERIFIED | Line 13: `from api.ensemble.pipeline import run_ensemble_pipeline  # noqa: F401`. Commit bef28c4. |
| `teleop-manager/backend/services/auth/app.py` | Standalone FastAPI sub-app with `/health` | VERIFIED | `app = FastAPI()`, `register_domain_handlers(app)`, `@app.get("/health")`, `app.include_router(router)` |
| `teleop-manager/backend/services/auth/routes.py` | update_profile delegates to `UserRepo.update` | VERIFIED | Line 149: `updated = await UserRepo.update(db, current_user.id, **kwargs)`. Zero setattr on ORM model. Commit c92d209. |
| `teleop-manager/backend/services/users/routes.py` | update_user delegates to `UserRepo.update` | VERIFIED | Line 114: `updated = await UserRepo.update(db, user_id, **updates)`. Commit c92d209. |
| `teleop-manager/backend/services/hardware/routes.py` | 3 PATCH handlers delegate to CameraModuleRepo/SavedRobotConfigRepo/ModelRepo.update | VERIFIED | Lines 58, 121, 229: `CameraModuleRepo.update`, `SavedRobotConfigRepo.update`, `ModelRepo.update`. Commit c92d209. |
| `teleop-manager/backend/services/trials/routes.py` | update_trial delegates to `TrialRepo.update` | VERIFIED | Lines 59 and 70: two `TrialRepo.update` calls (base fields + derived eval criteria). Commit 6247197. |
| `teleop-manager/backend/services/collections/routes.py` | archive/restore/assign_operators delegate to `CollectionRepo.update` | VERIFIED | Lines 123, 139, 230: `CollectionRepo.update`. Commit 6247197. |
| `teleop-manager/backend/services/stations/routes.py` | update_station delegates to `StationRepo.update` | VERIFIED | Line 87: `updated = await StationRepo.update(db, station_id, **updates)`. Config change logging preserved after repo call. Commit 5924fab. |
| `teleop-manager/backend/services/tasks/routes.py` | archive/restore/update/aggregation-job delegate to TaskRepo/TaskDatasetRepo.update | VERIFIED | Lines 144, 161, 182, 317: four `Repo.update` calls covering all previously-flagged handlers. Commit 5924fab. |
| `teleop-manager/backend/services/vocabularies/routes.py` | update/archive delegate to `VocabularyRepo.update` with version bump in kwargs | VERIFIED | Lines 93 and 108: `VocabularyRepo.update` in both handlers; version bump passed as kwarg. Commit 5924fab. |
| `teleop-manager/backend/services/episodes/routes.py` | update_episode delegates to `EpisodeRepo.update` | VERIFIED | Line 151: `updated = await EpisodeRepo.update(db, episode_id, **updates)`. Status transitions preserved after repo call. Commit 5924fab. |
| `teleop-manager/backend/services/invitations/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/hardware/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/vocabularies/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/stations/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/tasks/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/sync/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/uploads/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/collections/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/qc/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/annotations/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/assignments/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/ensemble/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/services/dashboard/app.py` | Standalone FastAPI sub-app | VERIFIED | Same template pattern |
| `teleop-manager/backend/api/routers/` | DELETED — must not exist | VERIFIED | Directory does not exist |

---

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|-----|--------|---------|
| `services/auth/routes.py` | `core.features.auth` | `from core.features.auth import` | VERIFIED | 8 functions imported: `login`, `register_user`, `refresh_tokens`, `accept_invitation`, `request_password_reset`, `reset_password`, `hash_password`, `verify_password` |
| `services/auth/routes.py` | `core.repository.UserRepo` | `UserRepo.update(db, current_user.id, **kwargs)` | VERIFIED | Line 149: `updated = await UserRepo.update(db, current_user.id, **kwargs)` |
| `services/users/routes.py` | `core.repository.UserRepo` | `UserRepo.update(db, user_id, **updates)` | VERIFIED | Line 114: `updated = await UserRepo.update(db, user_id, **updates)` |
| `services/hardware/routes.py` | `core.repository.CameraModuleRepo` | `CameraModuleRepo.update(db, module_id, **kwargs)` | VERIFIED | Lines 58, 121, 229 cover all 3 hardware PATCH handlers |
| `services/trials/routes.py` | `core.repository.TrialRepo` | `TrialRepo.update(db, trial_id, **kwargs)` | VERIFIED | Lines 59 and 70 |
| `services/collections/routes.py` | `core.repository.CollectionRepo` | `CollectionRepo.update(db, collection_id, ...)` | VERIFIED | Lines 123, 139, 230 |
| `services/stations/routes.py` | `core.repository.StationRepo` | `StationRepo.update(db, station_id, **updates)` | VERIFIED | Line 87 |
| `services/tasks/routes.py` | `core.repository.TaskRepo` | `TaskRepo.update(db, task_id, ...)` | VERIFIED | Lines 144, 161, 182, 317 |
| `services/vocabularies/routes.py` | `core.repository.VocabularyRepo` | `VocabularyRepo.update(db, vocabulary_id, **updates)` | VERIFIED | Lines 93 and 108 |
| `services/episodes/routes.py` | `core.repository.EpisodeRepo` | `EpisodeRepo.update(db, episode_id, **updates)` | VERIFIED | Line 151 |
| `services/*/app.py` | `core.exception_handlers` | `register_domain_handlers(app)` | VERIFIED | All 17 services call `register_domain_handlers(app)` |
| `services/stations/routes.py` | `core.features.station_lifecycle` | `from core.features.station_lifecycle import` | VERIFIED | `approve_station`, `log_station_event`, `process_heartbeat`, `register_station`, `rotate_station_key` imported |
| `services/episodes/routes.py` | `core.config` (S3) | `from core.config import MINIO_BUCKET` | VERIFIED | `MINIO_BUCKET, get_s3_config, get_s3_presign_config` from `core.config` |
| `services/collections/routes.py` | `core.features.collection_lifecycle` | `from core.features.collection_lifecycle import` | VERIFIED | Import confirmed |
| `services/dashboard/routes.py` | `core.features.dashboard` | `from core.features.dashboard import` | VERIFIED | `get_activity_feed`, `get_admin_summary`, `get_dashboard_overview` imported |
| `core/tasks.py` | `core.features.ensemble_pipeline` | `from core.features.ensemble_pipeline import run_ensemble_pipeline` | VERIFIED | Line 41 in `process_episode_task`; `core/features/ensemble_pipeline.py` re-exports from `api.ensemble.pipeline`. Gap closed by commit bef28c4. |

---

### Requirements Coverage

| Requirement | Source Plan | Description | Status | Evidence |
|-------------|-------------|-------------|--------|----------|
| SRVC-01 | 04-01 | `services/auth/` — login, JWT, refresh, password reset | SATISFIED | `services/auth/routes.py` has login, refresh, register, me, accept-invite, forgot-password, reset-password, PATCH /me. update_profile delegates to UserRepo.update. |
| SRVC-02 | 04-01 | `services/users/` — user CRUD, roles, profile (me) | SATISFIED | `services/users/routes.py` combines users CRUD + me self-service; update_user delegates to UserRepo.update |
| SRVC-03 | 04-01 | `services/invitations/` — email invitations | SATISFIED | `services/invitations/app.py` and `routes.py` exist and are substantive |
| SRVC-04 | 04-02 | `services/stations/` — station lifecycle, heartbeats, approval | SATISFIED | `services/stations/routes.py` has CRUD, TOFU, heartbeat, events, key rotation, WebSocket; update_station delegates to StationRepo.update |
| SRVC-05 | 04-01 | `services/hardware/` — camera modules, robot configs, ML models | SATISFIED | `services/hardware/routes.py` with 3 PATCH handlers all delegating to CameraModuleRepo/SavedRobotConfigRepo/ModelRepo.update |
| SRVC-06 | 04-02 | `services/tasks/` — task definitions, config auditing | SATISFIED | archive/restore/update/aggregation-job all delegate to TaskRepo/TaskDatasetRepo.update; config audit logging preserved |
| SRVC-07 | 04-03 | `services/collections/` — collection lifecycle, operator assignments | SATISFIED | archive/restore/assign_operators delegate to CollectionRepo.update; update_collection PATCH uses core.features |
| SRVC-08 | 04-02 | `services/trials/` — trial management | SATISFIED | update_trial delegates to TrialRepo.update with derived eval criteria update as second call |
| SRVC-09 | 04-02 | `services/episodes/` — episode lifecycle, S3 presigning | SATISFIED | EpisodeRepo.update replaces setattr loop; status transition side effects preserved |
| SRVC-10 | 04-02 | `services/sync/` — offline station batch sync | SATISFIED | Delegates to `core.features.sync.process_sync_batch` |
| SRVC-11 | 04-02 | `services/uploads/` — dataset uploads, state machine | SATISFIED | S3 presigning from `core.config` |
| SRVC-12 | 04-03 | `services/qc/` — quality control, Z-score analysis | SATISFIED | Only `setattr` is on Pydantic response object (response shaping); no ORM inline mutation |
| SRVC-13 | 04-03 | `services/annotations/` — annotation CRUD, versioning | SATISFIED | `services/annotations/routes.py` is substantive |
| SRVC-14 | 04-03 | `services/assignments/` — annotator queuing, review workflow | SATISFIED | `services/assignments/routes.py` is substantive |
| SRVC-15 | 04-01 | `services/vocabularies/` — label vocabularies, merging | SATISFIED | VocabularyRepo.update in both update/archive handlers; version bump in kwargs |
| SRVC-16 | 04-03 | `services/ensemble/` — VLM pipeline, batch runs, cost reporting | SATISFIED | Lazy `api.ensemble.adapters.registry` import inside function body preserved |
| SRVC-17 | 04-03 | `services/dashboard/` — analytics, activity feed, metrics | SATISFIED | Pure delegation to `core.features.dashboard` |
| SRVC-18 | 04-01, 04-02, 04-03, 04-04 | Each service has own `app.py` with standalone `FastAPI()` instance | SATISFIED | All 17 `app.py` files verified with `app = FastAPI()` and `GET /health` |
| QUAL-02 | 04-01, 04-02, 04-03, 04-04 | Each service exposes `GET /health` endpoint | SATISFIED | All 17 `app.py` files confirmed by grep count = 17 |

**All 19 requirement IDs satisfied.** No orphaned requirements — SRVC-01 through SRVC-18 and QUAL-02 are all mapped to Phase 4 and verified in codebase.

---

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| `services/qc/routes.py` | 130 | `setattr(resp, field, QcMetricStats(...))` on Pydantic response object | Info | Response shaping, not ORM mutation — acceptable per Plan 04-06 explicit note |
| `core/tasks.py` | 41, 56 | `process_batch_task` still has lazy `from api.ensemble.schemas import PipelineConfig` inside task body | Info | Schema import, not feature function — consistent with Phase 4 decision to keep schemas in api.*. Does not affect ROADMAP success criteria. |

**No blocker or warning anti-patterns.** Both remaining Info items are explicitly accepted per plan decisions.

---

### Human Verification Required

#### 1. Service Health Endpoint Responds at Runtime

**Test:** Run `uvicorn services.auth.app:app --port 8001` from `teleop-manager/backend/` and issue `curl http://localhost:8001/health`
**Expected:** HTTP 200 with body `{"status": "ok"}`
**Why human:** Static analysis confirms the handler exists and is registered; runtime confirmation requires a live FastAPI + uvicorn process with real Python environment and dependencies installed

#### 2. Taskiq Task Dispatch End-to-End

**Test:** With gateway running and a taskiq worker active, POST to `/api/v1/ensemble/batch` with valid episode IDs
**Expected:** `process_batch_task` is picked up by the worker; individual `process_episode_task` entries are dispatched per episode; EnsembleRun records created in database
**Why human:** Requires running broker (Redis/RabbitMQ), worker process, and database — cannot verify dispatch chain from static analysis

---

### Gap Closure Summary

**Previous status:** gaps_found (13/15 truths verified)

**Gap 1 CLOSED — Inline ORM mutations in PATCH/update route handlers:**

Plans 04-05 and 04-06 (commits c92d209, 6247197, 5924fab) eliminated inline `setattr + db.commit()` patterns from all 9 services:
- auth, users, hardware, trials, collections (Plan 04-05 / commits c92d209, 6247197)
- stations, tasks, vocabularies, episodes (Plan 04-06 / commit 5924fab)

All 9 services now call `XRepo.update(db, id, **kwargs)` for ORM field mutations. Side effects (config audit logging, eval criteria derivation, version bumps, status transitions, completion timestamps) are preserved correctly around the repo call. The `qc` service's `setattr` on a Pydantic response object was confirmed as response shaping — no change required.

**Gap 2 CLOSED — `core/tasks.py` import path:**

Plan 04-06 Task 2 (commit bef28c4) added a re-export to `core/features/ensemble_pipeline.py`:
```python
from api.ensemble.pipeline import run_ensemble_pipeline  # noqa: F401
```

And updated `core/tasks.py` `process_episode_task` to:
```python
from core.features.ensemble_pipeline import run_ensemble_pipeline
```

The PLAN 04-04 key_link `from core.features.ensemble_pipeline import` is now satisfied. ROADMAP SC-6 was already met; the PLAN-level key_link is now also met.

**No regressions detected:** All 13 previously-passing truths remain verified (17 services, health endpoints, no cross-service imports, no api.routers references, api/main.py wiring, etc.).

---

_Verified: 2026-02-22_
_Verifier: Claude (gsd-verifier)_
_Re-verification after: Plans 04-05 (c92d209, 6247197) and 04-06 (5924fab, bef28c4)_
