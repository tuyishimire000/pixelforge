#!/usr/bin/env bash
# Shared helpers for macOS dev scripts. Source this, don't run it directly.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LOG_DIR="$ROOT/.dev-logs"
PID_DIR="$ROOT/.dev-pids"

export PATH="$HOME/.cargo/bin:$HOME/.local/bin:$HOME/.bun/bin:$PATH"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

info()  { echo -e "${CYAN}[info]${NC}  $*"; }
ok()    { echo -e "${GREEN}[ok]${NC}    $*"; }
warn()  { echo -e "${YELLOW}[warn]${NC}  $*"; }
err()   { echo -e "${RED}[err]${NC}   $*"; }
header(){ echo -e "\n${BOLD}── $* ──${NC}"; }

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

wait_for_port() {
  local port="$1" label="$2" timeout="${3:-30}"
  for i in $(seq 1 "$timeout"); do
    if is_port_listening "$port"; then
      return 0
    fi
    printf "\r  Waiting for %s (%d/%ds)" "$label" "$i" "$timeout"
    sleep 1
  done
  printf "\r  %-60s\n" " "
  err "$label did not start within ${timeout}s"
  return 1
}

kill_on_port() {
  local port="$1"
  local pids
  pids=$(lsof -iTCP:"$port" -sTCP:LISTEN -P -n -t 2>/dev/null || true)
  if [[ -n "$pids" ]]; then
    for pid in $pids; do
      kill "$pid" 2>/dev/null || true
    done
    for _ in $(seq 1 10); do
      is_port_listening "$port" || return 0
      sleep 0.5
    done
    pids=$(lsof -iTCP:"$port" -sTCP:LISTEN -P -n -t 2>/dev/null || true)
    for pid in $pids; do
      kill -9 "$pid" 2>/dev/null || true
    done
    return 0
  fi
  return 1
}

kill_by_pid() {
  local name="$1"
  local pid
  pid=$(read_pid "$name")
  if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 10); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.5
    done
    kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$PID_DIR/$name.pid"
}

load_env() {
  if [[ -f "$ROOT/.env" ]]; then
    set -a
    source "$ROOT/.env"
    set +a
    ok "Loaded environment from .env"
  else
    err "No .env found — copy .env.example to .env and fill in values"
    exit 1
  fi
}

mkdir -p "$LOG_DIR" "$PID_DIR"
