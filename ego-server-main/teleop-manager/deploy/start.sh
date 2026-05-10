#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────
# start.sh — Entrypoint for Railway containers
# Starts Tailscale (if auth key provided) then runs API, worker, or annotation worker
#
# Usage:
#   ./start.sh api              Start FastAPI (uvicorn)
#   ./start.sh worker           Start arq worker (ingestion)
#   ./start.sh dataset-worker   Start dataset aggregation worker
#   ./start.sh gpu-worker       Start taskiq annotation worker (CPU-only, legacy name)
#   ./start.sh migrate          Run database migrations (Railway deploy command)
#
# Required env vars:
#   TELEOP_DATABASE_URL   Postgres connection string (Neon)
#   TELEOP_REDIS_URL      Redis connection string (Railway provides this)
#   MINIO_ENDPOINT        Facility MinIO via Tailscale (e.g. http://100.x.y.z:9000)
#
# Optional env vars:
#   TAILSCALE_AUTHKEY     Tailscale auth key (enables VPN to facility)
#   TAILSCALE_HOSTNAME    Hostname on tailnet (default: teleop-<mode>)
#   PORT                  API port (Railway sets this, default 8000)
# ─────────────────────────────────────────────────────────────
set -euo pipefail

MODE="${1:-api}"
PORT="${PORT:-8000}"

echo "=== teleop-manager $MODE ==="
echo "Mode: $MODE"
echo "Port: $PORT"

# ── Tailscale (non-blocking) ────────────────────────────────
start_tailscale() {
    # Start tailscaled in userspace networking mode (no TUN device needed in containers)
    tailscaled --tun=userspace-networking --state=/var/lib/tailscale/tailscaled.state &

    # Wait for tailscaled socket (max 5s with fine-grained polling)
    for i in $(seq 1 50); do
        if [ -S /var/run/tailscale/tailscaled.sock ] 2>/dev/null; then
            break
        fi
        sleep 0.1
    done

    TS_HOSTNAME="${TAILSCALE_HOSTNAME:-teleop-${MODE}}"
    tailscale up --authkey="$TAILSCALE_AUTHKEY" --hostname="$TS_HOSTNAME"

    TS_IP=$(tailscale ip -4 2>/dev/null || echo "unknown")
    echo "Tailscale connected: $TS_IP ($TS_HOSTNAME)"

    # Verify facility MinIO is reachable (fire-and-forget)
    FACILITY_IP="${MINIO_ENDPOINT:-}"
    if [[ -n "$FACILITY_IP" ]]; then
        FACILITY_HOST=$(echo "$FACILITY_IP" | sed 's|http://||;s|:.*||')
        {
            if tailscale ping --timeout=5s "$FACILITY_HOST" &>/dev/null; then
                echo "Facility MinIO reachable at $FACILITY_IP"
            else
                echo "WARNING: Cannot reach facility at $FACILITY_HOST via Tailscale"
            fi
        } &
    fi
}

if [[ -n "${TAILSCALE_AUTHKEY:-}" ]]; then
    echo "Starting Tailscale (background)..."
    start_tailscale &
else
    echo "TAILSCALE_AUTHKEY not set — skipping Tailscale (MinIO must be reachable otherwise)"
fi

# ── Application ──────────────────────────────────────────────
cd /app/backend
export PYTHONPATH="/app/backend"
export PATH="/app/backend/.venv/bin:$PATH"

case "$MODE" in
    migrate)
        echo "Running database migrations..."
        exec alembic -c alembic.ini upgrade head
        ;;
    api)
        echo "Running database migrations (background)..."
        alembic -c alembic.ini upgrade head &
        WORKERS="${TELEOP_WORKERS:-4}"
        echo "Starting API on port $PORT with $WORKERS workers..."
        exec uvicorn gateway.main:app \
            --host 0.0.0.0 \
            --port "$PORT" \
            --workers "$WORKERS" \
            --log-level info
        ;;
    worker)
        echo "Starting arq worker..."
        exec python -m arq services.ingestion.worker.WorkerSettings
        ;;
    dataset-worker)
        echo "Starting dataset aggregation worker..."
        exec python -m core.workflows.dataset_worker
        ;;
    gpu-worker)
        echo "Starting annotation worker (taskiq, CPU-only)..."
        exec python -m taskiq worker core.ensemble.broker:broker core.workflows.tasks
        ;;
    *)
        echo "Unknown mode: $MODE"
        echo "Usage: $0 [api|worker|dataset-worker|gpu-worker|migrate]"
        exit 1
        ;;
esac
