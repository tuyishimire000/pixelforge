#!/usr/bin/env bash
# Start all teleop-manager development services (skips anything already running).
# Usage:
#   ./dev.sh                Start unstarted services
#   ./dev.sh --seed         Start services and seed test data
#   ./dev.sh --seed-aloha   Start services and seed test data + ALOHA towel dataset
#   ./dev.sh --seed-fixtures Start services and seed test data + synthetic episodes with MinIO objects
#   ./dev.sh --skip-minio   Start without local MinIO (when using R2 for storage)
#   ./dev.sh seed-aloha     Seed ALOHA towel dataset independently (services must be running)
#   ./dev.sh seed-fixtures  Seed synthetic fixtures independently (services must be running)
#   ./dev.sh snapshot [opts] Pull prod DB + R2 subset into local env (requires PROD_DATABASE_URL)
#   ./dev.sh stop           Stop all background services (minio, api, station, webapp)
#   ./dev.sh stop <svc>    Stop a single service (api|station|webapp|minio)
#   ./dev.sh status         Show status of all services
#   ./dev.sh logs           Tail all service logs
#   ./dev.sh logs api       Tail a single service log (api|station|webapp|minio|migrations)
#   ./dev.sh preflight      Check connectivity to Postgres, Redis, R2 (also: ./dev.sh check)
#   ./dev.sh prod [...]     Start/stop/status/logs for prod webapp (:3001 → api.verlet.co)
#   ./dev.sh clean [...]    Reset to pre-setup state (requires --confirm)
#   ./dev.sh railway-status Check Railway deployment health
#
# Services:
#   PostgreSQL  (systemd)      – port 5432
#   MinIO       (docker)       – ports 9004 (API), 9005 (console)
#   FastAPI     (uvicorn)      – port 8000
#   Worker      (aggregation)  – polls API for aggregation jobs
#   arq         (ingestion)   – processes proxy generation, ego processing (requires Redis)
#   Station     (tauri + vite)  – port 1420
#   Webapp      (bun)          – port 3000
#
# Logs are written to .dev-logs/ in the project root.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LOG_DIR="$ROOT/.dev-logs"
PID_DIR="$ROOT/.dev-pids"
# Docker Compose project name isolates dev containers/volumes from facility
DC_PROJECT="teleop-dev"
DC_CMD="docker compose -p $DC_PROJECT --env-file $ROOT/.env -f $ROOT/docker-compose.minio.yml"

# Ensure cargo is on PATH
export PATH="$HOME/.cargo/bin:$PATH"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
DIM='\033[2m'
NC='\033[0m'

info()  { echo -e "${CYAN}[info]${NC}  $*"; }
ok()    { echo -e "${GREEN}[ok]${NC}    $*"; }
warn()  { echo -e "${YELLOW}[warn]${NC}  $*"; }
err()   { echo -e "${RED}[err]${NC}   $*"; }
header(){ echo -e "\n${BOLD}── $* ──${NC}"; }

SEED=false
SEED_ALOHA=false
SEED_FIXTURES=false
SKIP_MINIO=false

mkdir -p "$LOG_DIR" "$PID_DIR"

# ─── Helpers ──────────────────────────────────────────────────────────

is_port_listening() {
  ss -tlnp 2>/dev/null | grep -q ":$1 " 2>/dev/null
}

save_pid() {
  echo "$2" > "$PID_DIR/$1.pid"
}

read_pid() {
  local f="$PID_DIR/$1.pid"
  [[ -f "$f" ]] && cat "$f" || echo ""
}

kill_tree() {
  local pid=$1 sig=${2:-TERM}
  local children
  children=$(pgrep -P "$pid" 2>/dev/null || true)
  for child in $children; do
    kill_tree "$child" "$sig"
  done
  kill -"$sig" "$pid" 2>/dev/null || true
}

