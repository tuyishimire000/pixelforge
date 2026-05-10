#!/usr/bin/env bash
# Stop all teleop-manager services (frontend + backend).
# Usage:
#   ./scripts/mac/stop.sh              Stop everything
#   ./scripts/mac/stop.sh status       Show status of all services
#
# For individual control:
#   ./scripts/mac/backend/stop.sh      Backend only
#   ./scripts/mac/frontend/stop.sh     Frontend only

set -euo pipefail
source "$(dirname "$0")/_common.sh"

CMD="${1:-all}"

case "$CMD" in
  all)
    header "Stopping all dev services"
    bash "$(dirname "$0")/frontend/stop.sh"
    bash "$(dirname "$0")/backend/stop.sh"
    echo ""
    ok "All services stopped."
    ;;
  status)
    bash "$(dirname "$0")/backend/stop.sh" status
    bash "$(dirname "$0")/frontend/stop.sh" status
    ;;
  *)
    echo "Usage: $0 [all|status]"
    echo ""
    echo "For individual services use:"
    echo "  ./scripts/mac/backend/stop.sh  [all|postgres|minio|api|status]"
    echo "  ./scripts/mac/frontend/stop.sh [all|webapp|station|status]"
    exit 1
    ;;
esac
