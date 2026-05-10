# Ego Data Pipeline — Full System Overview

End-to-end architecture for collecting, uploading, validating, and reviewing egocentric RGB-D recordings from distributed collection devices through a centralized cloud platform.

---

## System Diagram

```
Collection Device                 Facility Server              Central Cloud
┌──────────────────────┐    ┌──────────────────────┐    ┌──────────────────────────┐
│                      │    │                      │    │                          │
│  ego-recorder        │    │  Facility API        │    │  Central API (FastAPI)   │
│  (C++ systemd svc)   │    │  (FastAPI + SQLite)  │    │  PostgreSQL + arq worker │
│    ↓                 │    │    port 8100         │    │                          │
│  .egorec files       │    │                      │    │  /api/v1/ego/*           │
│  /var/lib/ego-       │    │  /facility/ego/*     │    │  /api/v1/ego/internal/*  │
│   recorder/          │    │                      │    │                          │
│    ↓                 │    │  CloudSync worker    │    │  Validation workflow     │
│  ego_uploader.py     │    │    ↓                 │    │    ↓                     │
│  (Python systemd svc)│    │  Pushes to central   │    │  Manager Dashboard       │
│    ↓                 │    │  API on completion   │    │  (React SPA)             │
│  boto3 → R2          │    │                      │    │  /ego, /ego/:id,         │
│                      │    │                      │    │  /ego/episodes/:id       │
└──────────────────────┘    └──────────────────────┘    └──────────────────────────┘
         │                           │                            │
         └───── uploads to ──────────┴──── Cloudflare R2 ────────┘
                                        (S3-compatible storage)
```

---

## 1. Recording — ego-recorder

**Location:** `ego-recorder/`
**Language:** C++17 with Rust export tools
**Runs as:** `ego-recorder.service` (systemd Type=notify)

### What it does

Captures synchronized RGB + depth frames from an Intel RealSense D435/D435i at 640x480 @ 30fps and writes them to `.egorec` files — a custom binary container format.

### Architecture

Three-thread pipeline with constant memory usage:

1. **Capture thread** — polls the RealSense pipeline, pushes frames into a bounded queue (4-8 frames, drop-oldest on overflow)
2. **Writer thread** — pulls from queue, compresses, writes to disk
3. **Signal handler thread** — `sigwait()` for SIGTERM/SIGINT, triggers clean shutdown

### Compression (Container v2)

| Stream | Codec | Ratio | Notes |
|--------|-------|-------|-------|
| RGB | H.264 (libavcodec, CRF 23, no B-frames) | 30-50:1 | Standard for VLM datasets |
| Depth | Zdepth (kNotQuantized8191mm) | 8-10:1 | Bit-exact lossless roundtrip |

**Throughput:** ~140-190 MB/min (14-19x smaller than raw data).

### .egorec Binary Format

```
┌─────────────────────────────────────────────────┐
│ Header (368 bytes, fixed)                       │
│   Magic: EGOREC\x02\x00                        │
│   Camera serial, intrinsics (color + depth),    │
│   extrinsics (rotation + translation),          │
│   session name, start timestamp, codec IDs,     │
│   CRF quality, zstd level, IMU flag             │
├─────────────────────────────────────────────────┤
│ Frame data (variable length)                    │
│   Interleaved H.264 NALUs + Zdepth blocks      │
│   + optional IMU samples (D435i only)           │
├─────────────────────────────────────────────────┤
│ Index table (12 bytes per frame)                │
│   offset + size per frame for random access     │
├─────────────────────────────────────────────────┤
│ Footer (36 bytes, fixed)                        │
│   Magic: 0x454E4F44 ('DONE')                   │
│   total_frames, total_duration_us,              │
│   index_offset, index_entry_count               │
└─────────────────────────────────────────────────┘
```

The footer magic `DONE` confirms the file was closed cleanly. The uploader checks for this before uploading.

### Modes

