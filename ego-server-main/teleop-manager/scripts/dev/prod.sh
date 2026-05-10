#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# prod.sh — Run webapp + station pointed at production API (api.verlet.co).
#
# Webapp runs on :3001, station on :1421 (TELEOP_PROFILE=production).
# Both use fully isolated state from the dev instances on :3000 / :1420.
#
# Usage:
#   ./prod.sh                Start both webapp and station
#   ./prod.sh start          Same as above
#   ./prod.sh webapp         Start only webapp
#   ./prod.sh station        Start only station
#   ./prod.sh stop           Stop both
#   ./prod.sh stop webapp    Stop only webapp
#   ./prod.sh stop station   Stop only station
#   ./prod.sh status         Show status
#   ./prod.sh logs           Tail all prod logs
#   ./prod.sh logs webapp    Tail webapp log
#   ./prod.sh logs station   Tail station log
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LOG_DIR="$ROOT/.dev-logs"
PID_DIR="$ROOT/.dev-pids"
WEBAPP_DIR="$ROOT/frontend/webapp"
STATION_DIR="$ROOT/frontend/station"

PROD_API_URL="https://api.verlet.co"
WEBAPP_PORT=3001
STATION_VITE_PORT=1421

# Ensure cargo is on PATH (needed for tauri CLI)
export PATH="$HOME/.cargo/bin:$PATH"

# ── Colours ──────────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'
BOLD='\033[1m'; DIM='\033[2m'; NC='\033[0m'

ok()     { echo -e "  ${GREEN}[ok]${NC}    $*"; }
warn()   { echo -e "  ${YELLOW}[warn]${NC}  $*"; }
err()    { echo -e "  ${RED}[err]${NC}   $*"; }
info()   { echo -e "  ${CYAN}[info]${NC}  $*"; }
header() { echo -e "\n${BOLD}── $* ──${NC}"; }

mkdir -p "$LOG_DIR" "$PID_DIR"

# ── Helpers ──────────────────────────────────────────────────────────────────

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

  [[ "$killed" == true ]]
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

# ── Stop ─────────────────────────────────────────────────────────────────────

stop_webapp() {
  if kill_service "webapp-prod" "$WEBAPP_PORT"; then
    ok "Prod webapp stopped"
  else
    info "Prod webapp was not running"
  fi
}

stop_station() {
  if kill_service "station-prod" "$STATION_VITE_PORT"; then
    ok "Prod station stopped"
  else
    info "Prod station was not running"
  fi
}

cmd_stop() {
  local service="${1:-}"
  if [[ -n "$service" ]]; then
    case "$service" in
      webapp)  stop_webapp  ;;
      station) stop_station ;;
      *) err "Unknown service: $service (use webapp or station)"; exit 1 ;;
    esac
  else
    header "Stopping prod services"
    stop_station
    stop_webapp
    echo ""
    ok "All prod services stopped."
  fi
}

# ── Status ───────────────────────────────────────────────────────────────────

cmd_status() {
  header "Prod service status"

  printf "  %-16s" "Prod webapp:"
  if is_port_listening "$WEBAPP_PORT"; then
    echo -e "${GREEN}running${NC} (port $WEBAPP_PORT → $PROD_API_URL)"
  else
    echo -e "${RED}stopped${NC}"
  fi

  printf "  %-16s" "Prod station:"
  if is_port_listening "$STATION_VITE_PORT"; then
    echo -e "${GREEN}running${NC} (vite :$STATION_VITE_PORT, profile: production)"
  else
    echo -e "${RED}stopped${NC}"
  fi

  echo ""
}

# ── Logs ─────────────────────────────────────────────────────────────────────

