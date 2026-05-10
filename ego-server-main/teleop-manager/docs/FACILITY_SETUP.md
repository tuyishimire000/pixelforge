# Facility Setup Guide

How to set up a local facility for data collection and QC review. A "facility" is one server PC running MinIO + the API + the webapp, with one or more station PCs connected over the LAN.

> **Note:** Stations upload directly to R2 (Cloudflare) by default. Facility MinIO is used as an optional local cache for sites with limited internet connectivity. The instructions below cover the full facility-local setup, which is still needed for LAN-only or bandwidth-constrained deployments.

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│  LAN (e.g. 10.0.0.0/24)                                     │
│                                                              │
│  ┌──────────── Server PC ────────────┐                       │
│  │  MinIO       :9000  (LAN cache)   │                       │
│  │  MinIO UI    :9001  (admin)       │                       │
│  │  API         :8000  (FastAPI)     │                       │
│  │  Webapp      :3000  (QC review)   │                       │
│  │  Neon DB ──── remote (postgres)   │                       │
│  └───────────────────────────────────┘                       │
│       ▲          ▲          ▲                                │
│       │          │          │                                │
│  ┌────┴───┐ ┌────┴───┐ ┌────┴───┐                           │
│  │Station │ │Station │ │Station │  ...                       │
│  │  PC 1  │ │  PC 2  │ │  PC 3  │                           │
│  └────────┘ └────────┘ └────────┘                           │
│  (Tauri app + Dora + robot arms + cameras)                   │
└──────────────────────────────────────────────────────────────┘
```

- **Server PC** — runs MinIO as a LAN-local storage cache, serves the API and webapp. The Neon PostgreSQL database is remote (cloud-hosted), so all metadata survives if the server PC is replaced.
- **Station PCs** — each one controls a robot arm pair via Dora dataflows, records episodes locally, and uploads to R2 by default (or to the server's MinIO over the LAN in facility-local deployments). Operators log in through the station app.
- **QC reviewers** — open the webapp at `http://<SERVER_IP>:3000` in any browser on the LAN. In facility-local deployments, video presigned URLs point to MinIO on the server, so playback streams at LAN speed. In cloud deployments, videos stream from R2.

---

## Part 1: Server PC Setup

> **Note:** The automated facility setup script is available for both platforms: `scripts/mac/setup-facility.sh` (macOS) and `scripts/facility/setup.sh` (Linux). The manual steps documented below also work on both platforms, and station setup (Part 2) is fully Linux-compatible via `scripts/station/setup.sh`.

### Prerequisites

| Requirement | Minimum | Check |
|---|---|---|
| Ubuntu/Debian | 22.04+ | `lsb_release -a` |
| Docker + Compose | 24.x + v2 plugin | `docker compose version` |
| Python | 3.11+ | `python3 --version` |
| uv | any | `uv --version` |
| Bun | any | `bun --version` |

### 1. Clone the repo

```bash
git clone <repo-url> teleop-manager
cd teleop-manager
```

### 2. Get your Neon connection string

The facility API uses a remote Neon PostgreSQL database. You need a connection string that looks like:

```
postgresql+asyncpg://user:pass@ep-xxx.neon.tech/neondb?ssl=require
```

Get this from the Neon dashboard. The setup script will prompt you for it.

### 3. Run the setup script

```bash
bash scripts/mac/setup-facility.sh
```

This single command does everything:

1. Checks all prerequisites (docker, python, uv, bun)
2. Detects your LAN IP (or prompts you to pick one if multiple interfaces exist)
3. Prompts for the Neon database connection string (if not already configured)
4. Generates strong credentials for MinIO, JWT, and worker secrets
5. Writes the root `.env` and derives `backend/.env`
6. Installs Python deps (`uv sync`) and webapp deps (`bun install`)
7. Starts MinIO bound to the LAN IP with a production docker-compose override
8. Runs database migrations (`alembic upgrade head`)
9. Starts the API on `0.0.0.0:8000` (accessible from LAN)
10. Starts the webapp on `0.0.0.0:3000` (accessible from LAN)
11. Prints a summary with all URLs and a station `.env` copy-paste block