- **GUI mode** — Dear ImGui window with side-by-side RGB + colorized depth preview, recording controls, live stats overlay. Keyboard: Space=record, Tab=cycle view, Esc=quit.
- **Headless mode** — No display. Uses `sd_notify` for systemd watchdog, D-Bus inhibitor lock to prevent lid-close sleep, USB auto-reconnect on disconnect. Outputs machine-readable status to `/run/`.

### Export Tools

Built as Rust crates (`ego-recorder/rust/`), invoked via `ego-convert`:

| Command | Output | Description |
|---------|--------|-------------|
| `ego-convert rlds` | TFRecord | RLDS dataset (tensorflow-datasets) |
| `ego-convert lerobot` | Parquet + MP4 | LeRobot v3 dataset |
| `ego-convert validate` | stdout | Structural integrity check |
| `ego-convert analyze` | stdout | Activity detection (median + k*MAD) |
| `ego-convert prune` | moved files | Move low-activity episodes to `.pruned/` |
| `ego-convert splice` | new .egorec | Extract active segments from idle gaps |
| `ego-convert calibrate` | CSV/JSON | Per-episode features for threshold tuning |
| `ego-convert restore` | moved files | Recover pruned/spliced originals |

A pybind11 module (`egorec_reader.so`) exposes the Rust reader to Python for the export scripts.

---

## 2. Upload — ego-collection-pipeline

**Location:** `ego-collection-pipeline/`
**Language:** Python 3
**Runs as:** `ego-uploader.service` (systemd Type=simple)
**Dependencies:** boto3, python-dotenv, tomli

### What it does

Background daemon that monitors `/var/lib/ego-recorder/recordings/` for completed `.egorec` files and uploads them to Cloudflare R2.

### Configuration

`/etc/ego-recorder/upload_config.toml`:

```toml
[cloud]
bucket = "ego-data-verlet"
region = "auto"
prefix = ""                  # Optional global S3 prefix

[upload]
episodes_dir = "/var/lib/ego-recorder"
poll_interval_s = 30
file_settle_s = 10           # Wait for file to stop being written
connectivity_timeout_s = 5

[facility]
enabled = false              # Enable facility API integration
url = ""                     # e.g., "http://192.168.1.100:8100"
dataset_name = ""            # Defaults to hostname
```

R2 credentials live in `/etc/ego-recorder/.env` (mode 0600).

### Upload Loop

Every 30 seconds:

```
1. Network detection (3-tier fallback)
   ├─ nmcli -t -f TYPE,STATE device
   ├─ /sys/class/net/*/operstate
   └─ ip route show default

2. Connectivity probe
   └─ TCP socket to R2 endpoint on port 443

3. File scanning
   └─ Find *.egorec files, skip:
      ├─ Already uploaded (in .upload_manifest.json)
      ├─ < 1 KB (incomplete/empty)
      ├─ Modified < 10s ago (still being written)
      └─ flock-locked (recorder still has handle)
   └─ Sort by mtime (oldest first)

4. For each pending file:
   ├─ [Facility mode] Register with facility API
   │   ├─ Parse .egorec header → extract metadata
   │   ├─ POST /facility/ego/datasets → dataset_id, s3_prefix
   │   └─ POST /facility/ego/datasets/{id}/episodes → episode_id, s3_key
   │
   ├─ Upload via boto3.upload_file() → R2
   │   └─ Multipart internally for files > 8 MB
   │
   ├─ Compute SHA-256 checksum
   │
   ├─ [Facility mode] Notify completion
   │   └─ PATCH /facility/ego/episodes/{id}
   │       body: { status: "uploaded", sha256, file_size_bytes }
   │
   └─ Record in .upload_manifest.json
```

### Header Parser (egorec_header.py)

Pure Python, zero external dependencies. Reads only the first 368 bytes (header) and last 36 bytes (footer) — efficient for multi-GB files.

```python
metadata = read_metadata("/path/to/recording.egorec")
payload = metadata.to_episode_dict()
# → { session_name, frame_count, duration_s, resolution_w, resolution_h,
#     fps, file_size_bytes, recorded_at, camera_serial, has_depth, has_imu,
#     intrinsics: { color: {...}, depth: {...}, extrinsics: {...} } }
```

