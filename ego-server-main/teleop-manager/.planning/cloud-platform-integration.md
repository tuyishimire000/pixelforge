# Cloud Platform Integration — API & Data Contract

This document defines all schemas, endpoints, and data structures a cloud/distribution
platform needs to integrate with the teleop-manager data pipeline.

---

## 1. Current Architecture Summary

```
┌─────────┐   record    ┌───────────┐   S3 upload   ┌─────────┐
│ Station  │ ──────────► │ Local FS  │ ─────────────► │  MinIO  │
│ (Tauri)  │             │ LeRobot   │               │ (S3)    │
└────┬─────┘             │ v2.1      │               └────┬────┘
     │                   └───────────┘                    │
     │  REST + sync                                       │
     ▼                                                    │
┌─────────┐                                               │
│ Teleop  │  reads parquet/video from S3 for QC           │
│  API    │ ◄─────────────────────────────────────────────┘
│(FastAPI)│
└────┬────┘
     │
     ▼
┌──────────┐
│ Postgres │  (collections, episodes, uploads, QC, users, stations)
└──────────┘
```

The **cloud platform** would sit downstream of MinIO + the API, consuming
QC-approved datasets and distributing them to clients.

```
┌─────────┐              ┌────────────────┐              ┌─────────┐
│  MinIO  │ ────────────►│ Cloud Platform │ ────────────►│ Clients │
│  (S3)   │  pull/notify │  (your infra)  │  distribute  │         │
└─────────┘              └───────┬────────┘              └─────────┘
                                 │
                                 │ REST
                                 ▼
                          ┌──────────┐
                          │ Teleop   │
                          │   API    │
                          └──────────┘
```

---

## 2. MinIO Bucket Layout (What's Already There)

```
teleop-staging/                           # ← single bucket
  {dataset_name}/                         # = collection.dataset_name (e.g. "fold_towel_alice")
    data/
      chunk-000/
        episode_000000.parquet
        episode_000001.parquet
        ...
    videos/
      chunk-000/
        observation.images.wrist/
          episode_000000.mp4
          ...
        observation.images.top/
          episode_000000.mp4
          ...
    meta/
      info.json                           # dataset-level metadata (fps, shapes, etc.)
      tasks.jsonl                         # task descriptions
      episodes_stats.jsonl                # per-episode statistical summaries
    manifests/
      episode_000000.json                 # SHA-256 checksums for all episode files
      episode_000001.json
      ...
```

### Manifest File Schema (per episode)
```json
{
  "episode_index": 0,
  "files": {
    "data/chunk-000/episode_000000.parquet": "sha256:abcdef...",
    "videos/chunk-000/observation.images.wrist/episode_000000.mp4": "sha256:123456...",
    "videos/chunk-000/observation.images.top/episode_000000.mp4": "sha256:789abc..."
  },
  "created_at": "2026-02-10T14:30:00Z"
}
```

### info.json Schema
```json
{
  "codebase_version": "v2.1",
  "robot_type": "aloha",
  "fps": 30,
  "total_episodes": 42,
  "total_frames": 12600,
  "total_tasks": 1,
  "total_chunks": 1,
  "chunks_size": 1000,
  "data_path": "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet",
  "video_path": "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4",
  "features": {
    "observation.state": { "dtype": "float32", "shape": [14], "names": null },
    "action":            { "dtype": "float32", "shape": [14], "names": null },
    "observation.images.wrist": { "dtype": "video", "shape": [480, 640, 3], "video_info": { "video.fps": 30, "video.codec": "h264" } },
    "observation.images.top":   { "dtype": "video", "shape": [480, 640, 3], "video_info": { "video.fps": 30, "video.codec": "h264" } }
  }
}
```

---

## 3. Existing Database Models (Cloud Platform Needs to Know)

### Core Entity Relationships

