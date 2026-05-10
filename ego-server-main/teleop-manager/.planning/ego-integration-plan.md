# Ego Ecosystem Full Monorepo Integration Plan

**Date:** 2026-03-18
**Scope:** Merge `local-ego`, `simple-demo`, and `ego-recorder` into `verlet-server/teleop-manager`
**Approach:** Option C — full monorepo merge with unified auth, database, and deployment

---

## Executive Summary

Three separate repositories currently handle ego data: **ego-recorder** (capture), **local-ego** (processing pipeline + workers), and **simple-demo** (customer showcase). The teleop-manager backend already has ego domain models, a service layer, and webapp pages — but the actual processing workers and customer demo live outside the monorepo with their own database schema, auth, and deployment.

This plan merges everything into one codebase so that:
- One database schema governs all ego data
- One auth system protects all surfaces (manager dashboard, customer showcase, worker callbacks)
- One deployment pipeline builds and ships everything
- Workers are dispatchable from the existing backend, not from a standalone `deploy.py`

---

## Current State: Three Parallel Systems

### System A: teleop-manager ego backend (partial)
- **Location:** `backend/services/ego/`, `backend/core/domains/ego_*`
- **Database:** PostgreSQL (Neon) via SQLAlchemy — `ego_datasets`, `ego_episodes`, `ego_segments`, `ego_processing_jobs`
- **Features:** Dataset/episode CRUD, QC review, proxy MP4 generation, processing job dispatch (RunPod), segment extraction, HLS streaming, facility sync
- **Webapp:** Dataset listing, episode review with QC, intervals timeline, batch processing dialog
- **Gap:** Workers don't exist here — `dispatch_processing_job()` fires RunPod jobs but the actual worker code lives in local-ego

### System B: local-ego (processing pipeline)
- **Location:** `/home/mateoclean/Documents/GitHub/local-ego/`
- **Database:** Neon PostgreSQL — separate schema (`episodes`, `segments` tables with own status enums)
- **Workers:** 6 stages — extract, intervals, crop, hamer, rrd (+ review app)
- **Orchestration:** `runpod/deploy.py` (CLI) manages pod lifecycle, Docker images, network volumes
- **Docker:** 4 image variants (CPU, GPU base, GPU app, GPU cu128)
- **State machine:** `pending → mp4_ready → reviewing → reviewed → cropping → cropped` (episodes), `pending → cropped → hamer_done → rrd_done` (segments)
- **Gap:** Entirely standalone — own schema, own deploy, own state machine, no connection to teleop-manager auth or API

### System C: simple-demo (customer showcase)
- **Location:** `/home/mateoclean/Documents/GitHub/local-ego/simple-demo/`
- **Stack:** Next.js 15 + Cloudflare Workers + Supabase auth (UI-only) + Cloudflare KV access codes
- **Features:** Password-gated catalog browse, video + 3D Rerun viewer, segment metadata, download instructions (verlet CLI)
- **Data source:** Queries local-ego's PostgreSQL `segments` table directly, presigns R2 URLs
- **Gap:** Completely separate auth (KV access codes), separate database queries, no connection to teleop-manager

### System D: ego-recorder (capture)
- **Location:** `teleop-manager/ego-recorder/` (already nested, own `.git`)
- **Components:** C++ recorder, Tauri recorder-app, Tauri viewer-app, Rust workspace (egorec, ego-qc, ego-convert, egorec-mp4, lerobot-writer, tfrecord, zdepth-sys)
- **Status:** Self-contained, already in the monorepo, uploads to R2 independently
- **Gap:** recorder-app doesn't authenticate with or report to the central API

---

## Target State

