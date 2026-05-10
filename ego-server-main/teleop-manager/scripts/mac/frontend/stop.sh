#!/usr/bin/env bash
# Stop frontend services: Station, Webapp.
# Usage:
#   ./scripts/mac/frontend/stop.sh            Stop all frontend services
#   ./scripts/mac/frontend/stop.sh webapp     Stop a single service
#   ./scripts/mac/frontend/stop.sh status     Show frontend service status

set -euo pipefail
source "$(dirname "$0")/../_common.sh"

# ─── Stop functions ───────────────────────────────────────────────────

stop_webapp() {
  kill_by_pid "webapp"
  if kill_on_port 3000; then
    ok "Webapp stopped"
  else
    info "Webapp was not running"
  fi
}

stop_station() {
  kill_by_pid "station"
  if kill_on_port 1420; then
    ok "Station stopped"
  else
    info "Station was not running"
  fi
}

# ─── Status ───────────────────────────────────────────────────────────

cmd_status() {
  header "Frontend status"

  printf "  %-14s" "Webapp:"
  if is_port_listening 3000; then
    echo -e "${GREEN}running${NC} (port 3000)"
  else
    echo -e "${RED}stopped${NC}"
  fi

  printf "  %-14s" "Station:"
  if is_port_listening 1420; then
    echo -e "${GREEN}running${NC} (port 1420)"
  else
    echo -e "${RED}stopped${NC}"
  fi

  echo ""
}

# ─── Main ─────────────────────────────────────────────────────────────

CMD="${1:-all}"

case "$CMD" in
  all)
    header "Stopping frontend services"
    stop_station
    stop_webapp
    echo ""
    ok "Frontend stopped."
    ;;
  webapp)   stop_webapp ;;
  station)  stop_station ;;
  status)   cmd_status ;;
  *)
    echo "Usage: $0 [all|webapp|station|status]"
    exit 1
    ;;
esac
