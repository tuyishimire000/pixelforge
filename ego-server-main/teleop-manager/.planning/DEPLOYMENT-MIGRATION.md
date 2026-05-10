# Deployment Migration Plan: Split-Plane Architecture

## Current State

Everything runs on one machine (localhost):
- **API** (FastAPI) → `localhost:8000`
- **PostgreSQL** → `localhost:5432`
- **MinIO** → `localhost:9000`
- **Webapp** → `localhost:3000` (Vite dev server)
- **Station app** → connects to `localhost:8000` (API) + `localhost:9000` (MinIO directly via S3)

### Current Upload Flow
```
Station → Rust s3_pusher → MinIO (direct S3 PUT, localhost:9000)
Station → Rust api_client → API (metadata: create_episode, create_upload, update_upload)
```

The station already uploads data to MinIO directly and metadata to the API separately. This is good — it means the split is partially there.

### Key Coupling Points
1. **`webapp/src/lib/api-client.ts`** — hardcoded `API_BASE = "http://localhost:8000"`
2. **`api/config.py`** — MinIO config via env vars, DB URL via env var
3. **`station/src-tauri/src/s3_pusher.rs`** — reads `MINIO_*` env vars directly
4. **`station/src-tauri/src/api_client/client.rs`** — `base_url` passed at construction
5. **`api/routers/qc.py`** — generates presigned MinIO URLs for video preview (API must reach MinIO)
6. **`api/services/dataset_aggregation.py`** — reads from MinIO, writes to MinIO (heavy I/O)
7. **`api/services/episode_lifecycle.py`** — reads from MinIO for QC auto-analysis

---

## Target State

```
CLOUD                              FACILITY (Rwanda LAN)
┌─────────────────────┐            ┌──────────────────────┐
│ Vercel (webapp)     │            │ MinIO (NVMe)         │
│ Railway (API)       │◄──tunnel──►│ Aggregation Worker   │
│ Managed Postgres    │            │ cloudflared          │
└─────────────────────┘            ├──────────────────────┤
                                   │ Station 1..N         │
                                   │  → MinIO (LAN, S3)   │
                                   │  → API (internet)    │
                                   └──────────────────────┘
```

---

## Migration Phases

### Phase 1: Environment-Driven Configuration (No behavior change)

**Goal**: Make every external URL configurable so the same code runs locally or split.

#### 1a. Webapp — configurable API base URL

**File**: `webapp/src/lib/api-client.ts`
```typescript
// Before
const API_BASE = "http://localhost:8000";

// After
const API_BASE = process.env.PUBLIC_API_URL || "http://localhost:8000";
```

**File**: `webapp/.env` (dev)
```
PUBLIC_API_URL=http://localhost:8000
```

**File**: `webapp/.env.production`
```
PUBLIC_API_URL=https://api.verlet.co
```

**Impact**: Zero behavior change in dev. Production build points to cloud API.

#### 1b. API — separate MinIO URL for presigned URLs vs internal access

The API needs to generate presigned URLs that **clients/stations can reach**. When the API is in the cloud but MinIO is on-site, the presigned URL hostname must be the tunnel URL, not localhost.

**File**: `api/config.py` — add:
```python
# Internal MinIO endpoint (API → MinIO, may be localhost or LAN)
# Used for server-side S3 operations (aggregation, QC analysis)
MINIO_INTERNAL_ENDPOINT = os.environ.get("MINIO_INTERNAL_ENDPOINT", 
                                          os.environ.get("MINIO_ENDPOINT", "http://localhost:9000"))

# External MinIO endpoint (clients/stations → MinIO, may be tunnel URL or LAN)
# Used for generating presigned URLs
MINIO_EXTERNAL_ENDPOINT = os.environ.get("MINIO_EXTERNAL_ENDPOINT",
                                          os.environ.get("MINIO_ENDPOINT", "http://localhost:9000"))
```

**Why two endpoints?**
- `MINIO_INTERNAL_ENDPOINT`: Used by aggregation worker (on-site, fast LAN access) and API server-side ops
- `MINIO_EXTERNAL_ENDPOINT`: Used to generate presigned URLs that stations and webapp clients will hit

In dev: both are `localhost:9000`. In production: internal = `http://minio.local:9000` (LAN), external = `https://minio.verlet.co` (tunnel).

#### 1c. Station — configurable API + MinIO URLs

