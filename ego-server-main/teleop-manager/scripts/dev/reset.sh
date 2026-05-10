#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# reset.sh — Reset teleop-manager to a clean base state.
#
# What it does:
#   1. Stops all running services (API, Station, Dora, MinIO)
#   2. Drops and recreates the PostgreSQL databases
#   3. Wipes MinIO storage (docker volume)
#   4. Removes local recordings (dora datasets, station recordings)
#   5. Clears station auth & identity (session, keys, keychain)
#   6. Removes station local SQLite queue database & caches
#   7. Clears dev logs and PID files
#   8. Re-runs database migrations
#
# Usage:
#   ./reset.sh           Interactive — prompts before destructive actions
#   ./reset.sh --force   Skip all prompts
#   ./reset.sh --dry-run Show what would be deleted without doing anything
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

# ── Colours ──────────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'
BOLD='\033[1m'; DIM='\033[2m'; NC='\033[0m'

ok()     { echo -e "  ${GREEN}✔${NC} $*"; }
warn()   { echo -e "  ${YELLOW}⚠${NC} $*"; }
fail()   { echo -e "  ${RED}✖${NC} $*"; }
info()   { echo -e "  ${CYAN}→${NC} $*"; }
header() { echo -e "\n${BOLD}── $* ──${NC}"; }
skip()   { echo -e "  ${DIM}· $* (not found, skipping)${NC}"; }

# ── Parse flags ──────────────────────────────────────────────────────────────
FORCE=false
DRY_RUN=false
for arg in "$@"; do
    case "$arg" in
        --force)   FORCE=true ;;
        --dry-run) DRY_RUN=true ;;
        --help|-h)
            echo "Usage: ./reset.sh [--force] [--dry-run]"
            echo "  --force    Skip confirmation prompts"
            echo "  --dry-run  Show what would be deleted without doing anything"
            exit 0 ;;
        *) fail "Unknown flag: $arg"; exit 1 ;;
    esac
done

# ── Confirmation ─────────────────────────────────────────────────────────────
echo -e "${BOLD}${RED}⚠  TELEOP MANAGER — FULL RESET${NC}"
echo ""
echo "  This will destroy:"
echo "    • PostgreSQL databases (teleop, teleop_test)"
echo "    • MinIO storage (all uploaded episodes)"
echo "    • Local recordings (recordings/, /tmp/teleop_test_datasets, backend/products/station/dora/datasets, frontend/station app data)"
echo "    • Station auth session, identity config, and signing keys (keychain + file)"
echo "    • Station upload queue (local SQLite) and WebKit caches"
echo "    • Dev logs and PID files"
echo ""

if [[ "$DRY_RUN" == true ]]; then
    echo -e "  ${CYAN}DRY RUN — nothing will be modified.${NC}"
    echo ""
fi

if [[ "$FORCE" != true && "$DRY_RUN" != true ]]; then
    read -rp "  Type 'reset' to confirm: " confirm
    if [[ "$confirm" != "reset" ]]; then
        echo ""
        info "Aborted."
        exit 0
    fi
    echo ""
fi

run() {
    if [[ "$DRY_RUN" == true ]]; then
        info "[dry-run] $1"
        return 0
    fi
    # Safety: all commands are hardcoded within this script, never from user input.
    eval "$2"
}

# ── DB config ────────────────────────────────────────────────────────────────
DB_USER="postgres"
DB_PASS="postgres"
DB_HOST="localhost"
DB_PORT="5432"
DB_NAME="teleop"
DB_TEST_NAME="teleop_test"

# Override from .env if available
API_ENV="$ROOT/backend/.env"
if [[ -f "$API_ENV" ]]; then
    DB_URL=$(grep '^TELEOP_DATABASE_URL=' "$API_ENV" | cut -d= -f2- || true)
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
header "1/8  Stopping services"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [[ -f "$SCRIPT_DIR/dev.sh" ]]; then
    run "Stop all services via dev.sh" "bash '$SCRIPT_DIR/dev.sh' stop 2>/dev/null || true"
    ok "Services stopped"
