#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# clean.sh — Nuke everything back to a pre-setup state.
#
# Stops all services, drops databases, removes MinIO volumes, and deletes
# generated environment files. After running this you must re-run setup.sh.
#
# Usage:
#   ./clean.sh --confirm        Actually do it
#   ./clean.sh --dry-run        Show what would happen without doing anything
#   ./clean.sh                  Prints help (refuses to run without a flag)
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

# ── Colours ──────────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'
BOLD='\033[1m'; DIM='\033[2m'; NC='\033[0m'

ok()     { echo -e "  ${GREEN}[ok]${NC}    $*"; }
warn()   { echo -e "  ${YELLOW}[warn]${NC}  $*"; }
err()    { echo -e "  ${RED}[err]${NC}   $*"; }
info()   { echo -e "  ${CYAN}[info]${NC}  $*"; }
header() { echo -e "\n${BOLD}── $* ──${NC}"; }
skip()   { echo -e "  ${DIM}· $* (not found, skipping)${NC}"; }

# ── Parse flags ──────────────────────────────────────────────────────────────
CONFIRM=false
DRY_RUN=false
STATION_IDENTITY_RESET=""
STATION_IDENTITY_ONLY=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --confirm) CONFIRM=true; shift ;;
    --dry-run) DRY_RUN=true; shift ;;
    --station-identity)
      STATION_IDENTITY_ONLY=true
      CONFIRM=true  # standalone mode, no --confirm needed
      shift
      # Next arg is the optional profile name (if it doesn't start with --)
      if [[ $# -gt 0 && ! "$1" =~ ^-- ]]; then
        STATION_IDENTITY_RESET="$1"
        shift
      fi
      ;;
    --help|-h)
      echo "Usage: ./clean.sh [--confirm | --dry-run | --station-identity [profile]]"
      echo "  --confirm                Actually delete everything (required)"
      echo "  --dry-run                Show what would be deleted without doing anything"
      echo "  --station-identity       Reset default (dev) station identity"
      echo "  --station-identity prod  Reset a named profile's station identity"
      exit 0
      ;;
    *) err "Unknown flag: $1"; exit 1 ;;
  esac
done

if [[ "$CONFIRM" != true && "$DRY_RUN" != true ]]; then
  echo -e "${BOLD}${RED}This script will destroy your local dev environment.${NC}"
  echo ""
  echo "  It removes:"
  echo "    • PostgreSQL databases (teleop, teleop_test)"
  echo "    • MinIO docker volumes"
  echo "    • Generated .env files (.env, backend/.env, frontend/webapp/.env)"
  echo "    • Dev logs and PID files"
  echo ""
  echo "  Pass ${BOLD}--station-identity [profile]${NC} to ONLY reset a station identity:"
  echo "    ./clean.sh --station-identity production   Reset production station"
  echo "    ./clean.sh --station-identity              Reset default (dev) station"
  echo ""
  echo "  After cleaning, re-run:  bash scripts/dev/setup.sh --dev"
  echo ""
  echo -e "  Pass ${BOLD}--confirm${NC} to proceed, or ${BOLD}--dry-run${NC} to preview."
  exit 1
fi

run() {
  local label="$1"
  shift
  if [[ "$DRY_RUN" == true ]]; then
    info "[dry-run] $label"
  else
    "$@"
  fi
}

# ── Station identity reset ──────────────────────────────────────────────────
STATION_DATA_DIR="$HOME/.local/share/com.mateoclean.station"