```
User (operator/manager/admin)
  │
  ├── n:m ── TaskCollection (via collection_operators)
  │            │
  │            ├── belongs_to ── Task
  │            │
  │            ├── has_many ── Episode
  │            │                 │
  │            │                 ├── has_one ── DatasetUpload
  │            │                 │
  │            │                 └── has_one ── QcResult
  │            │
  │            └── has_many ── Trial (model eval)
  │
  └── operates ── Station
```

### Key Fields the Cloud Platform Cares About

#### Task
| Field | Type | Description |
|-------|------|-------------|
| `id` | UUID | Primary key |
| `name` | string | e.g. "Fold Towel" |
| `description` | string | What the robot should do |
| `task_type` | enum | `data_collection`, `model_eval`, `dagger` |
| `objects_list` | string[] | Objects involved |
| `setup_notes` | string | Physical setup instructions |
| `robot_config` | JSONB | Robot hardware config |

#### TaskCollection (= a "dataset")
| Field | Type | Description |
|-------|------|-------------|
| `id` | UUID | Primary key |
| `task_id` | UUID | FK → Task |
| `name` | string | e.g. "Fold Towel — Alice" |
| `status` | enum | `draft`, `assigned`, `in_progress`, `paused`, `completed`, `cancelled` |
| `target_episodes` | int | Goal |
| `dataset_name` | string | S3 prefix / disk folder name |
| `priority` | int | Higher = more urgent |
| `due_date` | date | Deadline |

#### Episode
| Field | Type | Description |
|-------|------|-------------|
| `id` | UUID | Primary key |
| `collection_id` | UUID | FK → TaskCollection |
| `station_id` | UUID | Which station recorded it |
| `operator_id` | UUID | Who recorded it |
| `episode_index` | int | Index within dataset |
| `status` | enum | `recording`, `finalizing`, `completed`, `discarded`, `flagged` |
| `frame_count` | int | Number of frames |
| `duration_secs` | float | Duration |
| `task_description` | string | Per-episode task description |
| `dataset_path` | string | Dataset name (= S3 prefix) |
| `parquet_path` | string | Relative path to parquet file |
| `video_paths` | JSONB | `{camera_name: path}` |
| `created_at` | datetime | When recorded |

#### DatasetUpload
| Field | Type | Description |
|-------|------|-------------|
| `id` | UUID | Primary key |
| `episode_id` | UUID | FK → Episode |
| `station_id` | UUID | Which station uploaded |
| `s3_bucket` | string | MinIO bucket |
| `s3_prefix` | string | Dataset name in bucket |
| `status` | enum | `pending`, `uploading`, `completed`, `failed`, `verified` |
| `total_bytes` | bigint | Total size |
| `transferred_bytes` | bigint | Progress |
| `manifest` | JSONB | SHA-256 checksums |
| `completed_at` | datetime | When upload finished |

#### QcResult
| Field | Type | Description |
|-------|------|-------------|
| `id` | UUID | Primary key |
| `episode_id` | UUID | FK → Episode |
| `status` | enum | `pending`, `auto_passed`, `flagged`, `rejected`, `approved` |
| `manifest_verified` | bool | SHA-256 integrity check |
| `hz_variance` | float | Control frequency stability |
| `dropped_frames` | int | Missing frames |
| `alignment_score` | float | State/action temporal alignment |
| `frozen_frame_count` | int | Frames with no motion |
| `mean_jerk` | float | Action smoothness (avg) |
| `max_jerk` | float | Action smoothness (worst) |
| `mean_action_norm` | float | Avg action magnitude |
| `max_action_norm` | float | Max action magnitude |
| `idle_frame_count` | int | Frames below motion threshold |
| `duration_zscore` | float | How unusual the duration is vs collection |
| `start_state` | float[] | Joint state at episode start |
| `end_state` | float[] | Joint state at episode end |
| `video_frame_aligned` | bool | Video frame count matches parquet |
| `video_frame_count` | int | Frames in video |
| `parquet_frame_count` | int | Frames in parquet |
| `proxy_video_key` | string | S3 key for proxy video |
| `reviewer_id` | UUID | Who reviewed (if manual) |
| `notes` | string | Review notes |
| `reviewed_at` | datetime | When reviewed |

