#!/usr/bin/env bash
# Reset a Teleop Manager database: drop all tables and re-run migrations.
# Usage: bash scripts/util/db-reset.sh [DATABASE_URL]
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

# --- Resolve database URL ---

DEFAULT_URL="${TELEOP_DATABASE_URL:-postgresql://postgres:postgres@localhost:5432/teleop}"

if [[ -n "${1:-}" ]]; then
  DB_URL="$1"
else
  read -rp "Database URL [$DEFAULT_URL]: " input
  DB_URL="${input:-$DEFAULT_URL}"
fi

# Extract host/db for display (strip password)
DB_DISPLAY=$(echo "$DB_URL" | sed -E 's|://[^:]+:[^@]+@|://***:***@|')
echo -e "${CYAN}Target database:${NC} $DB_DISPLAY"

# --- Safety confirmation ---

echo -e "\n${YELLOW}WARNING: This will DROP ALL TABLES and re-run migrations.${NC}"
echo -e "${YELLOW}All data (users, stations, episodes, etc.) will be permanently deleted.${NC}\n"
read -rp "Type 'yes' to confirm: " CONFIRM

if [[ "$CONFIRM" != "yes" ]]; then
  echo -e "${RED}Aborted.${NC}"
  exit 1
fi

# --- Convert async URL to psql-compatible format ---
# 1. Strip asyncpg driver prefix
# 2. Replace ssl=require (asyncpg) with sslmode=require (libpq/psql)
SYNC_URL=$(echo "$DB_URL" | sed 's|postgresql+asyncpg://|postgresql://|; s|ssl=require|sslmode=require|g')

# --- Drop all tables ---

echo -e "\n${BOLD}Dropping all tables...${NC}"

# Use psql if available, otherwise fall back to python
if command -v psql &>/dev/null; then
  psql "$SYNC_URL" -c "
    DO \$\$
    DECLARE r RECORD;
    BEGIN
      -- Drop all tables
      FOR r IN (SELECT tablename FROM pg_tables WHERE schemaname = 'public') LOOP
        EXECUTE 'DROP TABLE IF EXISTS public.' || quote_ident(r.tablename) || ' CASCADE';
      END LOOP;
      -- Drop all custom enum types
      FOR r IN (SELECT typname FROM pg_type t JOIN pg_namespace n ON t.typnamespace = n.oid WHERE n.nspname = 'public' AND t.typtype = 'e') LOOP
        EXECUTE 'DROP TYPE IF EXISTS public.' || quote_ident(r.typname) || ' CASCADE';
      END LOOP;
    END \$\$;
  " 2>&1
else
  python3 -c "
import psycopg2
conn = psycopg2.connect('$SYNC_URL')
conn.autocommit = True
cur = conn.cursor()
cur.execute(\"\"\"
  DO \$\$
  DECLARE r RECORD;
  BEGIN
    FOR r IN (SELECT tablename FROM pg_tables WHERE schemaname = 'public') LOOP
      EXECUTE 'DROP TABLE IF EXISTS public.' || quote_ident(r.tablename) || ' CASCADE';
    END LOOP;
    FOR r IN (SELECT typname FROM pg_type t JOIN pg_namespace n ON t.typnamespace = n.oid WHERE n.nspname = 'public' AND t.typtype = 'e') LOOP
      EXECUTE 'DROP TYPE IF EXISTS public.' || quote_ident(r.typname) || ' CASCADE';
    END LOOP;
  END \$\$;
\"\"\")
cur.close()
conn.close()
" 2>&1
fi

if [[ $? -ne 0 ]]; then
  echo -e "${RED}Failed to drop tables.${NC}"
  exit 1
fi

echo -e "${GREEN}All tables dropped.${NC}"

# --- Re-run migrations ---

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$SCRIPT_DIR/../backend"

if [[ -f "$BACKEND_DIR/alembic.ini" || -f "$BACKEND_DIR/api/alembic.ini" ]]; then
  echo -e "\n${BOLD}Running migrations...${NC}"

  # Alembic needs the async URL in the env
  export TELEOP_DATABASE_URL="$DB_URL"
  export PYTHONPATH="$BACKEND_DIR"

  ALEMBIC_INI="$BACKEND_DIR/api/alembic.ini"
  if [[ ! -f "$ALEMBIC_INI" ]]; then
    ALEMBIC_INI="$BACKEND_DIR/alembic.ini"
  fi

  (cd "$BACKEND_DIR" && uv run alembic -c "$ALEMBIC_INI" upgrade head)

  if [[ $? -eq 0 ]]; then
    echo -e "${GREEN}Migrations applied successfully.${NC}"
  else
    echo -e "${RED}Migration failed. Database has no tables — re-run migrations manually.${NC}"
    exit 1
  fi
else
  echo -e "${YELLOW}No alembic.ini found — skipping migrations. Run them manually.${NC}"
fi

echo -e "\n${GREEN}Database reset complete.${NC}"
echo -e "\n${BOLD}Next steps:${NC}"
echo -e "  ${YELLOW}1.${NC} Restart the API service (Railway redeploy / docker restart)"
echo -e "     The running server has stale prepared statement caches that will"
echo -e "     cause the first request to fail after a schema reset."
echo -e "  ${YELLOW}2.${NC} Run ${CYAN}bash scripts/util/bootstrap.sh${NC} to create the first admin user."
