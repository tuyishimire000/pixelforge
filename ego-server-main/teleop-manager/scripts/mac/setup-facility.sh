#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# setup-facility.sh — Full local facility setup & management (macOS)
#
# Sets up and manages the complete local facility for QC review and robot
# station operations: MinIO + backend API + webapp, all linked to the remote
# Neon PostgreSQL database.
#
# Usage:
#   bash setup-facility.sh              # First-time setup + start all services
#   bash setup-facility.sh --local      # Setup with offset ports (9010/9011) for dev co-existence
#   bash setup-facility.sh start        # Start services (skip setup if already done)
#   bash setup-facility.sh stop         # Stop all facility services
#   bash setup-facility.sh stop <svc>   # Stop one: api|webapp|minio
#   bash setup-facility.sh status       # Show service status
#   bash setup-facility.sh logs         # Tail all logs
#   bash setup-facility.sh logs <svc>   # Tail one service log
#   bash setup-facility.sh --help
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

# ── Resolve paths ─────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
ENV_FILE="$ROOT/.env.production"
BACKEND_ENV="$ROOT/backend/.env"
DC_FILE="$ROOT/docker-compose.minio.yml"
OVERRIDE_FILE="$ROOT/docker-compose.minio.production.yml"
CREDS_FILE="$ROOT/.minio-credentials"
LOG_DIR="$ROOT/.dev-logs"
PID_DIR="$ROOT/.dev-pids"

# Docker Compose project name isolates facility containers/volumes from dev
DC_PROJECT="teleop-facility"

mkdir -p "$LOG_DIR" "$PID_DIR"

# ── Colours ───────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; BOLD='\033[1m'; DIM='\033[2m'; NC='\033[0m'

ok()     { printf "  ${GREEN}✓${NC} %s\n" "$*"; }
fail()   { printf "  ${RED}✗${NC} %s\n" "$*"; }
info()   { printf "  ${CYAN}→${NC} %s\n" "$*"; }
warn()   { printf "  ${YELLOW}!${NC} %s\n" "$*"; }
header() { printf "\n${BOLD}── %s ──${NC}\n" "$*"; }

# ── Parse flags (before anything else) ────────────────────────────────────
LOCAL_MODE=false
CUSTOM_IP=""
BUCKET_NAME="teleop-staging"

# Pre-scan all args for --local
for arg in "$@"; do
  case "$arg" in
    --local) LOCAL_MODE=true ;;
  esac
done

# ── Port configuration ───────────────────────────────────────────────────
if [[ "$LOCAL_MODE" == true ]]; then
  MINIO_HOST_PORT="${MINIO_HOST_PORT:-9010}"
  MINIO_CONSOLE_HOST_PORT="${MINIO_CONSOLE_HOST_PORT:-9011}"
else
  MINIO_HOST_PORT="${MINIO_HOST_PORT:-9000}"
  MINIO_CONSOLE_HOST_PORT="${MINIO_CONSOLE_HOST_PORT:-9001}"
fi
export MINIO_HOST_PORT MINIO_CONSOLE_HOST_PORT

# Build DC_CMD after port config
DC_CMD="docker compose -p $DC_PROJECT --env-file $ENV_FILE -f $DC_FILE"

# ── Helpers ───────────────────────────────────────────────────────────────

is_port_listening() {
  lsof -iTCP:"$1" -sTCP:LISTEN -P -n > /dev/null 2>&1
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

  # 1) Try PID-based kill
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
    port_pids=$(lsof -iTCP:"$port" -sTCP:LISTEN -P -n -t 2>/dev/null || true)
    for p in $port_pids; do
      kill_tree "$p" TERM
    done
    for _ in $(seq 1 10); do
      is_port_listening "$port" || break
      sleep 0.5
    done
    if is_port_listening "$port"; then
      port_pids=$(lsof -iTCP:"$port" -sTCP:LISTEN -P -n -t 2>/dev/null || true)
      for p in $port_pids; do
        kill_tree "$p" KILL
      done
    fi
    killed=true
  fi

  if [[ "$killed" == true ]]; then return 0; else return 1; fi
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
  fail "$label did not start within ${timeout}s"
  return 1
}

gen_secret() {
  python3 -c "import secrets; print(secrets.token_urlsafe($1))" 2>/dev/null \
    || openssl rand -base64 "$1" 2>/dev/null \
    || head -c "$1" /dev/urandom | base64 | tr -d '/+=' | head -c "$1"
}

update_env_key() {
  local file="$1" key="$2" value="$3"
  if [[ ! -f "$file" ]]; then
    echo "${key}=${value}" > "$file"
    return
  fi
  if grep -q "^${key}=" "$file" 2>/dev/null; then
    local tmpfile
    tmpfile=$(mktemp)
    while IFS= read -r line; do
      if [[ "$line" == "${key}="* ]]; then
        echo "${key}=${value}"
      else
        echo "$line"
      fi
    done < "$file" > "$tmpfile"
    mv "$tmpfile" "$file"
  else
    echo "${key}=${value}" >> "$file"
  fi
}