#### Station
| Field | Type | Description |
|-------|------|-------------|
| `id` | UUID | Primary key |
| `name` | string | e.g. "Station Alpha" |
| `station_type` | enum | `single_arm`, `bimanual`, `teleop` |
| `hardware_config` | JSONB | Camera layout, arm config |
| `gpu_info` | JSONB | GPU details |
| `status` | enum | `offline`, `idle`, `active`, `recording`, `error` |

#### User (Operator)
| Field | Type | Description |
|-------|------|-------------|
| `id` | UUID | Primary key |
| `email` | string | Unique |
| `display_name` | string | |
| `role` | enum | `operator`, `manager`, `admin` |

---

## 4. Endpoints the Cloud Platform Needs

### 4A. Endpoints That Already Exist (usable as-is)

| Method | Endpoint | Purpose |
|--------|----------|---------|
| `GET` | `/api/v1/collections` | List all collections (datasets) |
| `GET` | `/api/v1/collections/{id}` | Collection details |
| `GET` | `/api/v1/episodes?collection_id=X` | List episodes in a collection |
| `GET` | `/api/v1/episodes/{id}` | Episode details |
| `GET` | `/api/v1/dataset-uploads?status=completed` | Find completed uploads |
| `GET` | `/api/v1/dataset-uploads/{id}` | Upload details (S3 location, manifest) |
| `GET` | `/api/v1/qc/queue?status=approved` | QC-approved episodes |
| `GET` | `/api/v1/qc/collection/{id}/stats` | Aggregate QC stats for a collection |
| `GET` | `/api/v1/qc/{id}` | Individual QC result |
| `GET` | `/api/v1/qc/{id}/camera-videos` | Presigned URLs for episode videos |
| `GET` | `/api/v1/tasks` | List all tasks |
| `GET` | `/api/v1/tasks/{id}` | Task details |
| `GET` | `/api/v1/models` | List trained models |
| `GET` | `/api/v1/trials?collection_id=X` | Model eval trials |
| `GET` | `/api/v1/dashboard/overview` | System-wide stats |
| `GET` | `/api/v1/users` | List operators (manager/admin auth) |
| `GET` | `/api/v1/stations` | List stations |

### 4B. New Endpoints to Build (Cloud Platform Integration)

These are endpoints that **don't exist yet** and would need to be added.

---

#### 4B.1 — Dataset Export / Packaging

**`GET /api/v1/export/datasets`**
List datasets ready for distribution (completed collections with all episodes QC-approved + uploaded).

```json
// Response
{
  "datasets": [
    {
      "collection_id": "uuid",
      "task_id": "uuid",
      "task_name": "Fold Towel",
      "dataset_name": "fold_towel_alice",
      "status": "completed",
      "s3_bucket": "teleop-staging",
      "s3_prefix": "fold_towel_alice",
      "total_episodes": 50,
      "approved_episodes": 48,
      "rejected_episodes": 2,
      "total_frames": 15000,
      "total_bytes": 2147483648,
      "format": "lerobot_v2.1",
      "fps": 30,
      "features": { ... },            // from info.json
      "robot_type": "aloha",
      "station_type": "bimanual",
      "operators": ["Alice", "Bob"],
      "stations": ["Station Alpha"],
      "qc_summary": {
        "mean_alignment_score": 0.98,
        "mean_hz_variance": 0.02,
        "total_dropped_frames": 3,
        "mean_duration_secs": 10.2
      },
      "created_at": "2026-01-15T10:00:00Z",
      "completed_at": "2026-02-10T14:30:00Z"
    }
  ]
}
```