```
teleop-manager/
├── backend/
│   ├── core/domains/ego_*/           # Unified domain models (extended)
│   ├── services/ego/                 # Unified service layer (extended)
│   │   ├── routes.py                 # Existing API + showcase endpoints
│   │   ├── processing.py            # Unified RunPod dispatch
│   │   ├── workers/                  # NEW: Worker code (from local-ego)
│   │   │   ├── extract.py
│   │   │   ├── intervals.py
│   │   │   ├── crop.py
│   │   │   ├── hamer.py
│   │   │   └── rrd.py
│   │   ├── deploy.py                # NEW: RunPod pod orchestration (from local-ego)
│   │   ├── showcase.py              # NEW: Customer showcase API (from simple-demo)
│   │   └── ...existing files...
│   └── deploy/
│       ├── Dockerfile.ego-cpu        # NEW: CPU worker image
│       ├── Dockerfile.ego-gpu-base   # NEW: GPU base image
│       └── Dockerfile.ego-gpu        # NEW: GPU app layer
├── frontend/
│   ├── webapp/src/pages/ego-*/       # Extended with showcase features
│   └── showcase/                     # NEW: Customer-facing Next.js app (from simple-demo)
├── ego-recorder/                     # Existing: C++ recorder + Tauri apps
│   ├── recorder-app/                 # Extended: API auth integration
│   └── ...
└── infra/roles/ego/                  # Existing Ansible role
```

---

## Phase Breakdown

### Phase 1: Absorb local-ego Workers into Backend

**Goal:** All 5 worker scripts live in the monorepo under `backend/services/ego/workers/` and can run against the existing teleop-manager database schema.

#### 1.1 Port Worker Code

Move from local-ego root to `backend/services/ego/workers/`:

| local-ego file | Target | Changes needed |
|----------------|--------|----------------|
| `extract_worker.py` | `workers/extract.py` | Replace `db.py` calls with SQLAlchemy repo calls |
| `intervals_worker.py` | `workers/intervals.py` | Same — use `EgoProcessingJobRepo` |
| `crop_worker.py` | `workers/crop.py` | Same — use `EgoSegmentRepo`, `EgoEpisodeRepo` |
| `hamer_worker.py` | `workers/hamer.py` | Same — use segment repo |
| `rrd_worker.py` | `workers/rrd.py` | Same — use segment repo |
| `reprocess_egodex.py` | `workers/reprocess_egodex.py` | Same pattern |
| `init.py` | `workers/init.py` | Schema init (no-op if using Alembic) |
| `config.py` | Merge into `core/infrastructure/config.py` | R2 helpers, binary locators, scratch paths |
| `db.py` | DELETE — replaced by repos | Worker-safe claiming moves to repo methods |

Key changes per worker:
- Replace `import db` / `import config` with teleop-manager infrastructure imports
- Replace raw SQL claiming (`FOR UPDATE SKIP LOCKED`) with new repo methods on `EgoEpisodeRepo` / `EgoSegmentRepo`
- Replace `boto3` R2 client with existing `core/infrastructure/r2.py`
- Replace `config.get_ego_qc()` / `config.get_ego_convert()` with settings from `core/infrastructure/config.py`

#### 1.2 Add Worker-Safe Claiming to Repos

Add to `EgoEpisodeRepo`:
```python
async def claim_for_processing(self, session, target_status: str, set_status: str) -> EgoEpisode | None:
    """Atomically claim one episode. Uses FOR UPDATE SKIP LOCKED."""
```

Add to `EgoSegmentRepo`:
```python
async def claim_for_stage(self, session, current_status: str, set_status: str) -> EgoSegment | None:
    """Atomically claim one segment for the next pipeline stage."""
```

These mirror the `FOR UPDATE SKIP LOCKED` pattern from local-ego's `db.py` but use SQLAlchemy.

#### 1.3 Extend Domain Models

The teleop-manager models are already richer than local-ego's. Additions needed:

**`ego_episodes` table — add columns:**
- `mp4_key` (text, nullable) — preview MP4 path (local-ego has this, teleop-manager uses `proxy_video_key` — reconcile naming)
- `depth_mp4_key` (text, nullable) — depth preview
- `meta_json_key` (text, nullable) — metadata JSON sidecar
- `category` (text, nullable) — task category (from local-ego segments, denormalized)
- `subcategory` (text, nullable) — task subcategory

