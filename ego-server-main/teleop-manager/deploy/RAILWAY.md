# Railway Deployment Guide

## Overview

Four Railway services from one repo, using Cloudflare R2 as primary storage.
Ego video processing (proxy generation, HaMeR, etc.) runs on RunPod — see RunPod config separately.

## Prerequisites

1. Railway account + CLI (`npm install -g @railway/cli`)
2. Cloudflare R2 bucket + API credentials
3. Tailscale account (free tier) — only needed if connecting to a facility MinIO

## Setup Steps

### 1. Create Railway Project

```bash
railway login
railway init  # or link to existing project
```

### 2. Add Plugins (Railway Dashboard)

- **Redis** → adds `REDIS_URL` automatically
- Postgres is on **Neon** (not Railway) — connection string is in the Verlet Notion

### 3. Create Tailscale Auth Key

Go to https://login.tailscale.com/admin/settings/keys → Generate auth key:
- Reusable: Yes
- Ephemeral: Yes (containers are ephemeral)
- Tags: optional

### 4. Configure API Service

In Railway dashboard, create service "teleop-api":

**Build settings:**
- Dockerfile path: `deploy/Dockerfile.cloud`

**Start command:**
```
./deploy/start.sh api
```

**Environment variables:**
```
TELEOP_DATABASE_URL=postgresql+asyncpg://user:pass@ep-xxx.neon.tech/neondb?sslmode=require  # from Neon dashboard
TELEOP_REDIS_URL=${{Redis.REDIS_URL}}           # Railway auto-injects
TELEOP_JWT_SECRET=<generated-secret>
TELEOP_DEBUG=false
TELEOP_CORS_ORIGINS=["https://api.verlet.co"]
TELEOP_APP_URL=https://api.verlet.co

# Worker/internal auth (required — used by Pi uploader, facility sync, RunPod callbacks)
WORKER_API_SECRET=<generate with: python3 -c "import secrets; print(secrets.token_urlsafe(32))">

# R2 (primary storage — required)
TELEOP_R2_ENDPOINT_URL=https://[ACCOUNT_ID].r2.cloudflarestorage.com
TELEOP_R2_ACCESS_KEY_ID=<r2-access-key>
TELEOP_R2_SECRET_ACCESS_KEY=<r2-secret-key>
TELEOP_R2_BUCKET_NAME=robotics-datasets
TELEOP_R2_EGO_BUCKET_NAME=ego-data-verlet

# MinIO (only needed if connecting to a facility MinIO via Tailscale)
MINIO_ENDPOINT=http://<FACILITY_TAILSCALE_IP>:9000
MINIO_INTERNAL_ENDPOINT=http://<FACILITY_TAILSCALE_IP>:9000
MINIO_EXTERNAL_ENDPOINT=http://<FACILITY_TAILSCALE_IP>:9000
MINIO_ACCESS_KEY=teleop-svc-mrxskw
MINIO_SECRET_KEY=<facility-service-account-secret>
MINIO_BUCKET=teleop-staging
MINIO_REGION=us-east-1

# Tailscale (only needed if connecting to a facility MinIO)
TAILSCALE_AUTHKEY=tskey-auth-...
TAILSCALE_HOSTNAME=teleop-api

# Aggregation
AGGREGATION_MODE=worker
```

**NOTE:** The R2 variables are required for all services. They are used for QC analysis, dataset aggregation, and station credential provisioning. The MinIO and Tailscale variables are only needed if connecting to a facility-local MinIO for legacy or poor-connectivity deployments.

**Domain:** Add custom domain `api.verlet.co` (or `api.verlet.co`)

**NOTE on DATABASE_URL:** The app uses Neon Postgres, not Railway's Postgres plugin.
Get your connection string from the Neon dashboard and ensure it uses the `postgresql+asyncpg://` scheme:
```
TELEOP_DATABASE_URL=postgresql+asyncpg://user:pass@ep-xxx.neon.tech/neondb?sslmode=require
```
The connection string is in the Verlet Notion (Infrastructure → Credentials).

### 5. Configure Worker Service

Create service "teleop-worker":

**Build settings:** Same Dockerfile

**Start command:**
```
./deploy/start.sh worker
```

**Environment variables:** Same as API (including `WORKER_API_SECRET`), except:
- No `PORT` needed
- `TAILSCALE_HOSTNAME=teleop-worker`

### 6. Configure Dataset Worker Service

Create service "teleop-dataset-worker":

**Build settings:** Same Dockerfile (`deploy/Dockerfile.cloud`)

**Start command:**
```
./deploy/start.sh dataset-worker
```

**Environment variables:** Subset of API vars — only needs DB and storage:
```
TELEOP_DATABASE_URL=<same as API>

# R2 (required — dataset files are stored here)
TELEOP_R2_ENDPOINT_URL=https://[ACCOUNT_ID].r2.cloudflarestorage.com
TELEOP_R2_ACCESS_KEY_ID=<r2-access-key>
TELEOP_R2_SECRET_ACCESS_KEY=<r2-secret-key>
TELEOP_R2_BUCKET_NAME=robotics-datasets

# MinIO (only needed if connecting to a facility MinIO via Tailscale)
MINIO_ENDPOINT=http://<FACILITY_TAILSCALE_IP>:9000
MINIO_ACCESS_KEY=teleop-svc-mrxskw
MINIO_SECRET_KEY=<same as API>
MINIO_BUCKET=teleop-staging

# Tailscale (only needed if connecting to a facility MinIO)
TAILSCALE_AUTHKEY=tskey-auth-...
TAILSCALE_HOSTNAME=teleop-dataset-worker

# Optional tuning
DATASET_WORKER_POLL_INTERVAL=15
```

