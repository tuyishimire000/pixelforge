#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# setup-station.sh — Station computer onboarding
#
# Sets up a station computer to run the Tauri station app and (optionally)
# Dora dataflows.  The station connects to the cloud API for task management
# and auth, and to a facility server on the LAN for MinIO storage.
#
# Usage:
#   bash setup-station.sh                          # Interactive (profile + facility IP)
#   bash setup-station.sh --profile dev            # Skip profile prompt
#   bash setup-station.sh --api-url 10.0.1.5          # LAN IP (→ http://10.0.1.5:8000)
#   bash setup-station.sh --api-url https://api.verlet.co  # Full URL
#   bash setup-station.sh --check                  # Verify only, no install
#   bash setup-station.sh --clean                  # Wipe build artifacts then re-run
#   bash setup-station.sh --skip-dora              # Skip Dora setup
#   bash setup-station.sh --help
#
# Profiles:
#   Each profile gets an independent .env.<profile> and isolated app data
#   (identity, auth, upload queue). Run dev and production side by side:
#     TELEOP_PROFILE=dev bun run tauri dev
#     TELEOP_PROFILE=production bun run tauri dev
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

# ── Resolve paths ─────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
ENV_FILE="$ROOT/.env"
DORA_SETUP="$ROOT/backend/products/station/dora/setup.sh"
STATION_FRONTEND="$ROOT/frontend/station"

# ── Colours ───────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; BOLD='\033[1m'; DIM='\033[2m'; NC='\033[0m'

ok()     { printf "  ${GREEN}✓${NC} %s\n" "$*"; }
fail()   { printf "  ${RED}✗${NC} %s\n" "$*"; }
info()   { printf "  ${CYAN}→${NC} %s\n" "$*"; }
warn()   { printf "  ${YELLOW}!${NC} %s\n" "$*"; }
header() { printf "\n${BOLD}── %s ──${NC}\n" "$*"; }

# ── Helpers ───────────────────────────────────────────────────────────────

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
    grep "^${key}=" "$file" 2>/dev/null | head -1 | cut -d'=' -f2-
  fi
}

# ── Parse flags ───────────────────────────────────────────────────────────
SERVER_IP=""
BUCKET_NAME="teleop-staging"
CHECK_ONLY=false
CLEAN=false
SKIP_DORA=false
PROFILE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --api-url|--facility-ip) SERVER_IP="$2"; shift 2 ;;
    --bucket)      BUCKET_NAME="$2"; shift 2 ;;
    --check)       CHECK_ONLY=true; shift ;;
    --clean)       CLEAN=true; shift ;;
    --skip-dora)   SKIP_DORA=true; shift ;;
    --profile)     PROFILE="$2"; shift 2 ;;
    --help|-h)
      echo "Usage: bash setup-station.sh [OPTIONS]"
      echo ""
      echo "Options:"
      echo "  --api-url <addr>     Cloud API address: IP, hostname, or full URL"
      echo "  --bucket <name>      MinIO bucket name (default: teleop-staging)"
      echo "  --profile <name>     Profile name (dev, production, etc.) for isolated config"
      echo "  --check              Verify existing setup without installing"
      echo "  --clean              Wipe build artifacts (venv, node_modules, Rust cache) then re-run"
      echo "  --skip-dora          Skip Dora dataflow setup (Tauri app only)"
      echo "  --help               Show this help message"
      exit 0
      ;;
    *)
      fail "Unknown option: $1"
      echo "Run 'bash setup-station.sh --help' for usage."
      exit 1
      ;;
  esac
done

# ── Apply profile to env file path ────────────────────────────────────────
# Profile-specific ENV_FILE is set interactively in setup mode below.
# When --profile is passed, it skips the interactive prompt.

# ═════════════════════════════════════════════════════════════════════════════
# CHECK MODE
# ═════════════════════════════════════════════════════════════════════════════

