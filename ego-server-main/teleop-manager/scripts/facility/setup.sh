#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# facility-setup.sh — Production facility setup & management
#
# Sets up and manages the facility data plane: MinIO (object storage) +
# Facility API (station provisioning) + Tailscale (VPN to cloud) +
# nginx (proxy restricting services to LAN/Tailscale).
#
# In production, the API and webapp run on Railway — NOT on the facility.
# The facility stores/serves data and provisions stations.
#
# Usage:
#   bash facility-setup.sh              # First-time setup + start MinIO
#   bash facility-setup.sh --local      # Setup for co-existence with dev stack (ports 9010/9011)
#   bash facility-setup.sh start        # Start MinIO
#   bash facility-setup.sh stop         # Stop MinIO
#   bash facility-setup.sh status       # Show all service status
#   bash facility-setup.sh logs         # Tail MinIO logs
#   bash facility-setup.sh --help
#
# Prerequisites:
#   - Docker + Docker Compose plugin
#   - curl
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

# ── Resolve paths ─────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
ENV_FILE="$ROOT/.env.production"
DC_FILE="$ROOT/docker-compose.minio.yml"
OVERRIDE_FILE="$ROOT/docker-compose.minio.production.yml"
CREDS_FILE="$ROOT/.minio-credentials"
NGINX_TEMPLATE="$SCRIPT_DIR/nginx.conf.template"
LOG_DIR="$ROOT/.dev-logs"

# Docker Compose project name isolates facility containers/volumes from dev
DC_PROJECT="teleop-facility"

mkdir -p "$LOG_DIR"

# ── Colours ───────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; BOLD='\033[1m'; DIM='\033[2m'; NC='\033[0m'

ok()     { printf "  ${GREEN}✓${NC} %s\n" "$*"; }
fail()   { printf "  ${RED}✗${NC} %s\n" "$*"; }
info()   { printf "  ${CYAN}→${NC} %s\n" "$*"; }
warn()   { printf "  ${YELLOW}!${NC} %s\n" "$*"; }
header() { printf "\n${BOLD}── %s ──${NC}\n" "$*"; }

# ── Parse flags (before anything else) ────────────────────────────────────
LOCAL_MODE=false
CUSTOM_IP="${CUSTOM_IP:-}"

# Pre-scan all args for --local (needed before DC_CMD is built)
for arg in "$@"; do
  case "$arg" in
    --local) LOCAL_MODE=true ;;
  esac
done

# ── Port configuration ───────────────────────────────────────────────────
if [[ "$LOCAL_MODE" == true ]]; then
  MINIO_HOST_PORT="${MINIO_HOST_PORT:-9010}"
  MINIO_CONSOLE_HOST_PORT="${MINIO_CONSOLE_HOST_PORT:-9011}"
else
  MINIO_HOST_PORT="${MINIO_HOST_PORT:-9000}"
  MINIO_CONSOLE_HOST_PORT="${MINIO_CONSOLE_HOST_PORT:-9001}"
fi
export MINIO_HOST_PORT MINIO_CONSOLE_HOST_PORT

# Build DC_CMD after port config (--env-file points to .env.production)
DC_CMD="docker compose -p $DC_PROJECT --env-file $ENV_FILE -f $DC_FILE"

# ── Helpers ───────────────────────────────────────────────────────────────

is_port_listening() {
  ss -tlnp 2>/dev/null | grep -q ":$1 " 2>/dev/null
}

gen_secret() {
  python3 -c "import secrets; print(secrets.token_urlsafe($1))" 2>/dev/null \
    || openssl rand -base64 "$1" 2>/dev/null \
    || head -c "$1" /dev/urandom | base64 | tr -d '/+=' | head -c "$1"
}

update_env_key() {
  local file="$1" key="$2" value="$3"
  if [[ ! -f "$file" ]]; then
    echo "${key}=${value}" > "$file"
    return
  fi
  if grep -q "^${key}=" "$file" 2>/dev/null; then
    local tmpfile
    tmpfile=$(mktemp)
    while IFS= read -r line; do
      if [[ "$line" == "${key}="* ]]; then
        echo "${key}=${value}"
      else
        echo "$line"
      fi
    done < "$file" > "$tmpfile"
    mv "$tmpfile" "$file"
  else
    echo "${key}=${value}" >> "$file"
  fi
}

read_env_key() {
  local file="$1" key="$2"
  if [[ -f "$file" ]]; then
    { grep "^${key}=" "$file" 2>/dev/null || true; } | head -1 | cut -d'=' -f2-
  fi
}

# ═════════════════════════════════════════════════════════════════════════════
# STOP
# ═════════════════════════════════════════════════════════════════════════════

cmd_stop() {
  header "Stopping MinIO"
  if $DC_CMD ps --status running 2>/dev/null | grep -q minio; then
    if [[ -f "$OVERRIDE_FILE" ]]; then
      $DC_CMD -f "$OVERRIDE_FILE" stop -t 5 > /dev/null 2>&1
    else
      $DC_CMD stop -t 5 > /dev/null 2>&1
    fi
    ok "MinIO stopped"
  else
    info "MinIO was not running"
  fi
}

# ═════════════════════════════════════════════════════════════════════════════
# STATUS
# ═════════════════════════════════════════════════════════════════════════════