kill_service() {
  local name="$1"
  local port="${2:-}"
  local killed=false

  # 1) Try PID-based kill — recursively kill the entire process tree
  local pid
  pid=$(read_pid "$name")
  if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
    kill_tree "$pid" TERM
    for _ in $(seq 1 10); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.5
    done
    if kill -0 "$pid" 2>/dev/null; then
      kill_tree "$pid" KILL
    fi
    killed=true
  fi
  rm -f "$PID_DIR/$name.pid"

  # 2) Fallback: kill whatever is still on the port
  if [[ -n "$port" ]] && is_port_listening "$port"; then
    local port_pids
    port_pids=$(ss -tlnp 2>/dev/null | grep ":${port} " | grep -oP 'pid=\K[0-9]+' | sort -u)
    for p in $port_pids; do
      kill_tree "$p" TERM
    done
    for _ in $(seq 1 10); do
      is_port_listening "$port" || break
      sleep 0.5
    done
    if is_port_listening "$port"; then
      port_pids=$(ss -tlnp 2>/dev/null | grep ":${port} " | grep -oP 'pid=\K[0-9]+' | sort -u)
      for p in $port_pids; do
        kill_tree "$p" KILL
      done
    fi
    killed=true
  fi

  if [[ "$killed" == true ]]; then
      return 0
  else
      return 1
  fi
}

wait_for_port() {
  local port="$1" label="$2" timeout="${3:-30}"
  local frames=('|' '/' '-' '\')
  for i in $(seq 1 "$timeout"); do
    if is_port_listening "$port"; then
      printf "\r  %-70s\r" " "
      return 0
    fi
    printf "\r  [${CYAN}%s${NC}] Waiting for %s (%d/%ds)" "${frames[$(( (i - 1) % 4))]}" "$label" "$i" "$timeout"
    sleep 1
  done
  printf "\r  %-70s\n" " "
  err "$label did not start within ${timeout}s"
  return 1
}

# ─── Seed ALOHA ──────────────────────────────────────────────────────

seed_aloha_data() {
  header "ALOHA towel dataset"
  info "Downloading, converting, uploading, and seeding ALOHA towel-fold dataset..."
  info "This may take a few minutes on first run (downloads ~1GB from HuggingFace)"
  if ! (cd "$ROOT" && PYTHONPATH="$ROOT/backend" uv run --project backend python3 backend/scripts/seed_aloha_towel.py \
    > "$LOG_DIR/seed-aloha.log" 2>&1); then
      err "ALOHA seeding failed — check $LOG_DIR/seed-aloha.log"
  else
      ok "ALOHA towel dataset seeded"
  fi
}

cmd_seed_aloha() {
  # Standalone command — ensure DB and MinIO are reachable
  if ! is_port_listening 5432; then
    err "PostgreSQL is not running — start services first: ./dev.sh"
    exit 1
  fi
  if ! is_port_listening 9004; then
    err "MinIO is not running — start services first: ./dev.sh"
    exit 1
  fi

  # Source env
  if [[ -f "$ROOT/.env" ]]; then
    set -a
    source "$ROOT/.env"
    set +a
  fi

  seed_aloha_data
}

# ─── Stop ─────────────────────────────────────────────────────────────

stop_webapp() {
  if kill_service "webapp" 3000; then
    ok "Webapp stopped"
  else
    info "Webapp was not running"
  fi
}

stop_station() {
  if kill_service "station" 1420; then
    ok "Station stopped"
  else
    info "Station was not running"
  fi
}

stop_api() {
  if kill_service "api" 8000; then
    ok "API stopped"
  else
    info "API was not running"
  fi
}

stop_worker() {
  if kill_service "worker"; then
    ok "Worker stopped"
  else
    info "Worker was not running"
  fi
}

stop_arq() {
  if kill_service "arq"; then
    ok "arq worker stopped"
  else
    info "arq worker was not running"
  fi
}

stop_minio() {
  if $DC_CMD ps --status running 2>/dev/null | grep -q minio; then
    $DC_CMD stop -t 5 > /dev/null 2>&1
    ok "MinIO stopped"
  else
    info "MinIO was not running"
  fi
}

cmd_stop() {
  local service="${1:-}"

  if [[ -n "$service" ]]; then
    header "Stopping $service"
    case "$service" in
      api)     stop_api     ;;
      worker)  stop_worker  ;;
      arq)     stop_arq     ;;
      station) stop_station ;;
      webapp)  stop_webapp  ;;
      minio)   stop_minio   ;;
      *)
        err "Unknown service '$service'"
        info "Available: api, worker, arq, station, webapp, minio"
        exit 1
        ;;
    esac
  else
    header "Stopping dev services"
    stop_webapp
    stop_station
    stop_worker
    stop_arq
    stop_api
    stop_minio
    echo ""
    ok "All services stopped."
  fi
}

