# Ego Pipeline Testing Guide

End-to-end tests for the R2 backfill, proxy, and RunPod processing pipeline.

## Prerequisites

- PostgreSQL with migrated schema (`alembic upgrade head`)
- Backfilled ego episodes (run `backfill-ego-from-r2.py`)
- R2 credentials in root `.env` (R2_ENDPOINT, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY)
- Redis (for pipeline job creation)
- RunPod CPU endpoint (for real processing; optional for webhook simulation)

## R2 Proxy URL

The proxy base URL must resolve. If using a custom domain (`r2-proxy.verlet.co`) that has no DNS, use the Workers URL instead:

```
TELEOP_R2_PROXY_BASE_URL=https://r2-proxy.verletrobotics.workers.dev
TELEOP_R2_PROXY_HMAC_SECRET=<must match Worker's HMAC_SECRET>
```

## Test Commands

From `teleop-manager/backend/`:

```bash
# 1. List backfilled episodes (pick an ID for subsequent tests)
PYTHONPATH=. uv run python ../scripts/test-processing-pipeline.py episodes -n 10

# 2. Test R2 proxy — fetches first 472 bytes of .egorec (ego bucket)
# Use --bucket ego for keys like DavidJenga/2026/03/10/foo.egorec
PYTHONPATH=. uv run python ../scripts/test-processing-pipeline.py proxy \
  "DavidJenga/2026/03/10/DavidJenga_001.egorec" --bucket ego

# 3. Create a processing job (requires Redis + arq worker)
PYTHONPATH=. uv run python ../scripts/test-processing-pipeline.py pipeline <episode_id>

# 4. Simulate RunPod webhook (TELEOP_APP_URL + WORKER_API_SECRET must match deployed API)
PYTHONPATH=. uv run python ../scripts/test-processing-pipeline.py webhook <job_id>

# 5. Run full sequence (episodes -> proxy -> pipeline -> webhook)
PYTHONPATH=. uv run python ../scripts/test-processing-pipeline.py all
PYTHONPATH=. uv run python ../scripts/test-processing-pipeline.py all <episode_id>
```

## Expected Outcomes

| Test       | Success                                 | Notes                                      |
|------------|-----------------------------------------|--------------------------------------------|
| episodes   | Lists episode IDs + s3_key              | Run backfill first if empty                |
| proxy      | 200 (data) or 404 (object missing)      | 404 with auth = proxy OK, key wrong/missing |
| pipeline   | Job ID printed                          | arq worker must be running to dispatch     |
| webhook    | 200 accepted                            | API must be deployed, secret must match   |
| all        | All four pass                           | Full E2E                                   |

## Running the arq Worker

To actually dispatch jobs to RunPod:

```bash
cd teleop-manager/backend
PYTHONPATH=. uv run arq services.ingestion.worker.WorkerSettings
```

Or use `./scripts/dev/dev.sh` which starts API + Redis + arq worker.

## R2 + RunPod architecture (large .egorec files)

For fast pipeline processing of large R2 files:

| Layer | Choice | Why |
|-------|--------|-----|
| **Download** | Direct R2 (boto3) | RunPod → R2, no proxy hop. boto3 uses parallel multipart for large files. Creds passed in job payload. |
| **Fallback** | Proxy/presigned URL | Used when R2 creds absent (e.g. external runner). Single HTTP stream. |
| **Disk** | Network volume (50–100 GB) | Default container disk is small. Attach at `/runpod-volume` for 1 GB+ .egorec. |
| **Streaming** | Not supported | ego-qc and egorec_reader need full file. Pre-segment long episodes for faster per-job time. |

The processing container prefers direct R2 download when `r2_endpoint` + creds + `input_key` are present; otherwise uses `input_url`.

## RunPod QC Test (intervals stage)

Directly dispatches an intervals job to RunPod and polls for completion:

```bash
cd teleop-manager/backend
PYTHONPATH=. uv run python ../scripts/test-runpod-qc.py [episode_id]
```

- Requires `TELEOP_RUNPOD_API_KEY`, `TELEOP_RUNPOD_CPU_ENDPOINT_ID`
- Uses `TELEOP_R2_PROXY_BASE_URL` for input (workers.dev works from RunPod; verlet.co may not resolve)
- RunPod image must include the `ego-qc` binary

