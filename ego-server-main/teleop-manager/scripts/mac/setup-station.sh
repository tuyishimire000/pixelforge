#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# setup-station.sh — Station computer onboarding (macOS)
#
# Sets up a macOS station computer to run the Tauri station app and
# (optionally) Dora dataflows. The station connects to a facility server
# over LAN for the API and MinIO object storage.
#
# Usage:
#   bash setup-station.sh                          # Interactive (profile + server IP + creds)
#   bash setup-station.sh --profile dev            # Skip profile prompt
#   bash setup-station.sh --server-ip 10.0.1.5     # Skip server IP prompt
#   bash setup-station.sh --check                  # Verify only, no install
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
SKIP_DORA=false
PROFILE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --server-ip)   SERVER_IP="$2"; shift 2 ;;
    --bucket)      BUCKET_NAME="$2"; shift 2 ;;
    --check)       CHECK_ONLY=true; shift ;;
    --skip-dora)   SKIP_DORA=true; shift ;;
    --profile)     PROFILE="$2"; shift 2 ;;
    --help|-h)
      echo "Usage: bash setup-station.sh [OPTIONS]"
      echo ""
      echo "Options:"
      echo "  --server-ip <addr>   Facility server IP (prompted if omitted)"
      echo "  --bucket <name>      MinIO bucket name (default: teleop-staging)"
      echo "  --profile <name>     Profile name (dev, production, etc.) for isolated config"
      echo "  --check              Verify existing setup without installing"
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

# ═════════════════════════════════════════════════════════════════════════════
# CHECK MODE
# ═════════════════════════════════════════════════════════════════════════════

if [[ "$CHECK_ONLY" == true ]]; then
  echo -e "\n${BOLD}╔═══════════════════════════════════════════════════════════╗${NC}"
  echo -e "${BOLD}║       Station Setup (macOS) — Verification Check         ║${NC}"
  echo -e "${BOLD}╚═══════════════════════════════════════════════════════════╝${NC}\n"

  errors=0

  header "System tools"

  # Xcode Command Line Tools
  if xcode-select -p &>/dev/null; then
    ok "Xcode Command Line Tools installed"
  else
    fail "Xcode Command Line Tools not installed"
    errors=$((errors + 1))
  fi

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

  header "Homebrew packages"

  brew_pkgs=(cmake pkg-config ffmpeg)
  for pkg in "${brew_pkgs[@]}"; do
    if brew list "$pkg" &>/dev/null 2>&1; then
      ok "$pkg"
    else
      fail "$pkg: not installed"
      errors=$((errors + 1))
    fi
  done

  header "Server connectivity"

  local_server_ip=$(read_env_key "$ENV_FILE" "TELEOP_API_URL" | sed 's|.*//||;s|:.*||' 2>/dev/null || echo "")
  if [[ -z "$local_server_ip" ]]; then
    local_server_ip=$(read_env_key "$ENV_FILE" "MINIO_ENDPOINT" | sed 's|.*//||;s|:.*||' 2>/dev/null || echo "")
  fi

  if [[ -n "$local_server_ip" ]]; then
    info "Server IP from .env: $local_server_ip"
    if curl -sf "http://${local_server_ip}:8000/health" -o /dev/null --connect-timeout 3 2>/dev/null; then
      ok "API reachable at http://${local_server_ip}:8000"
    else
      fail "API not reachable at http://${local_server_ip}:8000"
      errors=$((errors + 1))
    fi
    if curl -sf "http://${local_server_ip}:9000/minio/health/live" -o /dev/null --connect-timeout 3 2>/dev/null; then
      ok "MinIO reachable at http://${local_server_ip}:9000"
    else
      fail "MinIO not reachable at http://${local_server_ip}:9000"
      errors=$((errors + 1))
    fi
  else
    warn "No server IP found in .env — run setup first"
    errors=$((errors + 1))
  fi

  header "Station app"

  if [[ -d "$STATION_FRONTEND/node_modules" ]]; then
    ok "node_modules present"
  else
    fail "node_modules missing (run bun install)"
    errors=$((errors + 1))
  fi

  header "Environment"

  if [[ -f "$ENV_FILE" ]]; then
    ok ".env exists"
    for key in MINIO_ENDPOINT MINIO_ACCESS_KEY MINIO_SECRET_KEY MINIO_BUCKET; do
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
# SETUP MODE
# ═════════════════════════════════════════════════════════════════════════════

