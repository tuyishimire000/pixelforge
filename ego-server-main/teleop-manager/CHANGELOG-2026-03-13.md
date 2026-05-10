# Changelog — 2026-03-13

14 commits covering the ego data processing pipeline: from raw episode ingestion through interval detection, segment extraction, and GPU hand tracking inference.

---

## 1. `chore: remove wrangler temporary build artifacts` (`df45741`)

Deleted 8 leftover Cloudflare Wrangler build artifacts from `workers/r2-proxy/.wrangler/tmp/`. These were development-time temp files that should never have been committed.

---

## 2. `fix: sequential AsyncSession queries in dashboard and WebSocket error handling` (`f780652`)

**Files:** `backend/services/dashboard/workflows.py`, `backend/services/stations/routes.py`

- **Dashboard:** Replaced `asyncio.gather()` with sequential execution in `get_dashboard_overview()` and `get_admin_summary()`. SQLAlchemy's AsyncSession does not support concurrent operations on the same session — the gather calls could cause "session is already in use" errors under load.
- **Stations:** Fixed `WebSocketDisconnect` error handling by moving it to its own `except` clause instead of grouping it with `asyncio.TimeoutError`.

---

## 3. `fix: wrap CORS middleware to preserve app attributes on error responses` (`a13ebf3`)

**Files:** `backend/gateway/main.py`

New `DelegatingCORSMiddleware` class wraps the standard CORS middleware but delegates attribute access (like `routes`, `openapi_schema`) to the underlying FastAPI app. This ensures CORS headers are sent even on unhandled 500 errors while still allowing router introspection to work. Also registers `ensure_ego_proxy_schema_compat()` on startup for proxy field migration.

---

## 4. `feat: add EgoSegment domain model for interval-based video extraction` (`c90c52c`)

**Files:** `backend/core/domains/ego_segment/` (new), `backend/core/models/__init__.py`, `backend/core/repository/__init__.py`, migration

New bounded context following project domain conventions:
- **Model:** `EgoSegment` with `episode_id`, `dataset_id`, `start_s`, `end_s`, `status`, `source_job_id`, `output_key`
- **Repository:** Extends `BaseRepository[EgoSegment]` with `list_by_episode()` and `find_by_episode_and_times()`
- **Schema:** Pydantic create/read schemas
- **Migration:** `d8f2e3a4b5c6` creates the `ego_segments` table
- Exported via barrel imports in `core.models` and `core.repository`

---

## 5. `feat: add video streaming infrastructure with R2 chunked downloads` (`d3efe40`)

**Files:** `backend/core/infrastructure/config.py`, `backend/core/infrastructure/r2.py`, `backend/core/domains/user/middleware.py`, `backend/core/domains/ego_episode/repository.py`, `backend/core/domains/ego_processing/schema.py`, `backend/core/domains/ego_processing/repository.py`, `backend/services/ego/video_stream.py` (new), `backend/services/ego/schema_compat.py` (new), `backend/services/ego/volume_paths.py` (new)

- **R2Client:** New `stream_object()` async generator for chunked S3 downloads — enables streaming video playback without buffering entire files in memory.
- **Auth middleware:** New `get_current_user_from_header_or_query()` that supports Bearer token header with fallback to `access_token` query parameter — needed for HLS segment requests where headers can't be set.
- **Config:** New settings for `EGO_VIDEO_CACHE_DIR`, `EGO_VIDEO_CACHE_TTL`, `EGO_VIDEO_CACHE_MAX_BYTES`, and `EGO_QC_BINARY_PATH`. R2 proxy URL defaults to `workers.dev`.
- **Processing schema:** New `EgoProcessingBatchCreate` for batch job submission.
- **Processing repository:** New `find_latest_completed_by_episode()` method.
- **New service modules:**
  - `video_stream.py` — HLS/video streaming endpoints
  - `schema_compat.py` — runtime schema migration for proxy fields
  - `volume_paths.py` — shared volume path helpers for RunPod cache reuse

---

## 6. `feat: add video codec and streamability metadata to facility API` (`11a8596`)

**Files:** `backend/products/facility/db/sqlite_store.py`, `backend/products/facility/main.py`, `backend/products/facility/models.py`, `backend/products/facility/routes/ego.py`

- SQLite schema version 1 → 2 with auto-migration
- New columns: `rgb_codec`, `depth_codec`, `video_streamable` (bool or null), `video_stream_error`
- Episode registration and completion endpoints now accept and persist codec metadata
- Facility app gets the same CORS middleware wrapper fix as the gateway

---

## 7. `feat: implement ego batch processing with segment extraction and hand tracking` (`6e9dabb`)

**Files:** `backend/services/ego/processing.py`, `backend/services/ego/proxy.py`, `backend/services/ego/routes.py`, `backend/services/ego/workflows.py`, `backend/services/ego/cleanup.py` (new)

Core pipeline implementation:

- **Batch processing:** `POST /datasets/{id}/process-batch` dispatches N RunPod jobs in parallel, validates dataset is "approved"
- **Segment extraction:** `POST /episodes/{id}/extract-segments` creates EgoSegment records from selected intervals, dispatches extraction jobs
- **Auto-enqueue:** GPU hand_tracking jobs are automatically enqueued after segment extraction completes
- **Proxy re-encoding:** `remux_egorec_to_mp4()` → `transcode_egorec_to_proxy_mp4()` — now creates lightweight review proxy (5 fps, max 480p, CRF=30) instead of zero-copy remux
- **New endpoints:** segments list, job output presign, enhanced stats with episode/proxy status counts
- **Volume cleanup:** New `cleanup.py` module dispatches cache sweep jobs to RunPod