### Manifest (.upload_manifest.json)

Persistent JSON file that tracks completed uploads, preventing re-uploads across daemon restarts:

```json
{
  "recording_001.egorec": {
    "filename": "recording_001.egorec",
    "r2_key": "ego/facility-1/kitchen/recording_001.egorec",
    "uploaded_at": "2026-03-09T14:30:00Z",
    "size_bytes": 2684354560,
    "sha256": "a1b2c3...",
    "attempt_count": 1,
    "success": true
  }
}
```

### Retry Strategy

- Per-file exponential backoff: `min(2^attempts * 10, 300)` seconds (max 5 min)
- All backoff timers reset on connectivity restoration
- Never gives up — retries indefinitely while the daemon runs

### Facility Client

When `facility.enabled = true`, the uploader registers datasets and episodes with the local facility API before uploading:

```python
class FacilityClient:
    register_dataset(name, description, tags, device_id) → { dataset_id, s3_prefix }
    register_episode(filename, metadata_dict)             → { episode_id, s3_key }
    complete_episode(episode_id, sha256, file_size_bytes) → success
```

Without facility mode, the uploader uploads directly to R2 using a config-defined prefix but creates no database records.

---

## 3. Facility Server — Local Staging Layer

**Location:** `backend/products/facility/`
**Stack:** FastAPI + SQLite (WAL mode)
**Runs on:** Facility server alongside MinIO, port 8100

### Role

Acts as a local metadata store and cloud sync relay for collection devices. Devices talk to the facility over the local network; the facility syncs to the central cloud API when internet is available.

### Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/facility/ego/datasets` | Register dataset. Idempotent by name. Returns `dataset_id` + `s3_prefix`. |
| `POST` | `/facility/ego/datasets/{id}/episodes` | Register episode pre-upload. Parses metadata, returns `episode_id` + `s3_key`. |
| `PATCH` | `/facility/ego/episodes/{id}` | Mark upload complete. Accepts `status`, `sha256`, `file_size_bytes`. |

### S3 Key Construction

```
s3_prefix = ego/{facility_id}/{dataset_name}
s3_key    = {s3_prefix}/{filename}

Example: ego/facility-kigali-01/kitchen-tasks/session_20260309_143000.egorec
```

### Cloud Sync

On dataset creation and episode completion, the facility enqueues a sync operation in its SQLite queue:

| Event | Sync Operation | Target Endpoint |
|-------|---------------|-----------------|
| Dataset registered | `ego_dataset_created` | `POST /api/v1/ego/internal/dataset-sync` |
| Episode upload complete | `ego_episode_uploaded` | `POST /api/v1/ego/internal/episode-sync` |

The `CloudSync` worker processes the queue and pushes payloads to the central API, authenticated with `X-Worker-Secret`. Failed syncs are retried from the SQLite queue.

### SQLite Tables

The facility's `sqlite_store.py` extends the base station store with:

- `ego_datasets` — mirrors core EgoDataset fields locally
- `ego_episodes` — mirrors core EgoEpisode fields locally

---

## 4. Central Cloud API

**Location:** `backend/services/ego/`
**Stack:** FastAPI + PostgreSQL (async SQLAlchemy) + arq (Redis task queue)
**Mounted at:** `/api/v1/ego`

### Domain Models

#### EgoDataset (`core/domains/ego_dataset/`)

Top-level grouping of recordings. Key fields:

| Field | Type | Description |
|-------|------|-------------|
| `name` | str | Dataset name (e.g., "kitchen-tasks") |
| `facility_id` | str | Which facility collected this |
| `device_id` | str | Collection device identifier |
| `s3_bucket`, `s3_prefix` | str | Storage location in R2 |
| `episode_count` | int | Denormalized count |
| `total_duration_s` | float | Denormalized sum |
| `total_size_bytes` | int | Denormalized sum |
| `status` | str | active / processing / archived |
| `extra_metadata` | JSONB | Extensible metadata |