echo -e "\n${BOLD}╔═══════════════════════════════════════════════════════════╗${NC}"
echo -e "${BOLD}║    Station Setup (macOS) — Tauri App + Dora Dataflows    ║${NC}"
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

# Xcode Command Line Tools (required for Tauri on macOS)
if ! xcode-select -p &>/dev/null; then
  info "Installing Xcode Command Line Tools..."
  xcode-select --install
  echo ""
  warn "Xcode CLT installer launched. Please complete the installation,"
  warn "then re-run this script."
  exit 0
else
  ok "Xcode Command Line Tools found"
fi

# Homebrew
if ! command -v brew &>/dev/null; then
  fail "Homebrew is required but not installed"
  echo "  Install: /bin/bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)\""
  exit 1
fi
ok "Homebrew found"

# Python 3.11+
if ! command -v python3 &>/dev/null; then
  fail "python3 is required but not installed"
  echo "  Install: brew install python@3.12"
  exit 1
fi
pyver=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
if python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)'; then
  ok "python3 found (${pyver})"
else
  fail "Python 3.11+ required (found ${pyver})"
  echo "  Install: brew install python@3.12"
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

# Homebrew packages (macOS equivalents of the Linux system packages)
BREW_PACKAGES=(
  cmake
  pkg-config
  ffmpeg
)

missing_pkgs=()
for pkg in "${BREW_PACKAGES[@]}"; do
  if ! brew list "$pkg" &>/dev/null 2>&1; then
    missing_pkgs+=("$pkg")
  fi
done