**`ego_segments` table — add columns:**
- `clean_key` (text, nullable) — cleaned segment R2 path
- `hamer_key` (text, nullable) — HaMeR output R2 prefix
- `rrd_key` (text, nullable) — RRD visualization R2 path
- `overlay_key` (text, nullable) — overlay MP4 path
- `category` (text, nullable) — inherited from episode or manual
- `subcategory` (text, nullable)
- `hand_coverage` (float, nullable) — fraction of frames with detected hands
- `mean_hand_confidence` (float, nullable) — average detection confidence
- `camera_info` (JSONB, nullable) — intrinsics for showcase display
- `egodex_keys` (JSONB, nullable) — list of HDF5 output paths

**`ego_processing_jobs` table — no changes needed.** Already supports `pipeline_type`, `config` JSONB, `output_key`, `output_metadata` JSONB — flexible enough for all worker types.

**Alembic migration:** Single migration adding the new columns as nullable (backward compatible).

#### 1.4 Map Status State Machines

local-ego and teleop-manager have different status enums. The unified model keeps teleop-manager's richer statuses and maps local-ego's:

**Episodes:**
| local-ego status | teleop-manager equivalent | Notes |
|------------------|--------------------------|-------|
| `pending` | `uploaded` | Episode exists, awaiting processing |
| `processing` | `validating` | QC/validation in progress |
| `mp4_ready` | `validated` + `proxy_status=ready` | Preview generated |
| `reviewing` | `validated` + `qc_status=pending` | In QC review |
| `reviewed` | `validated` + `qc_status=passed` | QC approved |
| `cropping` | (processing job running) | Tracked via `ego_processing_jobs` |
| `cropped` | (all segment jobs done) | Derived from segment statuses |
| `rejected` | `validated` + `qc_status=rejected` | QC rejected |
| `error` | `failed` | Processing error |

**Segments:**
| local-ego status | teleop-manager equivalent | Notes |
|------------------|--------------------------|-------|
| `pending` | `pending` | Awaiting extraction |
| `cropped` | `ready` + processing job for hand_tracking pending | Segment extracted |
| `hamer_processing` | `ready` + hand_tracking job `running` | HaMeR in progress |
| `hamer_done` | `ready` + hand_tracking job `completed` | HaMeR complete |
| `rrd_processing` | `ready` + rrd job `running` | RRD in progress |
| `rrd_done` | `ready` + rrd job `completed` | Fully processed |

The key insight: local-ego bakes pipeline progress into the segment status enum. teleop-manager tracks this through `ego_processing_jobs` — which is more flexible (supports arbitrary pipeline types). **Keep teleop-manager's approach.** Add a computed property or query helper `segment.pipeline_stage` that derives the local-ego equivalent from the latest processing job.

#### 1.5 Port R2 Path Helpers

Move from local-ego `config.py` to `backend/services/ego/paths.py`:

```python
def r2_key_to_preview_key(r2_key: str) -> str: ...
def r2_key_to_clean_key(r2_key: str, segment_id: str) -> str: ...
def r2_key_to_hamer_prefix(clean_key: str) -> str: ...
def hamer_prefix_to_rrd_key(hamer_prefix: str) -> str: ...
def r2_key_to_output_prefix(r2_key: str, segment_id: str) -> str: ...
```

These are pure functions, no dependencies to resolve.

---

### Phase 2: Port RunPod Orchestration

**Goal:** The RunPod pod management from `local-ego/runpod/deploy.py` is available as a CLI command and/or API endpoint in the monorepo.

#### 2.1 Port deploy.py

Move `local-ego/runpod/deploy.py` → `backend/services/ego/deploy.py`

Changes:
- Import config from `core/infrastructure/config.py` instead of `.env`
- Keep CLI interface (`python -m services.ego.deploy launch --component hamer --pods 4`)
- Add optional API endpoints in `routes.py` for dashboard-triggered launches

#### 2.2 Port Docker Infrastructure

Move to `deploy/ego/`:

