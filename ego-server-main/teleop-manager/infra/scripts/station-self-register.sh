#!/usr/bin/env bash
set -euo pipefail

# Self-register a station PC in the Ansible inventory and push to GitHub.
#
# Run this ON the station PC itself. Prompts for a site code, auto-detects
# the next station number, adds it to inventory/production.yml, commits,
# and pushes.
#
# Naming convention: station-<site>-<NN>  (e.g. station-sf-01)
#
# Usage:
#   ./station-self-register.sh          # interactive prompt
#   ./station-self-register.sh sf       # skip prompt, use "sf" as site
#
# Requires: git with SSH access to the repo, Python 3.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(git -C "$SCRIPT_DIR" rev-parse --show-toplevel)"
INVENTORY="${REPO_DIR}/teleop-manager/infra/inventory/production.yml"

# --- Ensure SSH server is running (required for Ansible provisioning) ---
if ! systemctl is-active --quiet ssh 2>/dev/null && ! systemctl is-active --quiet sshd 2>/dev/null; then
  echo "SSH server not running. Installing and enabling..."
  sudo apt-get install -y openssh-server
  sudo systemctl enable --now ssh
  echo "SSH server started."
fi

# --- Ensure current user has passwordless sudo (required for Ansible bootstrap) ---
CURRENT_USER="$(whoami)"
if [ ! -f "/etc/sudoers.d/${CURRENT_USER}" ]; then
  echo "Setting up passwordless sudo for ${CURRENT_USER}..."
  sudo usermod -aG sudo "${CURRENT_USER}"
  echo "${CURRENT_USER} ALL=(ALL) NOPASSWD:ALL" | sudo tee "/etc/sudoers.d/${CURRENT_USER}" >/dev/null
  sudo chmod 440 "/etc/sudoers.d/${CURRENT_USER}"
  echo "Passwordless sudo configured for ${CURRENT_USER}."
fi

# --- Prompt for site code ---
if [ $# -ge 1 ]; then
  SITE="$1"
else
  echo "Enter a short site code (e.g. rw for Rwanda, yl for Yale):"
  read -rp "> " SITE
fi

SITE=$(echo "$SITE" | tr '[:upper:]' '[:lower:]')

if [[ ! "$SITE" =~ ^[a-z][a-z0-9]{0,9}$ ]]; then
  echo "Error: Site code must be 1-10 lowercase alphanumeric characters."
  exit 1
fi

# --- Pull latest (before computing next number) ---
echo "Pulling latest..."
git -C "$REPO_DIR" pull --ff-only origin main

# --- Ensure PyYAML is available ---
python3 -c "import yaml" 2>/dev/null || {
  echo "Installing PyYAML..."
  pip3 install --user --quiet pyyaml 2>/dev/null || sudo pip3 install --quiet pyyaml
}

# --- Auto-detect next station number for this site ---
NEXT_NUM=$(python3 - "$INVENTORY" "$SITE" <<'PYEOF'
import yaml, sys, re

inventory_file, site = sys.argv[1], sys.argv[2]

with open(inventory_file) as f:
    data = yaml.safe_load(f)

hosts = data.get("all", {}).get("children", {}).get("station", {}).get("hosts") or {}
pattern = re.compile(rf"^station-{re.escape(site)}-(\d+)$")

numbers = [int(m.group(1)) for h in hosts if (m := pattern.match(h))]
print(max(numbers) + 1 if numbers else 1)
PYEOF
)

HOSTNAME="station-${SITE}-$(printf '%02d' "$NEXT_NUM")"

# --- Detect LAN IP ---
IP=$(ip -4 route get 1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if ($i=="src") print $(i+1); exit}')
if [ -z "$IP" ]; then
  IP=$(hostname -I 2>/dev/null | awk '{print $1}')
fi
if [ -z "$IP" ]; then
  echo "Error: Could not detect LAN IP."
  exit 1
fi

echo ""
echo "Registering station:"
echo "  Hostname: ${HOSTNAME}"
echo "  IP:       ${IP}"
echo ""

# --- Add to inventory ---
python3 - "$INVENTORY" "$HOSTNAME" "$IP" <<'PYEOF'
import yaml, sys

inventory_file, hostname, ip = sys.argv[1], sys.argv[2], sys.argv[3]

with open(inventory_file) as f:
    data = yaml.safe_load(f)

hosts = data["all"]["children"]["station"].get("hosts") or {}

if hostname in hosts:
    existing_ip = hosts[hostname].get("ansible_host", "")
    if existing_ip == ip:
        print(f"Already registered: {hostname} ({ip})")
        sys.exit(0)
    print(f"Updating IP: {existing_ip} -> {ip}")

hosts[hostname] = {"ansible_host": ip}
data["all"]["children"]["station"]["hosts"] = hosts

with open(inventory_file, "w") as f:
    yaml.dump(data, f, default_flow_style=False, sort_keys=False, explicit_start=True)

print(f"Registered {hostname} ({ip})")
PYEOF

# --- Commit and push ---
cd "$REPO_DIR"
git add "$INVENTORY"
if git diff --cached --quiet; then
  echo "No changes to commit."
else
  git commit -m "inventory: register station ${HOSTNAME} (${IP})"
  git push origin main
  echo "Pushed to GitHub."
fi

echo ""
echo "Done. Now run from the control machine:"
echo "  cd infra && ./scripts/station-provision.sh ${HOSTNAME}"