cmd_logs() {
  local service="${1:-}"
  if [[ -n "$service" ]]; then
    local logfile="$LOG_DIR/${service}-prod.log"
    if [[ -f "$logfile" ]]; then
      exec tail -f "$logfile"
    else
      err "No log file for '$service'"
      info "Available: webapp, station"
      exit 1
    fi
  fi
  # Tail all prod logs
  local prod_logs=()
  for f in "$LOG_DIR"/webapp-prod.log "$LOG_DIR"/station-prod.log; do
    [[ -f "$f" ]] && prod_logs+=("$f")
  done
  if [[ ${#prod_logs[@]} -eq 0 ]]; then
    err "No prod log files found"
    exit 1
  fi
  exec tail -f "${prod_logs[@]}"
}

# ── Start webapp ─────────────────────────────────────────────────────────────

start_webapp() {
  header "Prod webapp"

  if is_port_listening "$WEBAPP_PORT"; then
    ok "Already running on port $WEBAPP_PORT — skipping"
    return
  fi

  if ! command -v bun &>/dev/null; then
    err "bun not found — install bun first"
    return 1
  fi

  info "Starting webapp on :$WEBAPP_PORT → $PROD_API_URL"

  (cd "$WEBAPP_DIR" && PORT=$WEBAPP_PORT PUBLIC_API_URL=$PROD_API_URL bun --hot src/index.ts \
    > "$LOG_DIR/webapp-prod.log" 2>&1) &
  save_pid "webapp-prod" $!

  if ! wait_for_port "$WEBAPP_PORT" "Prod webapp" 15; then
    err "Prod webapp failed to start — check $LOG_DIR/webapp-prod.log"
    return 1
  fi
  ok "Started on port $WEBAPP_PORT → $PROD_API_URL"
}

# ── Start station ────────────────────────────────────────────────────────────

start_station() {
  header "Prod station (TELEOP_PROFILE=production)"

  if is_port_listening "$STATION_VITE_PORT"; then
    ok "Already running on port $STATION_VITE_PORT — skipping"
    return
  fi

  if [[ ! -d "$STATION_DIR" ]]; then
    err "Station directory not found: $STATION_DIR"
    return 1
  fi

  if ! command -v bun &>/dev/null; then
    err "bun not found"
    return 1
  fi

  info "Starting station on :$STATION_VITE_PORT → $PROD_API_URL (profile: production)"
  info "First build compiles Rust code — may take 2-5 minutes"
  info "Data dir: ~/.local/share/com.mateoclean.station/profiles/production/"

  (cd "$STATION_DIR" && \
    VITE_PORT=$STATION_VITE_PORT \
    TELEOP_PROFILE=production \
    TELEOP_API_URL=$PROD_API_URL \
    RUST_LOG="${RUST_LOG:-info}" \
    bun run tauri dev --config "{\"build\":{\"devUrl\":\"http://localhost:$STATION_VITE_PORT\"}}" \
    > "$LOG_DIR/station-prod.log" 2>&1) &
  save_pid "station-prod" $!

  if ! wait_for_port "$STATION_VITE_PORT" "Prod station" 120; then
    err "Prod station failed to start — check $LOG_DIR/station-prod.log"
    err "First Tauri build takes 2-5 minutes — you may need to wait"
    return 1
  fi
  ok "Started on port $STATION_VITE_PORT (profile: production)"
}

# ── Start all ────────────────────────────────────────────────────────────────

cmd_start() {
  echo -e "${BOLD}Starting prod environment → $PROD_API_URL${NC}"
  start_webapp
  start_station

  header "Prod environment ready"
  echo ""
  echo -e "  ${BOLD}Prod webapp${NC}    http://localhost:$WEBAPP_PORT  →  $PROD_API_URL"
  echo -e "  ${BOLD}Prod station${NC}   vite :$STATION_VITE_PORT  (profile: production)"
  echo ""
  echo -e "  Logs:   ${CYAN}./prod.sh logs${NC}  or  ${CYAN}./prod.sh logs webapp${NC}  /  ${CYAN}./prod.sh logs station${NC}"
  echo -e "  Status: ${CYAN}./prod.sh status${NC}"
  echo -e "  Stop:   ${CYAN}./prod.sh stop${NC}"
  echo ""
}

# ── Main ─────────────────────────────────────────────────────────────────────

CMD="${1:-start}"
shift || true

case "$CMD" in
  start)   cmd_start   ;;
  webapp)  start_webapp ;;
  station) start_station ;;
  stop)    cmd_stop "$@" ;;
  status)  cmd_status ;;
  logs)    cmd_logs "$@" ;;
  *)
    echo "Usage: ./prod.sh [start|webapp|station|stop|status|logs] [webapp|station]"
    exit 1
    ;;
esac