| Source | Target |
|--------|--------|
| `runpod/Dockerfile` | `deploy/ego/Dockerfile.cpu` |
| `runpod/Dockerfile.gpu-base` | `deploy/ego/Dockerfile.gpu-base` |
| `runpod/Dockerfile.gpu` | `deploy/ego/Dockerfile.gpu` |
| `runpod/Dockerfile.gpu-cu128` | `deploy/ego/Dockerfile.gpu-cu128` |
| `runpod/Dockerfile.patch` | `deploy/ego/Dockerfile.cpu-patch` |
| `runpod/Dockerfile.gpu-patch` | `deploy/ego/Dockerfile.gpu-patch` |
| `runpod/entrypoint.sh` | `deploy/ego/entrypoint.sh` |
| `runpod/requirements.txt` | `deploy/ego/requirements.txt` |
| `runpod/egorec_reader.cmake` | `deploy/ego/egorec_reader.cmake` |

Update Dockerfiles:
- `COPY` paths adjusted for monorepo layout (workers now in `backend/services/ego/workers/`)
- Base image builds ego-recorder Rust binaries from `ego-recorder/rust/` in the monorepo
- Python deps from `backend/pyproject.toml` (not standalone requirements.txt)

#### 2.3 Port entrypoint.sh

Update component dispatch to reference new worker paths:
```bash
case "$COMPONENT" in
  extract)  python -m services.ego.workers.extract --workers "$WORKERS" ;;
  crop)     python -m services.ego.workers.crop --workers "$WORKERS" ;;
  hamer)    python -m services.ego.workers.hamer --workers "$WORKERS" ;;
  ...
esac
```

Keep: auto-terminate, HaMeR weight caching, crop→hamer chaining, network volume logic.

---

### Phase 3: Unify Database

**Goal:** One PostgreSQL schema, one set of migrations, one source of truth. local-ego's standalone `schema.sql` is retired.

#### 3.1 Data Migration

Write a one-time migration script (`scripts/util/migrate-ego-local-data.py`) that:

1. Connects to local-ego's Neon database (read-only)
2. For each episode in local-ego:
   - Find or create `EgoDataset` (group by station/task)
   - Create `EgoEpisode` with mapped fields:
     - `r2_key` → `s3_key`
     - `mp4_key` → `proxy_video_key`
     - `status` → map per table in 1.4
     - `qc_status` → derive from episode status
   - For each segment:
     - Create `EgoSegment` with `clean_key`, `start_s`/`end_s`
     - Create completed `EgoProcessingJob` records for each stage (extract, crop, hamer, rrd) based on segment status
     - Populate new columns: `hamer_key`, `rrd_key`, `hand_coverage`, `mean_hand_confidence`, `category`, `subcategory`
3. Verify: counts match, all R2 keys resolve

#### 3.2 Alembic Migration

Single migration adding new columns to existing tables (Phase 1.3). All new columns are nullable — no breaking changes.

#### 3.3 Retire local-ego schema.sql

After data migration is verified, the standalone `schema.sql` and `db.py` are no longer needed. Workers use SQLAlchemy repos exclusively.

---

### Phase 4: Integrate simple-demo as Customer Showcase

**Goal:** The customer-facing showcase (`ego.verlet.co`) is served from the monorepo — either as a standalone deployable frontend or integrated into the webapp.

#### Approach: Keep as Separate Frontend, Share Backend

The simple-demo is deployed on Cloudflare Workers (edge) and uses a different tech stack (Next.js + Cloudflare KV + aws4fetch) than the webapp (Bun + React SPA + TanStack). Merging the UI into the webapp would be high effort for low value. Instead:

1. **Move the code** into `frontend/showcase/` in the monorepo
2. **Replace its backend** with teleop-manager API endpoints
3. **Replace its auth** with teleop-manager JWT (access codes → API keys)
4. Keep deploying to Cloudflare Workers independently

#### 4.1 Move simple-demo to monorepo

`local-ego/simple-demo/` → `teleop-manager/frontend/showcase/`

#### 4.2 Add Showcase API Endpoints

Add to `backend/services/ego/showcase.py` (new file, router mounted at `/api/v1/ego/showcase`):

```python
# Replaces simple-demo's /api/catalog
@router.get("/catalog")
async def get_showcase_catalog(db: AsyncSession):
    """Return segments grouped by category/subcategory for showcase."""
    # Query ego_segments joined with ego_episodes
    # Filter: segment has rrd_key (fully processed)
    # Group by category, subcategory
    # Sort by hand_coverage * mean_hand_confidence

# Replaces simple-demo's /api/presign
@router.get("/presign")
async def presign_showcase_asset(key: str, bucket: str):
    """Presign R2 URL for showcase asset."""

# Replaces simple-demo's /api/video
@router.get("/video")
async def proxy_showcase_video(key: str, bucket: str, request: Request):
    """Proxy video with Range request support."""
```

