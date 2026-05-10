#!/usr/bin/env bash
set -euo pipefail

# Provision a registered station PC via Ansible.
#
# Run this from the control machine (where infra/ lives).
# Pulls latest inventory, generates credentials if needed, and runs the
# station playbook.
#
# Usage:
#   ./station-provision.sh <hostname>
#
# Prerequisites:
#   - Station has already run station-self-register.sh (host exists in inventory)
#   - SSH access to the station from this machine
#   - ansible and ansible-vault installed

if [ $# -lt 1 ]; then
  echo "Usage: $0 <hostname>"
  echo "Example: $0 station-sf-01"
  exit 1
fi

TARGET_HOST="$1"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
INFRA_DIR="$(dirname "$SCRIPT_DIR")"
REPO_ROOT="$(git -C "$INFRA_DIR" rev-parse --show-toplevel)"
INVENTORY="${INFRA_DIR}/inventory/production.yml"

# --- Pull latest (station may have just registered) ---
echo "Pulling latest inventory..."
git -C "$REPO_ROOT" pull --ff-only origin main

# --- Verify host exists in inventory ---
if ! grep -q "^[[:space:]]*${TARGET_HOST}:" "$INVENTORY"; then
  echo "Error: ${TARGET_HOST} not found in inventory."
  echo "Run station-self-register.sh on the station first."
  exit 1
fi
echo "Found ${TARGET_HOST} in inventory."

# --- Ensure .vault_pass exists ---
if [ ! -f "${INFRA_DIR}/.vault_pass" ]; then
  echo ""
  echo "Vault password required for credential encryption."
  read -rsp "Enter vault password: " VAULT_PASS
  echo ""
  echo "$VAULT_PASS" > "${INFRA_DIR}/.vault_pass"
  chmod 600 "${INFRA_DIR}/.vault_pass"
  echo "Saved to ${INFRA_DIR}/.vault_pass"
fi

# --- Generate credentials if needed ---
HOST_VARS_DIR="${INFRA_DIR}/inventory/host_vars/${TARGET_HOST}"
if [ ! -f "${HOST_VARS_DIR}/vault.yml" ]; then
  echo ""
  echo "Generating credentials for ${TARGET_HOST}..."
  "${SCRIPT_DIR}/init-credentials.sh" "${TARGET_HOST}"
else
  echo "Credentials already exist for ${TARGET_HOST}."
fi

# --- Run the station playbook ---
echo ""
echo "Provisioning ${TARGET_HOST}..."
cd "$INFRA_DIR"
ansible-playbook playbooks/station.yml --limit "${TARGET_HOST}" -v

echo ""
echo "Done. Station ${TARGET_HOST} is provisioned."