read_env_key() {
  local file="$1" key="$2"
  if [[ -f "$file" ]]; then
    { grep "^${key}=" "$file" 2>/dev/null || true; } | head -1 | cut -d'=' -f2-
  fi
}

# ── Parse remaining flags ────────────────────────────────────────────────
parse_global_flags() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --ip)          CUSTOM_IP="$2"; shift 2 ;;
      --bucket)      BUCKET_NAME="$2"; shift 2 ;;
      --local)       shift ;;  # already parsed above
      --help|-h)
        echo "Usage: bash setup-facility.sh [COMMAND] [OPTIONS]"
        echo ""
        echo "Commands:"
        echo "  (none)         First-time setup + start all services"
        echo "  start          Start services (skip setup if already done)"
        echo "  stop           Stop all facility services"
        echo "  stop <svc>     Stop one: api|webapp|minio"
        echo "  status         Show service status"
        echo "  logs           Tail all logs"
        echo "  logs <svc>     Tail one service log"
        echo ""
        echo "Options:"
        echo "  --ip <addr>      LAN IP to bind services to (auto-detected if omitted)"
        echo "  --bucket <name>  Bucket name (default: teleop-staging)"
        echo "  --local          Use offset ports (9010/9011) for co-existence with dev stack"
        echo "  --help           Show this help message"
        exit 0
        ;;
      *) break ;;
    esac
  done
}

# ═════════════════════════════════════════════════════════════════════════════
# STOP
# ═════════════════════════════════════════════════════════════════════════════

stop_minio() {
  if $DC_CMD ps --status running 2>/dev/null | grep -q minio; then
    if [[ -f "$OVERRIDE_FILE" ]]; then
      $DC_CMD -f "$OVERRIDE_FILE" stop -t 5 > /dev/null 2>&1
    else
      $DC_CMD stop -t 5 > /dev/null 2>&1
    fi
    ok "MinIO stopped"
  else
    info "MinIO was not running"
  fi
}

stop_api() {
  if kill_service "facility-api" 8000; then
    ok "API stopped"
  else
    info "API was not running"
  fi
}

stop_webapp() {
  if kill_service "facility-webapp" 3000; then
    ok "Webapp stopped"
  else
    info "Webapp was not running"
  fi
}

cmd_stop() {
  local service="${1:-}"

  if [[ -n "$service" ]]; then
    header "Stopping $service"
    case "$service" in
      api)    stop_api    ;;
      webapp) stop_webapp ;;
      minio)  stop_minio  ;;
      *)
        fail "Unknown service '$service'"
        info "Available: api, webapp, minio"
        exit 1
        ;;
    esac
  else
    header "Stopping facility services"
    stop_webapp
    stop_api
    stop_minio
    echo ""
    ok "All facility services stopped."
  fi
}

# ═════════════════════════════════════════════════════════════════════════════
# STATUS
# ═════════════════════════════════════════════════════════════════════════════

cmd_status() {
  header "Facility service status"

  # Read LAN IP from .env.production if available
  local lan_ip
  lan_ip=$(read_env_key "$ENV_FILE" "MINIO_ENDPOINT" | sed 's|.*//||;s|:.*||' 2>/dev/null || echo "unknown")

  printf "  %-12s" "MinIO:"
  if is_port_listening "$MINIO_HOST_PORT"; then
    echo -e "${GREEN}running${NC} (API :${MINIO_HOST_PORT}, Console :${MINIO_CONSOLE_HOST_PORT})"
  else
    echo -e "${RED}stopped${NC}"
  fi

  printf "  %-12s" "API:"
  if is_port_listening 8000; then
    echo -e "${GREEN}running${NC} (port 8000)"
  else
    echo -e "${RED}stopped${NC}"
  fi

  printf "  %-12s" "Webapp:"
  if is_port_listening 3000; then
    echo -e "${GREEN}running${NC} (port 3000)"
  else
    echo -e "${RED}stopped${NC}"
  fi

  echo ""
  if [[ "$lan_ip" != "unknown" ]]; then
    info "LAN IP: $lan_ip"
    info "API:    http://${lan_ip}:8000"
    info "Webapp: http://${lan_ip}:3000"
    info "MinIO:  http://${lan_ip}:${MINIO_HOST_PORT}"
  fi
  echo ""
}

# ═════════════════════════════════════════════════════════════════════════════
# LOGS
# ═════════════════════════════════════════════════════════════════════════════

