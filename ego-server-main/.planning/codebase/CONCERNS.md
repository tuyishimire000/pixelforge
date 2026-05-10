# Codebase Concerns

**Analysis Date:** 2026-02-22

---

## Security Considerations

**Insecure Default Secrets:**
- Risk: `jwt_secret` defaults to `"change-me-in-production"` and `MINIO_SECRET_KEY` defaults to `"changeme-in-production"`. If env vars are not set in production, any attacker can forge JWT tokens or access all S3 objects.
- Files: `teleop-manager/backend/core/config.py:11`, `teleop-manager/backend/core/config.py:55`, `teleop-manager/backend/worker/config.py:12`
- Current mitigation: None — there is no startup assertion that rejects default values.
- Recommendations: Add a startup check that panics if `jwt_secret == "change-me-in-production"` when `TELEOP_DEBUG=false`. Consider using `SecretStr` from pydantic-settings to prevent accidental logging.

**`debug=True` Default Leaks Internal Errors:**
- Risk: `settings.debug = True` is the hardcoded default in `config.py`. The global exception handler at `core/exception_handlers.py:41` returns full exception details (first 200 chars of `str(exc)`) to HTTP clients when `debug=True`. In production without an explicit `TELEOP_DEBUG=false` env var, stack trace fragments are returned to API consumers.
- Files: `teleop-manager/backend/core/config.py:19`, `teleop-manager/backend/core/exception_handlers.py:41`
- Current mitigation: None — must be explicitly disabled.
- Recommendations: Flip default to `debug: bool = False`. Require `TELEOP_DEBUG=true` to opt in.

**CORS Wildcard `allow_origins=["*"]` Ignores Config:**
- Risk: The gateway mounts `CORSMiddleware(allow_origins=["*"])` hardcoded, ignoring the `settings.cors_origins` field that lists only `localhost` origins. Any origin can make cross-origin requests to the API.
- Files: `teleop-manager/backend/gateway/main.py:137`, `teleop-manager/backend/core/config.py:16`
- Current mitigation: The code comment says `"user-locked decision"` — this is intentional for the current deployment model (Tauri desktop app can reach any origin). This is acceptable only if the API relies purely on token authentication (no cookies), which it does.
- Recommendations: Document the rationale more explicitly. If a web-hosted manager UI is deployed publicly, re-evaluate.

**Password Complexity: Minimum Length Only:**
- Risk: Password validation only enforces `min_length=8`. No uppercase, special characters, or digit requirements. Weak passwords like `"aaaaaaaa"` are accepted.
- Files: `teleop-manager/backend/core/schemas/auth.py:15`, `teleop-manager/backend/core/schemas/user.py:11`
- Current mitigation: `bcrypt` hashing protects stored passwords.
- Recommendations: Add a pydantic `@field_validator` to enforce complexity rules (mix of character classes).

**Seed Data Uses Weak Admin Credentials:**
- Risk: The seed script creates an admin account with password `"admin123"`. If run against a production database accidentally, or if a developer uses it for staging, the admin account is trivially compromised.
- Files: `teleop-manager/backend/scripts/seed_test_data.py:54`
- Current mitigation: Seed script is separate from production deployment.
- Recommendations: Remove the hardcoded `admin123` credential even from scripts; instead generate a random password and print it to stdout once.

**Pending Stations Can Send Heartbeats and Events:**
- Risk: `verify_station_signature` (used for heartbeat and events routes) does not check `approval_status`. A TOFU-registered but not-yet-approved station can continuously write heartbeat and event rows to the database, potentially abusing storage.
- Files: `teleop-manager/backend/core/station_auth.py:10-44`, `teleop-manager/backend/services/stations/routes.py:151-188`
- Current mitigation: `require_approved_station` is used for the sync/data-push route. Heartbeats from pending stations are allowed by design.
- Recommendations: Add a configurable option to reject heartbeats from `rejected` stations. Evaluate whether pending stations accumulating heartbeat rows is a concern.

---

## Performance Bottlenecks