**`GET /api/v1/export/datasets/{collection_id}`**
Full export manifest for a single dataset — everything the cloud platform needs to pull and repackage.

```json
// Response
{
  "collection_id": "uuid",
  "task": {
    "id": "uuid",
    "name": "Fold Towel",
    "description": "...",
    "task_type": "data_collection",
    "objects_list": ["towel"],
    "robot_config": { ... }
  },
  "dataset_name": "fold_towel_alice",
  "s3_bucket": "teleop-staging",
  "s3_prefix": "fold_towel_alice",
  "format": "lerobot_v2.1",
  "info_json": { ... },               // full info.json contents
  "episodes": [
    {
      "episode_id": "uuid",
      "episode_index": 0,
      "frame_count": 300,
      "duration_secs": 10.0,
      "task_description": "Fold the blue towel",
      "operator": { "id": "uuid", "display_name": "Alice" },
      "station": { "id": "uuid", "name": "Station Alpha", "station_type": "bimanual" },
      "recorded_at": "2026-02-01T09:00:00Z",
      "upload": {
        "id": "uuid",
        "status": "completed",
        "total_bytes": 42000000,
        "completed_at": "2026-02-01T09:05:00Z",
        "manifest": {
          "data/chunk-000/episode_000000.parquet": "sha256:abc...",
          "videos/chunk-000/observation.images.wrist/episode_000000.mp4": "sha256:def...",
          "videos/chunk-000/observation.images.top/episode_000000.mp4": "sha256:ghi..."
        }
      },
      "qc": {
        "id": "uuid",
        "status": "approved",
        "manifest_verified": true,
        "hz_variance": 0.01,
        "dropped_frames": 0,
        "alignment_score": 0.99,
        "frozen_frame_count": 0,
        "mean_jerk": 1.2,
        "max_jerk": 3.5,
        "idle_frame_count": 5,
        "video_frame_aligned": true,
        "reviewed_at": "2026-02-01T10:00:00Z",
        "reviewer_notes": null
      },
      "s3_files": [
        "fold_towel_alice/data/chunk-000/episode_000000.parquet",
        "fold_towel_alice/videos/chunk-000/observation.images.wrist/episode_000000.mp4",
        "fold_towel_alice/videos/chunk-000/observation.images.top/episode_000000.mp4"
      ]
    }
  ],
  "meta_files": [
    "fold_towel_alice/meta/info.json",
    "fold_towel_alice/meta/tasks.jsonl",
    "fold_towel_alice/meta/episodes_stats.jsonl"
  ]
}
```

---

#### 4B.2 — Presigned URL Generation (Bulk Download)

**`POST /api/v1/export/datasets/{collection_id}/presigned-urls`**
Generate time-limited presigned download URLs for all files in a dataset.

```json
// Request
{
  "episode_indices": [0, 1, 2],        // optional, omit = all
  "include_meta": true,                 // include meta/ files
  "include_manifests": true,            // include manifests/
  "expires_in_seconds": 3600            // URL lifetime (max 86400)
}

// Response
{
  "bucket": "teleop-staging",
  "prefix": "fold_towel_alice",
  "expires_at": "2026-02-12T15:00:00Z",
  "urls": {
    "meta/info.json": "https://minio.example.com/teleop-staging/fold_towel_alice/meta/info.json?X-Amz-...",
    "meta/tasks.jsonl": "https://...",
    "meta/episodes_stats.jsonl": "https://...",
    "data/chunk-000/episode_000000.parquet": "https://...",
    "videos/chunk-000/observation.images.wrist/episode_000000.mp4": "https://...",
    "videos/chunk-000/observation.images.top/episode_000000.mp4": "https://...",
    "manifests/episode_000000.json": "https://..."
  },
  "total_bytes": 2147483648
}
```

---

#### 4B.3 — Webhook / Event Notifications

**`POST /api/v1/webhooks`** — Register a webhook for events.

