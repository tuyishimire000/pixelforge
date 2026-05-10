#!/usr/bin/env bash
# Bootstrap the first admin user on a fresh deployment.
# Usage: bash scripts/bootstrap.sh [API_URL]
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

# --- Resolve API URL ---

DEFAULT_URL="${TELEOP_API_URL:-http://localhost:8000}"

if [[ -n "${1:-}" ]]; then
  API_URL="$1"
else
  read -rp "API URL [$DEFAULT_URL]: " input
  API_URL="${input:-$DEFAULT_URL}"
fi

# Strip trailing slash
API_URL="${API_URL%/}"
ENDPOINT="$API_URL/api/v1/auth/bootstrap"

echo -e "${CYAN}Using API:${NC} $API_URL"

# --- Collect credentials ---

read -rp "Admin email: " EMAIL
read -rp "Display name: " DISPLAY_NAME
read -srp "Password (min 8 chars): " PASSWORD
echo
read -srp "Confirm password: " PASSWORD_CONFIRM
echo

if [[ "$PASSWORD" != "$PASSWORD_CONFIRM" ]]; then
  echo -e "${RED}Passwords do not match.${NC}"
  exit 1
fi

if [[ ${#PASSWORD} -lt 8 ]]; then
  echo -e "${RED}Password must be at least 8 characters.${NC}"
  exit 1
fi

# --- Call bootstrap endpoint ---

echo -e "\n${BOLD}Creating admin user...${NC}"

HTTP_RESPONSE=$(curl -s -w "\n%{http_code}" -X POST "$ENDPOINT" \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"$EMAIL\",\"display_name\":\"$DISPLAY_NAME\",\"password\":\"$PASSWORD\"}")

HTTP_BODY=$(echo "$HTTP_RESPONSE" | sed '$d')
HTTP_CODE=$(echo "$HTTP_RESPONSE" | tail -1)

if [[ "$HTTP_CODE" == "201" ]]; then
  echo -e "${GREEN}Admin user created successfully.${NC}"
  echo -e "\nTokens:"
  echo "$HTTP_BODY" | python3 -m json.tool 2>/dev/null || echo "$HTTP_BODY"
elif [[ "$HTTP_CODE" == "403" ]]; then
  echo -e "${RED}Bootstrap unavailable — users already exist.${NC}"
  echo "Use the login endpoint or invitation flow instead."
  exit 1
else
  echo -e "${RED}Bootstrap failed (HTTP $HTTP_CODE):${NC}"
  echo "$HTTP_BODY" | python3 -m json.tool 2>/dev/null || echo "$HTTP_BODY"
  exit 1
fi
