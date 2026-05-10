#!/usr/bin/env bash
# Start frontend services: Webapp, Station.
# Usage:
#   ./scripts/mac/frontend/start.sh            Start all frontend services
#   ./scripts/mac/frontend/start.sh webapp     Start a single service

set -euo pipefail
source "$(dirname "$0")/../_common.sh"

# ─── Services ─────────────────────────────────────────────────────────

start_webapp() {
  header "Webapp (Bun)"
  if is_port_listening 3000; then
    ok "Already running on port 3000 — skipping"
    return
  fi

  info "Installing webapp dependencies..."
  (cd "$ROOT/frontend/webapp" && bun install --silent 2>&1) || true

  info "Starting webapp..."
  (cd "$ROOT/frontend/webapp" && bun --hot src/index.ts \
    > "$LOG_DIR/webapp.log" 2>&1) &
  save_pid "webapp" $!

  if ! wait_for_port 3000 "Webapp" 15; then
    err "Webapp failed to start — check $LOG_DIR/webapp.log"
    return 1
  fi
  ok "Started on port 3000"
}

start_station() {
  header "Station (Tauri)"
  if is_port_listening 1420; then
    ok "Already running on port 1420 — skipping"
    return
  fi

  info "Installing station dependencies..."
  (cd "$ROOT/frontend/station" && bun install --silent 2>&1) || true

  info "Starting Tauri app (first build compiles Rust — may take 2-5 min)..."
  (cd "$ROOT/frontend/station" && RUST_LOG="${RUST_LOG:-info}" bun run tauri dev \
    > "$LOG_DIR/station.log" 2>&1) &
  save_pid "station" $!

  if ! wait_for_port 1420 "Station (Vite)" 180; then
    err "Station failed to start — check $LOG_DIR/station.log"
    return 1
  fi
  ok "Started on port 1420"
}

# ─── Main ─────────────────────────────────────────────────────────────

SERVICE="${1:-all}"
load_env

case "$SERVICE" in
  all)
    start_webapp
    start_station
    ;;
  webapp)   start_webapp ;;
  station)  start_station ;;
  *)
    echo "Usage: $0 [all|webapp|station]"
    exit 1
    ;;
esac
