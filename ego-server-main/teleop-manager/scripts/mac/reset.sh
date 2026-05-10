#!/usr/bin/env bash
# Wipe all state back to clean slate (backend + frontend).
# Usage:
#   ./scripts/mac/reset.sh              Interactive reset (prompts for confirmation)
#   ./scripts/mac/reset.sh --force      Skip confirmation prompts
#   ./scripts/mac/reset.sh --dry-run    Show what would be deleted without doing it

set -euo pipefail
source "$(dirname "$0")/_common.sh"

STATION_DATA_DIR="$HOME/Library/Application Support/com.mateoclean.station"

FORCE=false
DRY_RUN=false

for arg in "$@"; do
  case "$arg" in
    --force)   FORCE=true ;;
    --dry-run) DRY_RUN=true ;;
  esac
done

# ─── Confirmation ─────────────────────────────────────────────────────

if [[ "$DRY_RUN" == true ]]; then
  echo -e "${BOLD}DRY RUN — showing what would be deleted:${NC}\n"
fi

if [[ "$FORCE" == false && "$DRY_RUN" == false ]]; then
  echo -e "${RED}${BOLD}WARNING: This will destroy all local data!${NC}"
  echo ""
  echo "  - PostgreSQL databases (teleop, teleop_test)"
  echo "  - MinIO storage volumes"
  echo "  - Local recordings & datasets"
  echo "  - Station identity & auth"
  echo "  - Dev logs & PID files"
  echo ""
  read -rp "Type 'reset' to confirm: " confirm
  if [[ "$confirm" != "reset" ]]; then
    echo "Aborted."
    exit 0
  fi
fi

remove_path() {
  local path="$1"
  local label="${2:-$1}"
  if [[ -e "$path" ]]; then
    if [[ "$DRY_RUN" == true ]]; then
      info "[dry-run] Would remove: $path"
    else
      rm -rf "$path"
      ok "Removed $label"
    fi
  else
    info "Not found (skip): $label"
  fi
}

# ─── 1) Stop all services ────────────────────────────────────────────

header "1. Stop all services"
if [[ "$DRY_RUN" == true ]]; then
  info "[dry-run] Would stop all services"
else
  bash "$(dirname "$0")/stop.sh" all 2>/dev/null || true
fi

# ─── 2) Reset PostgreSQL ─────────────────────────────────────────────

header "2. Reset PostgreSQL"
if docker ps -a --format '{{.Names}}' 2>/dev/null | grep -q '^teleop-postgres$'; then
  if [[ "$DRY_RUN" == true ]]; then
    info "[dry-run] Would drop and recreate teleop + teleop_test databases"
  else
    docker start teleop-postgres > /dev/null 2>&1 || true
    sleep 2
    info "Dropping and recreating databases..."
    docker exec teleop-postgres psql -U postgres -c \
      "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('teleop','teleop_test') AND pid <> pg_backend_pid();" \
      > /dev/null 2>&1 || true
    docker exec teleop-postgres psql -U postgres -c "DROP DATABASE IF EXISTS teleop;" > /dev/null 2>&1
    docker exec teleop-postgres psql -U postgres -c "DROP DATABASE IF EXISTS teleop_test;" > /dev/null 2>&1
    docker exec teleop-postgres psql -U postgres -c "CREATE DATABASE teleop;" > /dev/null 2>&1
    docker exec teleop-postgres psql -U postgres -c "CREATE DATABASE teleop_test;" > /dev/null 2>&1
    ok "Databases reset (teleop + teleop_test)"
  fi
else
  info "PostgreSQL container not found — skipping"
fi

# ─── 3) Wipe MinIO storage ───────────────────────────────────────────

header "3. Wipe MinIO storage"
if [[ "$DRY_RUN" == true ]]; then
  info "[dry-run] Would remove MinIO containers and volumes"
else
  docker compose -p teleop-dev -f "$ROOT/docker-compose.minio.yml" down -v > /dev/null 2>&1 || true
  ok "MinIO containers and volumes removed"
fi

# ─── 4) Remove local recordings & datasets ───────────────────────────

header "4. Remove local recordings & datasets"
remove_path "$ROOT/recordings"                          "recordings/"
remove_path "$ROOT/datasets"                            "datasets/"
remove_path "$ROOT/backend/products/station/dora/datasets"               "backend/products/station/dora/datasets/"
remove_path "/tmp/teleop_test_datasets"                 "/tmp/teleop_test_datasets/"
remove_path "$STATION_DATA_DIR/recordings"              "Station app recordings"

# ─── 5) Clear station identity & auth ────────────────────────────────

header "5. Clear station identity & auth"
remove_path "$STATION_DATA_DIR/auth"                    "Station auth tokens"
remove_path "$STATION_DATA_DIR/identity"                "Station identity"

if [[ "$DRY_RUN" == true ]]; then
  info "[dry-run] Would remove station keychain entry"
else
  security delete-generic-password -s "com.mateoclean.station" > /dev/null 2>&1 || true
  info "Cleared keychain entry (if any)"
fi

# ─── 6) Remove station local DB & caches ─────────────────────────────

header "6. Remove station local database & caches"
remove_path "$STATION_DATA_DIR/teleop_queue.db"         "Station SQLite queue"
remove_path "$STATION_DATA_DIR/teleop_queue.db-wal"     "Station SQLite WAL"
remove_path "$STATION_DATA_DIR/teleop_queue.db-shm"     "Station SQLite SHM"
remove_path "$STATION_DATA_DIR/CacheStorage"            "Station CacheStorage"
remove_path "$STATION_DATA_DIR/WebKit"                  "Station WebKit cache"

# ─── 7) Clear dev logs & PIDs ────────────────────────────────────────

header "7. Clear dev logs & PIDs"
remove_path "$ROOT/.dev-logs"                           ".dev-logs/"
remove_path "$ROOT/.dev-pids"                           ".dev-pids/"

# ─── 8) Re-run migrations ────────────────────────────────────────────

header "8. Re-run database migrations"
if [[ "$DRY_RUN" == true ]]; then
  info "[dry-run] Would run alembic upgrade head"
else
  if [[ -f "$ROOT/.env" ]]; then
    set -a
    source "$ROOT/.env"
    set +a
  fi

  if ! docker ps --format '{{.Names}}' 2>/dev/null | grep -q '^teleop-postgres$'; then
    info "Starting PostgreSQL for migrations..."
    docker start teleop-postgres > /dev/null 2>&1
    sleep 3
  fi

  info "Running alembic upgrade head..."
  if (cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend" uv run \
    alembic upgrade head > /dev/null 2>&1); then
    ok "Migrations applied — clean schema ready"
  else
    err "Migration failed — start services and try: ./scripts/mac/start.sh"
  fi
fi

# ─── Done ─────────────────────────────────────────────────────────────

header "Reset complete"
if [[ "$DRY_RUN" == true ]]; then
  echo -e "\n  ${YELLOW}No changes were made (dry run).${NC}"
else
  echo -e "\n  ${GREEN}All state wiped. Run ${CYAN}./scripts/mac/start.sh --seed${GREEN} to start fresh.${NC}"
fi
echo ""