Auth: Use API key auth (simpler than JWT for customer access). Add `EgoShowcaseApiKey` model or reuse existing auth with a `showcase` role.

#### 4.3 Replace simple-demo Backend Calls

Update `frontend/showcase/src/lib/`:
- `api.ts` → point to `/api/v1/ego/showcase/catalog` etc.
- `auth.ts` → replace Cloudflare KV with API key validation against backend
- `db.ts` → DELETE (backend handles DB queries now)
- `r2.ts` → DELETE (backend handles presigning now)
- `middleware.ts` → validate API key via backend instead of local JWT

#### 4.4 Replace Auth

**Current:** Cloudflare KV stores access codes → local JWT minted on login
**Target:** Backend stores API keys in `ego_showcase_access` table → backend issues JWT on validation

New model:
```python
class EgoShowcaseAccess(Base):
    id: UUID
    code: str  # access code (hashed)
    customer_name: str
    is_active: bool
    created_at, expires_at
```

New endpoint:
```python
@router.post("/auth")
async def showcase_authenticate(code: str, db: AsyncSession):
    """Validate access code, return JWT."""
```

Admin CLI (`admin.js`) replaced by:
- Webapp admin page for managing showcase access codes, OR
- Backend CLI command: `python -m services.ego.showcase_admin add/revoke/list`

#### 4.5 Deployment

Keep deploying to Cloudflare Workers via `wrangler`. The `wrangler.jsonc` stays in `frontend/showcase/`. CI builds and deploys it alongside the main webapp.

Add to `.github/workflows/`:
```yaml
- name: Deploy showcase
  working-directory: teleop-manager/frontend/showcase
  run: npx wrangler deploy
```

---

### Phase 5: Integrate ego-recorder with Central API

**Goal:** The recorder-app authenticates with the teleop-manager API and reports recordings directly, instead of uploading blindly to R2.

#### 5.1 Recorder-App API Client

Add to `ego-recorder/recorder-app/src-tauri/src/`:
- `api_client.rs` — HTTP client for teleop-manager API
  - `POST /api/v1/ego/internal/episode-sync` — register new recording
  - `GET /api/v1/ego/datasets` — list available datasets
  - Reuse station-style Ed25519 TOFU auth or simpler API key auth

#### 5.2 Upload Flow

Current: recorder-app uploads `.egorec` to R2 via `upload/` module, no API notification
Target: recorder-app uploads to R2, THEN calls `POST /internal/episode-sync` to register the episode

This mirrors how the station app already works for teleop episodes. The facility sync endpoints already exist — just wire the recorder-app to call them.

#### 5.3 Dataset Selection

Add dataset picker to recorder-app UI:
- On startup, fetch datasets from API (or create new)
- Selected dataset determines R2 prefix and episode grouping
- Store dataset_id in recording metadata

---

### Phase 6: Webapp Dashboard Extensions

**Goal:** The manager dashboard gains ego pipeline visibility — RunPod pod status, worker progress, segment pipeline stage, and links to the showcase.

#### 6.1 Pipeline Dashboard Page

New page: `/ego/pipeline` (add to ego sidebar)

Shows:
- **Pod status**: Active RunPod pods (count, type, uptime) — from `deploy.py` status query
- **Pipeline progress**: Episodes by stage, segments by stage — aggregate queries on processing jobs
- **Worker throughput**: Jobs completed per hour (last 24h)
- **Errors**: Recent failed jobs with error messages

API: `GET /api/v1/ego/pipeline/status` — new endpoint in routes.py

#### 6.2 Segment Detail View

Extend `ego-episode-review.tsx` to show per-segment:
- Pipeline stage badge (extracted → hamer → rrd → done)
- Links to outputs: overlay MP4, RRD viewer (embed Rerun), HDF5 download
- Hand coverage & confidence metrics
- Category/subcategory tags