Already configurable via env vars (`MINIO_ENDPOINT`, API URL passed at login). No changes needed, but document the production values:
```
MINIO_ENDPOINT=http://minio.local:9000    # LAN address
API_URL=https://api.verlet.co             # Cloud API
```

#### 1d. API — CORS for production origins

**File**: `api/config.py`
```python
cors_origins: list[str] = ["http://localhost:3000", "http://localhost:1420", "https://verlet.co"]
```

Or better, make it env-driven (already is via `TELEOP_CORS_ORIGINS`).

---

### Phase 2: Presigned Upload URLs (Key architectural change)

**Goal**: Stations get presigned PUT URLs from the API, upload directly to MinIO. API never proxies upload bytes.

**Current flow** (already correct!):
```
Station s3_pusher.rs → MinIO (direct S3 multipart PUT)
Station api_client.rs → API (create_upload, update_upload metadata)
```

The station already uploads directly to MinIO! The s3_pusher reads `MINIO_*` env vars and does S3 PUT directly. This means **Phase 2 is partially done**.

**What needs to change for split-plane**:
The station currently gets MinIO credentials from env vars and constructs S3 clients itself. In production, we want the station to **not have MinIO credentials baked in** — instead, it should request presigned URLs from the API.

#### 2a. New API endpoint: presigned upload URLs

**File**: `api/routers/uploads.py` — new endpoint:
```python
@router.post("/{upload_id}/presign-put")
async def presign_upload(upload_id: str, body: PresignRequest, ...):
    """Generate presigned PUT URLs for direct-to-MinIO upload.
    
    Station calls this before uploading each file. Returns a presigned URL
    valid for 1 hour that the station can PUT to directly.
    """
    s3 = boto3.client("s3", endpoint_url=MINIO_EXTERNAL_ENDPOINT, ...)
    urls = {}
    for key in body.object_keys:
        urls[key] = s3.generate_presigned_url(
            "put_object",
            Params={"Bucket": MINIO_BUCKET, "Key": key},
            ExpiresIn=3600,
        )
    return {"urls": urls}
```

#### 2b. New API endpoint: presigned multipart upload

For large files (video), presigned URLs need multipart support:
```python
@router.post("/{upload_id}/presign-multipart")
async def presign_multipart(upload_id: str, body: MultipartPresignRequest, ...):
    """Initiate multipart upload and return presigned URLs for each part."""
    s3 = boto3.client("s3", endpoint_url=MINIO_EXTERNAL_ENDPOINT, ...)
    # Create multipart upload
    mp = s3.create_multipart_upload(Bucket=MINIO_BUCKET, Key=body.object_key)
    upload_id_s3 = mp["UploadId"]
    # Generate presigned URLs for each part
    part_urls = []
    for part_num in range(1, body.num_parts + 1):
        url = s3.generate_presigned_url(
            "upload_part",
            Params={"Bucket": MINIO_BUCKET, "Key": body.object_key,
                    "UploadId": upload_id_s3, "PartNumber": part_num},
            ExpiresIn=3600,
        )
        part_urls.append({"part_number": part_num, "url": url})
    return {"upload_id": upload_id_s3, "part_urls": part_urls}

@router.post("/{upload_id}/complete-multipart")
async def complete_multipart(...):
    """Complete a multipart upload after all parts are uploaded."""
```

#### 2c. Station s3_pusher.rs refactor

Two modes:
1. **Direct mode** (current, for LAN): Station has MinIO credentials, uploads directly. Used when `MINIO_ENDPOINT` is set.
2. **Presigned mode** (new, for split-plane): Station requests presigned URLs from API, uploads via plain HTTPS PUT. Used when `UPLOAD_MODE=presigned`.

```rust
enum UploadMode {
    Direct(S3Config),       // LAN: direct S3 client
    Presigned { api_url: String },  // Split: presigned URLs from API
}
```

**Keep both modes.** Direct mode is simpler and faster on LAN. Presigned mode is for when MinIO isn't directly reachable (though in our architecture stations ARE on LAN with MinIO, so direct mode still works).

**Actually — in our target architecture, stations are STILL on the same LAN as MinIO.** So direct mode continues to work. Presigned mode is only needed if we ever have remote stations. **Defer Phase 2b/2c. The current direct upload works as-is.**

The presigned URL endpoints are still useful for:
- Webapp QC video preview (already exists in `qc.py`)
- Client platform episode viewing (future)
- Any remote station scenario (future)

#### 2a (revised): Just add presigned GET endpoints for client access

