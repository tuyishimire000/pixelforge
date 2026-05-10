#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# setup.sh — Unified onboarding for teleop-manager
#
# Takes a fresh clone to a fully working dev environment in 10 steps:
#   1. System dependencies     6.  Webapp JS deps
#   2. Environment files       7.  PostgreSQL
#   3. API Python deps         8.  MinIO
#   4. Dora Python deps        9.  Database migrations
#   5. Station JS deps         10. Dora Rust recorder
#
# Usage:
#   bash setup.sh                # deps + env + migrations only (no local Postgres/MinIO)
#   bash setup.sh --dev          # full local dev setup: also starts Postgres + MinIO
#   bash setup.sh --check        # validate only, don't install/modify
#   bash setup.sh --skip-dora    # skip Dora venv + Rust recorder (steps 4, 9)
#   bash setup.sh --skip-station # skip Station JS deps (step 5)
#   bash setup.sh --help         # show usage
#
# Prerequisites: bash scripts/dev/bootstrap.sh    install system-level deps (blank machine)
# After setup:   bash scripts/dev/dev.sh          start all services (local dev)
#                bash scripts/dev/dev.sh status   check service health
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

# ── Resolve paths ────────────────────────────────────────────────────────────
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT/.env"
ENV_EXAMPLE="$ROOT/.env.example"
API_DIR="$ROOT/backend"
API_ENV="$API_DIR/.env"
DORA_DIR="$ROOT/backend/products/station/dora"
DORA_VENV="$DORA_DIR/.venv"
STATION_DIR="$ROOT/frontend/station"
RECORDER_DIR="$DORA_DIR/operators/rust/teleop_recorder"
DC_FILE="$ROOT/docker-compose.minio.yml"

# Docker Compose project name isolates dev containers/volumes from facility
DC_PROJECT="teleop-dev"
DC_CMD="docker compose -p $DC_PROJECT --env-file $ENV_FILE -f $DC_FILE"

# Ensure cargo/dora venv are visible for check & install steps
export PATH="$HOME/.cargo/bin:$HOME/.local/bin:${DORA_VENV}/bin:$PATH"

# ── Colours ──────────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; BOLD='\033[1m'; DIM='\033[2m'; NC='\033[0m'

ok()     { printf "  ${GREEN}[ok]${NC}    %s\n" "$*"; }
warn()   { printf "  ${YELLOW}[warn]${NC}  %s\n" "$*"; }
fail()   { printf "  ${RED}[fail]${NC}  %s\n" "$*"; }
info()   { printf "  ${CYAN}[info]${NC}  %s\n" "$*"; }
header() { printf "\n${BOLD}── %s ──${NC}\n" "$*"; }

ERRORS=0
WARNINGS=0
error()   { fail "$*"; ERRORS=$((ERRORS + 1)); }
warning() { warn "$*"; WARNINGS=$((WARNINGS + 1)); }

# ── Parse flags ──────────────────────────────────────────────────────────────
CHECK_ONLY=false
SKIP_DORA=false
SKIP_STATION=false
DEV_MODE=false

for arg in "$@"; do
    case "$arg" in
        --check)        CHECK_ONLY=true ;;
        --dev)          DEV_MODE=true ;;
        --skip-dora)    SKIP_DORA=true ;;
        --skip-station) SKIP_STATION=true ;;
        --help|-h)
            echo "Usage: bash setup.sh [--dev] [--check] [--skip-dora] [--skip-station] [--help]"
            echo ""
            echo "  --dev            Full local dev setup: start PostgreSQL + MinIO Docker"
            echo "                   Without --dev, only deps/env/migrations are set up"
            echo "                   (for stations or machines where DB/MinIO run elsewhere)"
            echo "  --check          Validate everything without installing/modifying"
            echo "  --skip-dora      Skip Dora venv + Rust recorder (steps 4, 9)"
            echo "  --skip-station   Skip Station JS deps (step 5)"
            echo "  --help           Show this help message"
            echo ""
            echo "Steps:"
            echo "  1.  System dependencies (Python, uv, Rust, cargo, maturin, dora, psql, bun, docker, FFmpeg)"
            echo "  2.  Environment files (.env from .env.example, derive backend/.env, generate secrets)"
            echo "  3.  API Python dependencies (cd backend && uv sync --extra dev)"
            echo "  4.  Dora Python dependencies (cd backend/products/station/dora && uv sync)       [--skip-dora skips]"
            echo "  5.  Station JS dependencies (cd frontend/station && bun install)  [--skip-station skips]"
            echo "  6.  Webapp JS dependencies (cd frontend/webapp && bun install)"
            echo "  7.  PostgreSQL (start, create databases)            [--dev only]"
            echo "  8.  MinIO (docker compose up, validate bucket)      [--dev only]"
            echo "  9.  Database migrations (alembic upgrade head)"
            echo "  10. Dora Rust recorder (maturin develop --release)       [--skip-dora skips]"
            echo ""
            echo "After setup:  bash scripts/dev/dev.sh          start all services"
            echo "              bash scripts/dev/dev.sh status   check service health"
            echo ""
            echo "For hardware setup (CAN bus, cameras, udev):  cd backend/products/station/dora && ./setup.sh"
            exit 0
            ;;
        *) fail "Unknown flag: $arg"; exit 1 ;;
    esac
done

TOTAL_STEPS=10
if [[ "$SKIP_DORA" == true ]]; then
    TOTAL_STEPS=$((TOTAL_STEPS - 2))
fi
if [[ "$SKIP_STATION" == true ]]; then
    TOTAL_STEPS=$((TOTAL_STEPS - 1))
fi

# Track current step number for display
STEP=0
next_step() {
    STEP=$((STEP + 1))
    header "$STEP/$TOTAL_STEPS  $1"
}