```json
// Request
{
  "url": "https://cloud-platform.example.com/hooks/teleop",
  "secret": "shared-hmac-secret",       // for payload signing
  "events": [
    "dataset.ready",                     // collection completed + all episodes approved
    "episode.uploaded",                  // single episode upload completed
    "episode.qc_approved",              // single episode passed QC
    "episode.qc_rejected",              // single episode rejected
    "collection.completed",              // collection reached target_episodes
    "upload.failed"                      // upload failure (for alerting)
  ]
}

// Response
{
  "id": "uuid",
  "url": "https://cloud-platform.example.com/hooks/teleop",
  "events": [...],
  "active": true,
  "created_at": "2026-02-12T10:00:00Z"
}
```

**Webhook Payload Schema** (POST to registered URL):

```json
// Header: X-Teleop-Signature: sha256=<HMAC of body with secret>
{
  "event": "dataset.ready",
  "timestamp": "2026-02-12T14:30:00Z",
  "data": {
    "collection_id": "uuid",
    "dataset_name": "fold_towel_alice",
    "task_name": "Fold Towel",
    "s3_bucket": "teleop-staging",
    "s3_prefix": "fold_towel_alice",
    "total_episodes": 50,
    "approved_episodes": 48,
    "total_frames": 15000,
    "total_bytes": 2147483648,
    "format": "lerobot_v2.1"
  }
}
```

```json
// episode.uploaded / episode.qc_approved / episode.qc_rejected
{
  "event": "episode.qc_approved",
  "timestamp": "2026-02-12T14:30:00Z",
  "data": {
    "episode_id": "uuid",
    "collection_id": "uuid",
    "dataset_name": "fold_towel_alice",
    "episode_index": 5,
    "s3_bucket": "teleop-staging",
    "s3_prefix": "fold_towel_alice",
    "s3_files": [
      "fold_towel_alice/data/chunk-000/episode_000005.parquet",
      "fold_towel_alice/videos/chunk-000/observation.images.wrist/episode_000005.mp4"
    ],
    "frame_count": 300,
    "duration_secs": 10.0,
    "qc_status": "approved"
  }
}
```

---

#### 4B.4 — Distribution Tracking (Cloud → Teleop API)

Let the cloud platform report back which datasets have been distributed, to whom, and their status.

**`POST /api/v1/distributions`** — Record a distribution event

```json
// Request
{
  "collection_id": "uuid",
  "client_id": "uuid",                   // cloud platform's client identifier
  "client_name": "Robotics Lab Stanford",
  "distribution_type": "full_dataset",    // or "incremental", "episode_subset"
  "episode_ids": ["uuid", ...],           // which episodes were included
  "destination": "s3://stanford-bucket/datasets/fold_towel",
  "format": "lerobot_v2.1",              // or "lerobot_v3.0" if converted
  "total_bytes": 2147483648,
  "notes": "Initial delivery, all 48 approved episodes"
}

// Response
{
  "id": "uuid",
  "collection_id": "uuid",
  "client_id": "uuid",
  "client_name": "Robotics Lab Stanford",
  "status": "delivered",
  "episode_count": 48,
  "total_bytes": 2147483648,
  "created_at": "2026-02-12T15:00:00Z"
}
```

**`GET /api/v1/distributions?collection_id=X`** — List distributions for a dataset

**`GET /api/v1/distributions/{id}`** — Distribution details

**`PATCH /api/v1/distributions/{id}`** — Update status (e.g. `delivered` → `acknowledged` → `in_use`)

---

#### 4B.5 — Service-to-Service Auth

The cloud platform needs a dedicated auth mechanism (not operator JWT).

**`POST /api/v1/auth/service-token`** — Create a long-lived service token (admin only)

