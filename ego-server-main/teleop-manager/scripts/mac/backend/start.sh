#!/usr/bin/env bash
# Start backend services: PostgreSQL, MinIO, FastAPI.
# Usage:
#   ./scripts/mac/backend/start.sh              Start all backend services
#   ./scripts/mac/backend/start.sh --seed       Start and seed test data
#   ./scripts/mac/backend/start.sh postgres     Start a single service

set -euo pipefail
source "$(dirname "$0")/../_common.sh"

SEED=false
for arg in "$@"; do
  case "$arg" in --seed) SEED=true ;; esac
done

# ─── Services ─────────────────────────────────────────────────────────

start_postgres() {
  header "PostgreSQL (Docker)"
  if is_port_listening 5432; then
    ok "Already running on port 5432 — skipping"
    return
  fi

  if docker ps -a --format '{{.Names}}' | grep -q '^teleop-postgres$'; then
    info "Starting existing container..."
    docker start teleop-postgres > /dev/null 2>&1
  else
    info "Creating and starting PostgreSQL container..."
    docker run -d --name teleop-postgres \
      -e POSTGRES_PASSWORD=postgres \
      -e POSTGRES_DB=teleop \
      -p 5432:5432 \
      postgres:16 > /dev/null 2>&1
  fi

  if ! wait_for_port 5432 "PostgreSQL" 15; then
    err "PostgreSQL failed to start — check: docker logs teleop-postgres"
    return 1
  fi
  ok "Started on port 5432"
}

start_minio() {
  header "MinIO (Docker)"
  if is_port_listening 9000; then
    ok "Already running on port 9000 — skipping"
    return
  fi

  info "Starting MinIO via docker compose..."
  docker compose -p teleop-dev --env-file "$ROOT/.env" -f "$ROOT/docker-compose.minio.yml" up -d > "$LOG_DIR/minio-compose.log" 2>&1

  if ! wait_for_port 9000 "MinIO" 30; then
    err "MinIO failed to start — check $LOG_DIR/minio-compose.log"
    return 1
  fi
  ok "Started — API :9000  Console :9001"
}

start_api() {
  header "FastAPI"

  info "Syncing API dependencies..."
  if ! (cd "$ROOT/backend" && uv sync --quiet 2>&1); then
    err "uv sync failed"
    return 1
  fi
  ok "Dependencies up to date"

  info "Running database migrations..."
  if ! (cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend" uv run \
    alembic upgrade head > "$LOG_DIR/migrations.log" 2>&1); then
    err "Migration failed — check $LOG_DIR/migrations.log"
    return 1
  fi
  ok "Migrations up to date"

  if is_port_listening 8000; then
    ok "Already running on port 8000 — skipping"
    return
  fi

  info "Starting uvicorn..."
  (cd "$ROOT/backend" && \
    PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" \
    uv run uvicorn gateway.main:app --reload --host 127.0.0.1 --port 8000 \
    > "$LOG_DIR/api.log" 2>&1) &
  save_pid "api" $!

  if ! wait_for_port 8000 "API" 15; then
    err "API failed to start — check $LOG_DIR/api.log"
    return 1
  fi
  ok "Started on port 8000"
}

seed_data() {
  header "Seed data"
  info "Seeding test accounts..."
  if ! (cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend" uv run \
    python3 -m core.infrastructure.seed > "$LOG_DIR/seed.log" 2>&1); then
    warn "Seeding failed (may already exist) — check $LOG_DIR/seed.log"
  else
    ok "Test data seeded"
    echo -e "    admin@teleop.local / admin123"
    echo -e "    manager@teleop.local / manager123"
    echo -e "    operator@teleop.local / operator123"
  fi
}

# ─── Main ─────────────────────────────────────────────────────────────

SERVICE="${1:-all}"
load_env

case "$SERVICE" in
  all|--seed)
    start_postgres
    start_minio
    start_api
    [[ "$SEED" == true ]] && seed_data
    ;;
  postgres) start_postgres ;;
  minio)    start_minio ;;
  api)      start_api ;;
  seed)     seed_data ;;
  *)
    echo "Usage: $0 [all|postgres|minio|api|seed] [--seed]"
    exit 1
    ;;
esac