reset_station_identity() {
  local profile="${1:-}"
  local identity_dir

  if [[ -n "$profile" ]]; then
    identity_dir="$STATION_DATA_DIR/profiles/$profile/identity"
    header "Resetting station identity (profile: $profile)"
  else
    identity_dir="$STATION_DATA_DIR/identity"
    header "Resetting station identity (default profile)"
  fi

  if [[ -f "$identity_dir/config.json" ]]; then
    local station_name
    station_name=$(grep -oP '"station_name"\s*:\s*"\K[^"]+' "$identity_dir/config.json" 2>/dev/null || echo "unknown")
    local station_id
    station_id=$(grep -oP '"station_id"\s*:\s*"\K[^"]+' "$identity_dir/config.json" 2>/dev/null || echo "unknown")
    info "Station: $station_name ($station_id)"
    run "Remove identity config" rm -f "$identity_dir/config.json"
    ok "Removed identity/config.json"
  else
    skip "identity/config.json"
  fi

  if [[ -f "$identity_dir/key.enc" ]]; then
    run "Remove encrypted key file" rm -f "$identity_dir/key.enc"
    ok "Removed identity/key.enc"
  else
    skip "identity/key.enc"
  fi

  # Clear keychain entries (both legacy and profile-scoped)
  if command -v secret-tool &>/dev/null; then
    if secret-tool lookup service com.mateoclean.teleop-station username station-signing-key &>/dev/null; then
      run "Remove legacy keychain entry" \
        secret-tool clear service com.mateoclean.teleop-station username station-signing-key 2>/dev/null || true
      ok "Cleared legacy keychain entry"
    fi
    # Profile-scoped entries use station-key-<hash> — clear any matching
    # We can't easily enumerate them, but clearing the legacy one is the main fix
  fi

  # Also remove auth session files (operator login tokens)
  local auth_dir
  if [[ -n "$profile" ]]; then
    auth_dir="$STATION_DATA_DIR/profiles/$profile/auth"
  else
    auth_dir="$STATION_DATA_DIR/auth"
  fi
  if [[ -d "$auth_dir" ]]; then
    run "Remove auth sessions" rm -rf "$auth_dir"
    ok "Removed auth/"
  else
    skip "auth/"
  fi

  echo ""
  ok "Station identity reset. Re-run the station to re-register."
}

# ── Handle standalone --station-identity mode ───────────────────────────────
if [[ "$STATION_IDENTITY_ONLY" == true ]]; then
  reset_station_identity "$STATION_IDENTITY_RESET"
  exit 0
fi

# ── DB config ────────────────────────────────────────────────────────────────
DB_USER="postgres"
DB_PASS="postgres"
DB_HOST="localhost"
DB_PORT="5432"
DB_NAME="teleop"
DB_TEST_NAME="teleop_test"

