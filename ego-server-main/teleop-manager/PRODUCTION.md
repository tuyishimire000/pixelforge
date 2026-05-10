# Production Deployment Guide

Two production deployment targets: **Railway** (cloud API) and **Facility** (on-premises MinIO for fallback storage).

## Architecture

```
Stations                  Cloudflare R2              Railway (US Cloud)
┌──────────────┐         ┌──────────────┐          ┌──────────────────────────────┐
│  Record      │────────►│  R2 bucket   │◄────────►│  API (FastAPI)               │
│  Upload to   │  HTTPS  │  (primary)   │          │  Worker (arq — ingestion)    │
│  R2 directly │         └──────────────┘          │  GPU Worker (taskiq — VLM)   │
└──────────────┘                                   │  Neon Postgres (external)    │
                                                   │  Redis (managed)             │
Facility (fallback)                                │  Webapp at api.verlet.co     │
┌──────────────────────┐                           └──────────────────────────────┘
│  MinIO (local cache) │◄──Tailscale───────────────────────────┘
│  nginx (TS proxy)    │   (only for poor-connectivity sites)
└──────────────────────┘
```

## Facility Setup

One script does everything: MinIO + Tailscale + nginx.

```bash
bash scripts/facility/setup.sh
```

This will:
- Start MinIO (Docker Compose, bound to localhost)
- Generate credentials (root + service account)
- Install Tailscale and prompt you to connect
- Put nginx in front of MinIO, restricted to Tailscale subnet
- Write config to `.env.production`
- Print the facility's Tailscale IP and all env vars you need for Railway

**Config:** `.env.production` (separate from dev `.env`)

**Docker Compose project:** `teleop-facility`

### Flags

```bash
bash scripts/facility/setup.sh              # First-time setup + start MinIO
bash scripts/facility/setup.sh --local      # Setup for co-existence with dev (ports 9010/9011)
bash scripts/facility/setup.sh start        # Start MinIO
bash scripts/facility/setup.sh stop         # Stop MinIO
bash scripts/facility/setup.sh status       # Show all service status
bash scripts/facility/setup.sh logs         # Tail MinIO logs
```

### Station Enrollment

Stations auto-discover the facility via mDNS. On first launch, open
Settings → Storage → "Connect to Facility" and enter the enrollment token
printed by setup.sh.

To create additional enrollment tokens:

```bash
curl -X POST http://localhost:8100/facility/admin/enrollment-tokens \
  -H "Authorization: Bearer $FACILITY_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"max_uses": 50, "expires_in_hours": 720}'
```

### Running Both Dev + Facility on the Same Machine

Use `--local` to give the facility stack offset ports so it doesn't collide with dev:

```bash
# 1. Start dev stack (ports 9000/9001)
bash scripts/dev/dev.sh

# 2. Start facility stack with --local (ports 9010/9011)
bash scripts/facility/setup.sh --local

# Verify both are running
bash scripts/dev/dev.sh status                # dev on 9000
bash scripts/facility/setup.sh status         # facility on 9010
```

## Primary Storage: Cloudflare R2

Stations upload directly to R2 by default. The API provisions per-station R2 credentials at registration time. All cloud services (API, worker, GPU worker) read from R2 natively.

**Required environment variables (all services):**

```
TELEOP_R2_ENDPOINT_URL=https://[ACCOUNT_ID].r2.cloudflarestorage.com
TELEOP_R2_ACCESS_KEY_ID=<r2-access-key>
TELEOP_R2_SECRET_ACCESS_KEY=<r2-secret-key>
TELEOP_R2_BUCKET_NAME=robotics-datasets
TELEOP_R2_EGO_BUCKET_NAME=ego-data-verlet
```

See [`deploy/RAILWAY.md`](deploy/RAILWAY.md) for the full Railway configuration.

## Railway Setup

Three Railway services from one repo. See [`deploy/RAILWAY.md`](deploy/RAILWAY.md) for the full environment variable reference and troubleshooting.

### Services

**teleop-api:**
- Dockerfile: `deploy/Dockerfile.cloud`
- Start command: `./deploy/start.sh api`
- Custom domain: `api.verlet.co`

**teleop-worker:**
- Same Dockerfile as API
- Start command: `./deploy/start.sh worker`

