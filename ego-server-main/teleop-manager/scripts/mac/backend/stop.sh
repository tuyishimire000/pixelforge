#!/usr/bin/env bash
# Stop backend services: FastAPI, MinIO, PostgreSQL.
# Usage:
#   ./scripts/mac/backend/stop.sh          Stop all backend services
#   ./scripts/mac/backend/stop.sh api      Stop a single service
#   ./scripts/mac/backend/stop.sh status   Show backend service status

set -euo pipefail
source "$(dirname "$0")/../_common.sh"

# ─── Stop functions ───────────────────────────────────────────────────

stop_postgres() {
  if docker ps --format '{{.Names}}' 2>/dev/null | grep -q '^teleop-postgres$'; then
    docker stop teleop-postgres > /dev/null 2>&1
    ok "PostgreSQL stopped"
  else
    info "PostgreSQL was not running"
  fi
}

stop_minio() {
  if docker compose -p teleop-dev -f "$ROOT/docker-compose.minio.yml" ps --status running 2>/dev/null | grep -q minio; then
    docker compose -p teleop-dev -f "$ROOT/docker-compose.minio.yml" stop -t 5 > /dev/null 2>&1
    ok "MinIO stopped"
  else
    info "MinIO was not running"
  fi
}

stop_api() {
  kill_by_pid "api"
  if kill_on_port 8000; then
    ok "API stopped"
  else
    info "API was not running"
  fi
}

# ─── Status ───────────────────────────────────────────────────────────

cmd_status() {
  header "Backend status"

  printf "  %-14s" "PostgreSQL:"
  if docker ps --format '{{.Names}}' 2>/dev/null | grep -q '^teleop-postgres$'; then
    echo -e "${GREEN}running${NC} (Docker, port 5432)"
  else
    echo -e "${RED}stopped${NC}"
  fi

  printf "  %-14s" "MinIO:"
  if is_port_listening 9000; then
    echo -e "${GREEN}running${NC} (API :9000, Console :9001)"
  else
    echo -e "${RED}stopped${NC}"
  fi

  printf "  %-14s" "API:"
  if is_port_listening 8000; then
    echo -e "${GREEN}running${NC} (port 8000)"
  else
    echo -e "${RED}stopped${NC}"
  fi

  echo ""
}

# ─── Main ─────────────────────────────────────────────────────────────

CMD="${1:-all}"

case "$CMD" in
  all)
    header "Stopping backend services"
    stop_api
    stop_minio
    stop_postgres
    echo ""
    ok "Backend stopped."
    ;;
  postgres) stop_postgres ;;
  minio)    stop_minio ;;
  api)      stop_api ;;
  status)   cmd_status ;;
  *)
    echo "Usage: $0 [all|postgres|minio|api|status]"
    exit 1
    ;;
esac