**File**: `api/routers/uploads.py` — add:
```python
@router.get("/{upload_id}/presign-get")
async def presign_download(upload_id: str, ...):
    """Generate presigned GET URLs for accessing uploaded episode data."""
```

This lets the client platform (webapp, external clients) access MinIO data through presigned URLs without needing MinIO credentials.

---

### Phase 3: Extract Aggregation Worker

**Goal**: Dataset aggregation runs on-site (same LAN as MinIO), not in the cloud API.

**Current**: `api/services/dataset_aggregation.py` is called from `api/routers/tasks.py` inline.

**Problem**: When API moves to cloud, aggregation would pull all data through the internet. Unacceptable.

#### 3a. Create standalone worker service

**New directory**: `worker/`
```
worker/
├── __init__.py
├── main.py              # Entry point (systemd service)
├── aggregation.py       # Moved from api/services/dataset_aggregation.py
├── config.py            # Worker-specific config
└── requirements.txt
```

The worker:
1. Polls the API (or listens to a Redis/SQS queue) for aggregation jobs
2. Reads from MinIO locally (fast LAN)
3. Builds the aggregated dataset
4. Uploads result to US S3 bucket
5. Calls API to update task_dataset status

#### 3b. API triggers worker instead of running aggregation

**File**: `api/routers/tasks.py` — change aggregate endpoint:
```python
@router.post("/{task_id}/aggregate")
async def trigger_aggregation(task_id: str, ...):
    """Queue an aggregation job (executed by on-site worker)."""
    # Create task_dataset record with status="queued"
    # Publish job to queue (Redis, SQS, or simple HTTP callback)
    # Return immediately — worker picks it up
```

#### 3c. Simple job queue

For v1, avoid Redis/SQS complexity. Use a **polling model**:
- API sets `task_datasets.status = "queued"`
- Worker polls `GET /api/v1/internal/aggregation-jobs?status=queued` every 30s
- Worker claims a job (sets status = "building")
- Worker runs aggregation
- Worker updates status via API

**File**: `api/routers/tasks.py` — add internal endpoint:
```python
@router.get("/internal/aggregation-jobs")
async def list_aggregation_jobs(status: str = "queued", ...):
    """Internal endpoint for worker to poll for jobs."""
```

---

### Phase 4: Cloud Deployment

#### 4a. API → Railway

```yaml
# railway.toml
[build]
  builder = "nixpacks"

[deploy]
  startCommand = "uvicorn api.main:app --host 0.0.0.0 --port $PORT"
```

Environment variables on Railway:
```
TELEOP_DATABASE_URL=postgresql+asyncpg://...@railway-postgres:5432/teleop
TELEOP_JWT_SECRET=<production-secret>
TELEOP_CORS_ORIGINS=["https://verlet.co","https://api.verlet.co"]
TELEOP_APP_URL=https://verlet.co
MINIO_ENDPOINT=https://minio.verlet.co  # Via Cloudflare Tunnel
MINIO_EXTERNAL_ENDPOINT=https://minio.verlet.co
MINIO_ACCESS_KEY=<production-key>
MINIO_SECRET_KEY=<production-secret>
TELEOP_RESEND_API_KEY=<key>
```

#### 4b. PostgreSQL → Railway add-on or Neon

Railway has a PostgreSQL plugin. Or use Neon (free tier, auto-scaling).

**Migration**: `pg_dump` from local → `pg_restore` to cloud.

#### 4c. Webapp → Vercel

```json
// vercel.json
{
  "buildCommand": "cd webapp && bun run build",
  "outputDirectory": "webapp/dist",
  "framework": "vite"
}
```

Environment: `PUBLIC_API_URL=https://api.verlet.co`

#### 4d. Cloudflare Tunnel → MinIO

On infra box:
```bash
cloudflared tunnel create verlet-minio
cloudflared tunnel route dns verlet-minio minio.verlet.co
```

Config:
```yaml
tunnel: verlet-minio
ingress:
  - hostname: minio.verlet.co
    service: http://localhost:9000
  - service: http_status:404
```

#### 4e. DNS

```
api.verlet.co    → Railway (or Cloudflare Tunnel to API if self-hosted)
verlet.co        → Vercel
minio.verlet.co  → Cloudflare Tunnel to facility MinIO
```

---

### Phase 5: Aggregation Worker Deployment

