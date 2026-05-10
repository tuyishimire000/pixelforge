#!/usr/bin/env bash
set -euo pipefail

# Generate random credentials for a new host and encrypt with ansible-vault.
#
# Usage:
#   ./scripts/init-credentials.sh <hostname>
#
# Creates inventory/host_vars/<hostname>/vault.yml with all required secrets,
# then encrypts it with ansible-vault.

if [ $# -lt 1 ]; then
  echo "Usage: $0 <hostname>"
  echo "Example: $0 facility-sf"
  exit 1
fi

TARGET_HOST="$1"

if [[ ! "$TARGET_HOST" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]]; then
  echo "Error: Invalid hostname '${TARGET_HOST}'. Use only alphanumeric, dash, dot, underscore."
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
INFRA_DIR="$(dirname "$SCRIPT_DIR")"
HOST_VARS_DIR="${INFRA_DIR}/inventory/host_vars/${TARGET_HOST}"

if [ -f "${HOST_VARS_DIR}/vault.yml" ]; then
  echo "Error: ${HOST_VARS_DIR}/vault.yml already exists."
  echo "Delete it first if you want to regenerate credentials."
  exit 1
fi

# Generate random credentials
MINIO_ROOT_USER="admin-$(openssl rand -hex 4)"
MINIO_ROOT_PASSWORD="$(openssl rand -base64 32 | tr -d '=/+')"
MINIO_SVC_ACCESS_KEY="svc-$(openssl rand -hex 8)"
MINIO_SVC_SECRET_KEY="$(openssl rand -base64 32 | tr -d '=/+')"
FACILITY_ID="facility-$(openssl rand -hex 4)"
FACILITY_ADMIN_TOKEN="$(openssl rand -hex 32)"

mkdir -p "${HOST_VARS_DIR}"

cat > "${HOST_VARS_DIR}/vault.yml" <<EOF
---
minio_root_user: "${MINIO_ROOT_USER}"
minio_root_password: "${MINIO_ROOT_PASSWORD}"
minio_svc_access_key: "${MINIO_SVC_ACCESS_KEY}"
minio_svc_secret_key: "${MINIO_SVC_SECRET_KEY}"
facility_id: "${FACILITY_ID}"
facility_admin_token: "${FACILITY_ADMIN_TOKEN}"
EOF

echo "Generated credentials for ${TARGET_HOST}:"
echo "  MINIO_ROOT_USER:     ${MINIO_ROOT_USER}"
echo "  MINIO_SVC_ACCESS_KEY: ${MINIO_SVC_ACCESS_KEY}"
echo "  FACILITY_ID:          ${FACILITY_ID}"
echo ""
echo "Encrypting vault file..."

if [ ! -f "${INFRA_DIR}/.vault_pass" ]; then
  echo "Error: ${INFRA_DIR}/.vault_pass not found."
  echo "Create it with: echo 'your-vault-password' > ${INFRA_DIR}/.vault_pass && chmod 600 ${INFRA_DIR}/.vault_pass"
  exit 1
fi

cd "${INFRA_DIR}"
ansible-vault encrypt "${HOST_VARS_DIR}/vault.yml"

echo ""
echo "Done. Credentials saved to: ${HOST_VARS_DIR}/vault.yml (encrypted)"
echo "Add ${TARGET_HOST} to inventory/production.yml to use."