**WebSocket Station Feed: Per-Poll DB Session + Unbounded `StationRepo.list`:**
- Problem: The station WebSocket handler at `services/stations/routes.py:292-306` opens a new `async_session_factory()` context and calls `StationRepo.list(db)` (no limit, no filter) on every 2-second tick. `BaseRepository.list` returns all stations in a single query with no pagination.
- Files: `teleop-manager/backend/services/stations/routes.py:292-306`, `teleop-manager/backend/core/repository/base.py:33-40`
- Cause: No connection pool sharing across WebSocket iterations; new session per poll.
- Improvement path: Cache station snapshots in-process or use a `SELECT status, last_heartbeat FROM stations` projection query instead of full ORM object hydration. Alternatively, push updates from the heartbeat handler to connected WebSocket clients rather than polling.

**`EpisodeRepo.list_by_collection` Has No Limit:**
- Problem: `list_by_collection` returns all episodes for a collection as a Python list. In `services/episodes/routes.py:29`, this is returned directly as an API response with no pagination. A collection with 10,000 episodes loads all rows into memory simultaneously.
- Files: `teleop-manager/backend/core/repository/episode.py:16-23`, `teleop-manager/backend/services/episodes/routes.py:29`
- Cause: No `limit`/`offset` in the base query.
- Improvement path: Add `limit` and `offset` parameters to the endpoint and repository method. Return a paginated response schema.

**`TrialRepo.list_by_collection` Has No Limit:**
- Problem: Same issue as episodes — `list_by_collection` in trials repository returns all rows.
- Files: `teleop-manager/backend/core/repository/trial.py:15-22`, `teleop-manager/backend/services/trials/routes.py:22`
- Cause: No pagination.
- Improvement path: Add pagination to trial listing endpoint.

**Dataset Aggregation: Hardcoded 12-Thread S3 Pool:**
- Problem: `_MAX_S3_WORKERS = 12` is hardcoded. During aggregation, multiple `ThreadPoolExecutor(max_workers=12)` pools can be created (one per stage: video copy, parquet, archive). On a constrained worker host, this can spawn up to 48+ threads simultaneously.
- Files: `teleop-manager/backend/core/features/dataset_aggregation.py:29`, lines `242`, `578`, `620`, `674`
- Cause: Thread count is not configurable via environment.
- Improvement path: Expose `WORKER_S3_MAX_THREADS` env var and reference it. Reuse a single pool across stages when possible.

**QC Analysis: Dense `except Exception` Swallowing:**
- Problem: `qc_analysis.py` contains 15+ bare `except Exception` clauses, many with `pass` or just logging. If a metric computation silently fails, the QC result is written with `None` values and the episode may be incorrectly graded as `needs_review` rather than failing loudly.
- Files: `teleop-manager/backend/core/features/qc_analysis.py` — lines `114`, `139`, `159`, `171`, `188`, `204`, `221`, `231`, `247`, `276`, `304`, `615`, `648`, `684`, `697`
- Cause: Defensive coding intended to prevent one metric failing from aborting the full analysis.
- Improvement path: Distinguish between "metric unavailable" (return `None`) and "analysis crashed" (re-raise). Add a structured `failures: list[str]` field to `QcMetrics` so callers can see which metrics failed.

**S3 Client Created Per Call:**
- Problem: `get_s3_client()` and `get_s3_presign_client()` in `core/s3.py` call `boto3.client(...)` on every invocation. The docstring notes "clients are cheap config containers" but each call creates a new urllib3 connection pool.
- Files: `teleop-manager/backend/core/s3.py:13-18`, `teleop-manager/backend/core/features/qc_lifecycle.py:235`, `teleop-manager/backend/core/features/episode_lifecycle.py:34`
- Cause: No client caching/singleton.
- Improvement path: Use a module-level `lru_cache` or singleton pattern to reuse the boto3 client when config has not changed.

---

## Tech Debt