if [[ -f "$ROOT/backend/.env" ]]; then
  DB_URL=$(grep '^TELEOP_DATABASE_URL=' "$ROOT/backend/.env" | cut -d= -f2- || true)
  if [[ "$DB_URL" =~ ://([^:]+):([^@]+)@([^:]+):([0-9]+)/([a-zA-Z0-9_]+) ]]; then
    DB_USER="${BASH_REMATCH[1]}"
    DB_PASS="${BASH_REMATCH[2]}"
    DB_HOST="${BASH_REMATCH[3]}"
    DB_PORT="${BASH_REMATCH[4]}"
    DB_NAME="${BASH_REMATCH[5]}"
  fi
fi

pg_exec() {
  PGPASSWORD="$DB_PASS" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d postgres -qtAX -c "$1" 2>/dev/null
}

# ═════════════════════════════════════════════════════════════════════════════
# 1. STOP SERVICES
# ═════════════════════════════════════════════════════════════════════════════
header "1/6  Stopping services"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [[ -f "$SCRIPT_DIR/dev.sh" ]]; then
  run "Stop all services via dev.sh" bash "$SCRIPT_DIR/dev.sh" stop 2>/dev/null || true
  ok "Services stopped"
else
  warn "dev.sh not found — skipping service stop"
fi

# Also stop prod webapp if running
if [[ -f "$SCRIPT_DIR/prod.sh" ]]; then
  run "Stop prod webapp" bash "$SCRIPT_DIR/prod.sh" stop 2>/dev/null || true
fi

# ═════════════════════════════════════════════════════════════════════════════
# 2. DROP AND RECREATE DATABASES
# ═════════════════════════════════════════════════════════════════════════════
header "2/6  Resetting PostgreSQL databases"

if pg_isready -h "$DB_HOST" -p "$DB_PORT" -q 2>/dev/null; then
  for db in "$DB_NAME" "$DB_TEST_NAME"; do
    run "Terminate connections to $db" \
      pg_exec "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '${db}' AND pid <> pg_backend_pid();" > /dev/null 2>&1 || true
    run "DROP DATABASE $db" pg_exec "DROP DATABASE IF EXISTS ${db};"
    ok "Dropped '$db'"
  done
  for db in "$DB_NAME" "$DB_TEST_NAME"; do
    run "CREATE DATABASE $db" pg_exec "CREATE DATABASE ${db};"
    ok "Created '$db'"
  done
else
  warn "PostgreSQL not running — skipping database reset"
fi

# ═════════════════════════════════════════════════════════════════════════════
# 3. REMOVE MINIO VOLUMES
# ═════════════════════════════════════════════════════════════════════════════
header "3/6  Removing MinIO docker volumes"

MINIO_COMPOSE="$ROOT/docker-compose.minio.yml"
if [[ -f "$MINIO_COMPOSE" ]] && command -v docker &>/dev/null; then
  run "Stop MinIO and remove volumes" \
    docker compose -p teleop-dev -f "$MINIO_COMPOSE" down -v 2>/dev/null || true
  ok "MinIO container and volumes removed"
else
  skip "docker-compose.minio.yml or docker not available"
fi

# ═════════════════════════════════════════════════════════════════════════════
# 4. REMOVE GENERATED ENV FILES
# ═════════════════════════════════════════════════════════════════════════════
header "4/6  Removing generated environment files"

for envfile in "$ROOT/.env" "$ROOT/backend/.env" "$ROOT/frontend/webapp/.env"; do
  if [[ -f "$envfile" ]]; then
    run "Remove $envfile" rm -f "$envfile"
    ok "Removed $(realpath --relative-to="$ROOT" "$envfile" 2>/dev/null || echo "$envfile")"
  else
    skip "$(realpath --relative-to="$ROOT" "$envfile" 2>/dev/null || echo "$envfile")"
  fi
done

# Preserve .env.production — it's checked in
if [[ -f "$ROOT/frontend/webapp/.env.production" ]]; then
  ok "Kept frontend/webapp/.env.production (checked in)"
fi

# ═════════════════════════════════════════════════════════════════════════════
# 5. REMOVE DEV LOGS AND PID FILES
# ═════════════════════════════════════════════════════════════════════════════
header "5/6  Clearing dev logs and PID files"

for dir in "$ROOT/.dev-logs" "$ROOT/.dev-pids"; do
  if [[ -d "$dir" ]]; then
    run "Remove $(basename "$dir")/" rm -rf "$dir"
    ok "Removed $(basename "$dir")/"
  else
    skip "$(basename "$dir")/"
  fi
done

# ═════════════════════════════════════════════════════════════════════════════
# 6. RESET STATION IDENTITIES
# ═════════════════════════════════════════════════════════════════════════════
header "6/6  Resetting station identities"

# Reset default profile
reset_station_identity ""

# Reset any named profiles
if [[ -d "$STATION_DATA_DIR/profiles" ]]; then
  for profile_dir in "$STATION_DATA_DIR/profiles"/*/; do
    if [[ -d "$profile_dir" ]]; then
      profile_name=$(basename "$profile_dir")
      reset_station_identity "$profile_name"
    fi
  done
fi

# ═════════════════════════════════════════════════════════════════════════════
# DONE
# ═════════════════════════════════════════════════════════════════════════════
echo ""
if [[ "$DRY_RUN" == true ]]; then
  echo -e "${CYAN}${BOLD}Dry run complete — nothing was modified.${NC}"
else
  echo -e "${GREEN}${BOLD}Clean complete.${NC}"
fi
echo ""
echo -e "  To set up fresh:  ${CYAN}bash scripts/dev/setup.sh --dev${NC}"
echo ""