**Memory:** ~512MB-1GB (parquet processing is bounded)

**No public port needed.**

### 7. Configure Annotation Worker Service (formerly step 6)

Create service "teleop-annotation-worker":

**Build settings:**
- Dockerfile path: `deploy/Dockerfile.gpu` (name is legacy — runs CPU-only on Railway)

**Start command:**
```
./deploy/start.sh gpu-worker
```

**Memory:** ~4GB minimum (sentence-transformers loads embedding models into RAM)

**Environment variables:** Same as worker (including `WORKER_API_SECRET`), plus VLM API keys:
```
TELEOP_DATABASE_URL=<same as API>
TELEOP_REDIS_URL=${{Redis.REDIS_URL}}
TELEOP_DEBUG=false
WORKER_API_SECRET=<same as API>

# R2 (primary storage — required)
TELEOP_R2_ENDPOINT_URL=https://[ACCOUNT_ID].r2.cloudflarestorage.com
TELEOP_R2_ACCESS_KEY_ID=<r2-access-key>
TELEOP_R2_SECRET_ACCESS_KEY=<r2-secret-key>
TELEOP_R2_BUCKET_NAME=robotics-datasets
TELEOP_R2_EGO_BUCKET_NAME=ego-data-verlet

# MinIO (only needed if connecting to a facility MinIO via Tailscale)
MINIO_ENDPOINT=http://<FACILITY_TAILSCALE_IP>:9000
MINIO_INTERNAL_ENDPOINT=http://<FACILITY_TAILSCALE_IP>:9000
MINIO_EXTERNAL_ENDPOINT=http://<FACILITY_TAILSCALE_IP>:9000
MINIO_ACCESS_KEY=teleop-svc-mrxskw
MINIO_SECRET_KEY=<same as API>
MINIO_BUCKET=teleop-staging
MINIO_REGION=us-east-1

# Tailscale (only needed if connecting to a facility MinIO)
TAILSCALE_AUTHKEY=tskey-auth-...
TAILSCALE_HOSTNAME=teleop-annotation-worker

# VLM providers (needed for ensemble annotation)
GOOGLE_API_KEY=<google-genai-key>
ANTHROPIC_API_KEY=<anthropic-key>
OPENAI_API_KEY=<openai-key>
```

**Note:** This service uses a larger Docker image (`Dockerfile.gpu` ~8GB, name is legacy) that includes `sentence-transformers`, `ruptures`, and `scipy` for CPU-based annotation. No actual GPU is used — Railway does not offer GPU instances. The API and arq worker use the lean `Dockerfile.cloud` image (~500MB) which excludes these deps.

### 7. Migrations

Migrations run automatically on every deploy — `start.sh api` runs `alembic upgrade head` before starting uvicorn.

### 8. DNS

Point `api.verlet.co` (or `api.verlet.co`) to Railway's provided CNAME.
Railway handles TLS automatically.

### 9. Verify

1. `https://api.verlet.co/health` → `{"status": "ok"}`
2. Check Tailscale admin → `teleop-api`, `teleop-worker`, and `teleop-annotation-worker` nodes visible
3. Station app connects to `https://api.verlet.co/api/station/v1/`

## Webapp Deployment

Two options:

**Option A: Separate Railway service (recommended)**
- Create "teleop-webapp" service
- Build: `cd frontend/webapp && bun run build`
- Serve the `dist/` directory
- Set `PUBLIC_API_URL=https://api.verlet.co`

**Option B: Vercel/Cloudflare Pages (simpler for static)**
- Connect repo, set build command: `cd frontend/webapp && bun run build`
- Output dir: `frontend/webapp/dist`
- Env: `PUBLIC_API_URL=https://api.verlet.co`

## Cost Estimate

Railway pricing (as of 2026):
- Hobby plan: $5/month (includes $5 credit)
- Neon Postgres: free tier or ~$19/month (Pro)
- Redis: ~$3-5/month
- API service: ~$5-10/month (depends on compute)
- Worker service: ~$5-10/month
- Annotation worker: ~$15-30/month (needs ~4GB RAM for sentence-transformers)
- Dataset worker: ~$3-5/month (low CPU, ~512MB RAM)
- **Total: ~$40-70/month**

## Troubleshooting

**Tailscale not connecting:**
- Check `TAILSCALE_AUTHKEY` is valid and reusable
- Check Railway logs for tailscaled output
- Verify ephemeral key hasn't expired

**MinIO unreachable:**
- Verify facility nginx is running: `bash scripts/facility/setup.sh status`
- Verify Tailscale ping from Railway container
- Check Railway logs for "Cannot reach facility" warning

**Database connection refused:**
- Neon URL must use `postgresql+asyncpg://` scheme (not plain `postgresql://`)
- Ensure `?sslmode=require` is in the connection string

**Migrations not running:**
- Run manually via `railway run` or local machine with cloud DB URL
