# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-02-21)

**Core value:** Every service is independently mountable and plug-and-play — compose any product by selecting which services to mount
**Current focus:** Tech debt cleanup -- REPO-02 gap closure

## Current Position

Phase: 7 of 7 (Tech Debt Cleanup)
Plan: 1 of 1 in current phase (1 complete)
Status: Complete
Last activity: 2026-02-22 - Completed 07-01: Replace ORM session calls with repository methods, consolidate pyproject.toml

Progress: [██████████████████] 100%

## Performance Metrics

**Velocity:**
- Total plans completed: 28
- Average duration: 5min
- Total execution time: 2.22 hours

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| 01-core-infrastructure | 4/4 | 16min | 4min |
| 02-repository-layer | 5/5 | 29min | 6min |
| 03-core-features | 6/6 | 31min | 5min |
| 04-service-extraction | 6/6 | 27min | 5min |

| 05-gateway-composition | 2/2 | 5min | 3min |
| 06-compatibility-and-quality | 3/3 | 23min | 8min |
| 07-tech-debt-cleanup | 1/1 | 2min | 2min |

**Recent Trend:**
- Last 5 plans: 05-02 (1min), 06-01 (8min), 06-02 (3min), 06-03 (12min), 07-01 (2min)
- Trend: Stable

*Updated after each plan completion*
| Phase 05 P01 | 4min | 2 tasks | 8 files |
| Phase 05 P02 | 1min | 1 tasks | 2 files |
| Phase 06 P01 | 8min | 3 tasks | 41 files |
| Phase 06 P02 | 3min | 2 tasks | 2 files |
| Phase 06 P03 | 12min | 2 tasks | 4 files |
| Phase 07 P01 | 2min | 2 tasks | 3 files |

## Accumulated Context

### Decisions

Decisions are logged in PROJECT.md Key Decisions table.
Recent decisions affecting current work:

- [Roadmap]: Build order is hard-constrained — core infrastructure before repos, repos before features, features before services, gateway last. Any deviation forces inline db.execute() in services.
- [Roadmap]: Dashboard service reads only from core/repository/* — it imports no sibling service. This is the canonical cross-domain reader pattern.
- [Roadmap]: Gateway owns all lifespan — taskiq broker starts in gateway/main.py, not in the ensemble sub-app. Sub-app lifespan behavior is version-dependent in Starlette; gateway-owns-lifespan sidesteps this.
- [02-05]: Services (config_audit, station_service, episode_lifecycle) included in db.add() elimination scope -- plan success criteria requires zero db.add() in services too.
- [02-05]: episode_lifecycle QcResult creation refactored to kwargs dict + Repo.create inside savepoint -- preserves race-safe pattern.
- [02-05]: QcAssignmentRepo lazy import in tasks.py promoted to top-level import for consistency.
- [02-05]: Unused model imports removed only when model class no longer directly referenced (kept for type hints and __table__.columns access).
- [03-01]: compatibility.py retains api.schemas.robot_config import until schemas move to core in a later plan.
- [03-01]: DomainError handler registered before general Exception handler in create_app() for correct priority.
- [03-01]: Aliased imports (DomainPermissionError, DomainValidationError) in main.py to avoid shadowing builtins.
- [Phase 03-02]: Kept EmailService singleton pattern per RESEARCH.md Pitfall 5 guidance
- [Phase 03-02]: station_lifecycle.py uses core.models.station import instead of api.models.station for core-only dependency chain
- [03-03]: Replaced api.utils.error_handling.sanitize_error_message with inline _short() using core.config.settings.debug in qc_analysis.py
- [03-03]: ROADMAP lifecycle functions (create_episode, complete_episode, discard_episode) extracted as orchestrators from inline router logic
- [03-03]: complete_episode and discard_episode assume caller has already set status and flushed -- matches existing router pattern
- [03-04]: No structural changes to dataset_aggregation -- pure copy with import rewiring (api.config -> core.config, api.database -> core.database)
- [Phase 03]: Replaced api.utils.error_handling with inline _short() using core.config.settings.debug in qc_analysis
- [Phase 03]: ROADMAP lifecycle functions extracted as thin orchestrators delegating to existing cascade functions
- [03-05]: ensemble_pipeline.py and annotation_lifecycle.py retain lazy api.ensemble imports (subsystem not yet migrated to core)
- [03-05]: dashboard.py is read-only -- imports only from core.repository, no sibling feature imports
- [03-05]: sync.py process_sync_batch accepts plain dicts for framework independence
- [03-05]: enrich_qc_response is synchronous (no db arg) -- transforms ORM data without DB access
- [03-06]: Deleted api/services/ entirely per CONTEXT.md locked decision -- no re-exports, no thin wrappers
- [03-06]: core/auth_middleware.py decode_access_token imported from core.features.auth (replaced inlined copy from Phase 1)
- [03-06]: api/services/__pycache__/ left as bytecode artifact -- not source code, no cleanup needed
- [quick-1]: Auth orchestrators use ValueError for auth failures (not DomainPermissionError) -- matches episode_lifecycle pattern. Router catches and maps to HTTP 401/403/410.
- [quick-1]: Lazy import of email_service in request_password_reset to avoid circular imports
- [quick-1]: Aliased orchestrator imports in router (login as auth_login, etc.) to avoid name collisions with endpoint function names
- [04-01]: Empty path routes ("") changed to "/" to avoid FastAPI 'Prefix and path cannot be both empty' error in services without prefix
- [04-01]: Invitations resend_invitation uses core.config.settings instead of api.config.settings for invite_token_expire_hours
- [04-01]: Users service combines users.py + me.py into single routes.py; /me/ prefix for operator self-service endpoints
- [04-01]: Hardware service combines camera_modules, saved_robot_configs, models into single routes.py with descriptive path prefixes
- [04-02]: Episodes and uploads S3 config imports use core.config not api.config -- both modules export MINIO_BUCKET, get_s3_config, get_s3_presign_config
- [04-02]: Sync inline schemas (SyncOperation, SyncPushRequest, SyncOperationError, SyncPushResponse) kept in services/sync/routes.py as service-local
- [04-02]: WebSocket endpoint included in stations service at /ws path, uses core.database.async_session_factory
- [04-03]: Collections service uses mixed route paths (/collections, /my/collections) with no APIRouter prefix -- gateway mounts at /api/v1
- [04-03]: Assignments list_assignments inline enrichment kept in routes (HTTP-layer response shaping, not business logic)
- [04-03]: Ensemble lazy import of api.ensemble.adapters.registry kept inside function body per Phase 3 pattern
- [04-03]: Dashboard has zero api.schemas imports -- pure core.features delegation
- [04-04]: core/tasks.py imports broker from api.ensemble.broker -- broker instance stays in api.ensemble, gateway owns lifespan
- [04-04]: api/ensemble/tasks.py kept as thin re-export from core.tasks for backward compatibility
- [04-04]: api/main.py updated to import from services/*/routes.py during transition to gateway
- [04-04]: core/features/ensemble_pipeline.py lazy imports updated from api.ensemble.tasks to core.tasks
- [04-05]: UserRepo.update replaces inline setattr in auth and users; approval workflow enrichment stays in route handler as orchestration
- [04-05]: TrialRepo.update called twice in update_trial: once for base fields, once for derived result/progress
- [04-05]: CollectionRepo.update used for archive/restore/assign_operators; update_collection PATCH left unchanged (already uses core.features)
- [04-06]: Re-export run_ensemble_pipeline from core.features.ensemble_pipeline rather than moving function body -- keeps api.ensemble adapter dependencies isolated
- [04-06]: Vocabularies version bump included in kwargs dict passed to VocabularyRepo.update rather than separate setattr
- [04-06]: Episodes removed explicit db.flush() since BaseRepo.update already does flush+refresh
- [05-01]: CORS allow_origins=["*"] with allow_credentials=False per HTTP spec (wildcard + credentials is browser-rejected)
- [05-01]: SERVICE_REGISTRY list-of-tuples pattern for declarative router mounting with startup logging
- [05-01]: Exception handlers imported from core.exception_handlers (reuse, not duplicate from api/main.py)
- [05-02]: SERVICE_NAMES reports 17 logical services (not 19 registry entries) -- me and ws are sub-routers of users and stations
- [05-02]: Health endpoint is public (no auth, no rate limit) for load balancer and uptime monitor accessibility
- [05-02]: api/main.py kept as thin re-export from gateway.main -- backward compatibility during Phase 6 transition
- [06-01]: test_models_for_station.py uses from tests.conftest import _session_factory (direct import from top-level conftest)
- [06-01]: Backend-level pyproject.toml created for pytest discovery (testpaths=["tests"]) rather than modifying api/pyproject.toml
- [06-01]: test_trials.py TEMPLATES_PATH updated with Path(__file__).resolve() chain to reach api/seed/ from new deeper location
- [06-02]: import-linter config in api/pyproject.toml with --config flag; root_packages excludes api (schemas not yet migrated to core)
- [06-02]: Zero violations on first run (162 files, 353 deps) -- no ignore_imports needed
- [06-02]: Schema drift script requires PostgreSQL -- syntax-validated but not runtime-tested
- [06-03]: CI workflow at repository root (.github/workflows/quality.yml) with working directory set to teleop-manager/backend
- [06-03]: follow_redirects=True added to httpx AsyncClient in conftest.py -- fixes 75/178 test failures from 307 trailing-slash redirects
- [06-03]: Constraint alignment migration created to sync NOT NULL, enum, and unique constraints between models and database
- [06-03]: Synchronous PostgreSQL driver for alembic, async driver for pytest in CI workflow
- [07-01]: EnsembleRunRepo.update() replaces direct attribute assignment in process_episode_task error handler -- repo does flush+refresh, caller owns commit
- [07-01]: annotation.metadata_ assigned AFTER AnnotationRepo.create() to avoid Column alias ambiguity (per research Pitfall 2)
- [07-01]: pyproject.toml where=["."] since file is at backend/ level (was [".", ".."] when inside api/)

### Pending Todos

None yet.

### Quick Tasks Completed

| # | Description | Date | Commit | Directory |
|---|-------------|------|--------|-----------|
| 1 | Extract auth workflow orchestrators to core/features/auth.py | 2026-02-22 | 23f807d | [1-extract-auth-workflow-orchestrators-to-c](./quick/1-extract-auth-workflow-orchestrators-to-c/) |

### Blockers/Concerns

- [Phase 1]: RESOLVED -- core/models/__init__.py FK-ordered import sequence derived and verified in Plan 02 (25 tables, all FK dependencies satisfied).
- [Phase 5]: The existing lazy import in sync.py and the Trial/Collection cross-domain coupling require explicit design decisions before coding the sync service. Flag for deeper review during Phase 5 planning.
- [Phase 6]: Taskiq task serialization module path under taskiq 0.12.1 — verify that refactoring the task function's module path does not break in-flight task deserialization. Mitigation: empty queue before deployment.
- [Phase 6]: Starlette sub-application lifespan behavior is version-dependent. Spike a minimal gateway + mounted sub-app + taskiq broker before implementing the full ensemble service.

## Session Continuity

Last session: 2026-02-22
Stopped at: Completed 07-01-PLAN.md (Tech debt cleanup: REPO-02 gap closure, pyproject.toml consolidation)
Resume file: None