else
    # Manual stop fallback
    for pidfile in "$ROOT"/.dev-pids/*.pid; do
        [[ -f "$pidfile" ]] || continue
        pid=$(cat "$pidfile")
        if kill -0 "$pid" 2>/dev/null; then
            run "Kill PID $pid" "kill '$pid' 2>/dev/null || true"
        fi
    done
    ok "Processes stopped"
fi

# ═════════════════════════════════════════════════════════════════════════════
# 2. RESET POSTGRESQL
# ═════════════════════════════════════════════════════════════════════════════
header "2/8  Resetting PostgreSQL databases"

if pg_isready -h "$DB_HOST" -p "$DB_PORT" -q 2>/dev/null; then
    for db in "$DB_NAME" "$DB_TEST_NAME"; do
        # Terminate active connections before dropping
        run "Terminate connections to $db" \
            "pg_exec \"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '${db}' AND pid <> pg_backend_pid();\" > /dev/null || true"
        run "DROP DATABASE $db" "pg_exec 'DROP DATABASE IF EXISTS ${db};' || true"
        ok "Dropped '$db'"
    done
    for db in "$DB_NAME" "$DB_TEST_NAME"; do
        run "CREATE DATABASE $db" "pg_exec 'CREATE DATABASE ${db};'"
        ok "Created '$db'"
    done
else
    warn "PostgreSQL not running — skipping database reset"
    warn "Start PostgreSQL and re-run, or reset manually"
fi

# ═════════════════════════════════════════════════════════════════════════════
# 3. WIPE MINIO STORAGE
# ═════════════════════════════════════════════════════════════════════════════
header "3/8  Wiping MinIO storage"

MINIO_COMPOSE="$ROOT/docker-compose.minio.yml"
if [[ -f "$MINIO_COMPOSE" ]] && command -v docker &>/dev/null; then
    run "Stop MinIO and remove volume" \
        "docker compose -p teleop-dev -f '$MINIO_COMPOSE' down -v 2>/dev/null || true"
    ok "MinIO container and volume removed"
else
    skip "docker-compose.minio.yml or docker not available"
fi

# ── Station app data dir (Tauri app_data_dir on Linux) ───────────────────────
STATION_DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/com.mateoclean.station"

# ═════════════════════════════════════════════════════════════════════════════
# 4. REMOVE LOCAL RECORDINGS
# ═════════════════════════════════════════════════════════════════════════════
header "4/8  Removing local recordings"

# Test datasets (dora test dataflow)
if [[ -d /tmp/teleop_test_datasets ]]; then
    run "Remove /tmp/teleop_test_datasets" "rm -rf /tmp/teleop_test_datasets"
    ok "Removed /tmp/teleop_test_datasets"
else
    skip "/tmp/teleop_test_datasets"
fi

# Production datasets (dora production dataflow — relative to backend/products/station/dora/)
if [[ -d "$ROOT/backend/products/station/dora/datasets" ]]; then
    run "Remove backend/products/station/dora/datasets" "rm -rf '$ROOT/backend/products/station/dora/datasets'"
    ok "Removed backend/products/station/dora/datasets"
else
    skip "backend/products/station/dora/datasets"
fi

# Datasets at project root (in case dora was run from root)
if [[ -d "$ROOT/datasets" ]]; then
    run "Remove datasets/" "rm -rf '$ROOT/datasets'"
    ok "Removed datasets/"
else
    skip "datasets/"
fi

# Recordings at project root (frontend/station/recorder output)
if [[ -d "$ROOT/recordings" ]]; then
    run "Remove recordings/" "rm -rf '$ROOT/recordings'"
    ok "Removed recordings/"
else
    skip "recordings/"
fi

# Station app recordings (Tauri app data)
if [[ -d "$STATION_DATA_DIR/recordings" ]]; then
    run "Remove station recordings" "rm -rf '$STATION_DATA_DIR/recordings'"
    ok "Removed $STATION_DATA_DIR/recordings"
else
    skip "station recordings ($STATION_DATA_DIR/recordings)"
fi

# ═════════════════════════════════════════════════════════════════════════════
# 5. CLEAR STATION AUTH & IDENTITY
# ═════════════════════════════════════════════════════════════════════════════
header "5/8  Clearing station auth & identity"

# Auth session (refresh token, operator info)
if [[ -d "$STATION_DATA_DIR/auth" ]]; then
    run "Remove station auth session" "rm -rf '$STATION_DATA_DIR/auth'"
    ok "Removed auth session ($STATION_DATA_DIR/auth/)"
else
    skip "station auth session"
fi

# Identity config (station_id, fingerprint, public key)
if [[ -d "$STATION_DATA_DIR/identity" ]]; then
    run "Remove station identity config" "rm -rf '$STATION_DATA_DIR/identity'"
    ok "Removed identity config ($STATION_DATA_DIR/identity/)"
else
    skip "station identity config"
fi

# OS keychain entry (Ed25519 signing key)
# Service: com.mateoclean.teleop-station  User: station-signing-key
if command -v secret-tool &>/dev/null; then
    run "Remove signing key from OS keychain" \
        "secret-tool clear service com.mateoclean.teleop-station username station-signing-key 2>/dev/null || true"
    ok "Cleared OS keychain entry"
elif command -v keyctl &>/dev/null; then
    warn "secret-tool not found — if signing key is in keyring, remove manually"
else
    info "No keychain CLI found — signing key may persist in OS keychain"
    info "Install secret-tool (libsecret-tools) to auto-clear, or remove via Seahorse/KWallet"
fi

# ═════════════════════════════════════════════════════════════════════════════
# 6. REMOVE STATION LOCAL DATABASE & CACHES
# ═════════════════════════════════════════════════════════════════════════════
header "6/8  Removing station local database & caches"

QUEUE_DB="$STATION_DATA_DIR/teleop_queue.db"
if [[ -f "$QUEUE_DB" ]]; then
    run "Remove teleop_queue.db" "rm -f '$QUEUE_DB'"
    ok "Removed $QUEUE_DB"
else
    skip "teleop_queue.db"
fi

# SQLite WAL/SHM files
for ext in "-wal" "-shm"; do
    if [[ -f "${QUEUE_DB}${ext}" ]]; then
        run "Remove teleop_queue.db${ext}" "rm -f '${QUEUE_DB}${ext}'"
    fi
done

# WebKit / browser caches left by Tauri webview
for cache_dir in "CacheStorage" "WebKitCache" "localstorage" "storage" "mediakeys"; do
    if [[ -d "$STATION_DATA_DIR/$cache_dir" ]]; then
        run "Remove station $cache_dir" "rm -rf '$STATION_DATA_DIR/$cache_dir'"
        ok "Removed $cache_dir/"
    fi
done

# HSTS database
if [[ -f "$STATION_DATA_DIR/hsts-storage.sqlite" ]]; then
    run "Remove hsts-storage.sqlite" "rm -f '$STATION_DATA_DIR/hsts-storage.sqlite'"
    ok "Removed hsts-storage.sqlite"
fi

# ═════════════════════════════════════════════════════════════════════════════
# 7. CLEAR DEV LOGS & PIDS
# ═════════════════════════════════════════════════════════════════════════════
header "7/8  Clearing dev logs and PID files"

if [[ -d "$ROOT/.dev-logs" ]]; then
    run "Remove .dev-logs/" "rm -rf '$ROOT/.dev-logs'"
    ok "Removed .dev-logs/"
else
    skip ".dev-logs/"
fi

if [[ -d "$ROOT/.dev-pids" ]]; then
    run "Remove .dev-pids/" "rm -rf '$ROOT/.dev-pids'"
    ok "Removed .dev-pids/"
else
    skip ".dev-pids/"
fi

# ═════════════════════════════════════════════════════════════════════════════
# 8. RE-RUN MIGRATIONS
# ═════════════════════════════════════════════════════════════════════════════
header "8/8  Re-running database migrations"

if [[ "$DRY_RUN" == true ]]; then
    info "[dry-run] Would run: alembic upgrade head"
else
    if pg_isready -h "$DB_HOST" -p "$DB_PORT" -q 2>/dev/null && command -v uv &>/dev/null; then
        export PYTHONPATH="${ROOT}/backend${PYTHONPATH:+:$PYTHONPATH}"
        cd "$ROOT/backend"
        uv run --project "$ROOT/backend" alembic -c "$ROOT/backend/alembic.ini" upgrade head 2>&1
        ok "Migrations applied — clean schema ready"
    else
        warn "Skipping migrations (PostgreSQL or uv not available)"
        warn "Run manually: cd $ROOT/backend && PYTHONPATH=$ROOT/backend uv run --project $ROOT/backend alembic -c $ROOT/backend/alembic.ini upgrade head"
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# DONE
# ═════════════════════════════════════════════════════════════════════════════
echo ""
echo -e "${GREEN}${BOLD}Reset complete.${NC}"
echo ""
echo -e "  To start fresh:  ${CYAN}./dev.sh${NC}"
echo ""