#### EgoEpisode (`core/domains/ego_episode/`)

Individual `.egorec` recording. Key fields:

| Field | Type | Description |
|-------|------|-------------|
| `dataset_id` | FK | Parent dataset |
| `filename` | str | Original filename |
| `session_name` | str | Human-readable session label |
| `status` | str | Lifecycle state (see below) |
| `qc_status` | str | QC state (see below) |
| `frame_count` | int | Total frames |
| `duration_s` | float | Recording duration |
| `resolution_w`, `resolution_h` | int | Video dimensions |
| `fps` | float | Frames per second |
| `sha256` | str | File integrity checksum |
| `file_size_bytes` | int | File size |
| `s3_key` | str | Full S3 object key |
| `camera_serial` | str | RealSense serial number |
| `has_depth`, `has_imu` | bool | Sensor flags |
| `intrinsics` | JSONB | Camera calibration (color + depth + extrinsics) |
| `qc_metrics` | JSONB | Computed validation metrics |
| `qc_reviewer_id`, `qc_notes` | str | Human review data |
| `proxy_video_key` | str | Browser-playable MP4 (when available) |

#### EgoProcessingJob (`core/domains/ego_processing/`)

Tracks GPU processing pipeline jobs. Fields: `episode_id`, `pipeline_type` (hand_tracking / ego_motion / segmentation / full), `status`, `stage`, `config`, `output_key`. Currently scaffolding only — not yet wired to any pipeline.

### State Machines

Defined in `core/rules/state_machines.py`:

**Episode lifecycle:**
```
uploading → uploaded → validating → validated → processing → processed → archived
     ↑                      ↑              ↑
     └──────── failed ──────┴──────────────┘
              (retry paths)
```

**QC workflow:**
```
pending ──→ passed ──→ rejected (terminal)
   │
   └─────→ flagged ──→ passed
                  └──→ rejected (terminal)
```

### Public Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `GET` | `/datasets` | user | List (paginated, filter by facility/status) |
| `POST` | `/datasets` | user | Create dataset |
| `GET` | `/datasets/{id}` | user | Dataset detail |
| `PATCH` | `/datasets/{id}` | manager+ | Update metadata |
| `GET` | `/datasets/{id}/episodes` | user | List episodes (filter by status/qc_status) |
| `GET` | `/episodes/{id}` | user | Episode detail |
| `GET` | `/episodes/{id}/presign` | user | Presigned URL (proxy MP4 or raw .egorec, 1h expiry) |
| `PATCH` | `/episodes/{id}/qc` | manager+ | Submit QC review |
| `GET` | `/stats` | user | Aggregate dashboard stats |

### Internal Sync Endpoints (facility → cloud)

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `POST` | `/internal/dataset-sync` | X-Worker-Secret | Idempotent dataset creation (by name + facility_id) |
| `POST` | `/internal/episode-sync` | X-Worker-Secret | Idempotent episode creation (by s3_key), auto-enqueues validation, updates dataset counts |

### Validation Workflow

Triggered automatically when an episode syncs to the cloud:

```
1. episode.status: uploaded → validating

2. Compute QC metrics from metadata:
   ├─ Frame drops: (expected_frames - actual_frames) / expected_frames
   │   Flag: "high_frame_drops" if > 5%
   ├─ Duration: flag "very_short" if < 5s, "very_long" if > 2h
   └─ File size: MB/min ratio, flag "suspiciously_small" if < 50 MB/min

3. Auto-QC decision:
   ├─ "flagged" if: file_integrity=false OR high_frame_drops OR suspiciously_small
   └─ "passed" otherwise

4. episode.status: validating → validated
   episode.qc_status: pending → passed/flagged
   episode.qc_metrics: { flags, frame_drop_count, frame_drop_pct, actual_fps, mb_per_min }

5. Update dataset denormalized counts (episode_count, total_duration_s, total_size_bytes)
```