cmd_status() {
  header "Facility status"

  local lan_ip
  lan_ip=$(read_env_key "$ENV_FILE" "MINIO_ENDPOINT" | grep -oP '//\K[^:]+' 2>/dev/null || echo "unknown")

  printf "  %-14s" "MinIO:"
  if is_port_listening "$MINIO_HOST_PORT"; then
    echo -e "${GREEN}running${NC} (API :${MINIO_HOST_PORT}, Console :${MINIO_CONSOLE_HOST_PORT})"
  else
    echo -e "${RED}stopped${NC}"
  fi

  printf "  %-14s" "Facility API:"
  if is_port_listening 8100; then
    echo -e "${GREEN}running${NC} (API :8100)"
  else
    echo -e "${RED}stopped${NC}"
  fi

  printf "  %-14s" "Tailscale:"
  if command -v tailscale &>/dev/null; then
    local ts_status
    ts_status=$(tailscale status --json 2>/dev/null | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('BackendState','unknown'))" 2>/dev/null || echo "unknown")
    if [[ "$ts_status" == "Running" ]]; then
      local ts_ip
      ts_ip=$(tailscale ip -4 2>/dev/null || echo "?")
      echo -e "${GREEN}running${NC} (IP: $ts_ip)"
    else
      echo -e "${YELLOW}${ts_status}${NC}"
    fi
  else
    echo -e "${RED}not installed${NC}"
  fi

  printf "  %-14s" "nginx:"
  if systemctl is-active nginx &>/dev/null; then
    if [[ -f /etc/nginx/sites-enabled/minio-tailscale ]]; then
      echo -e "${GREEN}running${NC} (minio-tailscale proxy active)"
    else
      echo -e "${GREEN}running${NC} (minio-tailscale config NOT loaded)"
    fi
  else
    echo -e "${RED}stopped${NC}"
  fi

  echo ""
  if [[ "$lan_ip" != "unknown" ]]; then
    info "LAN IP: $lan_ip"
    info "MinIO LAN: http://${lan_ip}:${MINIO_HOST_PORT}"
    local ts_ip
    ts_ip=$(tailscale ip -4 2>/dev/null || echo "not set")
    if [[ "$ts_ip" != "not set" ]]; then
      info "MinIO Tailscale: http://${ts_ip}:${MINIO_HOST_PORT}"
    fi
  fi
  echo ""
}

# ═════════════════════════════════════════════════════════════════════════════
# LOGS
# ═════════════════════════════════════════════════════════════════════════════

cmd_logs() {
  $DC_CMD logs -f minio 2>/dev/null || fail "MinIO container not found"
}

# ═════════════════════════════════════════════════════════════════════════════
# START (MinIO only — assumes setup already done)
# ═════════════════════════════════════════════════════════════════════════════