### Rebuild and redeploy RunPod CPU image

The RunPod endpoint needs a Docker image with `ego-qc`. Build and push:

```bash
# From teleop-manager root.

# 1. Log in to your registry (Docker Hub, GHCR, etc.)
docker login

# 2. Set your image URL and deploy (replace YOUR_USER with your Docker Hub username)
export TELEOP_DOCKER_IMAGE=docker.io/YOUR_USER/ego-cpu-processing:latest
./scripts/deploy-processing-cpu.sh

# Or pass directly:
./scripts/deploy-processing-cpu.sh docker.io/YOUR_USER/ego-cpu-processing:latest

# Or add to .env and run:
# TELEOP_DOCKER_IMAGE=docker.io/verletrobotics/ego-cpu-processing:latest
./scripts/deploy-processing-cpu.sh
```

**After pushing:**

1. Go to [RunPod Console → Serverless](https://www.runpod.io/console/serverless)
2. Open your CPU endpoint (ID: `TELEOP_RUNPOD_CPU_ENDPOINT_ID`)
3. Edit → Container Image → paste the image URL (e.g. `docker.io/user/ego-cpu-processing:latest`)
4. Save. RunPod uses the new image on the next cold start (idle workers are recycled).

### Increase disk space (for large .egorec files)

The default container disk is small (~10–20 GB). For episodes &gt;10 min (~1 GB+ downloads), add a **Network Volume**:

1. Go to [RunPod Console → Storage](https://www.runpod.io/console/user/storage)
2. **Create Network Volume** → name (e.g. `ego-cpu-work`), size **50–100 GB**, pick a datacenter
3. Go to **Serverless** → your CPU endpoint → **Edit**
4. Expand **Advanced** → **Network Volumes** → attach the volume
5. Save. The volume mounts at `/runpod-volume`; the handler uses it when present.

Cost: ~$0.07/GB/month (first 1 TB).

On ARM (e.g. Apple Silicon), build with `--platform linux/amd64` for RunPod compatibility:

```bash
docker build --platform linux/amd64 -t ego-cpu-processing:latest .
# Then tag and push as above
```

If the RunPod image was built without ego-qc (old build), the intervals stage fails with exit 127.

## RunPod GPU (HaMeR hand tracking)

The hand_tracking pipeline runs on a separate GPU endpoint. Build and deploy:

```bash
# From teleop-manager root. Requires MANO_RIGHT.pkl in hamer-pipeline/models/
./scripts/build-processing-gpu.sh
TELEOP_DOCKER_IMAGE_GPU=docker.io/YOUR_USER/ego-gpu-hamer:latest ./scripts/deploy-processing-gpu.sh
```

Configure `TELEOP_RUNPOD_GPU_ENDPOINT_ID` in `.env` (create a Serverless GPU endpoint in RunPod, e.g. RTX 4090).

**Test HaMeR deployment** (after build + push, and RunPod GPU endpoint configured):

```bash
cd teleop-manager/backend && PYTHONPATH=. uv run python ../scripts/test-runpod-hamer.py [episode_id] [preset]
```

Defaults: first episode with s3_key, preset=`fast` (10 fps for quicker tests). Use `balanced` or `quality` for higher fidelity.

**Throughput presets** (via job config `preset`): `fast` (10 fps, detect every 4), `balanced` (15 fps, every 2), `quality` (30 fps, every frame).

## Batch processing & scaling

The arq worker dispatches ego processing jobs to RunPod. For throughput:

- **arq max_jobs=16** — up to 16 concurrent tasks per worker (batch dispatch uses asyncio.gather internally)
- **Batch dispatch** — when creating N jobs (N>1), one arq task dispatches all to RunPod in parallel (chunked at 50 per task)
- **Run multiple workers** for higher dispatch capacity: `arq worker.WorkerSettings &` (repeat for each worker)
- **RunPod endpoint** — set Active workers (2–5) and Max workers (e.g. 50–100) in the RunPod Console

## API Endpoints (manual check)

With the API running:

```bash
# List ego datasets (requires auth)
curl -H "Authorization: Bearer <token>" http://localhost:8000/api/v1/ego/datasets

# List episodes for a dataset
curl -H "Authorization: Bearer <token>" http://localhost:8000/api/v1/ego/datasets/<dataset_id>/episodes
```