# ── Helpers ──────────────────────────────────────────────────────────────────

# Read a key=value from a file (first match). Returns empty string if not found.
env_val() {
    local file="$1" key="$2"
    grep "^${key}=" "$file" 2>/dev/null | head -1 | cut -d= -f2- || true
}

# Mask a secret for display (show first 4 chars + ****)
mask() {
    local val="$1"
    if [[ ${#val} -le 4 ]]; then
        echo "****"
    else
        echo "${val:0:4}****"
    fi
}

# Check if a command exists and print status
check_cmd() {
    local label="$1" cmd="${2:-$1}"
    if command -v "$cmd" &>/dev/null; then
        local ver
        ver=$("$cmd" --version 2>&1 | head -1) || ver="(version unknown)"
        ok "$label: $ver"
        return 0
    else
        return 1
    fi
}

# ═════════════════════════════════════════════════════════════════════════════
# STEP 1: SYSTEM DEPENDENCIES
# ═════════════════════════════════════════════════════════════════════════════
next_step "System dependencies"

# ── Python 3.11+ ─────────────────────────────────────────────────────────────
if command -v python3 &>/dev/null; then
    PY_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
    PY_MAJOR=$(echo "$PY_VERSION" | cut -d. -f1)
    PY_MINOR=$(echo "$PY_VERSION" | cut -d. -f2)
    if (( PY_MAJOR >= 3 && PY_MINOR >= 11 )); then
        ok "Python $PY_VERSION"
    else
        error "Python >= 3.11 required, found $PY_VERSION"
    fi
else
    error "python3 not found — run 'bash scripts/dev/bootstrap.sh' first to install system dependencies"
fi

# ── uv ───────────────────────────────────────────────────────────────────────
if command -v uv &>/dev/null; then
    ok "uv $(uv --version 2>/dev/null | head -1)"
elif [[ "$CHECK_ONLY" == true ]]; then
    error "uv not found (install: curl -LsSf https://astral.sh/uv/install.sh | sh)"
else
    info "Installing uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
    ok "uv installed"
fi

# ── Rust toolchain ───────────────────────────────────────────────────────────
if command -v rustc &>/dev/null; then
    ok "Rust: $(rustc --version 2>&1)"
elif [[ "$SKIP_DORA" == true ]]; then
    info "Rust not found (skipped — not needed without Dora)"
elif [[ "$CHECK_ONLY" == true ]]; then
    warning "Rust not found (install: curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh)"
else
    info "Installing Rust toolchain..."
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
    source "$HOME/.cargo/env"
    # Re-export PATH so cargo, maturin, and dora are findable for the rest of the script
    export PATH="$HOME/.cargo/bin:$HOME/.local/bin:${DORA_VENV}/bin:$PATH"
    ok "Rust installed: $(rustc --version)"
fi

# ── cargo ────────────────────────────────────────────────────────────────────
if command -v cargo &>/dev/null; then
    ok "cargo: $(cargo --version 2>&1 | head -1)"
elif [[ "$SKIP_DORA" == true ]]; then
    info "cargo not found (skipped — not needed without Dora)"
else
    error "cargo not found (should have been installed with Rust)"
fi

# ── maturin ──────────────────────────────────────────────────────────────────
if [[ "$SKIP_DORA" == false ]]; then
    if command -v maturin &>/dev/null; then
        ok "maturin: $(maturin --version 2>&1 | head -1)"
    elif [[ "$CHECK_ONLY" == true ]]; then
        warning "maturin not found (install: uv tool install maturin)"
    else
        info "Installing maturin..."
        uv tool install maturin
        ok "maturin installed"
    fi
fi

# ── dora CLI ─────────────────────────────────────────────────────────────────
if [[ "$SKIP_DORA" == false ]]; then
    if command -v dora &>/dev/null; then
        ok "dora: $(dora --version 2>&1 | head -1)"
    elif [[ "$CHECK_ONLY" == true ]]; then
        warning "dora CLI not found (install: cargo install dora-cli --locked)"
    elif command -v cargo &>/dev/null; then
        info "Installing dora CLI (this may take a few minutes)..."
        cargo install dora-cli --locked
        ok "dora CLI installed"
    else
        warning "Cannot install dora CLI — cargo not available"
    fi
fi

# ── psql ─────────────────────────────────────────────────────────────────────
if command -v psql &>/dev/null; then
    ok "psql: $(psql --version 2>/dev/null | head -1)"
else
    error "psql not found — run 'bash scripts/dev/bootstrap.sh' first, or: sudo apt install postgresql-client"
fi

# ── bun ──────────────────────────────────────────────────────────────────────
if [[ "$SKIP_STATION" == false ]]; then
    if command -v bun &>/dev/null; then
        ok "bun: $(bun --version 2>/dev/null)"
    elif [[ "$CHECK_ONLY" == true ]]; then
        warning "bun not found (install: curl -fsSL https://bun.sh/install | bash)"
    else
        info "Installing bun..."
        curl -fsSL https://bun.sh/install | bash
        export PATH="$HOME/.bun/bin:$PATH"
        ok "bun installed"
    fi
fi

# ── docker ───────────────────────────────────────────────────────────────────
if command -v docker &>/dev/null; then
    ok "docker: $(docker --version 2>&1 | head -1)"
else
    warning "docker not found — MinIO step will be skipped"
fi

# ── System packages (apt) ────────────────────────────────────────────────────
SYSTEM_PACKAGES=(
    build-essential
    pkg-config
    clang
    cmake
    # FFmpeg development libraries (for Rust H.264 encoder)
    libavcodec-dev
    libavformat-dev
    libavutil-dev
    libswscale-dev
    libavdevice-dev
    ffmpeg
    # Hardware (CAN bus + video)
    can-utils
    v4l-utils
    # Python build deps
    python3-dev
    patchelf
)

# Tauri desktop app system deps (only when station is not skipped)
if [[ "$SKIP_STATION" == false ]]; then
    SYSTEM_PACKAGES+=(
        # Tauri 2 required libraries
        libwebkit2gtk-4.1-dev
        libayatana-appindicator3-dev
        librsvg2-dev
        libgtk-3-dev
        libssl-dev
        # udev Rust crate (Tauri station uses libudev for device detection)
        libudev-dev
        # pkexec for privileged hardware operations (CAN bring-up, udev rules)
        pkexec
    )
fi

missing_pkgs=()
for pkg in "${SYSTEM_PACKAGES[@]}"; do
    if ! dpkg -s "$pkg" &>/dev/null 2>&1; then
        missing_pkgs+=("$pkg")
    fi
done

if [[ ${#missing_pkgs[@]} -gt 0 ]]; then
    if [[ "$CHECK_ONLY" == true ]]; then
        warning "Missing system packages: ${missing_pkgs[*]}"
    else
        info "Installing missing system packages: ${missing_pkgs[*]}"
        sudo apt-get update -qq
        sudo apt-get install -y -qq "${missing_pkgs[@]}"
        ok "System packages installed"
    fi
else
    ok "All system packages present"
fi

# ── FFmpeg binary ───────────────────────────────────────────────────────────
if command -v ffmpeg &>/dev/null; then
    ok "FFmpeg: $(ffmpeg -version 2>&1 | head -1)"
else
    warning "FFmpeg not found (should have been installed with system packages above)"
fi

# Bail early on critical errors (Python, uv, psql)
if (( ERRORS > 0 )); then
    echo ""
    fail "$ERRORS critical error(s) in system dependencies — fix them and re-run."
    exit 1
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 2: ENVIRONMENT FILES
# ═════════════════════════════════════════════════════════════════════════════
next_step "Environment files"

if [[ ! -f "$ENV_EXAMPLE" ]]; then
    error ".env.example not found at $ROOT — cannot proceed"
    exit 1
fi

if [[ "$CHECK_ONLY" == true ]]; then
    if [[ -f "$ENV_FILE" ]]; then
        ok ".env exists"
    else
        error ".env does not exist (run without --check to generate)"
    fi
    if [[ -f "$API_ENV" ]]; then
        # Check sync (backend/.env only gets TELEOP_* — MINIO_* would cause pydantic extra_forbidden)
        expected_api=$(grep -E '^TELEOP_' "$ENV_FILE" 2>/dev/null | sort || true)
        existing_api=$(grep -E '^TELEOP_' "$API_ENV" 2>/dev/null | sort || true)
        if [[ "$existing_api" == "$expected_api" ]]; then
            ok "backend/.env in sync with root .env"
        else
            warning "backend/.env out of sync with root .env (run without --check to update)"
        fi
    else
        warning "backend/.env does not exist (run without --check to generate)"
    fi
else
    # Create .env from example if missing
    if [[ ! -f "$ENV_FILE" ]]; then
        info "Creating .env from .env.example..."
        cp "$ENV_EXAMPLE" "$ENV_FILE"
        ok ".env created"
    else
        ok ".env exists"
    fi

    # Merge keys present in .env.example but missing from .env
    ADDED=0
    while IFS= read -r line; do
        [[ -z "$line" || "$line" =~ ^# ]] && continue
        key="${line%%=*}"
        if ! grep -q "^${key}=" "$ENV_FILE" 2>/dev/null; then
            echo "$line" >> "$ENV_FILE"
            info "Added missing key: $key"
            ADDED=$((ADDED + 1))
        fi
    done < <(grep -E '^[A-Z_]+=' "$ENV_EXAMPLE")
    if (( ADDED > 0 )); then
        ok "Added $ADDED missing key(s) to .env"
    fi

    # Generate JWT secret if placeholder or missing
    jwt_val=$(env_val "$ENV_FILE" "TELEOP_JWT_SECRET")
    if [[ -z "$jwt_val" || "$jwt_val" == "<generated-at-setup>" ]]; then
        secret=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))" 2>/dev/null \
                 || openssl rand -base64 32 2>/dev/null \
                 || head -c 32 /dev/urandom | base64)
        if grep -q "^TELEOP_JWT_SECRET=" "$ENV_FILE" 2>/dev/null; then
            tmpfile=$(mktemp)
            while IFS= read -r line; do
                if [[ "$line" == TELEOP_JWT_SECRET=* ]]; then
                    echo "TELEOP_JWT_SECRET=${secret}"
                else
                    echo "$line"
                fi
            done < "$ENV_FILE" > "$tmpfile"
            mv "$tmpfile" "$ENV_FILE"
        else
            echo "TELEOP_JWT_SECRET=${secret}" >> "$ENV_FILE"
        fi
        ok "Generated JWT secret"
    else
        ok "JWT secret already set"
    fi

    # Generate worker API secret if placeholder or missing
    worker_secret_val=$(env_val "$ENV_FILE" "WORKER_API_SECRET")
    if [[ -z "$worker_secret_val" || "$worker_secret_val" == "<generated-at-setup>" ]]; then
        worker_secret=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))" 2>/dev/null \
                        || openssl rand -base64 32 2>/dev/null \
                        || head -c 32 /dev/urandom | base64)
        if grep -q "^WORKER_API_SECRET=" "$ENV_FILE" 2>/dev/null; then
            tmpfile=$(mktemp)
            while IFS= read -r line; do
                if [[ "$line" == WORKER_API_SECRET=* ]]; then
                    echo "WORKER_API_SECRET=${worker_secret}"
                else
                    echo "$line"
                fi
            done < "$ENV_FILE" > "$tmpfile"
            mv "$tmpfile" "$ENV_FILE"
        else
            echo "WORKER_API_SECRET=${worker_secret}" >> "$ENV_FILE"
        fi
        ok "Generated worker API secret"
    else
        ok "Worker API secret already set"
    fi

    # Prompt for Resend API key if not set
    resend_val=$(env_val "$ENV_FILE" "TELEOP_RESEND_API_KEY")
    if [[ -z "$resend_val" ]]; then
        echo ""
        printf "  ${CYAN}Email notifications require a Resend API key.${NC}\n"
        printf "  Get one at ${BOLD}https://resend.com${NC}\n"
        printf "  ${DIM}(press Enter to skip — emails will be disabled)${NC}\n"
        printf "  Resend API key: "
        read -r resend_input
        if [[ -n "$resend_input" ]]; then
            if grep -q "^TELEOP_RESEND_API_KEY=" "$ENV_FILE" 2>/dev/null; then
                tmpfile=$(mktemp)
                while IFS= read -r line; do
                    if [[ "$line" == TELEOP_RESEND_API_KEY=* ]]; then
                        echo "TELEOP_RESEND_API_KEY=${resend_input}"
                    else
                        echo "$line"
                    fi
                done < "$ENV_FILE" > "$tmpfile"
                mv "$tmpfile" "$ENV_FILE"
            else
                echo "TELEOP_RESEND_API_KEY=${resend_input}" >> "$ENV_FILE"
            fi
            ok "Resend API key set"
        else
            info "Skipped — email notifications disabled"
        fi
    else
        ok "Resend API key already set ($(mask "$resend_val"))"
    fi

    # Prompt for app URL if still default
    app_url_val=$(env_val "$ENV_FILE" "TELEOP_APP_URL")
    if [[ -z "$app_url_val" || "$app_url_val" == "http://localhost:3000" ]]; then
        echo ""
        printf "  ${CYAN}App URL used in email links (invite, password reset).${NC}\n"
        printf "  ${DIM}(press Enter for default: https://verlet.co)${NC}\n"
        printf "  App URL: "
        read -r url_input
        url_input="${url_input:-https://verlet.co}"
        if grep -q "^TELEOP_APP_URL=" "$ENV_FILE" 2>/dev/null; then
            tmpfile=$(mktemp)
            while IFS= read -r line; do
                if [[ "$line" == TELEOP_APP_URL=* ]]; then
                    echo "TELEOP_APP_URL=${url_input}"
                else
                    echo "$line"
                fi
            done < "$ENV_FILE" > "$tmpfile"
            mv "$tmpfile" "$ENV_FILE"
        else
            echo "TELEOP_APP_URL=${url_input}" >> "$ENV_FILE"
        fi
        ok "App URL set to ${url_input}"
    else
        ok "App URL already set ($app_url_val)"
    fi

    # Auto-replace RECORDER_DATASET_ROOT placeholder with actual path
    recorder_root=$(env_val "$ENV_FILE" "RECORDER_DATASET_ROOT")
    if [[ -z "$recorder_root" || "$recorder_root" == */path/to/* ]]; then
        tmpfile=$(mktemp)
        found=false
        while IFS= read -r line; do
            if [[ "$line" == RECORDER_DATASET_ROOT=* ]]; then
                echo "RECORDER_DATASET_ROOT=$ROOT/recordings"
                found=true
            else
                echo "$line"
            fi
        done < "$ENV_FILE" > "$tmpfile"
        if [[ "$found" == false ]]; then
            echo "RECORDER_DATASET_ROOT=$ROOT/recordings" >> "$tmpfile"
        fi
        mv "$tmpfile" "$ENV_FILE"
        ok "RECORDER_DATASET_ROOT set to $ROOT/recordings"
    fi

    # Derive backend/.env (TELEOP_* only — MINIO_* would cause pydantic extra_forbidden)
    api_content=$(grep -E '^TELEOP_' "$ENV_FILE" 2>/dev/null || true)
    if [[ -n "$api_content" ]]; then
        tmpfile=$(mktemp)
        echo "$api_content" > "$tmpfile"
        if cmp -s "$tmpfile" "$API_ENV" 2>/dev/null; then
            rm -f "$tmpfile"
            ok "backend/.env already in sync"
        else
            mv "$tmpfile" "$API_ENV"
            ok "backend/.env derived from root .env"
        fi
    else
        error "No TELEOP_* vars found in root .env"
    fi
fi

# Validate required keys
if [[ -f "$ENV_FILE" ]]; then
    REQUIRED_KEYS=(
        TELEOP_DATABASE_URL
        TELEOP_JWT_SECRET
        TELEOP_JWT_ALGORITHM
        WORKER_API_SECRET
    )
    MISSING=()
    for key in "${REQUIRED_KEYS[@]}"; do
        val=$(env_val "$ENV_FILE" "$key")
        if [[ -z "$val" || "$val" == "<generated-at-setup>" ]]; then
            MISSING+=("$key")
        fi
    done
    if (( ${#MISSING[@]} > 0 )); then
        error "Missing or placeholder keys in .env: ${MISSING[*]}"
    else
        ok "All required keys present"
    fi

    # Storage: need either R2 or MinIO configured
    r2_configured=false
    minio_configured=false
    if [[ -n "$(env_val "$ENV_FILE" "R2_ENDPOINT_URL")" ]]; then
        r2_configured=true
    fi
    if [[ -n "$(env_val "$ENV_FILE" "MINIO_ENDPOINT")" ]]; then
        minio_configured=true
    fi

    if [[ "$r2_configured" == true ]]; then
        ok "Storage: R2 configured (production)"
    elif [[ "$minio_configured" == true ]]; then
        ok "Storage: MinIO configured (local dev)"
    else
        warning "No storage configured. Set R2_* vars for cloud upload or MINIO_* for local dev."
        warning "Stations will auto-provision from the cloud API on first approval."
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 3: API PYTHON DEPENDENCIES
# ═════════════════════════════════════════════════════════════════════════════
next_step "API Python dependencies"

if [[ "$CHECK_ONLY" == true ]]; then
    if [[ -d "$API_DIR/.venv" ]]; then
        ok "API venv exists"
    else
        warning "API venv not found (run without --check to install)"
    fi
else
    info "Syncing API dependencies (including dev/test)..."
    (cd "$API_DIR" && uv sync --extra dev --quiet 2>&1)
    ok "API dependencies installed"
fi

# Verify critical imports
IMPORT_CHECK=$(cd "$API_DIR" && uv run python3 -c "
import importlib, sys
missing = []
for mod in ['fastapi', 'uvicorn', 'sqlalchemy', 'asyncpg', 'alembic', 'pydantic_settings', 'jose', 'passlib', 'nacl']:
    try:
        importlib.import_module(mod)
    except ImportError:
        missing.append(mod)
if missing:
    print('MISSING:' + ','.join(missing))
    sys.exit(1)
print('OK')
" 2>&1 | tail -1) || IMPORT_CHECK="FAILED"

if [[ "$IMPORT_CHECK" == "OK" ]]; then
    ok "All critical API packages importable"
elif [[ "$IMPORT_CHECK" == "FAILED" ]]; then
    error "Import check command failed to execute (is the API venv set up?)"
else
    error "Missing API packages: ${IMPORT_CHECK#MISSING:}"
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 4: DORA PYTHON DEPENDENCIES  (skippable)
# ═════════════════════════════════════════════════════════════════════════════
if [[ "$SKIP_DORA" == false ]]; then
    next_step "Dora Python dependencies"

    if [[ "$CHECK_ONLY" == true ]]; then
        if [[ -d "$DORA_VENV" ]]; then
            ok "Dora venv exists"
        else
            warning "Dora venv not found (run without --check to install)"
        fi
    else
        info "Syncing Dora dependencies..."
        (cd "$DORA_DIR" && uv sync 2>&1)
        ok "Dora dependencies installed"
    fi

    # Verify core dora imports
    if [[ -d "$DORA_VENV" ]]; then
        DORA_IMPORT=$("$DORA_VENV/bin/python" -c "
import sys
missing = []
for mod in ['dora', 'pyarrow', 'numpy', 'cv2']:
    try:
        __import__(mod)
    except ImportError:
        missing.append(mod)
if missing:
    print('MISSING:' + ','.join(missing))
    sys.exit(1)
print('OK')
" 2>&1 | tail -1) || DORA_IMPORT="FAILED"
        if [[ "$DORA_IMPORT" == "OK" ]]; then
            ok "Core Dora packages verified (dora, pyarrow, numpy, cv2)"
        elif [[ "$DORA_IMPORT" == "FAILED" ]]; then
            warning "Dora import check failed to execute (is the Dora venv set up?)"
        else
            warning "Missing Dora packages: ${DORA_IMPORT#MISSING:}"
        fi
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 5: STATION JS DEPENDENCIES  (skippable)
# ═════════════════════════════════════════════════════════════════════════════
if [[ "$SKIP_STATION" == false ]]; then
    next_step "Station dependencies"

    if ! command -v bun &>/dev/null; then
        warning "bun not available — skipping station deps"
    elif [[ "$CHECK_ONLY" == true ]]; then
        if [[ -d "$STATION_DIR/node_modules" ]]; then
            ok "Station node_modules present"
        else
            warning "Station node_modules missing (run without --check to install)"
        fi
    else
        info "Syncing station JS dependencies..."
        (cd "$STATION_DIR" && bun install --silent 2>&1)
        ok "Station dependencies installed"
    fi

    # ── Hardware helper (privileged CAN + udev operations via pkexec) ────────
    HW_HELPER_SRC="$STATION_DIR/scripts/teleop-hw-helper"
    HW_HELPER_DST="/usr/local/bin/teleop-hw-helper"
    POLKIT_SRC="$STATION_DIR/polkit/com.verlet.teleop-station.policy"
    POLKIT_DST="/usr/share/polkit-1/actions/com.verlet.teleop-station.policy"

    if [[ "$CHECK_ONLY" == true ]]; then
        if [[ -x "$HW_HELPER_DST" ]]; then
            ok "Hardware helper installed at $HW_HELPER_DST"
        else
            warning "Hardware helper not installed (run without --check to install)"
        fi
        if [[ -f "$POLKIT_DST" ]]; then
            ok "Polkit policy installed"
        else
            warning "Polkit policy not installed (run without --check to install)"
        fi
    else
        if [[ -f "$HW_HELPER_SRC" ]]; then
            # Install/update the hardware helper
            if ! cmp -s "$HW_HELPER_SRC" "$HW_HELPER_DST" 2>/dev/null; then
                info "Installing hardware helper to $HW_HELPER_DST..."
                sudo install -m 755 "$HW_HELPER_SRC" "$HW_HELPER_DST"
                ok "Hardware helper installed"
            else
                ok "Hardware helper already up to date"
            fi
        else
            warning "Hardware helper source not found at $HW_HELPER_SRC"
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
            warning "Polkit policy source not found at $POLKIT_SRC"
        fi
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 5b: WEBAPP DEPENDENCIES
# ═════════════════════════════════════════════════════════════════════════════
next_step "Webapp dependencies"

WEBAPP_DIR="$ROOT/frontend/webapp"
if ! command -v bun &>/dev/null; then
    warning "bun not available — skipping webapp deps"
elif [[ "$CHECK_ONLY" == true ]]; then
    if [[ -d "$WEBAPP_DIR/node_modules" ]]; then
        ok "Webapp node_modules present"
    else
        warning "Webapp node_modules missing (run without --check to install)"
    fi
else
    info "Syncing webapp JS dependencies..."
    (cd "$WEBAPP_DIR" && bun install --silent 2>&1)
    ok "Webapp dependencies installed"

    # Ensure webapp has a .env so Bun inlines PUBLIC_* vars into client bundles
    if [[ ! -f "$WEBAPP_DIR/.env" ]]; then
        echo "PUBLIC_API_URL=http://localhost:8000" > "$WEBAPP_DIR/.env"
        ok "Created webapp .env (PUBLIC_API_URL=http://localhost:8000)"
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 6: POSTGRESQL  (--dev only)
# ═════════════════════════════════════════════════════════════════════════════
# Parse DB connection from .env (needed by both PostgreSQL and migrations steps)
DB_USER="postgres"
DB_PASS="postgres"
DB_HOST="localhost"
DB_PORT="5432"
DB_NAME="teleop"
DB_TEST_NAME="teleop_test"

if [[ -f "$ENV_FILE" ]]; then
    db_url=$(env_val "$ENV_FILE" "TELEOP_DATABASE_URL")
    if [[ "$db_url" =~ ://([^:]+):([^@]+)@([^:]+):([0-9]+)/([a-zA-Z0-9_]+) ]]; then
        DB_USER="${BASH_REMATCH[1]}"
        DB_PASS="${BASH_REMATCH[2]}"
        DB_HOST="${BASH_REMATCH[3]}"
        DB_PORT="${BASH_REMATCH[4]}"
        DB_NAME="${BASH_REMATCH[5]}"
    fi
    # Extract test DB name
    test_url=$(env_val "$ENV_FILE" "TELEOP_TEST_DATABASE_URL")
    if [[ "$test_url" =~ ://[^/]+/([a-zA-Z0-9_]+) ]]; then
        DB_TEST_NAME="${BASH_REMATCH[1]}"
    fi
fi

pg_exec() {
    PGPASSWORD="$DB_PASS" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d postgres -qtAX -c "$1" 2>/dev/null
}

pg_db_exists() {
    PGPASSWORD="$DB_PASS" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d postgres -qtAX \
        -c "SELECT 1 FROM pg_database WHERE datname = '$1'" 2>/dev/null | grep -q 1
}

if [[ "$DEV_MODE" == false ]]; then
    next_step "PostgreSQL (skipped — pass --dev to start local Postgres)"
else
next_step "PostgreSQL"

# Check/start PostgreSQL
if pg_isready -h "$DB_HOST" -p "$DB_PORT" -q 2>/dev/null; then
    ok "PostgreSQL running on ${DB_HOST}:${DB_PORT}"
elif [[ "$CHECK_ONLY" == true ]]; then
    error "PostgreSQL not reachable on ${DB_HOST}:${DB_PORT}"
else
    info "Starting PostgreSQL..."
    sudo systemctl start postgresql
    sleep 2
    if pg_isready -h "$DB_HOST" -p "$DB_PORT" -q 2>/dev/null; then
        ok "PostgreSQL started"
    else
        error "Failed to start PostgreSQL on ${DB_HOST}:${DB_PORT}"
    fi
fi

# Verify auth
if pg_isready -h "$DB_HOST" -p "$DB_PORT" -q 2>/dev/null; then
    if PGPASSWORD="$DB_PASS" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d postgres -c "SELECT 1" -qtAX &>/dev/null; then
        ok "Authentication OK (user: $DB_USER)"
    else
        error "Authentication failed for user '$DB_USER' on ${DB_HOST}:${DB_PORT}"
    fi

    # Create databases if needed
    if [[ "$CHECK_ONLY" == true ]]; then
        for db in "$DB_NAME" "$DB_TEST_NAME"; do
            if pg_db_exists "$db"; then
                ok "Database '$db' exists"
            else
                warning "Database '$db' does not exist (run without --check to create)"
            fi
        done
    else
        for db in "$DB_NAME" "$DB_TEST_NAME"; do
            if pg_db_exists "$db"; then
                ok "Database '$db' exists"
            else
                info "Creating database '$db'..."
                pg_exec "CREATE DATABASE ${db};"
                ok "Database '$db' created"
            fi
        done
    fi
fi

fi  # DEV_MODE gate for PostgreSQL

# ═════════════════════════════════════════════════════════════════════════════
# STEP 7: MINIO  (--dev only)
# ═════════════════════════════════════════════════════════════════════════════
if [[ "$DEV_MODE" == false ]]; then
    next_step "MinIO (skipped — pass --dev to start local MinIO)"
else
next_step "MinIO"

if ! command -v docker &>/dev/null; then
    warning "docker not installed — skipping MinIO"
elif [[ ! -f "$DC_FILE" ]]; then
    warning "docker-compose.minio.yml not found — skipping MinIO"
elif [[ ! -f "$ENV_FILE" ]]; then
    warning "Root .env missing — skipping MinIO"
else
    minio_endpoint=$(env_val "$ENV_FILE" "MINIO_ENDPOINT")
    minio_access_key=$(env_val "$ENV_FILE" "MINIO_ACCESS_KEY")
    minio_secret_key=$(env_val "$ENV_FILE" "MINIO_SECRET_KEY")
    minio_bucket=$(env_val "$ENV_FILE" "MINIO_BUCKET")

    # Check if MinIO is reachable
    minio_up=false
    if curl -sf "${minio_endpoint}/minio/health/live" -o /dev/null 2>/dev/null; then
        minio_up=true
        ok "MinIO reachable at $minio_endpoint"
    fi

    if [[ "$minio_up" == false ]]; then
        if [[ "$CHECK_ONLY" == true ]]; then
            warning "MinIO not reachable at $minio_endpoint"
        else
            info "Starting MinIO via docker compose..."
            $DC_CMD up -d 2>&1

            # Wait for MinIO health (up to 30s) with progress spinner
            spin_frames=('|' '/' '-' '\')
            for i in $(seq 1 30); do
                if curl -sf "${minio_endpoint}/minio/health/live" -o /dev/null 2>/dev/null; then
                    minio_up=true
                    printf "\r  %-70s\r" " "
                    break
                fi
                printf "\r  [%s] Waiting for MinIO (%d/30s)" "${spin_frames[$(( (i - 1) % 4))]}" "$i"
                sleep 1
            done

            if [[ "$minio_up" == true ]]; then
                ok "MinIO started — API :9004, Console :9005"
            else
                warning "MinIO did not become healthy within 30s"
            fi
        fi
    fi

    # Validate credentials + bucket via mc inside the container
    if [[ "$minio_up" == true ]] && $DC_CMD ps --status running 2>/dev/null | grep -q minio; then
        auth_result=$($DC_CMD exec -T minio sh -c \
            "mc alias set setupcheck http://localhost:9000 '${minio_access_key}' '${minio_secret_key}' 2>&1" || true)
        if echo "$auth_result" | grep -qi "error\|invalid\|does not exist"; then
            error "MinIO credentials rejected (MINIO_ACCESS_KEY=$(mask "$minio_access_key"))"
        else
            ok "MinIO credentials valid"

            bucket_check=$($DC_CMD exec -T minio sh -c \
                "mc ls setupcheck/${minio_bucket}/ 2>&1" || true)
            if echo "$bucket_check" | grep -qi "does not exist\|not found"; then
                warning "Bucket '${minio_bucket}' does not exist yet (the minio-setup sidecar will create it)"
            else
                ok "Bucket '${minio_bucket}' exists"
            fi
        fi
    fi
fi

fi  # DEV_MODE gate for MinIO

# ═════════════════════════════════════════════════════════════════════════════
# STEP 8: DATABASE MIGRATIONS
# ═════════════════════════════════════════════════════════════════════════════
next_step "Database migrations"

export PYTHONPATH="${ROOT}/backend${PYTHONPATH:+:$PYTHONPATH}"
ALEMBIC_CMD="uv run --project $API_DIR alembic -c $API_DIR/alembic.ini"

# Only run migrations if PostgreSQL is up and databases exist
if ! pg_isready -h "$DB_HOST" -p "$DB_PORT" -q 2>/dev/null; then
    warning "PostgreSQL not reachable — skipping migrations"
elif ! pg_db_exists "$DB_NAME"; then
    warning "Database '$DB_NAME' does not exist — skipping migrations"
else
    if [[ "$CHECK_ONLY" == true ]]; then
        # In check mode, just verify current state
        CURRENT=$(cd "$ROOT/backend" && $ALEMBIC_CMD current 2>&1 || true)
        if echo "$CURRENT" | grep -q "(head)"; then
            ok "Migrations up to date"
        elif [[ -z "$CURRENT" ]] || echo "$CURRENT" | grep -q "^$"; then
            warning "No migrations applied yet (run without --check to migrate)"
        else
            warning "Migrations may be behind (run without --check to upgrade)"
        fi
    else
        info "Running alembic upgrade head..."
        if (cd "$ROOT/backend" && $ALEMBIC_CMD upgrade head 2>&1); then
            ok "Migrations up to date"
        else
            error "Migration failed — check database connection and migration files"
        fi
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 9: DORA RUST RECORDER  (skippable)
# ═════════════════════════════════════════════════════════════════════════════
if [[ "$SKIP_DORA" == false ]]; then
    next_step "Dora Rust recorder"

    if [[ ! -d "$RECORDER_DIR" ]]; then
        warning "Recorder source not found at $RECORDER_DIR — skipping"
    elif [[ ! -d "$DORA_VENV" ]]; then
        warning "Dora venv not found — skipping recorder build"
    elif "$DORA_VENV/bin/python" -c "import teleop_recorder" 2>/dev/null; then
        ok "teleop_recorder already importable — skipping build"
    elif [[ "$CHECK_ONLY" == true ]]; then
        warning "teleop_recorder not importable (run without --check to build)"
    elif ! command -v maturin &>/dev/null; then
        warning "maturin not available — cannot build recorder"
    else
        info "Building teleop_recorder with maturin (release mode)..."
        info "This compiles the H.264 encoder + Parquet writer — may take a few minutes."
        (cd "$RECORDER_DIR" && VIRTUAL_ENV="$DORA_VENV" maturin develop --release 2>&1 | tail -5)

        if "$DORA_VENV/bin/python" -c "import teleop_recorder" 2>/dev/null; then
            ok "teleop_recorder built and installed"
        else
            warning "teleop_recorder build may have failed — recorder will fall back to Python mock"
        fi
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# SUMMARY
# ═════════════════════════════════════════════════════════════════════════════
header "Summary"

echo ""
printf "  ${BOLD}%-22s %-10s${NC}\n" "Component" "Status"
printf "  %-22s %-10s\n"    "──────────────────────" "──────────"

# Python
if command -v python3 &>/dev/null; then
    printf "  %-22s ${GREEN}%s${NC}\n" "Python" "$(python3 --version 2>&1)"
else
    printf "  %-22s ${RED}%s${NC}\n" "Python" "not found"
fi

# uv
if command -v uv &>/dev/null; then
    printf "  %-22s ${GREEN}%s${NC}\n" "uv" "$(uv --version 2>&1 | head -1)"
else
    printf "  %-22s ${RED}%s${NC}\n" "uv" "not found"
fi

# API venv
if [[ -d "$API_DIR/.venv" ]]; then
    printf "  %-22s ${GREEN}%s${NC}\n" "API deps" "installed"
else
    printf "  %-22s ${RED}%s${NC}\n" "API deps" "missing"
fi

# Dora venv
if [[ "$SKIP_DORA" == true ]]; then
    printf "  %-22s ${DIM}%s${NC}\n" "Dora deps" "skipped"
elif [[ -d "$DORA_VENV" ]]; then
    printf "  %-22s ${GREEN}%s${NC}\n" "Dora deps" "installed"
else
    printf "  %-22s ${RED}%s${NC}\n" "Dora deps" "missing"
fi

# Station
if [[ "$SKIP_STATION" == true ]]; then
    printf "  %-22s ${DIM}%s${NC}\n" "Station deps" "skipped"
elif [[ -d "$STATION_DIR/node_modules" ]]; then
    printf "  %-22s ${GREEN}%s${NC}\n" "Station deps" "installed"
else
    printf "  %-22s ${RED}%s${NC}\n" "Station deps" "missing"
fi

# Hardware helper
if [[ "$SKIP_STATION" == true ]]; then
    printf "  %-22s ${DIM}%s${NC}\n" "Hardware helper" "skipped"
elif [[ -x "/usr/local/bin/teleop-hw-helper" ]]; then
    printf "  %-22s ${GREEN}%s${NC}\n" "Hardware helper" "installed"
else
    printf "  %-22s ${RED}%s${NC}\n" "Hardware helper" "not installed"
fi

# PostgreSQL
if pg_isready -h "$DB_HOST" -p "$DB_PORT" -q 2>/dev/null; then
    printf "  %-22s ${GREEN}%s${NC}\n" "PostgreSQL" "running (${DB_HOST}:${DB_PORT})"
else
    printf "  %-22s ${RED}%s${NC}\n" "PostgreSQL" "not running"
fi

# MinIO
minio_ep=$(env_val "$ENV_FILE" "MINIO_ENDPOINT" 2>/dev/null || echo "http://localhost:9004")
if curl -sf "${minio_ep}/minio/health/live" -o /dev/null 2>/dev/null; then
    printf "  %-22s ${GREEN}%s${NC}\n" "MinIO" "running ($minio_ep)"
else
    printf "  %-22s ${YELLOW}%s${NC}\n" "MinIO" "not running"
fi

# Migrations
if pg_isready -h "$DB_HOST" -p "$DB_PORT" -q 2>/dev/null && pg_db_exists "$DB_NAME" 2>/dev/null; then
    MIG_STATUS=$(cd "$ROOT/backend" && $ALEMBIC_CMD current 2>&1 || true)
    if echo "$MIG_STATUS" | grep -q "(head)"; then
        printf "  %-22s ${GREEN}%s${NC}\n" "Migrations" "up to date"
    elif [[ -z "$MIG_STATUS" ]] || ! echo "$MIG_STATUS" | grep -qE '[a-f0-9]'; then
        printf "  %-22s ${YELLOW}%s${NC}\n" "Migrations" "not applied"
    else
        printf "  %-22s ${YELLOW}%s${NC}\n" "Migrations" "behind"
    fi
else
    printf "  %-22s ${DIM}%s${NC}\n" "Migrations" "n/a"
fi

# Rust recorder
if [[ "$SKIP_DORA" == true ]]; then
    printf "  %-22s ${DIM}%s${NC}\n" "Rust recorder" "skipped"
elif [[ -d "$DORA_VENV" ]] && "$DORA_VENV/bin/python" -c "import teleop_recorder" 2>/dev/null; then
    printf "  %-22s ${GREEN}%s${NC}\n" "Rust recorder" "importable"
else
    printf "  %-22s ${YELLOW}%s${NC}\n" "Rust recorder" "not built"
fi

echo ""

# Final verdict
if (( ERRORS > 0 )); then
    fail "$ERRORS error(s) found. Fix them and re-run."
    exit 1
elif (( WARNINGS > 0 )); then
    warn "$WARNINGS warning(s). Environment is mostly ready — review the warnings above."
    echo ""
    info "Next steps:"
    if [[ "$DEV_MODE" == true ]]; then
        echo "    bash scripts/dev/dev.sh          # start all services"
        echo "    bash scripts/dev/dev.sh status   # check service health"
    else
        echo "    bash scripts/facility/setup.sh      # set up a facility (MinIO + Tailscale)"
        echo "    bash scripts/station/setup.sh        # set up a station (Tauri app + Dora)"
    fi
    echo ""
    if [[ "$SKIP_DORA" == true ]]; then
        info "Dora was skipped. For robot/camera setup:  cd backend/products/station/dora && ./setup.sh"
    fi
    exit 0
else
    ok "Setup complete. Environment is ready."
    echo ""
    info "Next steps:"
    if [[ "$DEV_MODE" == true ]]; then
        echo "    bash scripts/dev/dev.sh          # start all services"
        echo "    bash scripts/dev/dev.sh status   # check service health"
    else
        echo "    bash scripts/facility/setup.sh      # set up a facility (MinIO + Tailscale)"
        echo "    bash scripts/station/setup.sh        # set up a station (Tauri app + Dora)"
    fi
    echo ""
    if [[ "$SKIP_DORA" == true ]]; then
        info "Dora was skipped. For robot/camera setup:  cd backend/products/station/dora && ./setup.sh"
    else
        info "For hardware setup (CAN bus, cameras, udev):  cd backend/products/station/dora && ./setup.sh"
    fi
    exit 0
fi