if [[ "$CHECK_ONLY" == true ]]; then
  echo -e "\n${BOLD}╔═══════════════════════════════════════════════════════════╗${NC}"
  echo -e "${BOLD}║            Station Setup — Verification Check            ║${NC}"
  echo -e "${BOLD}╚═══════════════════════════════════════════════════════════╝${NC}\n"

  errors=0

  header "System tools"

  # Python
  if command -v python3 &>/dev/null; then
    pyver=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
    if python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)'; then
      ok "python3 ${pyver}"
    else
      fail "Python 3.11+ required (found ${pyver})"
      errors=$((errors + 1))
    fi
  else
    fail "python3 not found"
    errors=$((errors + 1))
  fi

  for tool in rustc cargo uv bun; do
    if command -v "$tool" &>/dev/null; then
      ver=$("$tool" --version 2>&1 | head -1)
      ok "$tool: $ver"
    else
      fail "$tool: not found"
      errors=$((errors + 1))
    fi
  done

  header "System packages"

  all_pkgs=(
    build-essential pkg-config clang cmake
    libavcodec-dev libavformat-dev libavutil-dev libswscale-dev libavdevice-dev
    ffmpeg can-utils v4l-utils python3-dev patchelf
    libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev libgtk-3-dev
    libssl-dev libudev-dev pkexec
  )
  for pkg in "${all_pkgs[@]}"; do
    if dpkg -s "$pkg" &>/dev/null 2>&1; then
      ok "$pkg"
    else
      fail "$pkg: not installed"
      errors=$((errors + 1))
    fi
  done

  header "Server connectivity"

  local check_api_url=$(read_env_key "$ENV_FILE" "TELEOP_API_URL" 2>/dev/null || echo "")
  local check_minio_url=$(read_env_key "$ENV_FILE" "MINIO_ENDPOINT" 2>/dev/null || echo "")

  if [[ -n "$check_api_url" ]]; then
    info "API URL from .env: $check_api_url"
    if curl -sf "${check_api_url}/health" -o /dev/null --connect-timeout 3 2>/dev/null; then
      ok "API reachable at ${check_api_url}"
    else
      fail "API not reachable at ${check_api_url}"
      errors=$((errors + 1))
    fi
    if [[ -n "$check_minio_url" ]]; then
      if curl -sf "${check_minio_url}/minio/health/live" -o /dev/null --connect-timeout 3 2>/dev/null; then
        ok "MinIO reachable at ${check_minio_url}"
      else
        fail "MinIO not reachable at ${check_minio_url}"
        errors=$((errors + 1))
      fi
    fi
  else
    warn "No server address found in .env — run setup first"
    errors=$((errors + 1))
  fi

  header "Station app"

  if [[ -d "$STATION_FRONTEND/node_modules" ]]; then
    ok "node_modules present"
  else
    fail "node_modules missing (run bun install)"
    errors=$((errors + 1))
  fi

  header "Hardware helper"

  if [[ -x "/usr/local/bin/teleop-hw-helper" ]]; then
    ok "teleop-hw-helper installed"
  else
    fail "teleop-hw-helper not installed at /usr/local/bin/ (re-run setup to install)"
    errors=$((errors + 1))
  fi

  if [[ -f "/usr/share/polkit-1/actions/com.verlet.teleop-station.policy" ]]; then
    ok "Polkit policy installed"
  else
    fail "Polkit policy not installed (re-run setup to install)"
    errors=$((errors + 1))
  fi

  if [[ -f "/etc/udev/rules.d/99-teleop-usb-access.rules" ]]; then
    ok "USB camera access udev rule installed"
  else
    fail "USB camera access udev rule missing (re-run setup to install)"
    errors=$((errors + 1))
  fi

  for grp in video plugdev; do
    if id -nG "$USER" | grep -qw "$grp"; then
      ok "$USER in $grp group"
    else
      fail "$USER not in $grp group (re-run setup or: sudo usermod -aG $grp $USER)"
      errors=$((errors + 1))
    fi
  done

  header "Environment"

  if [[ -f "$ENV_FILE" ]]; then
    ok ".env exists"
    # MinIO credentials (ENDPOINT, ACCESS_KEY, SECRET_KEY) are provisioned via
    # facility enrollment at runtime — only check non-credential env vars here.
    for key in TELEOP_API_URL MINIO_BUCKET; do
      val=$(read_env_key "$ENV_FILE" "$key")
      if [[ -n "$val" ]]; then
        ok "$key is set"
      else
        fail "$key is not set"
        errors=$((errors + 1))
      fi
    done
  else
    fail ".env not found"
    errors=$((errors + 1))
  fi

  header "Summary"

  if [[ "$errors" -gt 0 ]]; then
    fail "$errors issue(s) found. Run 'bash setup-station.sh' to fix."
    exit 1
  else
    ok "All checks passed."
    exit 0
  fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# CLEAN MODE — wipe build artifacts before re-running setup
