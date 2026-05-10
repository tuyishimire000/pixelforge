#!/usr/bin/env bash
# Detect available CAN interfaces and print their status.
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
BOLD='\033[1m'
NC='\033[0m'

if ! command -v ip &>/dev/null; then
  echo -e "${RED}ip command not found${NC}" >&2
  exit 1
fi

interfaces=$(ip -brief link show type can 2>/dev/null || true)

if [[ -z "$interfaces" ]]; then
  echo "No CAN interfaces found."
  exit 0
fi

echo -e "${BOLD}CAN interfaces:${NC}"
while read -r name state rest; do
  if [[ "$state" == "UP" ]]; then
    bitrate=$(ip -details link show "$name" 2>/dev/null | grep -oP 'bitrate \K[0-9]+' || echo "unknown")
    echo -e "  ${GREEN}$name${NC}  UP  bitrate ${bitrate}"
  else
    echo -e "  ${RED}$name${NC}  $state"
  fi
done <<< "$interfaces"