**`StationEvent` (Heartbeat) Table Has No Retention Policy:**
- Issue: Every heartbeat from every station is written as a new `StationEvent` row. At 120 heartbeats/minute per station with no purge mechanism, a 10-station deployment generates ~1,800 rows/minute or ~2.5M rows/day. There is no cleanup job, TTL index, or archival strategy.
- Files: `teleop-manager/backend/core/models/station.py:48-56`, `teleop-manager/backend/core/features/station_lifecycle.py:58-66`
- Impact: The `station_events` table will grow without bound, degrading query performance over weeks of operation.
- Fix approach: Add a nightly cleanup job or Postgres partitioning/archival. Consider not persisting heartbeat events at all — update only the `Station.last_heartbeat` column instead.

**`cors_origins` Config Field Is Dead Code:**
- Issue: `Settings.cors_origins` in `core/config.py:16` defines a list of allowed origins, but the gateway at `gateway/main.py:137` hardcodes `allow_origins=["*"]` and never reads `settings.cors_origins`.
- Files: `teleop-manager/backend/core/config.py:16`, `teleop-manager/backend/gateway/main.py:137`
- Impact: Configuration drift — operators who set `TELEOP_CORS_ORIGINS` in their env file get no effect.
- Fix approach: Either remove `cors_origins` from Settings and document the `"*"` decision explicitly, or use `settings.cors_origins` in the gateway CORS middleware.

**`dora` Operator Nodes Use `print()` Instead of Structured Logging:**
- Issue: 147 `print()` calls exist across dora operator nodes (`leader_node.py`, `control_node.py`, `recorder_node.py`, etc.). These bypass the Python logging system, preventing log level control, structured output, and centralized log aggregation.
- Files: `teleop-manager/backend/dora/operators/python/leader_node.py` (15+ print calls), `teleop-manager/backend/dora/operators/python/control_node.py:788-794`, `teleop-manager/backend/dora/operators/python/recorder_node.py:89-273`
- Impact: Production robot logs cannot be filtered by severity. Errors are mixed with status messages in stdout.
- Fix approach: Replace `print()` with `logger = logging.getLogger(__name__)` and use `logger.info/warning/error`. Since dora nodes run as subprocesses, configure `basicConfig` in the node entry point.

**`eslint-disable-next-line react-hooks/exhaustive-deps` Suppressed Warning:**
- Issue: A React hooks dependency violation is suppressed in `task-wizard.tsx:191`. This can lead to stale closure bugs where the effect does not re-run when dependencies change.
- Files: `teleop-manager/frontend/webapp/src/components/tasks/task-wizard.tsx:191`
- Impact: Potential stale state in the task creation wizard, which is a primary user flow.
- Fix approach: Add the missing dependency to the dependency array, or refactor the effect to use `useCallback`/`useRef` to stabilize references.

**Station Episodes Tab Is a Stub:**
- Issue: The station detail page has a placeholder `{/* TODO: Add episodes tab... */}` tab showing "Coming soon" with no implementation. The comment cites a missing `station_id` filter in the episodes API.
- Files: `teleop-manager/frontend/webapp/src/pages/station-detail.tsx:461-471`
- Impact: Operators cannot view episode history per station from the UI.
- Fix approach: Add `station_id` filter parameter to `EpisodeRepo.list_recent` and the episodes service route, then implement the tab component.

**Health Endpoint Is Static — Does Not Check DB or Dependencies:**
- Issue: `GET /health` at `gateway/main.py:152-155` always returns `{"status": "ok", "services": {all_ok}}` without performing any real probe. It never checks if the database is reachable, MinIO is accessible, or taskiq broker is running.
- Files: `teleop-manager/backend/gateway/main.py:151-155`
- Impact: Load balancers and monitoring systems will see a healthy response even when the database is down.
- Fix approach: Add a lightweight DB ping (`SELECT 1`) in the health handler and surface individual service status.