**teleop-gpu-worker:**
- Dockerfile: `deploy/Dockerfile.gpu` (~8GB image)
- Start command: `./deploy/start.sh gpu-worker`
- ~4GB RAM minimum

Migrations run automatically — `start.sh api` runs `alembic upgrade head` before starting uvicorn.

### Verify

- `https://api.verlet.co/health` → `{"status": "ok"}`
- Station connects to `https://api.verlet.co/api/station/v1/`
- QC approval triggers R2 video sync

## Station Onboarding

Each station PC is set up independently. See [`docs/FACILITY_SETUP.md`](docs/FACILITY_SETUP.md) for the full guide.

```bash
bash scripts/station/setup.sh                          # Interactive
bash scripts/station/setup.sh --profile dev             # Skip profile prompt
bash scripts/station/setup.sh --facility-ip 10.0.1.5    # Skip server IP prompt
bash scripts/station/setup.sh --check                  # Verify only
bash scripts/station/setup.sh --skip-dora              # Skip Dora setup
```

## Environment Profiles

Dev and facility stacks are fully isolated via Docker Compose project names, separate env files, and offset ports.

| | Dev | Facility |
|---|---|---|
| **Config file** | `.env` | `.env.production` |
| **Compose project** | `teleop-dev` | `teleop-facility` |
| **MinIO ports** | 9000 / 9001 | 9000 / 9001 (or 9010 / 9011 with `--local`) |
| **Container prefix** | `teleop-dev-minio-1` | `teleop-facility-minio-1` |
| **Volume prefix** | `teleop-dev_minio-data` | `teleop-facility_minio-data` |
| **Scripts** | `scripts/dev/dev.sh` | `scripts/facility/setup.sh` |

### Port Summary

| Service | Dev | Facility | Facility (`--local`) |
|---|---|---|---|
| MinIO S3 API | 9000 | 9000 | 9010 |
| MinIO Console | 9001 | 9001 | 9011 |
| PostgreSQL | 5432 | (Neon) | (Neon) |
| FastAPI | 8000 | — | — |
| Webapp | 3000 | — | — |
| Station (Tauri) | 1420 | N/A | N/A |

## Data Flow

1. **Record** — Station uploads video/parquet directly to R2 (default). Fallback: write to facility MinIO for poor-connectivity sites.
2. **Sync** — Station pushes metadata to cloud API
3. **QC** — Worker reads parquet from R2, runs auto-analysis
4. **Approve** — Manager approves episode
5. **Annotate** — GPU worker reads from R2, runs VLM ensemble

> **Legacy facility-local deployments:** Sites still using MinIO can sync to R2 via `scripts/util/sync_minio_to_r2.py`. This path is deprecated in favor of direct R2 uploads.

## File Reference

```
deploy/                            # CI/CD artifacts
  RAILWAY.md                       #   Railway env vars and troubleshooting
  Dockerfile.cloud                 #   Lean image for API + arq worker (~500MB)
  Dockerfile.gpu                   #   GPU image for taskiq annotation worker (~8GB)
  Dockerfile.facility              #   Facility API image
  start.sh                         #   Container entrypoint (api, worker, or gpu-worker mode)
  railway.toml                     #   Railway build config

scripts/facility/                  # Facility deployment scripts
  setup.sh                         #   MinIO + Tailscale + nginx setup & management
  nginx.conf.template              #   nginx config template for Tailscale proxy

scripts/station/                   # Station PC onboarding
  setup.sh                         #   Station setup (profiles + Tauri + Dora)
  detect-can.sh                    #   CAN bus detection utility

.env.example                       #   Dev env template
.env.production.example            #   Facility/production env template
docker-compose.minio.yml           #   Shared MinIO compose (parameterized by project name)
```

## Resetting Station Identity

If a station gets a 403 "Invalid station signature" error, its signing key no longer matches the public key registered on the server. Reset the identity and re-register:

```bash
# Reset the production station identity:
./scripts/dev/clean.sh --station-identity production

# Then relaunch:
./scripts/dev/prod.sh station
```

This removes the identity config, encrypted key file, legacy keychain entry, and auth sessions. The station will open the registration wizard on next launch.

### What NOT to Use in Production

- `scripts/dev/` — everything in this folder is for local development only