---

## 8. `feat: add batch job queue dispatch and scheduled volume cleanup` (`4cff9b8`)

**Files:** `backend/services/ingestion/queue.py`, `backend/services/ingestion/worker.py`

- Removed single-episode `enqueue_ego_proxy()` — proxy is now created as a processing job at sync time
- New `enqueue_ego_processing_batch()` chunks job IDs into groups of 50 for parallel dispatch
- New `process_ego_volume_cleanup()` arq task runs every 6 hours (cron at 0, 6, 12, 18)
- `max_jobs` increased from 2 to 16 for concurrent batch processing

---

## 9. `feat: multi-stage CPU pipeline with volume cache and MediaPipe Tasks API` (`f239ddf`)

**Files:** `processing/cpu/Dockerfile`, `processing/cpu/common.py`, `processing/cpu/handler.py`, `processing/cpu/requirements.txt`, `processing/cpu/stages/intervals.py`, `processing/cpu/stages/proxy.py`, `processing/cpu/stages/segments.py`, `processing/cpu/stages/volume_cleanup.py` (new)

- **Dockerfile:** Multi-stage build that compiles `ego-qc` binary from Rust source and builds `egorec_reader` Python wheel. Downloads MediaPipe HandLandmarker model at build time.
- **Volume cache:** `download_input()` checks shared RunPod network volume before downloading from R2. Files are cached at `volume_raw_path` / `volume_segment_path` for reuse across jobs.
- **HandLandmarker:** Migrated from legacy `mp.solutions.hands` to new MediaPipe Tasks API (`HandLandmarker`). Model loaded from pre-downloaded `/app/hand_landmarker.task`.
- **Error handling:** Enhanced ego-qc subprocess calls with stderr/stdout capture and RuntimeError fallback.
- **Volume cleanup stage:** Sweeps aged cache files from network volume.

---

## 10. `feat: add GPU pipeline for HaMeR hand tracking inference` (`3232b25`)

**Files:** `processing/gpu/` (new directory)

New RunPod serverless GPU endpoint for hand tracking:
- Multi-stage Docker build with CUDA support
- HaMeR model inference on extracted video segments
- Input from R2 (segment video), output to R2 (hand tracking data)
- Shares volume path conventions with CPU pipeline for cache reuse

---

## 11. `feat: ego data UI with dataset approval, intervals timeline, and segment browser` (`31e3c6f`)

**Files:** 14 files across `frontend/webapp/src/`

Major frontend feature:

- **EgoLayout:** New sidebar navigation wrapping all ego routes (`/ego/*`)
- **Dataset approval:** "Approve for processing" button transitions dataset status and auto-enqueues interval detection
- **Batch processing:** Dialog for selecting pipeline stages and dispatching batch jobs
- **Intervals timeline:** Visual timeline showing detected activity intervals with selection checkboxes and "Select all"
- **Segment extraction:** Extract selected intervals to segments with one click
- **Segment browser:** List of extracted segments with status badges and download buttons
- **Processing jobs panel:** Job status tracking with output presign for completed jobs
- **Video playback:** Speed control (0.5x–10x), added `hls.js` dependency for HLS support
- **API hooks:** New TanStack Query hooks for jobs, segments, intervals, batch processing, output presign

---

## 12. `test: update ego tests for proxy job creation and batch processing` (`288fd8f`)

**Files:** `backend/tests/services/ego/test_ego.py`, `backend/tests/services/ego/test_ego_unit.py`, `backend/tests/unit/test_core_infrastructure.py`

- New test: `test_episode_sync_creates_proxy_job()` — verifies a processing job is auto-created when an episode syncs
- `_create_episode_via_sync()` helper now accepts `**overrides` for payload customization
- Updated presign test to reflect that `proxy_video_key` is initially null (set after proxy generation completes)
- Fixed infrastructure test assertions

---

## 13. `chore: deployment scripts, RunPod test harnesses, and backfill enhancements` (`53cef16`)

**Files:** 13 files across `scripts/`, `deploy/`, `.dockerignore`, `.env.example`

- **Build/deploy scripts:** `build-processing-{cpu,gpu}.sh` and `deploy-processing-{cpu,gpu}.sh` for Docker image lifecycle
- **Test harnesses:** `test-runpod-qc.py` (CPU intervals) and `test-runpod-hamer.py` (GPU hand tracking) for end-to-end RunPod validation
- **Backfill:** Enhanced `backfill-ego-from-r2.py` with `--no-validate` and `--intervals` flags, idempotent skip logic
- **dev.sh:** arq worker management (start/stop/status/logs), warns if arq is down
- **TESTING.md:** Comprehensive docs on R2/RunPod architecture, QC testing, HaMeR deployment, batch processing, scaling
- **.dockerignore:** Allow ego-recorder/rust, hamer-pipeline, processing in Docker build context
- **.env.example:** Add `TELEOP_DOCKER_IMAGE`, `TELEOP_DOCKER_IMAGE_GPU`, RunPod scaling guidance
- **Dockerfiles:** Minor cleanup (remove stale comment, fix start.sh chmod)

---

## 14. `docs: add ego segment extraction workflow implementation plan` (`d19451c`)

**Files:** `.planning/ego-segment-workflow-plan.md` (new)

Implementation plan documenting the full ego segment extraction and HaMeR workflow: interval detection → visual review → segment extraction → GPU hand tracking. Covers UX flow, keyboard-driven batch review, and pipeline architecture.