# ═════════════════════════════════════════════════════════════════════════════

if [[ "$CLEAN" == true ]]; then
  header "Cleaning build artifacts"

  # Station frontend node_modules
  if [[ -d "$STATION_FRONTEND/node_modules" ]]; then
    info "Removing $STATION_FRONTEND/node_modules"
    rm -rf "$STATION_FRONTEND/node_modules"
    ok "Removed station node_modules"
  fi

  ok "Station artifacts cleaned — Dora artifacts will be cleaned in step 5"
  echo ""
fi

# ═════════════════════════════════════════════════════════════════════════════
# SETUP MODE
# ═════════════════════════════════════════════════════════════════════════════

echo -e "\n${BOLD}╔═══════════════════════════════════════════════════════════╗${NC}"
echo -e "${BOLD}║         Station Setup — Tauri App + Dora Dataflows       ║${NC}"
echo -e "${BOLD}╚═══════════════════════════════════════════════════════════╝${NC}\n"

# ── Profile selection (interactive if not passed via --profile) ───────
if [[ -z "$PROFILE" ]]; then
  echo -e "  ${BOLD}Select environment profile:${NC}"
  echo ""
  echo -e "    ${CYAN}1)${NC} dev         — Local development server"
  echo -e "    ${CYAN}2)${NC} production  — Facility production server"
  echo -e "    ${CYAN}3)${NC} custom      — Enter a custom profile name"
  echo ""
  printf "  Choice [1]: "
  read -r profile_choice
  profile_choice="${profile_choice:-1}"

  case "$profile_choice" in
    1|dev)        PROFILE="dev" ;;
    2|prod|production) PROFILE="production" ;;
    3|custom)
      printf "  Profile name: "
      read -r PROFILE
      if [[ -z "$PROFILE" ]]; then
        fail "Profile name cannot be empty"
        exit 1
      fi
      ;;
    *)
      fail "Invalid choice: $profile_choice"
      exit 1
      ;;
  esac
fi

ENV_FILE="$ROOT/.env.${PROFILE}"
info "Profile: ${BOLD}${PROFILE}${NC} (env file: .env.${PROFILE})"
echo ""

# ── Step 1: Preflight checks ────────────────────────────────────────────
header "Step 1/7: Preflight checks"

# Python 3.11+
if ! command -v python3 &>/dev/null; then
  fail "python3 is required but not installed"
  exit 1
fi
pyver=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
if python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)'; then
  ok "python3 found (${pyver})"
else
  fail "Python 3.11+ required (found ${pyver})"
  echo "  Install: sudo apt install python3.12 python3.12-venv"
  exit 1
fi

# Rust toolchain
if ! command -v rustc &>/dev/null; then
  info "Installing Rust toolchain..."
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
  source "$HOME/.cargo/env"
  ok "Rust installed: $(rustc --version)"
else
  ok "Rust found: $(rustc --version)"