**Aggregation Worker Uses Polling, Not Pub/Sub:**
- Issue: The worker polls the API via HTTP every 30 seconds (`POLL_INTERVAL_SECS=30`) to check for queued aggregation jobs. The API is also polled by the frontend every 2 seconds (`refetchInterval=2000`) during aggregation to show progress. This means the UI can lag by up to 32 seconds before a job is claimed.
- Files: `teleop-manager/backend/worker/main.py:48-59`, `teleop-manager/frontend/webapp/src/lib/api/task-datasets.ts:30-32`
- Impact: Poor UX during the aggregation trigger-to-start transition.
- Fix approach: Reduce the default `WORKER_POLL_INTERVAL` to 5 seconds, or implement a push mechanism via WebSocket or a lightweight message queue (taskiq broker already exists).

---

## Fragile Areas

**`dora` Control Node: Silent Frame Error Swallowing:**
- Files: `teleop-manager/backend/dora/operators/python/control_node.py:775-776`
- Why fragile: `except Exception: pass` in the frame processing loop silently ignores video frame decode errors. Corrupted frames during recording are never surfaced in logs or to the operator.
- Safe modification: Replace `pass` with `logger.debug("Frame error: %s", e)` at minimum, and add a counter to alert on sustained frame drop rates.
- Test coverage: No automated tests for dora operator nodes in `backend/tests/`. Dora tests live in `backend/dora/tests/` and test integration with actual hardware.

**`robot_interface.py`: Blocking `time.sleep` in Synchronous Callbacks:**
- Files: `teleop-manager/backend/dora/operators/python/robot_interface.py:302`, `robot_interface.py:691`
- Why fragile: `time.sleep()` calls in robot interface code block the entire Python thread. In a time-critical teleoperation loop running at 50Hz, a 0.5-second sleep at `line:302` stalls robot control for 25 control cycles.
- Safe modification: Replace with non-blocking wait patterns (polling with a timeout counter in the control loop) or move to async.
- Test coverage: No unit tests for robot_interface; hardware dependency makes mocking required.

**Bare Except in `leader_node.py`:**
- Files: `teleop-manager/backend/dora/operators/python/leader_node.py:77`
- Why fragile: A bare `except:` (catching `BaseException` including `SystemExit` and `KeyboardInterrupt`) is used during robot safe-position return. This can prevent clean shutdown signals from propagating to the process.
- Safe modification: Replace with `except Exception:` and re-raise `KeyboardInterrupt` and `SystemExit`.

**Ensemble Pipeline: All 3 VLM Adapters Required:**
- Files: `teleop-manager/backend/core/ensemble/adapters/registry.py:51-56`, `teleop-manager/backend/core/ensemble/pipeline.py`
- Why fragile: The ensemble pipeline logs a `warning` when fewer than 3 adapters are configured, but continues to run. If only 1 or 2 adapters are available, consensus logic in `core/ensemble/consensus.py` may produce undefined behavior depending on quorum requirements.
- Safe modification: Add an explicit check at pipeline startup that raises a configuration error if the configured adapter count is below the minimum required for consensus.
- Test coverage: Ensemble service (`services/ensemble/`) has no service-level test directory.

**`annotation_lifecycle.py`: `except ImportError` for Required Dependency:**
- Files: `teleop-manager/backend/core/features/annotation_lifecycle.py:235-237`
- Why fragile: If `GPT4oAdapter` is missing (no `OPENAI_API_KEY`), `regenerate_narration` raises a `RuntimeError` at request time rather than at startup. This surfaces as a 500 error to the user after they already created the annotation.
- Safe modification: Check adapter availability at the start of the narration request and return a 503 with a clear message before processing the annotation data.

---

## Test Coverage Gaps

**6 Services Have No Test Directory:**
- What's not tested: `annotations`, `assignments`, `dashboard`, `ensemble`, `invitations`, `vocabularies` services have no corresponding test directories.
- Files: `teleop-manager/backend/services/annotations/routes.py`, `teleop-manager/backend/services/assignments/routes.py`, `teleop-manager/backend/services/dashboard/routes.py`, `teleop-manager/backend/services/ensemble/routes.py`, `teleop-manager/backend/services/invitations/routes.py`, `teleop-manager/backend/services/vocabularies/routes.py`
- Risk: Annotation creation/versioning, assignment distribution, vocabulary CRUD, and ensemble batch submission are untested at the service level. Regressions in these flows will not be caught by CI.
- Priority: High — annotations and ensemble are core product features.

