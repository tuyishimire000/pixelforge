#!/usr/bin/env bash
set -euo pipefail

# Bootstrap a registered ego device from the control machine.
#
# Run this AFTER ego-self-register.sh has been run on the device.
# Sets up the 'verlet' user, SSH keys, and runs Ansible provisioning.
#
# Flow:
#   1. On the ego device:  ./ego-self-register.sh rw
#   2. On control machine: ./ego-bootstrap.sh ego-rw-01
#
# What it does:
#   1. Looks up the device IP from inventory
#   2. SSHs in as your current user (password auth ok)
#   3. Creates 'verlet' user with passwordless sudo
#   4. Copies your SSH key to 'verlet'
#   5. Runs the full Ansible provision playbook
#
# Prerequisites:
#   - Device has run ego-self-register.sh (host exists in inventory)
#   - You can SSH to the device as some user (password or key)
#   - ansible and ansible-vault installed on this machine

if [ $# -lt 1 ]; then
  echo "Usage: $0 <hostname>"
  echo ""
  echo "Example:"
  echo "  $0 ego-rw-01"
  exit 1
fi

TARGET_HOST="$1"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
INFRA_DIR="$(dirname "$SCRIPT_DIR")"
REPO_ROOT="$(git -C "$INFRA_DIR" rev-parse --show-toplevel)"
INVENTORY="${INFRA_DIR}/inventory/production.yml"
ANSIBLE_USER="verlet"

# --- Pull latest ---
echo "Pulling latest inventory..."
git -C "$REPO_ROOT" pull --ff-only origin main

# --- Look up IP from inventory ---
DEVICE_IP=$(python3 - "$INVENTORY" "$TARGET_HOST" <<'PYEOF'
import yaml, sys

inventory_file, hostname = sys.argv[1], sys.argv[2]

with open(inventory_file) as f:
    data = yaml.safe_load(f)

hosts = data.get("all", {}).get("children", {}).get("ego", {}).get("hosts") or {}
if hostname not in hosts:
    print(f"Error: {hostname} not found in inventory.", file=sys.stderr)
    print(f"Run ego-self-register.sh on the device first.", file=sys.stderr)
    sys.exit(1)

print(hosts[hostname]["ansible_host"])
PYEOF
)

echo "Found ${TARGET_HOST} at ${DEVICE_IP}"

# --- Determine SSH user for initial connection ---
echo ""
echo "What user can you SSH into ${DEVICE_IP} as right now?"
read -rp "Username [$(whoami)]: " INITIAL_USER
INITIAL_USER="${INITIAL_USER:-$(whoami)}"

# --- Test SSH connectivity ---
echo ""
echo "Testing SSH to ${INITIAL_USER}@${DEVICE_IP}..."
if ssh -o ConnectTimeout=5 -o BatchMode=yes "${INITIAL_USER}@${DEVICE_IP}" "echo ok" &>/dev/null; then
  echo "Key-based SSH works."
else
  echo "Key-based SSH failed. You'll be prompted for ${INITIAL_USER}'s password."
  echo ""
fi

# --- Read SSH public key before connecting ---
PUBKEY=$(cat ~/.ssh/id_ed25519.pub 2>/dev/null || cat ~/.ssh/id_rsa.pub 2>/dev/null) || {
  echo "Error: No SSH public key found (~/.ssh/id_ed25519.pub or ~/.ssh/id_rsa.pub)."
  echo "Run: ssh-keygen -t ed25519"
  exit 1
}

# --- Create verlet user, set up sudo and SSH key in a single connection ---
echo "Setting up '${ANSIBLE_USER}' user (create, sudo, SSH key)..."
ssh -o StrictHostKeyChecking=accept-new "${INITIAL_USER}@${DEVICE_IP}" bash -s <<REMOTE
set -euo pipefail

# Create user if needed
if id ${ANSIBLE_USER} &>/dev/null; then
  echo "${ANSIBLE_USER} already exists."
else
  sudo useradd -m -s /bin/bash -G sudo ${ANSIBLE_USER}
  echo "${ANSIBLE_USER} user created."
fi

# Passwordless sudo
echo '${ANSIBLE_USER} ALL=(ALL) NOPASSWD:ALL' | sudo tee /etc/sudoers.d/${ANSIBLE_USER} >/dev/null
sudo chmod 440 /etc/sudoers.d/${ANSIBLE_USER}
echo "Passwordless sudo configured."

# Set desktop login password
echo '${ANSIBLE_USER}:${ANSIBLE_USER}2026' | sudo chpasswd
echo "Desktop password set."

# SSH key
sudo mkdir -p /home/${ANSIBLE_USER}/.ssh
echo '${PUBKEY}' | sudo tee -a /home/${ANSIBLE_USER}/.ssh/authorized_keys >/dev/null
sudo sort -u -o /home/${ANSIBLE_USER}/.ssh/authorized_keys /home/${ANSIBLE_USER}/.ssh/authorized_keys
sudo chmod 700 /home/${ANSIBLE_USER}/.ssh
sudo chmod 600 /home/${ANSIBLE_USER}/.ssh/authorized_keys
sudo chown -R ${ANSIBLE_USER}:${ANSIBLE_USER} /home/${ANSIBLE_USER}/.ssh
echo "SSH key installed."
REMOTE

# --- Verify SSH as verlet ---
echo "Verifying SSH as '${ANSIBLE_USER}'..."
if ! ssh -o ConnectTimeout=5 -o BatchMode=yes "${ANSIBLE_USER}@${DEVICE_IP}" "echo ok" &>/dev/null; then
  echo "Error: Cannot SSH as ${ANSIBLE_USER}@${DEVICE_IP} after key setup."
  exit 1
fi
echo "SSH verified."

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

# --- Run the provision playbook ---
echo ""
echo "Provisioning ${TARGET_HOST}..."
cd "$INFRA_DIR"
ansible-playbook playbooks/ego.yml --limit "${TARGET_HOST}" -v

echo ""
echo "Done. Ego device ${TARGET_HOST} is fully bootstrapped and provisioned."