fi

if ! command -v cargo &>/dev/null; then
  fail "cargo not found (should come with Rust toolchain)"
  exit 1
fi
ok "cargo found"

# uv
if ! command -v uv &>/dev/null; then
  info "Installing uv..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
  ok "uv installed"
else
  ok "uv found"
fi

# bun
if ! command -v bun &>/dev/null; then
  info "Installing bun..."
  curl -fsSL https://bun.sh/install | bash
  export PATH="$HOME/.bun/bin:$PATH"
  ok "bun installed"
else
  ok "bun found"
fi

# System packages
PACKAGES=(
  # Build essentials
  build-essential pkg-config clang cmake
  # FFmpeg development libraries (for Rust recorder)
  libavcodec-dev libavformat-dev libavutil-dev libswscale-dev libavdevice-dev
  ffmpeg
  # CAN bus & video
  can-utils v4l-utils
  # Python build deps
  python3-dev patchelf
  # Tauri 2 system deps
  libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev libgtk-3-dev
  libssl-dev
  # udev Rust crate (station app uses libudev for device detection)
  libudev-dev
  # pkexec for privileged hardware operations (CAN bring-up, udev rules)
  pkexec
)

missing_pkgs=()
for pkg in "${PACKAGES[@]}"; do
  if ! dpkg -s "$pkg" &>/dev/null 2>&1; then
    missing_pkgs+=("$pkg")
  fi
done