# ─── Status ───────────────────────────────────────────────────────────

cmd_status() {
  header "Service status"

  printf "  %-14s" "PostgreSQL:"
  if is_port_listening 5432; then echo -e "${GREEN}running${NC} (port 5432)"; else echo -e "${RED}stopped${NC}"; fi

  printf "  %-14s" "Redis:"
  local redis_port
  redis_port=$(echo "${TELEOP_REDIS_URL:-redis://localhost:6379/0}" | grep -oP ':\K[0-9]+' | head -1)
  redis_port=${redis_port:-6379}
  if is_port_listening "$redis_port"; then echo -e "${GREEN}running${NC} (port $redis_port)"; else echo -e "${RED}stopped${NC} ${DIM}(arq jobs will fail)${NC}"; fi

  printf "  %-14s" "MinIO:"
  if is_port_listening 9004; then echo -e "${GREEN}running${NC} (API :9004, Console :9005)"; else echo -e "${RED}stopped${NC}"; fi

  printf "  %-14s" "API:"
  if is_port_listening 8000; then echo -e "${GREEN}running${NC} (port 8000)"; else echo -e "${RED}stopped${NC}"; fi

  printf "  %-14s" "Worker:"
  local worker_pid
  worker_pid=$(read_pid "worker")
  if [[ -n "$worker_pid" ]] && kill -0 "$worker_pid" 2>/dev/null; then
    echo -e "${GREEN}running${NC} (pid $worker_pid)"
  else
    echo -e "${RED}stopped${NC}"
  fi

  printf "  %-14s" "arq:"
  local arq_pid
  arq_pid=$(read_pid "arq")
  if [[ -n "$arq_pid" ]] && kill -0 "$arq_pid" 2>/dev/null; then
    echo -e "${GREEN}running${NC} (pid $arq_pid)"
  else
    echo -e "${RED}stopped${NC} ${DIM}(proxy generation will hang)${NC}"
  fi

  printf "  %-14s" "Station:"
  if is_port_listening 1420; then echo -e "${GREEN}running${NC} (port 1420)"; else echo -e "${RED}stopped${NC}"; fi

  printf "  %-14s" "Webapp:"
  if is_port_listening 3000; then echo -e "${GREEN}running${NC} (port 3000)"; else echo -e "${RED}stopped${NC}"; fi

  printf "  %-14s" "Prod webapp:"
  if is_port_listening 3001; then echo -e "${GREEN}running${NC} (port 3001 → api.verlet.co)"; else echo -e "${DIM}stopped${NC}"; fi

  printf "  %-14s" "Prod station:"
  if is_port_listening 1421; then echo -e "${GREEN}running${NC} (port 1421, profile: production)"; else echo -e "${DIM}stopped${NC}"; fi

  # R2 (cloud) — only check if configured
  printf "  %-14s" "R2 (cloud):"
  if [[ -n "${TELEOP_R2_ENDPOINT_URL:-}" ]]; then
    echo -e "${DIM}configured${NC} ${DIM}(run ${CYAN}./dev.sh preflight${DIM} to verify)${NC}"
  else
    echo -e "${DIM}not configured${NC}"
  fi

  echo ""
}

# ─── Logs ─────────────────────────────────────────────────────────────