#### 6.3 RunPod Controls

Add to pipeline dashboard:
- "Launch pods" button → calls `POST /api/v1/ego/pipeline/launch` with component + pod count
- "Stop all" button → calls `POST /api/v1/ego/pipeline/stop`
- Pod list with individual stop buttons

Auth: Manager role only.

#### 6.4 Showcase Link

Add to ego sidebar: "Customer Showcase" external link → `ego.verlet.co`
Add to ego dataset detail: "Share" button → generates showcase access code for this dataset's segments

---

### Phase 7: Unify ego-recorder Submodule

**Goal:** ego-recorder stays as a nested directory (with its own `.git`) but its Rust workspace is buildable from the monorepo, and its Tauri apps share the frontend toolchain.

#### 7.1 Rust Workspace Integration

The ego-recorder Rust workspace (`ego-recorder/rust/`) contains:
- `egorec` — format library
- `egorec-mp4` — MP4 extraction (used by HLS streaming)
- `ego-qc` — quality control CLI
- `ego-convert` — format conversion
- `lerobot-writer` — LeRobot export
- `tfrecord` — TFRecord writer
- `zdepth-sys` — depth compression bindings
- `egorec_reader` — PyO3 Python bindings

These are already used by:
- `backend/services/ego/video_stream.py` (calls `egorec-mp4` binary)
- local-ego workers (call `ego-qc clip`, `ego-convert`)
- Docker images (build Rust binaries in container)

**No code changes needed.** Just ensure the Docker build context includes `ego-recorder/rust/` and the `Cargo.toml` workspace is accessible.

#### 7.2 Keep as Git Submodule

ego-recorder has its own `.git` — it can stay as a submodule. If it's currently just a nested directory, formalize it:
```bash
git submodule add <ego-recorder-repo-url> teleop-manager/ego-recorder
```

This allows ego-recorder to be versioned independently while still being buildable from the monorepo.

---

## Implementation Order

```
Phase 1 (Workers)       ████████████████  — Foundation, must be first
Phase 3 (Database)      ████████████      — Depends on Phase 1 model changes
Phase 2 (RunPod)        ████████████      — Can parallel with Phase 3
Phase 4 (Showcase)      ████████████████  — Independent, can start after Phase 3
Phase 5 (Recorder)      ████████          — Independent, low priority
Phase 6 (Dashboard)     ████████████████  — Depends on Phases 1-4
Phase 7 (Submodule)     ████              — Housekeeping, anytime
```

**Critical path:** Phase 1 → Phase 3 → Phase 4 (everything else parallelizes)

---

## Risk Assessment

| Risk | Impact | Mitigation |
|------|--------|------------|
| Worker code assumes raw SQL | High — every worker needs rewrite | Port incrementally; keep local-ego running until each worker is verified |
| Status enum mismatch causes data loss | High | Data migration script with dry-run mode; verify counts before/after |
| RunPod Docker builds break with new paths | Medium | Test in CI before cutting over; keep old images as fallback |
| simple-demo Cloudflare deployment breaks | Medium | Keep `.dev.vars` working; test locally before deploying |
| HLS streaming depends on egorec-mp4 binary | Low | Binary already built in Docker; just ensure path is correct |
| Concurrent workers hit SQLAlchemy session issues | High | Use dedicated sync sessions in workers (not async); test under load |

---

## Files to Create

| File | Purpose |
|------|---------|
| `backend/services/ego/workers/__init__.py` | Worker package init |
| `backend/services/ego/workers/extract.py` | Extract worker (from local-ego) |
| `backend/services/ego/workers/intervals.py` | Intervals worker (from local-ego) |
| `backend/services/ego/workers/crop.py` | Crop worker (from local-ego) |
| `backend/services/ego/workers/hamer.py` | HaMeR worker (from local-ego) |
| `backend/services/ego/workers/rrd.py` | RRD worker (from local-ego) |
| `backend/services/ego/workers/base.py` | Shared worker utilities (claiming, R2, logging) |
| `backend/services/ego/paths.py` | R2 path helpers (from local-ego config.py) |
| `backend/services/ego/deploy.py` | RunPod orchestration CLI (from local-ego) |
| `backend/services/ego/showcase.py` | Customer showcase API endpoints |
| `backend/core/migrations/versions/xxx_ego_integration.py` | New columns migration |
| `deploy/ego/Dockerfile.cpu` | CPU worker Docker image |
| `deploy/ego/Dockerfile.gpu-base` | GPU base Docker image |
| `deploy/ego/Dockerfile.gpu` | GPU app Docker image |
| `deploy/ego/Dockerfile.gpu-cu128` | CUDA 12.8 GPU Docker image |
| `deploy/ego/entrypoint.sh` | Pod startup script |
| `frontend/showcase/` | Entire simple-demo app (moved) |
| `scripts/util/migrate-ego-local-data.py` | One-time data migration |