if [[ ${#missing_pkgs[@]} -gt 0 ]]; then
  info "Installing missing Homebrew packages: ${missing_pkgs[*]}"
  brew install "${missing_pkgs[@]}"
  ok "Homebrew packages installed"
else
  ok "All Homebrew packages already installed"
fi

# ── Step 2: Server connection ───────────────────────────────────────────
header "Step 2/7: Server connection"

if [[ -z "$SERVER_IP" ]]; then
  # Try to read from existing .env
  existing_ip=$(read_env_key "$ENV_FILE" "MINIO_ENDPOINT" | sed 's|.*//||;s|:.*||' 2>/dev/null || echo "")
  if [[ -n "$existing_ip" && "$existing_ip" != "localhost" ]]; then
    info "Found server IP in existing .env: $existing_ip"
    printf "  Use this IP? [Y/n] "
    read -r answer
    answer=$(echo "$answer" | tr '[:upper:]' '[:lower:]')
    if [[ "$answer" != "n" ]]; then
      SERVER_IP="$existing_ip"
    fi
  fi

  if [[ -z "$SERVER_IP" ]]; then
    echo ""
    info "Enter the facility server IP address."
    info "This is the LAN IP printed at the end of setup-facility.sh."
    echo ""
    printf "  Server IP: "
    read -r SERVER_IP
  fi
fi

if [[ -z "$SERVER_IP" ]]; then
  fail "Server IP is required"
  exit 1
fi

if [[ ! "$SERVER_IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  fail "Invalid IP address: $SERVER_IP"
  exit 1
fi

ok "Server IP: $SERVER_IP"

# Test API connectivity
info "Testing API connectivity..."
if curl -sf "http://${SERVER_IP}:8000/health" -o /dev/null --connect-timeout 5 2>/dev/null; then
  ok "API reachable at http://${SERVER_IP}:8000"
else
  warn "API not reachable at http://${SERVER_IP}:8000"
  warn "Make sure the facility server is running (bash setup-facility.sh start)"
fi

# Test MinIO connectivity
info "Testing MinIO connectivity..."
if curl -sf "http://${SERVER_IP}:9000/minio/health/live" -o /dev/null --connect-timeout 5 2>/dev/null; then
  ok "MinIO reachable at http://${SERVER_IP}:9000"
else
  warn "MinIO not reachable at http://${SERVER_IP}:9000"
  warn "Make sure the facility server is running (bash setup-facility.sh start)"
fi

# Prompt for MinIO credentials
MINIO_ACCESS_KEY=$(read_env_key "$ENV_FILE" "MINIO_ACCESS_KEY")
MINIO_SECRET_KEY=$(read_env_key "$ENV_FILE" "MINIO_SECRET_KEY")

if [[ -z "$MINIO_ACCESS_KEY" || -z "$MINIO_SECRET_KEY" ]]; then
  echo ""
  info "Enter the MinIO service account credentials."
  info "These are printed at the end of setup-facility.sh under"
  info "'Service Account (stations + backend)' or in .minio-credentials."
  echo ""
  printf "  MINIO_ACCESS_KEY: "
  read -r MINIO_ACCESS_KEY
  printf "  MINIO_SECRET_KEY: "
  read -rs MINIO_SECRET_KEY
  echo ""

  if [[ -z "$MINIO_ACCESS_KEY" || -z "$MINIO_SECRET_KEY" ]]; then
    fail "MinIO credentials are required"
    exit 1
  fi
  ok "MinIO credentials received"
else
  ok "MinIO credentials already in .env"
fi

# ── Step 3: Write .env ──────────────────────────────────────────────────
header "Step 3/7: Writing .env.${PROFILE}"

update_env_key "$ENV_FILE" "MINIO_ENDPOINT"          "http://${SERVER_IP}:9000"
update_env_key "$ENV_FILE" "MINIO_ACCESS_KEY"         "$MINIO_ACCESS_KEY"
update_env_key "$ENV_FILE" "MINIO_SECRET_KEY"         "$MINIO_SECRET_KEY"
update_env_key "$ENV_FILE" "MINIO_BUCKET"             "$BUCKET_NAME"
update_env_key "$ENV_FILE" "MINIO_REGION"             "us-east-1"
update_env_key "$ENV_FILE" "RECORDER_DATASET_ROOT"    "$ROOT/recordings"
update_env_key "$ENV_FILE" "TELEOP_API_URL"           "http://${SERVER_IP}:8000"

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
    bash "$DORA_SETUP" --software
    ok "Dora setup complete"
  fi
fi

# ── Step 6: Verify connectivity ─────────────────────────────────────────
header "Step 6/7: Verify connectivity"

verify_errors=0

# API health
if curl -sf "http://${SERVER_IP}:8000/health" -o /dev/null --connect-timeout 5 2>/dev/null; then
  ok "API health check passed"
else
  warn "API health check failed (server may not be running)"
  verify_errors=$((verify_errors + 1))
fi

# MinIO health
if curl -sf "http://${SERVER_IP}:9000/minio/health/live" -o /dev/null --connect-timeout 5 2>/dev/null; then
  ok "MinIO health check passed"
else
  warn "MinIO health check failed (server may not be running)"
  verify_errors=$((verify_errors + 1))
fi

# Test S3 credentials by listing the bucket
info "Testing MinIO credentials..."
s3_result=$(python3 -c "
import sys
try:
    import boto3
    from botocore.config import Config
    s3 = boto3.client('s3',
        endpoint_url='http://${SERVER_IP}:9000',
        aws_access_key_id='${MINIO_ACCESS_KEY}',
        aws_secret_access_key='${MINIO_SECRET_KEY}',
        region_name='us-east-1',
        config=Config(signature_version='s3v4'))
    s3.head_bucket(Bucket='${BUCKET_NAME}')
    print('ok')
except ImportError:
    print('skip')
except Exception as e:
    print('fail')
" 2>/dev/null || echo "fail")

if [[ "$s3_result" == "ok" ]]; then
  ok "MinIO credentials verified — bucket '${BUCKET_NAME}' accessible"
elif [[ "$s3_result" == "skip" ]]; then
  info "boto3 not available — skipping credential verification"
else
  warn "MinIO credential verification failed"
  verify_errors=$((verify_errors + 1))
fi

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
printf "  ${BOLD}%-22s${NC} %s\n" "Server API:"      "http://${SERVER_IP}:8000"
printf "  ${BOLD}%-22s${NC} %s\n" "MinIO S3:"         "http://${SERVER_IP}:9000"
printf "  ${BOLD}%-22s${NC} %s\n" "MinIO Bucket:"     "$BUCKET_NAME"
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