```json
// Request
{
  "name": "cloud-platform-prod",
  "scopes": ["read:datasets", "read:episodes", "read:qc", "write:distributions", "generate:presigned"],
  "expires_in_days": 365
}

// Response
{
  "id": "uuid",
  "name": "cloud-platform-prod",
  "token": "tp_live_xxxxxxxxxxxxxxxxxxxx",   // shown once
  "scopes": [...],
  "expires_at": "2027-02-12T10:00:00Z",
  "created_at": "2026-02-12T10:00:00Z"
}
```

Auth header: `Authorization: Bearer tp_live_xxxxxxxxxxxxxxxxxxxx`

Scopes:
| Scope | Grants |
|-------|--------|
| `read:datasets` | GET export endpoints, collections, tasks |
| `read:episodes` | GET episodes, uploads |
| `read:qc` | GET QC results, stats |
| `write:distributions` | POST/PATCH distributions |
| `generate:presigned` | POST presigned URL generation |
| `manage:webhooks` | POST/DELETE webhooks |

---

#### 4B.6 — Incremental Sync (Polling Alternative to Webhooks)

For platforms that prefer polling over webhooks.

**`GET /api/v1/export/changelog`** — Get changes since a cursor

```json
// Request: GET /api/v1/export/changelog?since=2026-02-10T00:00:00Z&limit=100

// Response
{
  "changes": [
    {
      "type": "episode.uploaded",
      "entity_id": "uuid",
      "collection_id": "uuid",
      "dataset_name": "fold_towel_alice",
      "timestamp": "2026-02-10T14:30:00Z",
      "data": { "episode_index": 5, "s3_files": [...] }
    },
    {
      "type": "episode.qc_approved",
      "entity_id": "uuid",
      "collection_id": "uuid",
      "dataset_name": "fold_towel_alice",
      "timestamp": "2026-02-10T14:31:00Z",
      "data": { "episode_index": 5, "qc_status": "approved" }
    }
  ],
  "next_cursor": "2026-02-10T14:31:00Z",
  "has_more": false
}
```

---

## 5. S3 Access Patterns

The cloud platform will need **direct S3 access** to pull data efficiently. Two options:

### Option A: Presigned URLs (Recommended for Security)
- Cloud platform calls `POST /api/v1/export/datasets/{id}/presigned-urls`
- Gets time-limited download URLs
- Downloads directly from MinIO
- No permanent S3 credentials needed

### Option B: Dedicated S3 Credentials (for bulk sync)
- Create a read-only MinIO service account for the cloud platform
- Cloud platform uses `aws s3 sync` or equivalent to mirror datasets
- More efficient for large-scale pulls, less access control granularity

### Option C: S3 Bucket Notifications → SQS/Kafka (Event-Driven)
- Configure MinIO bucket notifications to emit events on object creation
- Cloud platform subscribes to the event stream
- Most real-time, requires MinIO notification config

---

## 6. Suggested Data Flow for Cloud Platform

```
1. DISCOVER  →  GET /api/v1/export/datasets
                  (or subscribe to "dataset.ready" webhook)

2. INSPECT   →  GET /api/v1/export/datasets/{collection_id}
                  (full manifest: episodes, QC, S3 paths, checksums)

3. DOWNLOAD  →  POST /api/v1/export/datasets/{id}/presigned-urls
                  (get signed download URLs for all files)

                  Then: parallel download all files via HTTP GET

4. VERIFY    →  Compare SHA-256 from manifest against downloaded files

5. CONVERT   →  (optional) lerobot v2.1 → v3.0 if clients need v3.0

6. DISTRIBUTE → Push to client S3 buckets / CDN / HuggingFace Hub

7. REPORT    →  POST /api/v1/distributions
                  (record what was sent to whom)
```

---

## 7. New Database Tables Needed