cmd_logs() {
  if ! ls "$LOG_DIR"/*.log 1>/dev/null 2>&1; then
    warn "No log files found in $LOG_DIR"
    exit 1
  fi
  # Filter by service name if provided (e.g. ./dev.sh logs api)
  local service="${1:-}"
  if [[ -n "$service" ]]; then
    local logfile="$LOG_DIR/${service}.log"
    if [[ -f "$logfile" ]]; then
      exec tail -f "$logfile"
    else
      err "No log file for '$service'"
      info "Available: $(ls "$LOG_DIR"/*.log 2>/dev/null | xargs -I{} basename {} .log | tr '\n' ' ')"
      exit 1
    fi
  fi
  exec tail -f "$LOG_DIR"/*.log
}

# ─── Start ────────────────────────────────────────────────────────────

cmd_start() {
  echo -e "${BOLD}Starting teleop-manager dev environment${NC}"
  STARTED=0

  # ── Source root .env (single source of truth for all env vars) ───────
  if [[ -f "$ROOT/.env" ]]; then
    set -a
    source "$ROOT/.env"
    set +a
    ok "Loaded environment from .env"
  else
    warn "No root .env found — run ./setup.sh first"
    warn "Services may use incorrect default credentials"
  fi

  # 1) PostgreSQL
  header "PostgreSQL"
  if is_port_listening 5432; then
    ok "Already running on port 5432 — skipping"
  else
    info "Starting PostgreSQL..."
    sudo systemctl start postgresql
    if ! wait_for_port 5432 "PostgreSQL" 10; then
        err "PostgreSQL failed to start — check systemctl status postgresql"
    else
        ok "Started on port 5432"
        STARTED=$((STARTED + 1))
    fi
  fi

  # 2) MinIO (skip with --skip-minio when using R2 for storage)
  header "MinIO"
  if [[ "$SKIP_MINIO" == true ]]; then
    info "Skipped (--skip-minio) — using R2 or external storage"
  elif is_port_listening 9004; then
    ok "Already running on port 9004 — skipping"
  else
    info "Starting MinIO via docker compose..."
    $DC_CMD up -d > "$LOG_DIR/minio-compose.log" 2>&1
    if ! wait_for_port 9004 "MinIO" 30; then
        err "MinIO failed to start — check $LOG_DIR/minio-compose.log"
    else
        ok "Started — API :9004  Console :9005"
        STARTED=$((STARTED + 1))
    fi
  fi

  # 2b) Python dependencies
  header "Python dependencies"
  info "Syncing API dependencies..."
  if (cd "$ROOT/backend" && uv sync --quiet 2>&1); then
    ok "API dependencies up to date"
  else
    err "uv sync failed — check pyproject.toml"
    exit 1
  fi

  # 3) Database migrations
  header "Database migrations"
  info "Running alembic upgrade head..."
  if ! (cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend" uv run alembic -c alembic.ini upgrade head > "$LOG_DIR/migrations.log" 2>&1); then
      err "Migration failed — check $LOG_DIR/migrations.log"
      exit 1
  fi
  ok "Migrations up to date"

  # 3b) Seed test data (auto on empty DB, or when --seed is passed)
  local user_count
  user_count=$(PGPASSWORD=postgres psql -h localhost -p 5432 -U postgres -d teleop -qtAX \
    -c "SELECT count(*) FROM users" 2>/dev/null || echo "0")
  if [[ "$SEED" == true ]] || [[ "$user_count" == "0" ]]; then
    if [[ "$user_count" == "0" ]]; then
      info "Empty database detected — seeding test data..."
    else
      info "Seeding test data (--seed)..."
    fi
    if ! (cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend" uv run --project "$ROOT/backend" python3 -m core.infrastructure.seed > "$LOG_DIR/seed.log" 2>&1); then
        err "Seeding failed — check $LOG_DIR/seed.log"
    else
        ok "Test data seeded (admin@teleop.local / admin123)"
    fi
  fi

  # 3c) Seed synthetic fixtures (when --seed-fixtures is passed, or on auto-seed)
  if [[ "$SEED_FIXTURES" == true ]] || { [[ "$SEED" == true ]] && [[ "$user_count" == "0" ]]; }; then
    header "Synthetic fixtures"
    info "Generating synthetic episodes + S3 objects in MinIO..."
    if ! (cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend" uv run --project "$ROOT/backend" python3 -m core.infrastructure.seed_fixtures \
      > "$LOG_DIR/seed-fixtures.log" 2>&1); then
        err "Fixtures failed — check $LOG_DIR/seed-fixtures.log"
    else
        ok "Synthetic fixtures seeded"
    fi
  fi

  # 3d) Seed ALOHA towel dataset (when --seed-aloha is passed)
  if [[ "$SEED_ALOHA" == true ]]; then
    seed_aloha_data
  fi

  # 3e) Preflight connectivity checks
  header "Preflight checks"
  info "Verifying external dependencies (Postgres, Redis, R2)..."
  if PYTHONPATH="$ROOT/backend" uv run --project "$ROOT/backend" python3 -m core.infrastructure.preflight 2>&1; then
    ok "All dependencies reachable"
  else
    warn "Some dependencies are unreachable — ingestion and proxy jobs may fail"
    warn "Run ${CYAN}./dev.sh preflight${NC} for details"
  fi

  # 4) FastAPI
  header "FastAPI"
  if is_port_listening 8000; then
    ok "Already running on port 8000 — skipping"
  else
    info "Starting uvicorn..."
    (cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" uv run uvicorn gateway.main:app --reload --host 127.0.0.1 --port 8000 \
      > "$LOG_DIR/api.log" 2>&1) &
    save_pid "api" $!
    if ! wait_for_port 8000 "API" 15; then
        err "API failed to start — check $LOG_DIR/api.log"
    else
        ok "Started on port 8000"
        STARTED=$((STARTED + 1))
    fi
  fi

  # 4b) Aggregation Worker
  header "Aggregation Worker"
  local worker_pid
  worker_pid=$(read_pid "worker")
  if [[ -n "$worker_pid" ]] && kill -0 "$worker_pid" 2>/dev/null; then
    ok "Already running (pid $worker_pid) — skipping"
  else
    info "Starting aggregation worker..."
    (cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" uv run python3 -m products.facility_manager.worker.main \
      > "$LOG_DIR/worker.log" 2>&1) &
    save_pid "worker" $!
    sleep 1
    worker_pid=$(read_pid "worker")
    if [[ -n "$worker_pid" ]] && kill -0 "$worker_pid" 2>/dev/null; then
      ok "Started (pid $worker_pid) — polling API every ${WORKER_POLL_INTERVAL:-30}s"
      STARTED=$((STARTED + 1))
    else
      err "Worker failed to start — check $LOG_DIR/worker.log"
    fi
  fi

  # 4c) arq worker (proxy generation, ego processing)
  header "arq worker"
  local arq_pid
  arq_pid=$(read_pid "arq")
  if [[ -n "$arq_pid" ]] && kill -0 "$arq_pid" 2>/dev/null; then
    ok "Already running (pid $arq_pid) — skipping"
  else
    info "Starting arq worker (proxy, ego processing)..."
    (cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" uv run python -m arq services.ingestion.worker.WorkerSettings \
      > "$LOG_DIR/arq.log" 2>&1) &
    save_pid "arq" $!
    sleep 1
    arq_pid=$(read_pid "arq")
    if [[ -n "$arq_pid" ]] && kill -0 "$arq_pid" 2>/dev/null; then
      ok "Started (pid $arq_pid)"
      STARTED=$((STARTED + 1))
    else
      warn "arq worker failed to start — proxy generation will hang (check Redis + $LOG_DIR/arq.log)"
    fi
  fi

  # 5) Station (Tauri + Vite)
  header "Station (Tauri)"
  if is_port_listening 1420; then
    ok "Already running on port 1420 — skipping"
  else
    info "Starting Tauri app (Rust backend + Vite frontend)..."
    info "First build compiles Rust code — may take 2-5 minutes"
    (cd "$ROOT/frontend/station" && TELEOP_PROFILE=dev TELEOP_API_URL=http://localhost:8000 RUST_LOG="${RUST_LOG:-info}" bun run tauri dev \
      > "$LOG_DIR/station.log" 2>&1) &
    save_pid "station" $!
    if ! wait_for_port 1420 "Station" 120; then
        err "Station failed to start — check $LOG_DIR/station.log"
        err "First Tauri build takes 2-5 minutes — you may need to increase timeout"
    else
        ok "Started on port 1420"
        STARTED=$((STARTED + 1))
    fi
  fi

  # 6) Webapp (Bun)
  header "Webapp (Bun)"
  if is_port_listening 3000; then
    ok "Already running on port 3000 — skipping"
  else
    info "Starting webapp..."
    (cd "$ROOT/frontend/webapp" && bun --hot src/index.ts \
      > "$LOG_DIR/webapp.log" 2>&1) &
    save_pid "webapp" $!
    if ! wait_for_port 3000 "Webapp" 15; then
        err "Webapp failed to start — check $LOG_DIR/webapp.log"
    else
        ok "Started on port 3000"
        STARTED=$((STARTED + 1))
    fi
  fi

  # Summary
  header "Dev environment ready"
  if [[ $STARTED -eq 0 ]]; then
    echo -e "\n  ${GREEN}Everything was already running — nothing to start.${NC}"
  else
    echo -e "\n  Started ${BOLD}${STARTED}${NC} service(s)."
  fi
  echo ""
  echo -e "  ${BOLD}PostgreSQL${NC}   http://localhost:5432"
  echo -e "  ${BOLD}MinIO API${NC}    http://localhost:9004"
  echo -e "  ${BOLD}MinIO UI${NC}     http://localhost:9005   (teleop-admin / changeme-in-production)"
  echo -e "  ${BOLD}API docs${NC}     http://localhost:8000/docs"
  echo -e "  ${BOLD}Worker${NC}       aggregation worker (polls API every ${WORKER_POLL_INTERVAL:-30}s)"
  echo -e "  ${BOLD}arq${NC}          proxy generation, ego processing (requires Redis)"
  echo -e "  ${BOLD}Station${NC}      http://localhost:1420"
  echo -e "  ${BOLD}Webapp${NC}       http://localhost:3000"
  echo ""
  echo -e "  Logs:   ${CYAN}./dev.sh logs${NC}"
  echo -e "  Status: ${CYAN}./dev.sh status${NC}"
  echo -e "  Stop:   ${CYAN}./dev.sh stop${NC}"
  echo ""
}

# ─── Main ─────────────────────────────────────────────────────────────

CMD="${1:-start}"
shift || true

# Parse flags from remaining args
for arg in "$@"; do
  case "$arg" in
    --seed) SEED=true ;;
    --seed-aloha) SEED=true; SEED_ALOHA=true ;;
    --seed-fixtures) SEED=true; SEED_FIXTURES=true ;;
    --skip-minio) SKIP_MINIO=true ;;
  esac
done

case "$CMD" in
  start)  cmd_start  ;;
  --seed) SEED=true; cmd_start ;;
  --seed-aloha) SEED=true; SEED_ALOHA=true; cmd_start ;;
  --seed-fixtures) SEED=true; SEED_FIXTURES=true; cmd_start ;;
  --skip-minio) SKIP_MINIO=true; cmd_start ;;
  seed-aloha) cmd_seed_aloha ;;
  seed-fixtures)
    # Standalone: just run fixtures (services must be running)
    if ! is_port_listening 5432; then
      err "PostgreSQL is not running — start services first: ./dev.sh"
      exit 1
    fi
    if ! is_port_listening 9004; then
      err "MinIO is not running — start services first: ./dev.sh"
      exit 1
    fi
    if [[ -f "$ROOT/.env" ]]; then set -a; source "$ROOT/.env"; set +a; fi
    header "Synthetic fixtures"
    PYTHONPATH="$ROOT/backend" uv run --project "$ROOT/backend" python3 -m core.infrastructure.seed_fixtures
    ;;
  snapshot)
    # Prod snapshot → local
    if ! is_port_listening 5432; then
      err "PostgreSQL is not running — start services first: ./dev.sh"
      exit 1
    fi
    if [[ -f "$ROOT/.env" ]]; then set -a; source "$ROOT/.env"; set +a; fi
    header "Production snapshot"
    PYTHONPATH="$ROOT/backend" uv run --project "$ROOT/backend" python3 "$ROOT/scripts/dev/snapshot.py" "$@"
    ;;
  stop)   cmd_stop "$@" ;;
  status) cmd_status ;;
  logs)   cmd_logs "$@" ;;
  prod)   exec "$ROOT/scripts/dev/prod.sh" "$@" ;;
  clean)  exec "$ROOT/scripts/dev/clean.sh" "$@" ;;
  preflight|check)
    header "Preflight connectivity checks"
    if [[ -f "$ROOT/.env" ]]; then
      set -a
      source "$ROOT/.env"
      set +a
    fi
    PYTHONPATH="$ROOT/backend" uv run --project "$ROOT/backend" python3 -m core.infrastructure.preflight
    ;;
  railway-status)
    header "Railway deployment status"
    if ! command -v railway &>/dev/null; then
      err "railway CLI not found — install: curl -fsSL https://railway.com/install.sh | sh"
      exit 1
    fi
    railway status
    echo ""
    info "Recent logs:"
    railway logs --latest 2>/dev/null || warn "Could not fetch logs (are you linked to a project?)"
    ;;
  *)
    echo "Usage: ./dev.sh [start|stop|status|logs|preflight|seed-aloha|seed-fixtures|snapshot|prod|clean|railway-status] [--seed] [--seed-aloha] [--seed-fixtures] [--skip-minio]"
    exit 1
    ;;
esac