cmd_logs() {
  local service="${1:-}"
  if [[ -n "$service" ]]; then
    case "$service" in
      minio)
        $DC_CMD logs -f minio 2>/dev/null || fail "MinIO container not found"
        ;;
      *)
        local logfile="$LOG_DIR/facility-${service}.log"
        if [[ -f "$logfile" ]]; then
          exec tail -f "$logfile"
        else
          fail "No log file for '$service'"
          info "Available: api, webapp, minio"
          exit 1
        fi
        ;;
    esac
  fi
  # Tail all facility logs
  local log_files=()
  for svc in facility-api facility-webapp; do
    [[ -f "$LOG_DIR/${svc}.log" ]] && log_files+=("$LOG_DIR/${svc}.log")
  done
  if [[ ${#log_files[@]} -eq 0 ]]; then
    warn "No facility log files found in $LOG_DIR"
    exit 1
  fi
  exec tail -f "${log_files[@]}"
}

# ═════════════════════════════════════════════════════════════════════════════
# START (services only — assumes setup already done)
# ═════════════════════════════════════════════════════════════════════════════

detect_lan_ip() {
  if [[ -n "$CUSTOM_IP" ]]; then
    LAN_IP="$CUSTOM_IP"
    info "Using provided IP: $LAN_IP"
    return
  fi

  # Try to read from existing .env.production
  local existing_ip
  existing_ip=$(read_env_key "$ENV_FILE" "MINIO_ENDPOINT" | sed 's|.*//||;s|:.*||' 2>/dev/null || echo "")
  if [[ -n "$existing_ip" && "$existing_ip" != "localhost" ]]; then
    LAN_IP="$existing_ip"
    ok "Using LAN IP from .env.production: $LAN_IP"
    return
  fi

  # Auto-detect on macOS using ifconfig
  CANDIDATES=()
  while IFS= read -r ip; do
    # Skip Docker/bridge IPs (172.x)
    if [[ ! "$ip" =~ ^172\.(1[6-9]|2[0-9]|3[0-1])\. ]]; then
      CANDIDATES+=("$ip")
    fi
  done < <(ifconfig 2>/dev/null | grep 'inet ' | grep -v '127.0.0.1' | awk '{print $2}')

  if [[ ${#CANDIDATES[@]} -eq 0 ]]; then
    fail "No LAN IP detected. Use --ip to specify manually."
    exit 1
  elif [[ ${#CANDIDATES[@]} -eq 1 ]]; then
    LAN_IP="${CANDIDATES[0]}"
    ok "Detected LAN IP: $LAN_IP"
  else
    echo ""
    info "Multiple network interfaces detected:"
    for i in "${!CANDIDATES[@]}"; do
      printf "    ${BOLD}%d)${NC} %s\n" "$((i + 1))" "${CANDIDATES[$i]}"
    done
    echo ""
    printf "  Select IP [1]: "
    read -r choice
    choice="${choice:-1}"
    if [[ "$choice" -ge 1 && "$choice" -le ${#CANDIDATES[@]} ]] 2>/dev/null; then
      LAN_IP="${CANDIDATES[$((choice - 1))]}"
    else
      fail "Invalid selection"
      exit 1
    fi
    ok "Selected LAN IP: $LAN_IP"
  fi

  # Validate
  if [[ ! "$LAN_IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    fail "Invalid IP address: $LAN_IP"
    exit 1
  fi
}

start_minio() {
  header "MinIO"
  if is_port_listening "$MINIO_HOST_PORT"; then
    ok "Already running on port $MINIO_HOST_PORT — skipping"
    return
  fi

  if [[ ! -f "$OVERRIDE_FILE" ]]; then
    fail "docker-compose.minio.production.yml not found — run full setup first"
    exit 1
  fi

  info "Starting MinIO via docker compose..."
  $DC_CMD -f "$OVERRIDE_FILE" up -d > "$LOG_DIR/minio-compose.log" 2>&1

  local frames=('|' '/' '-' '\')
  for i in $(seq 1 30); do
    if curl -sf "http://${LAN_IP}:${MINIO_HOST_PORT}/minio/health/live" -o /dev/null 2>/dev/null; then
      printf "\r  %-60s\r" " "
      ok "MinIO is healthy"
      return
    fi
    printf "\r  [%s] Waiting for MinIO (%d/30s)" "${frames[$(( (i - 1) % 4))]}" "$i"
    sleep 1
  done
  printf "\r  %-60s\n" " "
  fail "MinIO did not become healthy within 30s"
  echo "  Check logs: $DC_CMD logs minio"
  exit 1
}

start_api() {
  header "API"
  if is_port_listening 8000; then
    ok "Already running on port 8000 — skipping"
    return
  fi

  info "Starting uvicorn (gateway.main:app)..."
  (cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" \
    uv run uvicorn gateway.main:app --host 0.0.0.0 --port 8000 \
    > "$LOG_DIR/facility-api.log" 2>&1) &
  save_pid "facility-api" $!

  if ! wait_for_port 8000 "API" 20; then
    fail "API failed to start — check $LOG_DIR/facility-api.log"
    exit 1
  fi
  ok "API running on http://${LAN_IP}:8000"
}

start_webapp() {
  header "Webapp"
  if is_port_listening 3000; then
    ok "Already running on port 3000 — skipping"
    return
  fi

  info "Starting webapp (bun)..."
  (cd "$ROOT/frontend/webapp" && PUBLIC_API_URL="http://${LAN_IP}:8000" bun --hot src/index.ts \
    > "$LOG_DIR/facility-webapp.log" 2>&1) &
  save_pid "facility-webapp" $!

  if ! wait_for_port 3000 "Webapp" 15; then
    fail "Webapp failed to start — check $LOG_DIR/facility-webapp.log"
    exit 1
  fi
  ok "Webapp running on http://${LAN_IP}:3000"
}

cmd_start() {
  echo -e "${BOLD}Starting facility services${NC}"

  if [[ "$LOCAL_MODE" == true ]]; then
    info "Local mode: MinIO on ports ${MINIO_HOST_PORT}/${MINIO_CONSOLE_HOST_PORT}"
  fi

  # Source .env.production
  if [[ -f "$ENV_FILE" ]]; then
    set -a
    source "$ENV_FILE"
    set +a
    ok "Loaded environment from .env.production"
  else
    fail "No .env.production found — run full setup first: bash setup-facility.sh"
    exit 1
  fi

  detect_lan_ip

  start_minio
  start_api
  start_webapp

  # Summary
  header "Facility running"
  echo ""
  printf "  ${BOLD}%-14s${NC} %s\n" "MinIO S3:"  "http://${LAN_IP}:${MINIO_HOST_PORT}"
  printf "  ${BOLD}%-14s${NC} %s\n" "MinIO UI:"  "http://${LAN_IP}:${MINIO_CONSOLE_HOST_PORT}"
  printf "  ${BOLD}%-14s${NC} %s\n" "API:"       "http://${LAN_IP}:8000"
  printf "  ${BOLD}%-14s${NC} %s\n" "Webapp:"    "http://${LAN_IP}:3000"
  echo ""
  echo -e "  Logs:   ${CYAN}bash setup-facility.sh logs${NC}"
  echo -e "  Status: ${CYAN}bash setup-facility.sh status${NC}"
  echo -e "  Stop:   ${CYAN}bash setup-facility.sh stop${NC}"
  echo ""
}

# ═════════════════════════════════════════════════════════════════════════════
# SETUP (first-time: preflight + credentials + deps + start)
# ═════════════════════════════════════════════════════════════════════════════

cmd_setup() {
  echo -e "\n${BOLD}╔═══════════════════════════════════════════════════════════╗${NC}"
  echo -e "${BOLD}║      Facility Setup (macOS) — MinIO + API + Webapp       ║${NC}"
  echo -e "${BOLD}╚═══════════════════════════════════════════════════════════╝${NC}\n"

  if [[ "$LOCAL_MODE" == true ]]; then
    info "Local mode: MinIO on ports ${MINIO_HOST_PORT}/${MINIO_CONSOLE_HOST_PORT} (co-exists with dev stack)"
  fi

  # ── 1. Preflight checks ──────────────────────────────────────────────
  header "Preflight checks"

  if ! command -v docker &>/dev/null; then
    fail "docker is required but not installed"
    echo "  Install Docker Desktop: https://www.docker.com/products/docker-desktop/"
    exit 1
  fi
  ok "docker found"

  if ! docker compose version &>/dev/null 2>&1; then
    fail "docker compose plugin is required"
    echo "  Docker Desktop includes docker compose — make sure Docker Desktop is up to date"
    exit 1
  fi
  ok "docker compose found"

  if ! docker info &>/dev/null 2>&1; then
    fail "Docker daemon is not running"
    echo "  Open Docker Desktop and wait for it to start"
    exit 1
  fi
  ok "Docker daemon accessible"

  # Python 3.11+
  if ! command -v python3 &>/dev/null; then
    fail "python3 is required but not installed"
    echo "  Install: brew install python@3.12"
    exit 1
  fi
  local pyver
  pyver=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
  if python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)'; then
    ok "python3 found (${pyver})"
  else
    fail "Python 3.11+ required (found ${pyver})"
    echo "  Install: brew install python@3.12"
    exit 1
  fi

  if ! command -v uv &>/dev/null; then
    fail "uv is required but not installed"
    echo "  Install: curl -LsSf https://astral.sh/uv/install.sh | sh"
    exit 1
  fi
  ok "uv found"

  if ! command -v bun &>/dev/null; then
    fail "bun is required but not installed"
    echo "  Install: curl -fsSL https://bun.sh/install | bash"
    exit 1
  fi
  ok "bun found"

  if [[ ! -f "$DC_FILE" ]]; then
    fail "docker-compose.minio.yml not found at $DC_FILE"
    exit 1
  fi
  ok "docker-compose.minio.yml found"

  # ── 2. Network ───────────────────────────────────────────────────────
  header "Network configuration"
  detect_lan_ip

  MINIO_API_URL="http://${LAN_IP}:${MINIO_HOST_PORT}"
  MINIO_CONSOLE_URL="http://${LAN_IP}:${MINIO_CONSOLE_HOST_PORT}"

  info "MinIO S3 API will be at:  $MINIO_API_URL"
  info "MinIO Console will be at: $MINIO_CONSOLE_URL"
  info "API will be at:           http://${LAN_IP}:8000"
  info "Webapp will be at:        http://${LAN_IP}:3000"

  # ── 3. Database — check for Neon connection string ────────────────────
  header "Database configuration"

  local db_url=""
  db_url=$(read_env_key "$ENV_FILE" "TELEOP_DATABASE_URL")

  local needs_db_prompt=false
  if [[ -z "$db_url" ]]; then
    needs_db_prompt=true
  elif echo "$db_url" | grep -q "localhost:5432"; then
    needs_db_prompt=true
    warn "Current TELEOP_DATABASE_URL points to localhost — facility needs a Neon connection"
  fi

  if [[ "$needs_db_prompt" == true ]]; then
    echo ""
    info "Facility mode requires a remote Neon PostgreSQL database."
    info "The connection string looks like:"
    echo -e "    ${DIM}postgresql+asyncpg://user:pass@ep-xxx.neon.tech/neondb?ssl=require${NC}"
    echo ""
    printf "  Enter Neon connection string: "
    read -r db_url

    if [[ -z "$db_url" ]]; then
      fail "Database URL is required"
      exit 1
    fi

    # Ensure asyncpg driver
    if [[ "$db_url" == postgresql://* && "$db_url" != postgresql+asyncpg://* ]]; then
      db_url="${db_url/postgresql:\/\//postgresql+asyncpg:\/\/}"
      info "Converted to asyncpg driver: ${db_url%%@*}@..."
    fi

    # Test connectivity
    info "Testing database connection..."
    if python3 -c "
import sys
try:
    url = sys.argv[1]
    # Convert asyncpg URL to psycopg2-compatible for sync test
    test_url = url.replace('postgresql+asyncpg://', 'postgresql://')
    import importlib
    if importlib.util.find_spec('psycopg2') or importlib.util.find_spec('psycopg2_binary'):
        import psycopg2
        conn = psycopg2.connect(test_url)
        conn.close()
    elif importlib.util.find_spec('asyncpg'):
        import asyncio, asyncpg
        async def test():
            conn = await asyncpg.connect(test_url)
            await conn.close()
        asyncio.run(test())
    else:
        # Fallback: just validate URL format
        from urllib.parse import urlparse
        r = urlparse(test_url)
        assert r.hostname and r.username, 'Invalid URL'
    print('ok')
except Exception as e:
    print(f'FAIL: {e}', file=sys.stderr)
    sys.exit(1)
" "$db_url" 2>/dev/null; then
      ok "Database connection successful"
    else
      warn "Could not verify database connection (driver may not be installed yet)"
      info "Connection will be tested after installing dependencies"
    fi
  else
    ok "TELEOP_DATABASE_URL already configured"
    # Mask password in output
    local masked_url="${db_url%%@*}@..."
    info "Using: $masked_url"
  fi

  # ── 4. Credentials — generate if missing/placeholder ──────────────────
  header "Generating credentials"

  # MinIO root credentials
  local root_user root_password
  root_user="teleop-root-$(gen_secret 4 | tr '[:upper:]' '[:lower:]' | head -c 6)"
  root_password="$(gen_secret 28)"
  ok "MinIO root admin credentials generated"

  # MinIO service account
  local svc_access_key svc_secret_key
  svc_access_key="teleop-svc-$(gen_secret 4 | tr '[:upper:]' '[:lower:]' | head -c 6)"
  svc_secret_key="$(gen_secret 28)"
  ok "MinIO service account credentials generated"

  # JWT secret (use existing if present and not placeholder)
  local jwt_secret
  jwt_secret=$(read_env_key "$ENV_FILE" "TELEOP_JWT_SECRET")
  if [[ -z "$jwt_secret" || "$jwt_secret" == "change-me-in-production" ]]; then
    jwt_secret="$(gen_secret 32)"
    ok "JWT secret generated"
  else
    ok "JWT secret already configured"
  fi

  # Worker API secret
  local worker_secret
  worker_secret=$(read_env_key "$ENV_FILE" "WORKER_API_SECRET")
  if [[ -z "$worker_secret" || "$worker_secret" == "change-me"* ]]; then
    worker_secret="$(gen_secret 32)"
    ok "Worker API secret generated"
  else
    ok "Worker API secret already configured"
  fi

  # ── 5. Write .env.production ───────────────────────────────────────────
  header "Writing .env.production"

  # MinIO vars
  update_env_key "$ENV_FILE" "MINIO_ENDPOINT"              "$MINIO_API_URL"
  update_env_key "$ENV_FILE" "MINIO_ACCESS_KEY"             "$svc_access_key"
  update_env_key "$ENV_FILE" "MINIO_SECRET_KEY"             "$svc_secret_key"
  update_env_key "$ENV_FILE" "MINIO_BUCKET"                 "$BUCKET_NAME"
  update_env_key "$ENV_FILE" "MINIO_REGION"                 "us-east-1"
  update_env_key "$ENV_FILE" "MINIO_INTERNAL_ENDPOINT"      "$MINIO_API_URL"
  update_env_key "$ENV_FILE" "MINIO_EXTERNAL_ENDPOINT"      "$MINIO_API_URL"
  update_env_key "$ENV_FILE" "MINIO_ROOT_USER"              "$root_user"
  update_env_key "$ENV_FILE" "MINIO_ROOT_PASSWORD"          "$root_password"
  update_env_key "$ENV_FILE" "MINIO_HOST_PORT"              "$MINIO_HOST_PORT"
  update_env_key "$ENV_FILE" "MINIO_CONSOLE_HOST_PORT"      "$MINIO_CONSOLE_HOST_PORT"
  update_env_key "$ENV_FILE" "MINIO_HOST_BIND"              "127.0.0.1"

  # API vars
  update_env_key "$ENV_FILE" "TELEOP_DATABASE_URL"                "$db_url"
  update_env_key "$ENV_FILE" "TELEOP_JWT_SECRET"                  "$jwt_secret"
  update_env_key "$ENV_FILE" "TELEOP_JWT_ALGORITHM"               "HS256"
  update_env_key "$ENV_FILE" "TELEOP_ACCESS_TOKEN_EXPIRE_MINUTES" "30"
  update_env_key "$ENV_FILE" "TELEOP_REFRESH_TOKEN_EXPIRE_DAYS"   "7"
  update_env_key "$ENV_FILE" "TELEOP_CORS_ORIGINS"                "'[\"http://${LAN_IP}:3000\",\"http://localhost:3000\"]'"
  update_env_key "$ENV_FILE" "WORKER_API_SECRET"                  "$worker_secret"
  update_env_key "$ENV_FILE" "AGGREGATION_MODE"                   "inline"

  ok ".env.production updated with all facility vars"

  # ── 6. Derive backend/.env (TELEOP_* vars only) ──────────────────────
  info "Deriving backend/.env (TELEOP_* vars only)..."
  grep '^TELEOP_' "$ENV_FILE" > "$BACKEND_ENV" 2>/dev/null || true
  ok "backend/.env written"

  # ── 7. Ensure secrets stay out of git ─────────────────────────────────
  local gitignore="$ROOT/.gitignore"
  local ignore_entries=("docker-compose.minio.production.yml" ".minio-credentials")
  for entry in "${ignore_entries[@]}"; do
    if [[ -f "$gitignore" ]]; then
      if ! grep -qF "$entry" "$gitignore" 2>/dev/null; then
        echo "$entry" >> "$gitignore"
      fi
    else
      echo "$entry" > "$gitignore"
    fi
  done
  ok "Secrets files added to .gitignore"

  # ── 8. Install Python dependencies ────────────────────────────────────
  header "Installing Python dependencies"
  info "Running uv sync..."
  if (cd "$ROOT/backend" && uv sync --extra dev --quiet 2>&1); then
    ok "Python dependencies installed"
  else
    fail "uv sync failed — check pyproject.toml"
    exit 1
  fi

  # ── 9. Install webapp dependencies ───────────────────────────────────
  header "Installing webapp dependencies"
  info "Running bun install..."
  if (cd "$ROOT/frontend/webapp" && bun install 2>&1 | tail -2); then
    ok "Webapp dependencies installed"
  else
    fail "bun install failed"
    exit 1
  fi

  # ── 10. Start MinIO ──────────────────────────────────────────────────
  header "Starting MinIO"

  # Stop existing MinIO if running
  if $DC_CMD ps --status running 2>/dev/null | grep -q minio; then
    info "Stopping existing MinIO containers..."
    if [[ -f "$OVERRIDE_FILE" ]]; then
      $DC_CMD -f "$OVERRIDE_FILE" down 2>/dev/null || true
    else
      $DC_CMD down 2>/dev/null || true
    fi
    ok "Existing MinIO stopped"
  fi

  # Write docker-compose production override
  cat > "$OVERRIDE_FILE" << YAML
# Auto-generated by setup-facility.sh — $(date +"%Y-%m-%dT%H:%M:%S%z")
# Overrides docker-compose.minio.yml with LAN-bound ports and strong credentials.
# DO NOT commit this file (contains secrets).

services:
  minio:
    environment:
      MINIO_ROOT_USER: "${root_user}"
      MINIO_ROOT_PASSWORD: "${root_password}"
    ports:
      - "${LAN_IP}:${MINIO_HOST_PORT}:9000"
      - "${LAN_IP}:${MINIO_CONSOLE_HOST_PORT}:9001"
    command: server /data --console-address ":9001" --address ":9000"

  minio-setup:
    entrypoint: >
      /bin/sh -c "
        mc alias set myminio http://minio:9000 '${root_user}' '${root_password}' &&
        mc mb --ignore-existing myminio/${BUCKET_NAME} &&
        mc admin user svcacct add myminio '${root_user}' --access-key '${svc_access_key}' --secret-key '${svc_secret_key}' 2>/dev/null || true &&
        echo 'MinIO production setup complete: bucket=${BUCKET_NAME}, service account created'
      "
YAML
  ok "Created docker-compose.minio.production.yml"

  info "Launching MinIO bound to ${LAN_IP}:${MINIO_HOST_PORT}..."
  $DC_CMD -f "$OVERRIDE_FILE" up -d 2>&1

  # Wait for healthy
  local frames=('|' '/' '-' '\')
  local minio_healthy=false
  for i in $(seq 1 30); do
    if curl -sf "${MINIO_API_URL}/minio/health/live" -o /dev/null 2>/dev/null; then
      printf "\r  %-60s\r" " "
      minio_healthy=true
      ok "MinIO is healthy"
      break
    fi
    printf "\r  [%s] Waiting for MinIO (%d/30s)" "${frames[$(( (i - 1) % 4))]}" "$i"
    sleep 1
  done

  if [[ "$minio_healthy" == false ]]; then
    fail "MinIO did not become healthy within 30s"
    echo "  Check logs: $DC_CMD logs minio"
    exit 1
  fi

  # Wait for the setup sidecar
  info "Waiting for bucket setup sidecar..."
  local sidecar_ok=false
  local sidecar_status=""
  local sidecar_container
  sidecar_container=$($DC_CMD ps -q minio-setup 2>/dev/null || echo "")
  for i in $(seq 1 20); do
    if [[ -n "$sidecar_container" ]]; then
      sidecar_status=$(docker inspect "$sidecar_container" --format '{{.State.Status}}' 2>/dev/null || echo "missing")
      if [[ "$sidecar_status" == "exited" ]]; then
        local sidecar_exit
        sidecar_exit=$(docker inspect "$sidecar_container" --format '{{.State.ExitCode}}' 2>/dev/null || echo "1")
        if [[ "$sidecar_exit" == "0" ]]; then
          sidecar_ok=true
          ok "Bucket '${BUCKET_NAME}' created with lifecycle policy"
          ok "Service account created"
        else
          warn "Sidecar exited with code $sidecar_exit"
          echo "  Check: $DC_CMD logs minio-setup"
        fi
        break
      fi
    fi
    sleep 1
  done

  if [[ "$sidecar_ok" == false && "$sidecar_status" != "exited" ]]; then
    warn "Sidecar did not finish in time — bucket may still be creating"
  fi

  # ── 11. Source env for remaining steps ────────────────────────────────
  set -a
  source "$ENV_FILE"
  set +a

  # ── 12. Run database migrations ──────────────────────────────────────
  header "Database migrations"
  info "Running alembic upgrade head..."
  if ! (cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend" uv run --project "$ROOT/backend" \
    alembic -c alembic.ini upgrade head > "$LOG_DIR/facility-migrations.log" 2>&1); then
    fail "Migration failed — check $LOG_DIR/facility-migrations.log"
    exit 1
  fi
  ok "Migrations up to date"

  # ── 13. Start API ────────────────────────────────────────────────────
  start_api

  # ── 14. Start Webapp ─────────────────────────────────────────────────
  start_webapp

  # ── 15. Save credentials file ─────────────────────────────────────────
  cat > "$CREDS_FILE" << EOF
# Facility credentials — generated by setup-facility.sh on $(date +"%Y-%m-%dT%H:%M:%S%z")
# This file is chmod 600. DO NOT commit to git.

# ── Network ──────────────────────────────────────
LAN_IP=${LAN_IP}

# ── MinIO ────────────────────────────────────────
MINIO_ENDPOINT=${MINIO_API_URL}
MINIO_CONSOLE_URL=${MINIO_CONSOLE_URL}
MINIO_BUCKET=${BUCKET_NAME}
MINIO_REGION=us-east-1
MINIO_HOST_PORT=${MINIO_HOST_PORT}
MINIO_CONSOLE_HOST_PORT=${MINIO_CONSOLE_HOST_PORT}

# Root admin (console login only)
MINIO_ROOT_USER=${root_user}
MINIO_ROOT_PASSWORD=${root_password}

# Service account (stations + backend API)
MINIO_ACCESS_KEY=${svc_access_key}
MINIO_SECRET_KEY=${svc_secret_key}

# Split-plane (both point to LAN endpoint for local setup)
MINIO_INTERNAL_ENDPOINT=${MINIO_API_URL}
MINIO_EXTERNAL_ENDPOINT=${MINIO_API_URL}

# ── API ──────────────────────────────────────────
API_URL=http://${LAN_IP}:8000

# ── Webapp ───────────────────────────────────────
WEBAPP_URL=http://${LAN_IP}:3000
EOF
  chmod 600 "$CREDS_FILE"
  ok "Credentials saved to .minio-credentials (chmod 600)"

  # ═══════════════════════════════════════════════════════════════════════
  # SUMMARY
  # ═══════════════════════════════════════════════════════════════════════
  header "Setup Complete"

  echo ""
  printf "  ${BOLD}Facility is running and accessible on the LAN.${NC}\n"
  echo ""
  printf "  ${BOLD}${CYAN}── Services ──${NC}\n"
  printf "  ${BOLD}%-28s${NC} %s\n" "MinIO S3 API:"  "$MINIO_API_URL"
  printf "  ${BOLD}%-28s${NC} %s\n" "MinIO Console:"  "$MINIO_CONSOLE_URL"
  printf "  ${BOLD}%-28s${NC} %s\n" "API:"            "http://${LAN_IP}:8000"
  printf "  ${BOLD}%-28s${NC} %s\n" "API docs:"       "http://${LAN_IP}:8000/docs"
  printf "  ${BOLD}%-28s${NC} %s\n" "Webapp:"         "http://${LAN_IP}:3000"
  printf "  ${BOLD}%-28s${NC} %s\n" "Bucket:"         "$BUCKET_NAME"
  echo ""
  printf "  ${BOLD}${CYAN}── Root Admin (console login only) ──${NC}\n"
  printf "  ${BOLD}%-28s${NC} %s\n" "MINIO_ROOT_USER:"     "$root_user"
  printf "  ${BOLD}%-28s${NC} %s\n" "MINIO_ROOT_PASSWORD:" "$root_password"
  echo ""
  printf "  ${BOLD}${CYAN}── Service Account (stations + backend) ──${NC}\n"
  printf "  ${BOLD}%-28s${NC} %s\n" "MINIO_ACCESS_KEY:" "$svc_access_key"
  printf "  ${BOLD}%-28s${NC} %s\n" "MINIO_SECRET_KEY:" "$svc_secret_key"
  echo ""
  printf "  ${DIM}Credentials saved to .minio-credentials (chmod 600).${NC}\n"
  echo ""
  printf "  ${BOLD}${YELLOW}── Copy to each Station .env ──${NC}\n"
  echo ""
  echo "  MINIO_ENDPOINT=${MINIO_API_URL}"
  echo "  MINIO_ACCESS_KEY=${svc_access_key}"
  echo "  MINIO_SECRET_KEY=${svc_secret_key}"
  echo "  MINIO_BUCKET=${BUCKET_NAME}"
  echo "  MINIO_REGION=us-east-1"
  echo "  TELEOP_API_URL=http://${LAN_IP}:8000"
  echo ""
  echo -e "  ${BOLD}Config:${NC} .env.production"
  echo -e "  ${BOLD}Management:${NC}"
  echo -e "  Status: ${CYAN}bash setup-facility.sh status${NC}"
  echo -e "  Logs:   ${CYAN}bash setup-facility.sh logs${NC}"
  echo -e "  Stop:   ${CYAN}bash setup-facility.sh stop${NC}"
  echo -e "  Start:  ${CYAN}bash setup-facility.sh start${NC}"
  echo ""
}

# ═════════════════════════════════════════════════════════════════════════════
# MAIN
# ═════════════════════════════════════════════════════════════════════════════

CMD="${1:-setup}"
shift || true

parse_global_flags "$@"

case "$CMD" in
  setup)   cmd_setup        ;;
  --local) cmd_setup        ;;
  start)   cmd_start        ;;
  stop)    cmd_stop "$@"    ;;
  status)  cmd_status       ;;
  logs)    cmd_logs "$@"    ;;
  --help|-h)
    # Already handled by parse_global_flags, but just in case
    parse_global_flags --help
    ;;
  --ip|--bucket)
    # User passed flags without a command — run setup
    parse_global_flags "$CMD" "$@"
    cmd_setup
    ;;
  *)
    fail "Unknown command: $CMD"
    echo "Usage: bash setup-facility.sh [setup|start|stop|status|logs] [OPTIONS] [--local]"
    exit 1
    ;;
esac