### `webhooks`
```sql
CREATE TABLE webhooks (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    url         TEXT NOT NULL,
    secret_hash TEXT NOT NULL,           -- bcrypt hash of HMAC secret
    events      TEXT[] NOT NULL,         -- array of event types
    active      BOOLEAN NOT NULL DEFAULT true,
    created_by  UUID REFERENCES users(id),
    last_triggered_at TIMESTAMPTZ,
    failure_count     INT NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

### `service_tokens`
```sql
CREATE TABLE service_tokens (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        TEXT NOT NULL UNIQUE,
    token_hash  TEXT NOT NULL,           -- bcrypt/argon2 hash
    scopes      TEXT[] NOT NULL,
    is_active   BOOLEAN NOT NULL DEFAULT true,
    created_by  UUID REFERENCES users(id),
    last_used_at TIMESTAMPTZ,
    expires_at  TIMESTAMPTZ NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

### `distributions`
```sql
CREATE TABLE distributions (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    collection_id     UUID NOT NULL REFERENCES task_collections(id),
    client_id         TEXT NOT NULL,     -- external client identifier
    client_name       TEXT,
    distribution_type TEXT NOT NULL,     -- 'full_dataset', 'incremental', 'episode_subset'
    episode_ids       UUID[],           -- which episodes included
    episode_count     INT NOT NULL,
    destination       TEXT,             -- target location description
    format            TEXT NOT NULL,    -- 'lerobot_v2.1', 'lerobot_v3.0'
    total_bytes       BIGINT,
    status            TEXT NOT NULL DEFAULT 'delivered',  -- delivered, acknowledged, in_use, revoked
    notes             TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_distributions_collection ON distributions(collection_id);
CREATE INDEX idx_distributions_client     ON distributions(client_id);
```

### `webhook_deliveries` (audit log)
```sql
CREATE TABLE webhook_deliveries (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    webhook_id   UUID NOT NULL REFERENCES webhooks(id) ON DELETE CASCADE,
    event        TEXT NOT NULL,
    payload      JSONB NOT NULL,
    status_code  INT,
    response_ms  INT,
    success      BOOLEAN NOT NULL,
    error        TEXT,
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_webhook_deliveries_webhook ON webhook_deliveries(webhook_id);
```

---

## 8. Auth Summary for Cloud Platform

| Access Type | Mechanism | Use Case |
|-------------|-----------|----------|
| API reads | Service token (`tp_live_*`) | Query datasets, episodes, QC |
| S3 downloads | Presigned URLs (generated via API) | Pull parquet + video files |
| S3 bulk sync | Dedicated MinIO read-only credentials | Mirror entire bucket |
| Webhooks | HMAC-signed payloads to registered URL | Real-time notifications |
| Write-back | Service token with `write:distributions` scope | Report distribution events |

---

## 9. Migration / Versioning Considerations

- **LeRobot format**: We output v2.1. If clients need v3.0, the cloud platform should run the converter. The API reports `format: "lerobot_v2.1"` so the platform knows.
- **API versioning**: All endpoints are under `/api/v1/`. The new export endpoints should be under the same prefix. When breaking changes are needed, introduce `/api/v2/`.
- **S3 key stability**: Once an episode is uploaded and QC-approved, its S3 keys are immutable. The cloud platform can cache/mirror without worrying about overwrite.

---

## 10. What the Cloud Dev Should Build on Their Side

1. **Dataset Catalog** — Mirror the collection/task/episode metadata from our API into their own DB for fast client-facing queries
2. **S3 Mirror/Cache** — Pull datasets from our MinIO into their own object storage (regional, closer to clients)
3. **Access Control** — Map their clients to datasets they're authorized to access (our `distributions` table tracks this)
4. **Download API** — Serve presigned URLs from their own S3 to end clients
5. **Webhook Receiver** — Listen for `dataset.ready` events to trigger automatic mirroring
6. **Integrity Verification** — Verify SHA-256 manifests after pull, before distributing
7. **Format Conversion** — Optional v2.1 → v3.0 conversion pipeline if clients need it
8. **Usage Tracking** — Report distributions back to our API so we have full lineage