---

## 5. Manager Dashboard

**Location:** `frontend/webapp/src/pages/ego-*.tsx`
**Stack:** React 19, TanStack Query/Table, Tailwind, shadcn/ui
**Access:** Admin and manager roles only

### Pages

#### Datasets Overview — `/ego`

- **Stats cards:** total datasets, episodes, hours, size (with icons)
- **QC summary:** badge counts for pending/passed/flagged/rejected
- **Sortable table:** dataset name (links to detail), episode count, duration, size, status badge, device ID, created date
- Auto-refetches every 30 seconds

#### Dataset Detail — `/ego/:datasetId`

- Header with dataset name, description, status badge, tags
- QC filter dropdown: all / pending / passed / flagged / rejected
- Responsive episode card grid (1-4 columns by breakpoint):
  - Session name, QC badge (color-coded), duration, frame count
  - Resolution, FPS, file size, status
  - Capability badges: depth, imu, video
  - Click → episode review page

#### Episode Review — `/ego/episodes/:episodeId`

Two-column responsive layout:

- **Left:** HTML5 video player using presigned URL for proxy MP4
- **Right:**
  - Episode metadata card (duration, frames, resolution, fps, size, camera serial, depth/imu, recorded_at)
  - QC metrics panel (frame drop %, drop count, actual fps, MB/min, flag badges with alert icons)
  - Review notes textarea (preserves previous notes)
  - Action buttons: Approve (green) / Flag (orange) / Reject (red)
  - Keyboard shortcuts: **A**pprove, **F**lag, **R**eject, **Esc** to go back
  - Only valid transitions are enabled (state machine enforced)

### API Hooks (`lib/api/ego.ts`)

| Hook | Refetch | Notes |
|------|---------|-------|
| `useEgoDatasets(facilityId?, status?)` | 30s | |
| `useEgoDataset(id)` | default | |
| `useEgoEpisodes(datasetId, status?, qcStatus?)` | 30s | |
| `useEgoEpisode(id)` | default | |
| `useEgoPresignedUrl(episodeId, type)` | staleTime: 50min | URL expires in 60min |
| `useSubmitEgoQc()` | — | Invalidates all ego queries on success |
| `useEgoStats()` | staleTime: 60s | |

---

## 6. Deployment

### Collection Device

Installed via `ego-collection-pipeline/setup.sh` (root, idempotent):

1. Builds ego-recorder from source (CMake + system deps)
2. Creates `ego-recorder` system user + `/var/lib/ego-recorder/recordings/`
3. Installs binary to `/usr/local/bin/ego-recorder`, config to `/etc/ego-recorder/`
4. Installs udev rules for RealSense USB permissions
5. Sets up Python venv at `/opt/ego-uploader/` with ego_uploader.py
6. Prompts for R2 credentials → saves to `/etc/ego-recorder/.env`
7. Generates and enables both systemd services

Two systemd units:

| Service | Type | Description |
|---------|------|-------------|
| `ego-recorder.service` | notify | Camera capture with watchdog, OOM protection |
| `ego-uploader.service` | simple | Cloud upload with systemd hardening (NoNewPrivileges, ProtectSystem=strict) |

Teardown: `stop.sh [--purge]`

### Facility Server

Standard facility deployment (`backend/products/facility/`). The ego routes are mounted automatically in the facility app. No additional setup beyond ensuring `facility_id` is configured.

### Central Cloud

The ego service mounts at `/api/v1/ego` in the gateway. Migration `ae248adece78` creates the three database tables. The arq worker must have `process_ego_validation` registered.

---

## 7. Database Migration

**File:** `core/migrations/versions/ae248adece78_add_ego_pipeline_tables.py`

Creates three tables:

- `ego_datasets` — 17 columns, indexed on `facility_id` and `status`
- `ego_episodes` — 24 columns, FK to `ego_datasets`, indexed on `dataset_id`, `status`, `qc_status`, `s3_key`
- `ego_processing_jobs` — 12 columns, FK to `ego_episodes`, indexed on `episode_id`, `status`