**If you need to specify the LAN IP manually:**

```bash
bash scripts/mac/setup-facility.sh --ip 10.0.0.5
```

**Other flags:**

```bash
bash scripts/mac/setup-facility.sh --bucket my-bucket   # custom bucket name (default: teleop-staging)
```

### 4. Verify

After setup completes, verify all three services:

```bash
# API health
curl http://<LAN_IP>:8000/health

# MinIO health
curl http://<LAN_IP>:9000/minio/health/live

# Webapp — open in browser
# http://<LAN_IP>:3000
```

### 5. Day-to-day management

After initial setup, use these subcommands:

```bash
# Start all services (skips setup, uses existing config)
bash scripts/mac/setup-facility.sh start

# Stop everything
bash scripts/mac/setup-facility.sh stop

# Stop just one service
bash scripts/mac/setup-facility.sh stop api
bash scripts/mac/setup-facility.sh stop webapp
bash scripts/mac/setup-facility.sh stop minio

# Check what's running
bash scripts/mac/setup-facility.sh status

# Tail logs
bash scripts/mac/setup-facility.sh logs          # all services
bash scripts/mac/setup-facility.sh logs api       # just API
bash scripts/mac/setup-facility.sh logs webapp    # just webapp
bash scripts/mac/setup-facility.sh logs minio     # docker logs
```

### Credentials

All generated credentials are saved to `.minio-credentials` (chmod 600, gitignored). The setup summary also prints them to the terminal. The root `.env` file contains the service account credentials used by the API and stations.

---

## Part 2: Station PC Setup

Each station PC needs to be set up independently. A station runs the Tauri desktop app + Dora dataflows to control robot arms and record episodes.

### Automated setup (recommended)

```bash
git clone <repo-url> teleop-manager
cd teleop-manager
bash scripts/station/setup.sh
```

The script prompts you to choose an environment profile (`dev`, `production`, or custom), then handles everything: installs system packages (including Tauri GTK/WebKit deps), installs Rust/uv/bun if missing, prompts for the facility server IP, writes `.env.<profile>`, installs station app deps, and runs Dora setup. MinIO credentials are provisioned automatically via facility enrollment — no manual credential entry needed.

Each profile gets isolated auth, upload queues, and config — you can run dev and production side by side.

**Flags:**

```bash
bash scripts/station/setup.sh                          # Interactive (prompts for profile + facility IP)
bash scripts/station/setup.sh --profile dev             # Skip profile prompt
bash scripts/station/setup.sh --facility-ip 10.0.1.5   # Skip server IP prompt
bash scripts/station/setup.sh --check                  # Verify only, no install
bash scripts/station/setup.sh --skip-dora              # Skip Dora setup (Tauri app only)
```

After setup, launch the station app with the profile:

```bash
cd frontend/station
TELEOP_PROFILE=dev bun run tauri dev        # dev instance
TELEOP_PROFILE=production bun run tauri dev # production instance
```

### Manual setup

If you prefer to set things up step by step:

#### Prerequisites

| Requirement | Minimum | Check |
|---|---|---|
| Ubuntu/Debian | 22.04+ | `lsb_release -a` |
| Python | 3.11+ | `python3 --version` |
| uv | any | `uv --version` |
| Rust toolchain | stable | `rustc --version` |
| Bun | any | `bun --version` |
| CAN interfaces | depends on robot | `ip -br link show type can` |
| USB cameras | V4L2/MJPEG | `ls /dev/video*` |

#### 1. Clone the repo

```bash
git clone <repo-url> teleop-manager
cd teleop-manager
```

#### 2. Create the `.env.<profile>` file

Create `.env.dev` (or `.env.production`) manually at the project root. MinIO credentials are provisioned automatically via facility enrollment — only the API URL and recording path need manual config:

```bash
# ── API (read by the Tauri app via dotenvy) ──────────────
TELEOP_API_URL=http://<SERVER_IP>:8000

# ── Storage defaults ─────────────────────────────────────
MINIO_BUCKET=teleop-staging
MINIO_REGION=us-east-1

# ── Recording storage (optional) ─────────────────────────
# Where datasets are saved on this station. If unset, defaults
# to ~/.local/share/com.mateoclean.station/recordings
# RECORDER_DATASET_ROOT=/path/to/recordings
```

MinIO endpoint and credentials (`MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`) are provisioned automatically when you enroll the station with the facility via Settings → Storage → "Connect to Facility".

You can have multiple env files for different environments (`.env.dev`, `.env.production`). The `TELEOP_PROFILE` env var tells the app which to load.

#### 3. Set up the Dora dataflow system

This installs system packages (FFmpeg dev libs, CAN utils, v4l-utils), the Python environment, the Rust recorder, and optionally configures CAN hardware:

```bash
cd backend/products/station/dora
./setup.sh
```

Use `./setup.sh --software` to skip hardware setup (CAN, cameras) if you're just testing.

Use `./setup.sh --check` to verify an existing setup without installing anything.

#### 4. Install station app dependencies

```bash
cd frontend/station
bun install
```

#### 5. Launch the station app

```bash
cd frontend/station
TELEOP_PROFILE=dev bun run tauri dev
```

Set `TELEOP_PROFILE` to match the `.env.<profile>` file you created. Each profile gets isolated identity, auth, and upload queues.

The first build compiles the Rust backend — this takes 2-5 minutes. Subsequent launches are fast.

### First-launch setup wizard

When the station app opens for the first time, it walks through a 3-step setup wizard:

1. **API connection** — enter the server API URL: `http://<SERVER_IP>:8000`. If `TELEOP_API_URL` is set in `.env.<profile>`, the app picks it up automatically.
2. **Station registration** — the app generates an Ed25519 keypair, computes a hardware fingerprint, and registers with the API. The station appears in the webapp admin panel.
3. **Approval** — an admin must approve the station in the webapp. The app polls until approved.

After approval, operators can log in with their credentials and start recording.

### Verify connectivity

From the station PC, verify it can reach the server:

```bash
# API
curl http://<SERVER_IP>:8000/health

# MinIO (episode uploads go here)
curl http://<SERVER_IP>:9000/minio/health/live

# Or use the setup script's check mode
bash scripts/station/setup.sh --check
```

---

## Troubleshooting

### Station can't reach MinIO

- Check that `MINIO_ENDPOINT` in the station's `.env` uses the server's LAN IP, not `localhost`
- Verify firewall: `sudo ufw status` on the server — ports 9000, 9001, 8000, 3000 must be open to the LAN subnet
- Test from station: `curl http://<SERVER_IP>:9000/minio/health/live`

### Videos don't play in QC review

- In facility-local deployments, presigned URLs are generated using `MINIO_EXTERNAL_ENDPOINT`. On the server, this should be `http://<LAN_IP>:9000` (set automatically by the setup script). The reviewer's browser must be able to reach that IP. Open `http://<SERVER_IP>:9000` directly in the browser to test
- In cloud deployments (R2), presigned URLs point to R2 directly -- verify the `R2_ENDPOINT_URL` and R2 credentials are configured correctly

### Station app shows "Offline"

- The station sends heartbeats to the API every 5 seconds. After 3 failures it goes offline
- Check that `http://<SERVER_IP>:8000/health` returns 200 from the station
- The station app stores the API URL in `~/.local/share/com.mateoclean.station/identity_config.json` — verify it's correct

### Database migrations fail

- The Neon connection string must use the `postgresql+asyncpg://` driver prefix
- Check that `TELEOP_DATABASE_URL` in `.env` is correct
- Test connectivity: `python3 -c "import asyncpg, asyncio; asyncio.run(asyncpg.connect('<your-neon-url>'))"` (use the plain `postgresql://` URL for this test)

### Server reboot

After a reboot, restart all services:

```bash
bash scripts/mac/setup-facility.sh start
```

MinIO data persists in Docker volumes. The API and webapp are started as background processes (PID files in `.dev-pids/`).