cmd_start() {
  header "Starting MinIO"

  if is_port_listening "$MINIO_HOST_PORT"; then
    ok "Already running on port $MINIO_HOST_PORT"
    return
  fi

  if [[ ! -f "$OVERRIDE_FILE" ]]; then
    fail "docker-compose.minio.production.yml not found — run full setup first"
    exit 1
  fi

  $DC_CMD -f "$OVERRIDE_FILE" up -d > "$LOG_DIR/minio-compose.log" 2>&1

  local frames=('|' '/' '-' '\')
  for i in $(seq 1 30); do
    if is_port_listening "$MINIO_HOST_PORT"; then
      printf "\r  %-60s\r" " "
      ok "MinIO running"
      return
    fi
    printf "\r  [%s] Waiting for MinIO (%d/30s)" "${frames[$(( (i - 1) % 4))]}" "$i"
    sleep 1
  done
  printf "\r  %-60s\n" " "
  fail "MinIO did not start within 30s — check: $DC_CMD logs minio"
  exit 1
}

# ═════════════════════════════════════════════════════════════════════════════
# SETUP (first-time: MinIO + Tailscale + nginx)
# ═════════════════════════════════════════════════════════════════════════════

detect_lan_ip() {
  CUSTOM_IP="${CUSTOM_IP:-}"
  if [[ -n "$CUSTOM_IP" ]]; then
    LAN_IP="$CUSTOM_IP"
    info "Using provided IP: $LAN_IP"
    return
  fi

  local existing_ip
  existing_ip=$(read_env_key "$ENV_FILE" "MINIO_ENDPOINT" | grep -oP '//\K[^:]+' 2>/dev/null || echo "")
  if [[ -n "$existing_ip" && "$existing_ip" != "localhost" ]]; then
    # Reject Tailscale CGNAT IPs (100.64-127.x.x) — those are NOT LAN IPs
    local is_ts=false
    if [[ "$existing_ip" =~ ^100\. ]]; then
      local so
      so=$(echo "$existing_ip" | cut -d. -f2)
      if (( so >= 64 && so <= 127 )); then is_ts=true; fi
    fi
    if [[ "$is_ts" == true ]]; then
      warn "Previous MINIO_ENDPOINT uses Tailscale IP ${existing_ip} — detecting real LAN IP"
    elif ip -4 addr show 2>/dev/null | grep -qP "inet\s+${existing_ip}/"; then
      LAN_IP="$existing_ip"
      ok "Using LAN IP from .env.production: $LAN_IP"
      return
    else
      warn "Previous IP ${existing_ip} is no longer on this machine"
    fi
  fi

  CANDIDATES=()
  while IFS= read -r ip; do
    # Skip Docker bridge (172.16-31.x.x)
    if [[ "$ip" =~ ^172\.(1[6-9]|2[0-9]|3[0-1])\. ]]; then continue; fi
    # Skip Tailscale CGNAT (100.64-127.x.x)
    if [[ "$ip" =~ ^100\. ]]; then
      local second_octet
      second_octet=$(echo "$ip" | cut -d. -f2)
      if (( second_octet >= 64 && second_octet <= 127 )); then continue; fi
    fi
    CANDIDATES+=("$ip")
  done < <(ip -4 addr show | grep -oP '(?<=inet\s)\d+(\.\d+){3}' | grep -v '127.0.0.1')

  if [[ ${#CANDIDATES[@]} -eq 0 ]]; then
    fail "No LAN IP detected. Use --ip to specify manually."
    exit 1
  elif [[ ${#CANDIDATES[@]} -eq 1 ]]; then
    LAN_IP="${CANDIDATES[0]}"
    ok "Detected LAN IP: $LAN_IP"
  else
    echo ""
    info "Multiple network interfaces detected:"
    for i in "${!CANDIDATES[@]}"; do
      printf "    ${BOLD}%d)${NC} %s\n" "$((i + 1))" "${CANDIDATES[$i]}"
    done
    echo ""
    printf "  Select IP [1]: "
    read -r choice
    choice="${choice:-1}"
    if [[ "$choice" -ge 1 && "$choice" -le ${#CANDIDATES[@]} ]] 2>/dev/null; then
      LAN_IP="${CANDIDATES[$((choice - 1))]}"
    else
      fail "Invalid selection"
      exit 1
    fi
    ok "Selected LAN IP: $LAN_IP"
  fi
}

ensure_static_ip() {
  # Detect the network interface that owns LAN_IP
  local device=""
  device=$(ip -4 addr show 2>/dev/null | grep -B2 "inet ${LAN_IP}/" | head -1 | awk -F: '{print $2}' | tr -d ' ')

  if [[ -z "$device" ]]; then
    warn "Could not find network interface for $LAN_IP"
    warn "Set a static IP or DHCP reservation manually to prevent IP changes"
    return
  fi

  # Detect current gateway, DNS, and prefix
  local gateway prefix dns
  gateway=$(ip route show default dev "$device" 2>/dev/null | awk '/default via/{print $3; exit}')
  gateway="${gateway:-$(ip route show default 2>/dev/null | awk '/default via/{print $3; exit}')}"
  prefix=$(ip -4 addr show dev "$device" 2>/dev/null | grep -oP "${LAN_IP}/\K[0-9]+" | head -1)
  prefix="${prefix:-24}"
  dns=$(resolvectl dns "$device" 2>/dev/null | sed 's/.*: //' | grep -oP '\d+(\.\d+){3}' | paste -sd',' || echo "")

  if [[ -z "$gateway" ]]; then
    printf "  Could not detect gateway. Enter gateway IP: "
    read -r gateway
    if [[ -z "$gateway" ]]; then
      fail "No gateway provided — skipping static IP"
      return
    fi
  fi
  dns="${dns:-$gateway}"

  # ── Try nmcli first (Ubuntu Desktop, systems with NetworkManager) ──
  if command -v nmcli &>/dev/null; then
    local conn_name=""
    while IFS=: read -r name dev type state; do
      if [[ "$dev" == "$device" ]]; then
        conn_name="$name"
        break
      fi
    done < <(nmcli -t -f NAME,DEVICE,TYPE,STATE connection show --active 2>/dev/null)

    if [[ -n "$conn_name" ]]; then
      local method
      method=$(nmcli -t -f ipv4.method connection show "$conn_name" 2>/dev/null | cut -d: -f2)
      if [[ "$method" == "manual" ]]; then
        ok "IP $LAN_IP is already static (NetworkManager: $conn_name)"
        return
      fi

      info "IP $LAN_IP is DHCP on interface $device (NetworkManager: $conn_name)"
      echo ""
      printf "  Set ${BOLD}${LAN_IP}${NC} as a permanent static IP? [Y/n]: "
      read -r confirm
      confirm="${confirm:-Y}"
      if [[ ! "$confirm" =~ ^[Yy] ]]; then
        warn "Skipping static IP — DHCP may reassign a different IP after reboot"
        return
      fi

      info "Gateway: $gateway | DNS: $dns | Subnet: /${prefix}"
      nmcli connection modify "$conn_name" \
        ipv4.method manual \
        ipv4.addresses "${LAN_IP}/${prefix}" \
        ipv4.gateway "$gateway" \
        ipv4.dns "$dns" 2>/dev/null

      info "Applying network changes..."
      nmcli connection up "$conn_name" > /dev/null 2>&1
      sleep 2

      local current_ip
      current_ip=$(ip -4 addr show dev "$device" 2>/dev/null | grep -oP '(?<=inet\s)\d+(\.\d+){3}' | head -1)
      if [[ "$current_ip" == "$LAN_IP" ]]; then
        ok "Static IP configured via NetworkManager: $LAN_IP"
      else
        fail "IP changed after applying — current: ${current_ip:-unknown}"
      fi
      return
    fi
  fi

  # ── Fallback: netplan (Ubuntu Server with systemd-networkd) ──
  if command -v netplan &>/dev/null; then
    # Check if already static in existing netplan config
    if grep -rq "addresses:.*${LAN_IP}" /etc/netplan/ 2>/dev/null; then
      ok "IP $LAN_IP is already static (netplan)"
      return
    fi

    info "IP $LAN_IP is DHCP on interface $device (netplan/systemd-networkd)"
    echo ""
    printf "  Set ${BOLD}${LAN_IP}${NC} as a permanent static IP? [Y/n]: "
    read -r confirm
    confirm="${confirm:-Y}"
    if [[ ! "$confirm" =~ ^[Yy] ]]; then
      warn "Skipping static IP — DHCP may reassign a different IP after reboot"
      return
    fi

    info "Gateway: $gateway | DNS: $dns | Subnet: /${prefix}"

    local netplan_file="/etc/netplan/90-facility-static.yaml"
    sudo tee "$netplan_file" > /dev/null << YAML
# Auto-generated by facility-setup.sh — $(date -Iseconds)
# Static IP for facility MinIO server
network:
  version: 2
  ethernets:
    ${device}:
      dhcp4: false
      addresses:
        - ${LAN_IP}/${prefix}
      routes:
        - to: default
          via: ${gateway}
      nameservers:
        addresses:
          - ${dns}
YAML
    sudo chmod 600 "$netplan_file"

    info "Applying netplan..."
    sudo netplan apply 2>/dev/null

    sleep 2
    local current_ip
    current_ip=$(ip -4 addr show dev "$device" 2>/dev/null | grep -oP '(?<=inet\s)\d+(\.\d+){3}' | head -1)
    if [[ "$current_ip" == "$LAN_IP" ]]; then
      ok "Static IP configured via netplan: $LAN_IP"
    else
      fail "IP changed after applying — current: ${current_ip:-unknown}"
      fail "Check: cat $netplan_file"
    fi
    return
  fi

  warn "Neither NetworkManager nor netplan found"
  warn "Set a static IP or DHCP reservation manually to prevent IP changes"
}

cmd_setup() {
  echo -e "\n${BOLD}╔═══════════════════════════════════════════════════════════╗${NC}"
  echo -e "${BOLD}║    Facility Setup — MinIO + Tailscale + nginx            ║${NC}"
  echo -e "${BOLD}╚═══════════════════════════════════════════════════════════╝${NC}\n"

  if [[ "$LOCAL_MODE" == true ]]; then
    info "Local mode: MinIO on ports ${MINIO_HOST_PORT}/${MINIO_CONSOLE_HOST_PORT} (co-exists with dev stack)"
  fi

  # ── 1. Preflight ─────────────────────────────────────────────────────
  header "Preflight checks"

  if ! command -v docker &>/dev/null; then
    fail "docker is required"
    echo "  Install: https://docs.docker.com/engine/install/"
    exit 1
  fi
  ok "docker found"

  if ! docker compose version &>/dev/null 2>&1; then
    fail "docker compose plugin is required"
    echo "  Install: sudo apt install docker-compose-plugin"
    exit 1
  fi
  ok "docker compose found"

  if ! docker info &>/dev/null 2>&1; then
    fail "Docker daemon not running or user lacks permissions"
    echo "  Try: sudo systemctl start docker"
    echo "  Or:  sudo usermod -aG docker \$USER && newgrp docker"
    exit 1
  fi
  ok "Docker daemon accessible"

  if [[ ! -f "$DC_FILE" ]]; then
    fail "docker-compose.minio.yml not found at $DC_FILE"
    exit 1
  fi
  ok "docker-compose.minio.yml found"

  # ── 2. Network ──────────────────────────────────────────────────────
  header "Network configuration"
  detect_lan_ip
  ensure_static_ip

  MINIO_API_URL="http://${LAN_IP}:${MINIO_HOST_PORT}"
  MINIO_CONSOLE_URL="http://${LAN_IP}:${MINIO_CONSOLE_HOST_PORT}"

  info "MinIO S3 API:  $MINIO_API_URL"
  info "MinIO Console: $MINIO_CONSOLE_URL"

  # ── 3. Credentials ─────────────────────────────────────────────────
  header "Credentials"

  local root_user root_password
  if [[ -f "$CREDS_FILE" ]]; then
    root_user=$(read_env_key "$CREDS_FILE" "MINIO_ROOT_USER")
    root_password=$(read_env_key "$CREDS_FILE" "MINIO_ROOT_PASSWORD")
  fi
  if [[ -z "${root_user:-}" || -z "${root_password:-}" ]]; then
    root_user="teleop-root-$(gen_secret 4 | tr '[:upper:]' '[:lower:]' | head -c 6)"
    root_password="$(gen_secret 28)"
    ok "MinIO root credentials generated"
  else
    ok "MinIO root credentials reused from .minio-credentials"
  fi

  local svc_access_key svc_secret_key
  svc_access_key=$(read_env_key "$ENV_FILE" "MINIO_ACCESS_KEY")
  svc_secret_key=$(read_env_key "$ENV_FILE" "MINIO_SECRET_KEY")
  if [[ -z "$svc_access_key" || -z "$svc_secret_key" ]]; then
    svc_access_key="teleop-svc-$(gen_secret 4 | tr '[:upper:]' '[:lower:]' | head -c 6)"
    svc_secret_key="$(gen_secret 28)"
    ok "MinIO service account credentials generated"
  else
    ok "MinIO service account credentials reused from .env.production"
  fi

  BUCKET_NAME="${BUCKET_NAME:-teleop-staging}"

  # Facility API credentials
  local facility_id facility_admin_token
  facility_id=$(read_env_key "$ENV_FILE" "FACILITY_ID")
  facility_admin_token=$(read_env_key "$ENV_FILE" "FACILITY_ADMIN_TOKEN")
  if [[ -z "$facility_id" ]]; then
    facility_id="fac-$(gen_secret 8 | tr '[:upper:]' '[:lower:]' | head -c 12)"
    ok "Facility ID generated: $facility_id"
  else
    ok "Facility ID reused: $facility_id"
  fi
  if [[ -z "$facility_admin_token" ]]; then
    facility_admin_token="$(gen_secret 32)"
    ok "Facility admin token generated"
  else
    ok "Facility admin token reused from .env.production"
  fi

  # ── 4. Write .env.production ────────────────────────────────────────
  header "Writing .env.production"

  update_env_key "$ENV_FILE" "MINIO_ENDPOINT"              "$MINIO_API_URL"
  update_env_key "$ENV_FILE" "MINIO_ACCESS_KEY"            "$svc_access_key"
  update_env_key "$ENV_FILE" "MINIO_SECRET_KEY"            "$svc_secret_key"
  update_env_key "$ENV_FILE" "MINIO_BUCKET"                "$BUCKET_NAME"
  update_env_key "$ENV_FILE" "MINIO_REGION"                "us-east-1"
  update_env_key "$ENV_FILE" "MINIO_INTERNAL_ENDPOINT"     "$MINIO_API_URL"
  update_env_key "$ENV_FILE" "MINIO_EXTERNAL_ENDPOINT"     "$MINIO_API_URL"
  update_env_key "$ENV_FILE" "MINIO_ROOT_USER"             "$root_user"
  update_env_key "$ENV_FILE" "MINIO_ROOT_PASSWORD"         "$root_password"
  update_env_key "$ENV_FILE" "MINIO_HOST_PORT"             "$MINIO_HOST_PORT"
  update_env_key "$ENV_FILE" "MINIO_CONSOLE_HOST_PORT"     "$MINIO_CONSOLE_HOST_PORT"
  update_env_key "$ENV_FILE" "MINIO_HOST_BIND"             "127.0.0.1"
  update_env_key "$ENV_FILE" "FACILITY_API_BIND"           "127.0.0.1"

  # Facility API settings
  update_env_key "$ENV_FILE" "FACILITY_ID"                "$facility_id"
  update_env_key "$ENV_FILE" "FACILITY_NAME"              "$(hostname -s 2>/dev/null || echo 'Facility')"
  update_env_key "$ENV_FILE" "FACILITY_ADMIN_TOKEN"       "$facility_admin_token"
  update_env_key "$ENV_FILE" "FACILITY_LAN_IP"            "$LAN_IP"

  ok ".env.production updated"

  # Gitignore secrets
  local gitignore="$ROOT/.gitignore"
  for entry in "docker-compose.minio.production.yml" ".minio-credentials"; do
    if [[ -f "$gitignore" ]]; then
      grep -qF "$entry" "$gitignore" 2>/dev/null || echo "$entry" >> "$gitignore"
    fi
  done

  # ── 5. Start MinIO ─────────────────────────────────────────────────
  header "Starting MinIO"

  local minio_already_healthy=false
  if is_port_listening "$MINIO_HOST_PORT" && \
     curl -sf "http://127.0.0.1:${MINIO_HOST_PORT}/minio/health/live" -o /dev/null 2>/dev/null && \
     [[ -f "$OVERRIDE_FILE" ]]; then
    if grep -q "${LAN_IP}:${MINIO_HOST_PORT}" "$OVERRIDE_FILE" 2>/dev/null; then
      minio_already_healthy=true
      ok "MinIO already running and healthy on ${LAN_IP}:${MINIO_HOST_PORT}"
    fi
  fi

  if [[ "$minio_already_healthy" == false ]]; then
    if $DC_CMD ps --status running 2>/dev/null | grep -q minio; then
      info "Stopping existing MinIO..."
      if [[ -f "$OVERRIDE_FILE" ]]; then
        $DC_CMD -f "$OVERRIDE_FILE" down 2>/dev/null || true
      else
        $DC_CMD down 2>/dev/null || true
      fi
    fi

    cat > "$OVERRIDE_FILE" << YAML
# Auto-generated by facility-setup.sh — $(date -Iseconds)
# DO NOT commit this file (contains secrets).
services:
  minio:
    environment:
      MINIO_ROOT_USER: "${root_user}"
      MINIO_ROOT_PASSWORD: "${root_password}"
    ports:
      - "127.0.0.1:${MINIO_HOST_PORT}:9000"
      - "127.0.0.1:${MINIO_CONSOLE_HOST_PORT}:9001"
    command: server /data --console-address ":9001" --address ":9000"

  minio-setup:
    entrypoint: >
      /bin/sh -c "
        mc alias set myminio http://minio:9000 '${root_user}' '${root_password}' &&
        mc mb --ignore-existing myminio/${BUCKET_NAME} &&
        if ! mc admin user svcacct add myminio '${root_user}' --access-key '${svc_access_key}' --secret-key '${svc_secret_key}' 2>&1; then
          echo 'Service account creation failed, attempting remove + recreate...' &&
          mc admin user svcacct rm myminio '${svc_access_key}' 2>/dev/null;
          mc admin user svcacct add myminio '${root_user}' --access-key '${svc_access_key}' --secret-key '${svc_secret_key}' || {
            echo 'FATAL: Could not create service account' >&2;
            exit 1;
          };
        fi &&
        mc alias set svc-test http://minio:9000 '${svc_access_key}' '${svc_secret_key}' &&
        mc ls svc-test/${BUCKET_NAME}/ > /dev/null 2>&1 || {
          echo 'FATAL: Service account created but cannot access bucket ${BUCKET_NAME}' >&2;
          exit 1;
        } &&
        echo 'MinIO setup complete: bucket=${BUCKET_NAME}, service account verified'
      "
YAML
    ok "Created docker-compose.minio.production.yml"
    info "MinIO bound to 127.0.0.1:${MINIO_HOST_PORT} (localhost only — nginx will proxy)"

    $DC_CMD -f "$OVERRIDE_FILE" up -d 2>&1

    local frames=('|' '/' '-' '\')
    local minio_healthy=false
    for i in $(seq 1 30); do
      if curl -sf "http://127.0.0.1:${MINIO_HOST_PORT}/minio/health/live" -o /dev/null 2>/dev/null; then
        printf "\r  %-60s\r" " "
        minio_healthy=true
        ok "MinIO is healthy"
        break
      fi
      printf "\r  [%s] Waiting for MinIO (%d/30s)" "${frames[$(( (i - 1) % 4))]}" "$i"
      sleep 1
    done

    if [[ "$minio_healthy" == false ]]; then
      fail "MinIO did not start — check: $DC_CMD logs minio"
      exit 1
    fi

    # Wait for sidecar
    info "Waiting for bucket setup..."
    local sidecar_container
    sidecar_container=$($DC_CMD ps -q minio-setup 2>/dev/null || echo "")
    local sidecar_ok=false
    for i in $(seq 1 20); do
      if [[ -n "$sidecar_container" ]]; then
        local sidecar_status
        sidecar_status=$(docker inspect "$sidecar_container" --format '{{.State.Status}}' 2>/dev/null || echo "missing")
        if [[ "$sidecar_status" == "exited" ]]; then
          local sidecar_exit
          sidecar_exit=$(docker inspect "$sidecar_container" --format '{{.State.ExitCode}}' 2>/dev/null || echo "1")
          if [[ "$sidecar_exit" == "0" ]]; then
            ok "Bucket '${BUCKET_NAME}' created with service account"
            sidecar_ok=true
          else
            fail "Sidecar exited with code $sidecar_exit"
            fail "Logs: $DC_CMD logs minio-setup"
            exit 1
          fi
          break
        fi
      fi
      sleep 1
    done

    if [[ "$sidecar_ok" == false ]]; then
      fail "Sidecar did not complete within 20s — check: $DC_CMD logs minio-setup"
      exit 1
    fi

    # Verify service account credentials from the host
    if command -v mc &>/dev/null; then
      mc alias set svc-verify "http://127.0.0.1:${MINIO_HOST_PORT}" "$svc_access_key" "$svc_secret_key" 2>/dev/null
      if mc ls "svc-verify/${BUCKET_NAME}/" >/dev/null 2>&1; then
        ok "Service account verified: can list bucket via localhost"
      else
        fail "Service account FAILED: cannot list bucket with $svc_access_key"
        fail "Uploads from stations WILL FAIL"
        fail "Try: mc admin user svcacct add myminio '$root_user' --access-key '$svc_access_key' --secret-key '$svc_secret_key'"
        exit 1
      fi
    else
      info "mc not installed on host — skipping host-side credential verification"
    fi
  fi

  # ── 5b. Facility API ──────────────────────────────────────────────
  header "Facility API"

  info "Building and starting Facility API container..."
  $DC_CMD -f "$OVERRIDE_FILE" --profile facility up -d --build facility-api 2>&1

  local fapi_healthy=false
  for i in $(seq 1 20); do
    if curl -sf "http://127.0.0.1:8100/health" -o /dev/null 2>/dev/null; then
      fapi_healthy=true
      break
    fi
    sleep 1
  done

  if [[ "$fapi_healthy" == true ]]; then
    ok "Facility API running on port 8100"
  else
    warn "Facility API did not start within 20s — check: $DC_CMD logs facility-api"
    warn "Station auto-provisioning will not be available"
  fi

  # Generate initial enrollment token
  if [[ "$fapi_healthy" == true ]]; then
    local enroll_token
    enroll_token=$(curl -sf -X POST "http://127.0.0.1:8100/facility/admin/enrollment-tokens" \
      -H "Authorization: Bearer ${facility_admin_token}" \
      -H "Content-Type: application/json" \
      -d '{"max_uses": 50, "expires_in_hours": 720}' | python3 -c "import sys,json; print(json.load(sys.stdin)['token'])" 2>/dev/null || echo "")
    if [[ -n "$enroll_token" ]]; then
      ok "Enrollment token generated: $enroll_token"
      update_env_key "$CREDS_FILE" "FACILITY_ENROLLMENT_TOKEN" "$enroll_token"
    else
      warn "Could not generate enrollment token"
    fi
  fi

  # ── 6. Tailscale ───────────────────────────────────────────────────
  header "Tailscale"

  if ! command -v tailscale &>/dev/null; then
    info "Installing Tailscale..."
    curl -fsSL https://tailscale.com/install.sh | sh
  fi
  ok "Tailscale installed"

  local ts_status
  ts_status=$(tailscale status --json 2>/dev/null | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('BackendState','unknown'))" 2>/dev/null || echo "not_running")

  if [[ "$ts_status" != "Running" ]]; then
    warn "Tailscale is not connected"
    echo ""
    info "Get the Tailscale auth key from the Verlet Notion (Infrastructure → Credentials)"
    info "  Or generate one at: https://login.tailscale.com/admin/settings/keys"
    echo ""
    printf "  Paste your Tailscale auth key (tskey-auth-...): "
    read -r ts_authkey

    if [[ -n "$ts_authkey" ]]; then
      info "Connecting to Tailscale..."
      sudo tailscale up --authkey="$ts_authkey" --hostname="teleop-facility"
    else
      warn "No auth key provided — trying interactive login..."
      sudo tailscale up --hostname="teleop-facility"
    fi

    sleep 2
    ts_status=$(tailscale status --json 2>/dev/null | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('BackendState','unknown'))" 2>/dev/null || echo "not_running")
    if [[ "$ts_status" != "Running" ]]; then
      fail "Tailscale failed to connect"
      exit 1
    fi
  fi

  local facility_ts_ip
  facility_ts_ip=$(tailscale ip -4 2>/dev/null || echo "")

  if [[ -z "$facility_ts_ip" ]]; then
    fail "Could not determine Tailscale IP"
    exit 1
  fi

  ok "Tailscale connected — IP: $facility_ts_ip"

  # ── 7. nginx ───────────────────────────────────────────────────────
  header "nginx (MinIO proxy for LAN + Tailscale)"

  if ! command -v nginx &>/dev/null; then
    info "Installing nginx..."
    sudo apt-get update -qq && sudo apt-get install -y -qq nginx
  fi
  ok "nginx installed"

  if [[ ! -f "$NGINX_TEMPLATE" ]]; then
    fail "nginx template not found: $NGINX_TEMPLATE"
    exit 1
  fi

  # Compute LAN subnet (e.g. 10.0.1.5 → 10.0.1.0/24)
  local lan_subnet
  lan_subnet=$(echo "$LAN_IP" | sed 's/\.[0-9]*$/.0\/24/')

  sudo cp "$NGINX_TEMPLATE" /etc/nginx/sites-available/minio-tailscale
  sudo sed -i "s/FACILITY_TAILSCALE_IP/${facility_ts_ip}/g" /etc/nginx/sites-available/minio-tailscale
  sudo sed -i "s|FACILITY_LAN_IP|${LAN_IP}|g" /etc/nginx/sites-available/minio-tailscale
  sudo sed -i "s|LAN_SUBNET|${lan_subnet}|g" /etc/nginx/sites-available/minio-tailscale
  sudo sed -i "s/MINIO_BACKEND_PORT/${MINIO_HOST_PORT}/g" /etc/nginx/sites-available/minio-tailscale
  sudo sed -i "s/MINIO_CONSOLE_BACKEND_PORT/${MINIO_CONSOLE_HOST_PORT}/g" /etc/nginx/sites-available/minio-tailscale
  sudo ln -sf /etc/nginx/sites-available/minio-tailscale /etc/nginx/sites-enabled/

  if sudo nginx -t 2>/dev/null; then
    sudo systemctl enable nginx 2>/dev/null || true
    if systemctl is-active nginx &>/dev/null; then
      sudo systemctl reload nginx
    else
      sudo systemctl start nginx
    fi
    ok "nginx configured — MinIO proxied on LAN ($LAN_IP) and Tailscale ($facility_ts_ip)"
  else
    fail "nginx config test failed:"
    sudo nginx -t
    exit 1
  fi

  # Verify LAN proxy
  sleep 1
  if curl -sf "http://${LAN_IP}:${MINIO_HOST_PORT}/minio/health/live" -o /dev/null --connect-timeout 5 2>/dev/null; then
    ok "MinIO accessible via LAN at http://${LAN_IP}:${MINIO_HOST_PORT}"
  else
    warn "MinIO NOT reachable via LAN at http://${LAN_IP}:${MINIO_HOST_PORT}"
    warn "Stations will not be able to upload — check: sudo journalctl -u nginx"
  fi

  # Verify Tailscale proxy
  if curl -sf "http://${facility_ts_ip}:${MINIO_HOST_PORT}/minio/health/live" -o /dev/null --connect-timeout 5 2>/dev/null; then
    ok "MinIO accessible via Tailscale at http://${facility_ts_ip}:${MINIO_HOST_PORT}"
  else
    warn "MinIO NOT reachable via Tailscale — check: sudo journalctl -u nginx"
  fi

  # ── 8. Update .env.production with Tailscale ────────────────────────
  local ts_minio_url="http://${facility_ts_ip}:${MINIO_HOST_PORT}"
  update_env_key "$ENV_FILE" "MINIO_EXTERNAL_ENDPOINT" "$ts_minio_url"
  update_env_key "$ENV_FILE" "FACILITY_TAILSCALE_IP"   "$facility_ts_ip"
  update_env_key "$ENV_FILE" "TELEOP_API_URL"          "https://api.verlet.co"
  ok "Updated MINIO_EXTERNAL_ENDPOINT to Tailscale"

  # ── 9. Firewall (optional) ────────────────────────────────────────
  if command -v ufw &>/dev/null; then
    local ufw_status
    ufw_status=$(sudo ufw status 2>/dev/null | head -1 || echo "inactive")
    if echo "$ufw_status" | grep -qi "active"; then
      header "Firewall rules"
      local subnet
      subnet=$(echo "$LAN_IP" | sed 's/\.[0-9]*$/.0\/24/')
      # Allow LAN access to MinIO (for stations)
      sudo ufw allow from "$subnet" to "$LAN_IP" port "$MINIO_HOST_PORT" proto tcp 2>/dev/null && ok "LAN → :${MINIO_HOST_PORT}"
      sudo ufw allow from "$subnet" to "$LAN_IP" port "$MINIO_CONSOLE_HOST_PORT" proto tcp 2>/dev/null && ok "LAN → :${MINIO_CONSOLE_HOST_PORT}"
      sudo ufw allow from "$subnet" to "$LAN_IP" port 8100 proto tcp 2>/dev/null && ok "LAN → :8100 (Facility API)"
      # Tailscale range
      sudo ufw allow from 100.64.0.0/10 to "$facility_ts_ip" port "$MINIO_HOST_PORT" proto tcp 2>/dev/null && ok "Tailscale → :${MINIO_HOST_PORT}"
      sudo ufw allow from 100.64.0.0/10 to "$facility_ts_ip" port "$MINIO_CONSOLE_HOST_PORT" proto tcp 2>/dev/null && ok "Tailscale → :${MINIO_CONSOLE_HOST_PORT}"
    fi
  fi

  # ── 10. Save credentials ──────────────────────────────────────────
  cat > "$CREDS_FILE" << EOF
# Facility credentials — generated by facility-setup.sh on $(date -Iseconds)
# chmod 600. DO NOT commit to git.

LAN_IP=${LAN_IP}
FACILITY_TAILSCALE_IP=${facility_ts_ip}
FACILITY_ID=${facility_id}

# LAN endpoint — stations on the facility network connect here
MINIO_ENDPOINT=${MINIO_API_URL}
MINIO_CONSOLE_URL=${MINIO_CONSOLE_URL}
MINIO_BUCKET=${BUCKET_NAME}
MINIO_HOST_PORT=${MINIO_HOST_PORT}
MINIO_CONSOLE_HOST_PORT=${MINIO_CONSOLE_HOST_PORT}

# Root admin (console login)
MINIO_ROOT_USER=${root_user}
MINIO_ROOT_PASSWORD=${root_password}

# Service account (stations + cloud API) — manual fallback only
MINIO_ACCESS_KEY=${svc_access_key}
MINIO_SECRET_KEY=${svc_secret_key}

# Tailscale endpoint — ONLY for cloud services (Railway API), NOT for stations
MINIO_TAILSCALE_URL=${ts_minio_url}

# Facility API — station auto-provisioning
FACILITY_API_URL=http://${LAN_IP}:8100
FACILITY_ADMIN_TOKEN=${facility_admin_token}
EOF
  chmod 600 "$CREDS_FILE"
  ok "Credentials saved to .minio-credentials (chmod 600)"

  # ═══════════════════════════════════════════════════════════════════
  # SUMMARY
  # ═══════════════════════════════════════════════════════════════════
  header "Facility Setup Complete"

  echo ""
  printf "  ${BOLD}${CYAN}── MinIO ──${NC}\n"
  printf "  ${BOLD}%-24s${NC} %s\n" "LAN endpoint:"      "$MINIO_API_URL"
  printf "  ${BOLD}%-24s${NC} %s\n" "Console:"            "$MINIO_CONSOLE_URL"
  printf "  ${BOLD}%-24s${NC} %s\n" "Tailscale endpoint:" "$ts_minio_url"
  printf "  ${BOLD}%-24s${NC} %s\n" "Bucket:"             "$BUCKET_NAME"
  echo ""
  printf "  ${BOLD}${CYAN}── Facility API ──${NC}\n"
  printf "  ${BOLD}%-24s${NC} %s\n" "Facility ID:"        "$facility_id"
  printf "  ${BOLD}%-24s${NC} %s\n" "API endpoint:"       "http://${LAN_IP}:8100"
  printf "  ${BOLD}%-24s${NC} %s\n" "Admin token:"        "$facility_admin_token"
  if [[ -n "${enroll_token:-}" ]]; then
  printf "  ${BOLD}%-24s${NC} %s\n" "Enrollment token:"   "$enroll_token"
  fi
  echo ""
  printf "  ${BOLD}${CYAN}── Credentials ──${NC}\n"
  printf "  ${BOLD}%-24s${NC} %s\n" "Root user:"     "$root_user"
  printf "  ${BOLD}%-24s${NC} %s\n" "Root password:"  "$root_password"
  printf "  ${BOLD}%-24s${NC} %s\n" "Service key:"    "$svc_access_key"
  printf "  ${BOLD}%-24s${NC} %s\n" "Service secret:" "$svc_secret_key"
  echo ""
  printf "  ${BOLD}${YELLOW}── Set these on Railway (both services) ──${NC}\n"
  echo ""
  echo "  MINIO_ENDPOINT=$ts_minio_url"
  echo "  MINIO_INTERNAL_ENDPOINT=$ts_minio_url"
  echo "  MINIO_EXTERNAL_ENDPOINT=$ts_minio_url"
  echo "  MINIO_ACCESS_KEY=$svc_access_key"
  echo "  MINIO_SECRET_KEY=$svc_secret_key"
  echo "  MINIO_BUCKET=$BUCKET_NAME"
  echo "  MINIO_REGION=us-east-1"
  echo ""
  printf "  ${BOLD}${YELLOW}── Station Setup ──${NC}\n"
  printf "  ${DIM}Stations auto-discover the facility via mDNS and enroll automatically.${NC}\n"
  printf "  ${DIM}Open the Station app → Settings → Storage → 'Connect to Facility'.${NC}\n"
  if [[ -n "${enroll_token:-}" ]]; then
  printf "  ${DIM}Enter enrollment token when prompted: ${BOLD}${enroll_token}${NC}\n"
  fi
  echo ""
  echo -e "  ${BOLD}Config:${NC} .env.production"
  echo -e "  ${BOLD}Management:${NC}"
  echo -e "  Status: ${CYAN}bash scripts/facility/setup.sh status${NC}"
  echo -e "  Logs:   ${CYAN}bash scripts/facility/setup.sh logs${NC}"
  echo -e "  Stop:   ${CYAN}bash scripts/facility/setup.sh stop${NC}"
  echo -e "  Start:  ${CYAN}bash scripts/facility/setup.sh start${NC}"
  echo ""
}

# ═════════════════════════════════════════════════════════════════════════════
# MAIN
# ═════════════════════════════════════════════════════════════════════════════

CMD="${1:-setup}"
shift || true

case "$CMD" in
  setup)    cmd_setup     ;;
  --local)  cmd_setup     ;;
  start)    cmd_start     ;;
  stop)     cmd_stop      ;;
  status)   cmd_status    ;;
  logs)     cmd_logs      ;;
  --help|-h)
    echo "Usage: bash scripts/facility/setup.sh [COMMAND] [OPTIONS]"
    echo ""
    echo "Commands:"
    echo "  (none)    Full setup (MinIO + Tailscale + nginx)"
    echo "  start     Start MinIO"
    echo "  stop      Stop MinIO"
    echo "  status    Show MinIO + Tailscale + nginx status"
    echo "  logs      Tail MinIO logs"
    echo "  --help    Show this help"
    echo ""
    echo "Options:"
    echo "  --local   Use offset ports (9010/9011) for co-existence with dev stack"
    exit 0
    ;;
  *)
    fail "Unknown command: $CMD"
    echo "Usage: bash scripts/facility/setup.sh [setup|start|stop|status|logs|--help] [--local]"
    exit 1
    ;;
esac