On infra box:
```ini
# /etc/systemd/system/teleop-worker.service
[Unit]
Description=Teleop Aggregation Worker
After=network.target

[Service]
Type=simple
User=teleop
WorkingDirectory=/opt/teleop-worker
ExecStart=/opt/teleop-worker/.venv/bin/python -m worker.main
Environment=API_URL=https://api.verlet.co
Environment=API_TOKEN=<service-account-token>
Environment=MINIO_ENDPOINT=http://localhost:9000
Environment=MINIO_ACCESS_KEY=<key>
Environment=MINIO_SECRET_KEY=<secret>
Environment=S3_DESTINATION_BUCKET=verlet-datasets
Environment=S3_DESTINATION_REGION=us-east-1
Restart=always

[Install]
WantedBy=multi-user.target
```

---

## File Changes Summary

### Phase 1 (Config) — ~5 files
| File | Change |
|---|---|
| `webapp/src/lib/api-client.ts` | `API_BASE` from `process.env.PUBLIC_API_URL` |
| `webapp/.env` | Add `PUBLIC_API_URL=http://localhost:8000` |
| `webapp/.env.production` | Add `PUBLIC_API_URL=https://api.verlet.co` |
| `api/config.py` | Add `MINIO_INTERNAL_ENDPOINT`, `MINIO_EXTERNAL_ENDPOINT` |
| `api/routers/qc.py` | Use `MINIO_EXTERNAL_ENDPOINT` for presigned URLs |
| `api/services/dataset_aggregation.py` | Use `MINIO_INTERNAL_ENDPOINT` for server-side ops |
| `api/services/episode_lifecycle.py` | Use `MINIO_INTERNAL_ENDPOINT` for server-side ops |

### Phase 2 (Presigned GETs) — ~2 files
| File | Change |
|---|---|
| `api/routers/uploads.py` | Add presigned GET endpoint for client access |
| `webapp/src/lib/api/uploads.ts` | Hook for presigned download URLs |

### Phase 3 (Worker extraction) — ~6 new files, ~2 modified
| File | Change |
|---|---|
| `worker/` (new directory) | Standalone aggregation service |
| `worker/main.py` | Entry point, poll loop |
| `worker/aggregation.py` | Moved from `api/services/dataset_aggregation.py` |
| `worker/config.py` | Worker config (API URL, MinIO, S3 destination) |
| `api/routers/tasks.py` | Change aggregate to queue job instead of inline |
| `api/routers/tasks.py` | Add internal job polling endpoint |

### Phase 4 (Cloud deploy) — config/infra only
| File | Change |
|---|---|
| `railway.toml` (new) | Railway deployment config |
| `vercel.json` (new) | Vercel deployment config |
| `Dockerfile` (new, optional) | API container for Railway |
| `scripts/deploy-tunnel.sh` (new) | Cloudflare Tunnel setup script |

### Phase 5 (Worker deploy) — config/infra only
| File | Change |
|---|---|
| `worker/systemd/teleop-worker.service` (new) | systemd unit |
| `scripts/setup-worker.sh` (new) | Worker deployment script |

---

## Migration Order

```
Phase 1 → Phase 4a/4b/4c → Phase 2 → Phase 3 → Phase 4d → Phase 5
  ↑                            ↑          ↑
  Config changes              Cloud       Worker
  (safe, no behavior          deploy      extraction
   change in dev)             (API +      (aggregation
                              Postgres    moves on-site)
                              + webapp)
```

**Phase 1 first** because it's pure config — zero risk, makes everything else possible.

**Phase 4 (cloud deploy) before Phase 3** because the API works fine with MinIO via tunnel initially. Aggregation will be slower (cloud → tunnel → MinIO) but functional. This lets you validate the cloud setup before extracting the worker.

**Phase 3 last** because it's the biggest refactor and aggregation-via-tunnel works as a stopgap.

---

## What Stays the Same

- **Station ↔ MinIO**: Direct S3 upload over LAN. No change.
- **Station ↔ API**: HTTPS to cloud API (was localhost, becomes `api.verlet.co`). Only change is the URL.
- **All API routes**: No changes to route structure, auth, or business logic.
- **All models/schemas**: No changes.
- **Webapp components/pages**: No changes (just API base URL).
- **Tauri station app**: No Rust changes. Just env var config.

## What's New

- **`PUBLIC_API_URL`** env var for webapp
- **`MINIO_INTERNAL_ENDPOINT`** / **`MINIO_EXTERNAL_ENDPOINT`** env vars
- **Presigned GET endpoint** for client data access
- **`worker/` service** for on-site aggregation
- **Railway/Vercel/Cloudflare** deployment configs