**No Frontend Tests:**
- What's not tested: The entire `teleop-manager/frontend/webapp/src/` directory has zero `.test.ts`, `.test.tsx`, `.spec.ts`, or `.spec.tsx` files. The `teleop-manager/frontend/station/src/` has no tests either.
- Files: All files under `teleop-manager/frontend/webapp/src/` and `teleop-manager/frontend/station/src/`
- Risk: UI behavior (task wizard multi-step, QC dashboard filtering, video sync player, trial store state machine) is entirely untested. Any component refactor could introduce regressions with no safety net.
- Priority: High for critical paths (task wizard, auth flow, trial state machine).

**QC Analysis `qc_analysis.py` Has No Unit Tests:**
- What's not tested: The heavy numerical QC metric computation (jerk, alignment score, frozen frame detection, fps variance) in `core/features/qc_analysis.py` is not unit tested. Only the API routes that call it are tested.
- Files: `teleop-manager/backend/core/features/qc_analysis.py` (709 lines)
- Risk: Threshold changes or numpy logic bugs silently affect pass/fail decisions on episode quality, corrupting the training dataset.
- Priority: High — incorrect QC metrics directly impact robot training data quality.

**`dora` Operator Nodes Have No Unit Tests:**
- What's not tested: `control_node.py` (843 lines), `lerobot_inference_node.py` (908 lines), `teleop_controller.py` (684 lines), and `robot_interface.py` (696 lines) have no unit tests.
- Files: `teleop-manager/backend/dora/operators/python/`
- Risk: Logic changes in robot control, recording, or inference nodes cannot be verified without hardware. Subtle state machine bugs in teleoperation can cause robot damage.
- Priority: Medium — mocking the CAN bus and camera interfaces would allow unit testing of state machine and data flow logic.

**Ensemble Pipeline Has No Integration Tests:**
- What's not tested: The multi-adapter VLM pipeline (`core/ensemble/pipeline.py`, `core/ensemble/consensus.py`, `core/ensemble/boundary.py`) including frame sampling, prompt construction, adapter fan-out, and consensus voting.
- Files: `teleop-manager/backend/core/ensemble/pipeline.py`, `teleop-manager/backend/core/ensemble/consensus.py`, `teleop-manager/backend/core/ensemble/boundary.py`
- Risk: Any change to the consensus algorithm or adapter result parsing will not be caught before production.
- Priority: High — ensemble annotations feed the training data pipeline.

---

## Scaling Limits

**`station_events` Table:**
- Current capacity: Grows at ~120 rows/station/minute for active stations.
- Limit: No enforced limit; Postgres performance degrades without vacuuming above ~100M rows in a single table.
- Scaling path: Implement a nightly retention job that deletes heartbeat events older than N days. Use Postgres table partitioning by `created_at` month.

**Worker Aggregation: Single-Concurrent-Job Design:**
- Current capacity: One aggregation job at a time per worker process. The poll loop claims a single job and runs it to completion before polling again.
- Limit: Large datasets (1,000+ episodes) can take minutes to hours. Other queued jobs wait for the full duration.
- Scaling path: Run multiple worker processes in parallel, or implement a concurrent job claim system with per-dataset locking.

---

## Dependencies at Risk

**`python-jose` for JWT:**
- Risk: `python-jose` (used in `core/features/auth.py:7`) has a history of security vulnerabilities and is considered unmaintained by parts of the Python security community. Known issues include algorithm confusion attacks.
- Impact: JWT token forgery if exploited.
- Migration plan: Replace with `PyJWT` (actively maintained) or `authlib`. The change is localized to `create_access_token` and `decode_access_token` in `core/features/auth.py`.

---

*Concerns audit: 2026-02-22*