if [[ ${#missing_pkgs[@]} -gt 0 ]]; then
  info "Installing missing system packages: ${missing_pkgs[*]}"
  sudo apt-get update -qq
  sudo apt-get install -y -qq "${missing_pkgs[@]}"
  ok "System packages installed"
else
  ok "All system packages already installed"
fi

# ── Step 2: Cloud API connection ──────────────────────────────────────
header "Step 2/7: Cloud API connection"

# This configures TELEOP_API_URL — the central cloud API (task management,
# auth, station registration). NOT the facility API (port 8100) which handles
# storage provisioning separately.
# Accepts a bare LAN IP (→ http://<ip>:8000), a hostname (→ https://<host>),
# or a full URL (used as-is).

existing_url=$(read_env_key "$ENV_FILE" "TELEOP_API_URL" 2>/dev/null || echo "")
existing_host=$(echo "$existing_url" | grep -oP '//\K[^:/]+' 2>/dev/null || echo "")

if [[ -n "$SERVER_IP" ]]; then
  : # --api-url flag provided
elif [[ -n "$existing_host" ]]; then
  info "Found existing API URL in .env: $existing_url"
  printf "  Use existing config? [Y/n] "
  read -r answer
  if [[ "${answer,,}" != "n" ]]; then
    SERVER_IP="$existing_url"
    BUCKET_NAME=$(read_env_key "$ENV_FILE" "MINIO_BUCKET")
    BUCKET_NAME="${BUCKET_NAME:-teleop-staging}"
  fi
fi

if [[ -z "$SERVER_IP" ]]; then
  echo ""
  info "Enter the cloud API server address."
  info "LAN IP (e.g. 10.0.1.5) or full URL (e.g. https://api.verlet.co)"
  echo ""
  printf "  API server address: "
  read -r SERVER_IP
fi

# Validate
if [[ -z "$SERVER_IP" ]]; then
  fail "Server address is required"
  exit 1
fi

# Build EFFECTIVE_API_URL from the input
if [[ "$SERVER_IP" =~ ^https?:// ]]; then
  # Full URL provided — use as-is
  EFFECTIVE_API_URL="${SERVER_IP%/}"
elif [[ "$SERVER_IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  # Bare IP — LAN setup, default to http + port 8000
  EFFECTIVE_API_URL="http://${SERVER_IP}:8000"
elif [[ "$SERVER_IP" =~ ^[a-zA-Z0-9]([a-zA-Z0-9.-]*[a-zA-Z0-9])?$ ]]; then
  # Hostname — likely cloud/production, default to https (no port)
  EFFECTIVE_API_URL="https://${SERVER_IP}"
else
  fail "Invalid server address: $SERVER_IP"
  exit 1
fi

ok "API URL: $EFFECTIVE_API_URL"

# Test API connectivity
info "Testing API connectivity..."
if curl -sf "${EFFECTIVE_API_URL}/health" -o /dev/null --connect-timeout 5 2>/dev/null; then
  ok "API reachable at ${EFFECTIVE_API_URL}"
else
  warn "API not reachable at ${EFFECTIVE_API_URL}"
  warn "Make sure the API server is running"
fi

# ── Step 3: Write .env ──────────────────────────────────────────────────
header "Step 3/7: Writing .env.${PROFILE}"

# MinIO credentials (MINIO_ENDPOINT, MINIO_ACCESS_KEY, MINIO_SECRET_KEY) are
# provisioned automatically via facility enrollment at runtime.
update_env_key "$ENV_FILE" "TELEOP_API_URL"           "$EFFECTIVE_API_URL"
update_env_key "$ENV_FILE" "MINIO_BUCKET"             "$BUCKET_NAME"
update_env_key "$ENV_FILE" "MINIO_REGION"             "us-east-1"
update_env_key "$ENV_FILE" "RECORDER_DATASET_ROOT"    "$ROOT/recordings"

ok ".env.${PROFILE} written"

# Create recordings directory
mkdir -p "$ROOT/recordings"
ok "recordings/ directory ready"

# ── Step 4: Station app dependencies ────────────────────────────────────
header "Step 4/7: Station app dependencies"

if [[ ! -d "$STATION_FRONTEND" ]]; then
  fail "Station frontend not found at $STATION_FRONTEND"
  exit 1
fi

info "Running bun install..."
if (cd "$STATION_FRONTEND" && bun install 2>&1 | tail -2); then
  ok "Station app dependencies installed"
else
  fail "bun install failed"
  exit 1
fi

# ── Hardware helper (privileged CAN + udev operations via pkexec) ────────
HW_HELPER_SRC="$STATION_FRONTEND/scripts/teleop-hw-helper"
HW_HELPER_DST="/usr/local/bin/teleop-hw-helper"
POLKIT_SRC="$STATION_FRONTEND/polkit/com.verlet.teleop-station.policy"
POLKIT_DST="/usr/share/polkit-1/actions/com.verlet.teleop-station.policy"

if [[ -f "$HW_HELPER_SRC" ]]; then
  if ! cmp -s "$HW_HELPER_SRC" "$HW_HELPER_DST" 2>/dev/null; then
    info "Installing hardware helper to $HW_HELPER_DST..."
    sudo install -m 755 "$HW_HELPER_SRC" "$HW_HELPER_DST"
    ok "Hardware helper installed"
  else
    ok "Hardware helper already up to date"
  fi
else
  warn "Hardware helper source not found at $HW_HELPER_SRC"
fi

if [[ -f "$POLKIT_SRC" ]]; then
  if ! cmp -s "$POLKIT_SRC" "$POLKIT_DST" 2>/dev/null; then
    info "Installing polkit policy..."
    sudo install -m 644 "$POLKIT_SRC" "$POLKIT_DST"
    ok "Polkit policy installed"
  else
    ok "Polkit policy already up to date"
  fi
else
  warn "Polkit policy source not found at $POLKIT_SRC"
fi

# ── USB camera access (udev rule for USBDEVFS_RESET) ─────────────────────
UDEV_USB_SRC="$STATION_FRONTEND/udev/99-teleop-usb-access.rules"
UDEV_USB_DST="/etc/udev/rules.d/99-teleop-usb-access.rules"

if [[ -f "$UDEV_USB_SRC" ]]; then
  if ! cmp -s "$UDEV_USB_SRC" "$UDEV_USB_DST" 2>/dev/null; then
    info "Installing USB camera access udev rule..."
    sudo install -m 644 "$UDEV_USB_SRC" "$UDEV_USB_DST"
    sudo udevadm control --reload-rules
    sudo udevadm trigger --subsystem-match=usb
    ok "USB camera access udev rule installed"
  else
    ok "USB camera access udev rule already up to date"
  fi
else
  warn "USB camera udev rule not found at $UDEV_USB_SRC"
fi

# ── Ensure current user is in video and plugdev groups ────────────────────
for grp in video plugdev; do
  if ! id -nG "$USER" | grep -qw "$grp"; then
    info "Adding $USER to $grp group..."
    sudo usermod -aG "$grp" "$USER"
    ok "Added $USER to $grp group (log out and back in to take effect)"
  else
    ok "$USER already in $grp group"
  fi
done

# ── Step 5: Dora setup ──────────────────────────────────────────────────
header "Step 5/7: Dora setup"

if [[ "$SKIP_DORA" == true ]]; then
  info "Skipped (--skip-dora)"
else
  if [[ ! -f "$DORA_SETUP" ]]; then
    warn "Dora setup script not found at $DORA_SETUP"
    warn "Skipping Dora setup — you can run it manually later"
  else
    info "Running Dora setup (software only)..."
    info "CAN + camera hardware is managed by the station app at runtime."
    DORA_ARGS="--software"
    [[ "$CLEAN" == true ]] && DORA_ARGS="--clean --software"
    bash "$DORA_SETUP" $DORA_ARGS
    ok "Dora setup complete"
  fi
fi

# ── Step 6: Verify connectivity ─────────────────────────────────────────
header "Step 6/7: Verify connectivity"

verify_errors=0

# API health
if curl -sf "${EFFECTIVE_API_URL}/health" -o /dev/null --connect-timeout 5 2>/dev/null; then
  ok "API health check passed"
else
  warn "API health check failed (server may not be running)"
  verify_errors=$((verify_errors + 1))
fi

info "MinIO credentials will be provisioned automatically via facility enrollment"

if [[ "$verify_errors" -eq 0 ]]; then
  ok "All connectivity checks passed"
else
  warn "$verify_errors connectivity check(s) failed — server may not be running yet"
fi

# ── Step 7: Summary ────────────────────────────────────────────────────
header "Setup Complete"

echo ""
printf "  ${BOLD}Station is configured and ready.${NC}\n"
echo ""
printf "  ${BOLD}${CYAN}── Configured Endpoints ──${NC}\n"
printf "  ${BOLD}%-22s${NC} %s\n" "Cloud API:"        "$EFFECTIVE_API_URL"
printf "  ${BOLD}%-22s${NC} %s\n" "MinIO Bucket:"     "$BUCKET_NAME"
printf "  ${BOLD}%-22s${NC} %s\n" "Storage:"          "Via facility enrollment"
printf "  ${BOLD}%-22s${NC} %s\n" "Recordings:"       "$ROOT/recordings"
printf "  ${BOLD}%-22s${NC} %s\n" "Profile:"          "$PROFILE"
echo ""
printf "  ${BOLD}${CYAN}── Next Steps ──${NC}\n"
echo ""
echo -e "  1. Launch the station app:"
echo -e "     ${CYAN}cd frontend/station && TELEOP_PROFILE=${PROFILE} bun run tauri dev${NC}"
echo ""
echo -e "  2. The app will open a registration wizard."
echo -e "     Register this station, then wait for admin approval"
echo -e "     in the facility webapp."
echo ""
if [[ "$SKIP_DORA" == true ]]; then
  echo -e "  3. When ready for Dora dataflows, run:"
  echo -e "     ${CYAN}bash backend/products/station/dora/setup.sh --software${NC}"
  echo ""
fi
echo -e "  ${DIM}Verify at any time: bash setup-station.sh --check${NC}"
echo ""