---

## 8. Tests

**Location:** `backend/tests/services/ego/`

- **23 integration tests** (`test_ego.py`) — full CRUD, QC workflow transitions, state machine enforcement, auth/RBAC, sync endpoint idempotency, stats aggregation
- **21 unit tests** (`test_ego_unit.py`) — state machine transitions, auto-QC decision logic, QC metrics computation

---

## 9. Known Gaps

| # | Gap | Impact | Mitigation Path |
|---|-----|--------|-----------------|
| 1 | **No resumable multipart upload** | Multi-GB files restart from 0% on failure | Track S3 multipart upload ID + completed parts in manifest |
| 2 | **No proxy video generation** | QC reviewers can't watch episodes in browser | Add `ego-convert proxy` (extract H.264 → MP4) or Python ffmpeg script |
| 3 | **Hardcoded R2 credentials per device** | Credential distribution doesn't scale | Presigned PUT URLs from facility API instead of device-local credentials |
| 4 | **Processing pipeline not connected** | EgoProcessingJob model is empty scaffolding | Wire arq jobs for HaMeR, SLAM, segmentation, EgoDex export |
| 5 | **S3 prefix collision on dataset re-creation** | Overwritten data if same name reused | Add timestamp or UUID suffix to prefix |
| 6 | **No upload progress reporting** | No visibility into multi-hour uploads | Periodic PATCH to facility API with bytes_uploaded |
| 7 | **No bandwidth throttling** | Concurrent devices saturate facility internet | `max_concurrent_uploads` config or facility admission control |
| 8 | **Validation doesn't verify S3 file** | `file_integrity` is always `true` | HEAD request + optional range read for header/footer verification |
| 9 | **Direct mode creates no DB records** | Uploaded files invisible to dashboard | Require facility mode or add standalone cloud registration |

---

## File Inventory

```
ego-recorder/                              # C++ recorder + Rust export tools
├── src/                                   # C++ source (capture, compression, storage, presenter)
├── rust/                                  # Rust crates (egorec, ego-convert, tfrecord, lerobot-writer)
├── python/                                # Python export scripts (RLDS, LeRobot)
├── deploy/                                # systemd units, config templates
└── CMakeLists.txt

ego-collection-pipeline/                   # Deployment + uploader
├── ego_uploader.py                        # Upload daemon
├── egorec_header.py                       # Pure Python .egorec parser
├── upload_config.toml                     # Configuration template
├── setup.sh                               # Device provisioning script
├── stop.sh                                # Service teardown
└── requirements.txt

backend/core/domains/
├── ego_dataset/                           # ORM model, repo, schema
├── ego_episode/                           # ORM model, repo, schema, lifecycle
└── ego_processing/                        # ORM model, repo, schema (scaffolding)

backend/core/rules/state_machines.py       # Episode, QC, processing transitions
backend/core/migrations/versions/ae248adece78_*.py  # Table creation

backend/services/ego/
├── app.py                                 # FastAPI sub-app
├── routes.py                              # 11 endpoints
└── workflows.py                           # Validation + QC logic

backend/products/facility/
├── routes/ego.py                          # 3 facility endpoints
├── models.py                              # Pydantic request/response models
├── db/sqlite_store.py                     # SQLite ego tables
└── services/cloud_sync.py                 # Sync op → endpoint mappings

backend/services/ingestion/
├── queue.py                               # enqueue_ego_validation()
└── worker.py                              # process_ego_validation arq task

frontend/webapp/src/
├── pages/ego-datasets.tsx                 # Dataset list + stats
├── pages/ego-dataset-detail.tsx           # Episode grid + QC filter
├── pages/ego-episode-review.tsx           # Video player + QC review
├── lib/api/ego.ts                         # TanStack Query hooks
└── lib/types.ts                           # TypeScript interfaces

backend/tests/services/ego/
├── test_ego.py                            # 23 integration tests
└── test_ego_unit.py                       # 21 unit tests
```
