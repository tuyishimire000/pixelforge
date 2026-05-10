#!/usr/bin/env bash
# Start all teleop-manager services (backend + frontend).
# Usage:
#   ./scripts/mac/start.sh              Start everything
#   ./scripts/mac/start.sh --seed       Start and seed test data
#
# For individual control:
#   ./scripts/mac/backend/start.sh      Backend only (postgres, minio, api)
#   ./scripts/mac/frontend/start.sh     Frontend only (webapp, station)

set -euo pipefail
source "$(dirname "$0")/_common.sh"

SEED_FLAG=""
for arg in "$@"; do
  case "$arg" in --seed) SEED_FLAG="--seed" ;; esac
done

echo -e "${BOLD}Starting teleop-manager dev environment (macOS)${NC}"

bash "$(dirname "$0")/backend/start.sh" $SEED_FLAG
bash "$(dirname "$0")/frontend/start.sh"

header "Dev environment ready"
echo ""
echo -e "  ${BOLD}PostgreSQL${NC}   localhost:5432"
echo -e "  ${BOLD}MinIO API${NC}    http://localhost:9002   (dev stack)"
echo -e "  ${BOLD}MinIO UI${NC}     http://localhost:9003   (dev stack — teleop-admin / changeme-in-production)"
echo -e "  ${BOLD}API docs${NC}     http://localhost:8000/docs"
echo -e "  ${BOLD}Webapp${NC}       http://localhost:3000"
echo -e "  ${BOLD}Station${NC}      http://localhost:1420   (Tauri desktop window)"
echo ""
echo -e "  Stop:   ${CYAN}./scripts/mac/stop.sh${NC}"
echo -e "  Reset:  ${CYAN}./scripts/mac/reset.sh${NC}"
echo ""