## Files to Modify

| File | Change |
|------|--------|
| `backend/core/domains/ego_episode/model.py` | Add mp4_key, category, subcategory columns |
| `backend/core/domains/ego_segment/model.py` | Add clean_key, hamer_key, rrd_key, overlay_key, hand_coverage, mean_hand_confidence, category, subcategory, camera_info, egodex_keys |
| `backend/core/domains/ego_episode/repository.py` | Add `claim_for_processing()` method |
| `backend/core/domains/ego_segment/repository.py` | Add `claim_for_stage()` method |
| `backend/services/ego/routes.py` | Mount showcase router, add pipeline status endpoints |
| `backend/services/ego/processing.py` | Update dispatch to match worker expectations |
| `backend/core/infrastructure/config.py` | Add ego worker config (scratch path, binary paths, RunPod API key) |
| `backend/gateway/main.py` | Mount showcase routes |
| `frontend/webapp/src/App.tsx` | Add pipeline dashboard route |
| `frontend/webapp/src/components/ego/ego-sidebar.tsx` | Add pipeline + showcase links |
| `frontend/webapp/src/lib/api/ego.ts` | Add pipeline status queries |
| `.github/workflows/quality.yml` | Add showcase build + deploy step |

## Files to Delete (after migration verified)

The local-ego repo becomes read-only archive:
- `local-ego/db.py` — replaced by repos
- `local-ego/config.py` — merged into backend config
- `local-ego/schema.sql` — replaced by Alembic
- `local-ego/init.py` — no longer needed
- `local-ego/component1/`, `component1.5/`, `component2/`, `component3/` — replaced by `workers/`

---

## Verification Checklist

After each phase, verify:

- [ ] **Phase 1:** Each worker runs standalone (`python -m services.ego.workers.extract`) and processes one episode end-to-end
- [ ] **Phase 2:** `python -m services.ego.deploy launch --component extract --pods 1` creates a RunPod pod that runs the new worker code
- [ ] **Phase 3:** Data migration script produces correct counts; webapp shows migrated episodes; no duplicate records
- [ ] **Phase 4:** `ego.verlet.co` serves showcase from backend API; access codes work; video + 3D viewer functional
- [ ] **Phase 5:** recorder-app registers recordings with API after upload; episodes appear in webapp
- [ ] **Phase 6:** Pipeline dashboard shows real pod/job status; launch/stop controls work
- [ ] **Phase 7:** `git submodule update --init` pulls ego-recorder; Docker builds succeed

---

## Open Questions

1. **Worker runtime:** Should workers use sync or async SQLAlchemy? local-ego uses sync `psycopg2`. Teleop-manager uses async `asyncpg`. Workers may need sync sessions for simplicity (long-running blocking operations).
2. **Showcase auth:** API keys vs JWT vs existing teleop-manager user accounts? Customers probably shouldn't need full teleop-manager accounts.
3. **Review app (component2):** local-ego has a standalone FastAPI+React review app. Is this replaced by the teleop-manager webapp's ego-episode-review page, or does it need to coexist?
4. **Network volume:** RunPod pods share a network volume for HaMeR weights and scratch space. Does this change with the new deployment?
5. **Output bucket:** local-ego uses `R2_OUTPUT_BUCKET_NAME` (separate from source). Does teleop-manager use the same bucket or a different one?
6. **verlet-cli:** simple-demo references `verlet ego download` CLI. Where does this live and does it need updating?
