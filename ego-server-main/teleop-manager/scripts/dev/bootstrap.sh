#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# bootstrap.sh — System-level setup for a blank Ubuntu/Debian machine
#
# Installs everything that setup.sh *assumes* is already present:
#   1. Core utilities (curl, git, jq, etc.)
#   2. Python 3.12 (via deadsnakes PPA if needed)
#   3. Build toolchain (gcc, clang, cmake, pkg-config, etc.)
#   4. FFmpeg (binary + dev headers)
#   5. PostgreSQL client (psql)
#   6. Docker Engine + Compose plugin
#   7. Tauri 2 desktop dependencies
#   8. Hardware/robotics tools (can-utils, v4l-utils)
#   9. Language runtimes (uv, Rust, Bun)
#
# Usage:
#   bash bootstrap.sh                # install everything
#   bash bootstrap.sh --check        # report what's missing without installing
#   bash bootstrap.sh --skip-docker  # skip Docker Engine installation
#   bash bootstrap.sh --skip-station # skip Tauri desktop dependencies
#   bash bootstrap.sh --help         # show usage
#
# Run once per machine, then use setup.sh for project-level setup.
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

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
INSTALLED=()
SKIPPED=()

error()   { fail "$*"; ERRORS=$((ERRORS + 1)); }
warning() { warn "$*"; WARNINGS=$((WARNINGS + 1)); }

# ── Parse flags ──────────────────────────────────────────────────────────────
CHECK_ONLY=false
SKIP_DOCKER=false
SKIP_STATION=false

for arg in "$@"; do
    case "$arg" in
        --check)        CHECK_ONLY=true ;;
        --skip-docker)  SKIP_DOCKER=true ;;
        --skip-station) SKIP_STATION=true ;;
        --help|-h)
            echo "Usage: bash bootstrap.sh [--check] [--skip-docker] [--skip-station] [--help]"
            echo ""
            echo "  --check          Report what's missing without installing anything"
            echo "  --skip-docker    Skip Docker Engine + Compose installation"
            echo "  --skip-station   Skip Tauri 2 desktop dependencies"
            echo "  --help           Show this help message"
            echo ""
            echo "This script prepares a blank Ubuntu/Debian machine for setup.sh."
            echo "Run once per machine, then use: bash scripts/dev/setup.sh"
            exit 0
            ;;
        *) fail "Unknown flag: $arg"; exit 1 ;;
    esac
done

# ── Detect OS ────────────────────────────────────────────────────────────────
header "Detecting OS"

if [[ ! -f /etc/os-release ]]; then
    fail "Cannot detect OS — /etc/os-release not found. This script requires Ubuntu or Debian."
    exit 1
fi

# shellcheck source=/dev/null
source /etc/os-release

if [[ "$ID" != "ubuntu" && "$ID" != "debian" && "$ID_LIKE" != *"ubuntu"* && "$ID_LIKE" != *"debian"* ]]; then
    fail "Unsupported OS: $PRETTY_NAME"
    fail "This script only supports Ubuntu and Debian."
    exit 1
fi

ok "$PRETTY_NAME detected"

# ═════════════════════════════════════════════════════════════════════════════
# STEP 1: CORE UTILITIES
# ═════════════════════════════════════════════════════════════════════════════
header "1/9  Core utilities"

CORE_PACKAGES=(
    curl
    wget
    git
    ca-certificates
    gnupg
    unzip
    jq
    file
    lsb-release
    software-properties-common
    apt-transport-https
    xdg-utils
)

missing_core=()
for pkg in "${CORE_PACKAGES[@]}"; do
    if ! dpkg -s "$pkg" &>/dev/null 2>&1; then
        missing_core+=("$pkg")
    fi
done

if [[ ${#missing_core[@]} -gt 0 ]]; then
    if [[ "$CHECK_ONLY" == true ]]; then
        warning "Missing core packages: ${missing_core[*]}"
    else
        info "Installing core packages: ${missing_core[*]}"
        sudo DEBIAN_FRONTEND=noninteractive apt-get update -qq
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing_core[@]}"
        ok "Core packages installed"
        INSTALLED+=("core-utils")
    fi
else
    ok "All core packages present"
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 2: PYTHON 3.12
# ═════════════════════════════════════════════════════════════════════════════
header "2/9  Python 3.12"

python312_installed=false
if command -v python3.12 &>/dev/null; then
    python312_installed=true
    ok "python3.12: $(python3.12 --version 2>&1)"
fi

if [[ "$python312_installed" == false ]]; then
    if [[ "$CHECK_ONLY" == true ]]; then
        error "python3.12 not found"
    else
        # Add deadsnakes PPA if on Ubuntu and python3.12 isn't in default repos
        if [[ "$ID" == "ubuntu" ]]; then
            if ! apt-cache show python3.12 &>/dev/null 2>&1; then
                info "Adding deadsnakes PPA..."
                sudo DEBIAN_FRONTEND=noninteractive add-apt-repository -y ppa:deadsnakes/ppa
                sudo DEBIAN_FRONTEND=noninteractive apt-get update -qq
            fi
        fi
        info "Installing Python 3.12..."
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3.12 python3.12-dev python3.12-venv
        ok "Python 3.12 installed"
        INSTALLED+=("python3.12")
    fi
else
    # Ensure dev + venv packages are also installed
    py12_extras_missing=()
    for pkg in python3.12-dev python3.12-venv; do
        if ! dpkg -s "$pkg" &>/dev/null 2>&1; then
            py12_extras_missing+=("$pkg")
        fi
    done
    if [[ ${#py12_extras_missing[@]} -gt 0 ]]; then
        if [[ "$CHECK_ONLY" == true ]]; then
            warning "Missing Python 3.12 extras: ${py12_extras_missing[*]}"
        else
            info "Installing Python 3.12 extras: ${py12_extras_missing[*]}"
            sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${py12_extras_missing[@]}"
            ok "Python 3.12 extras installed"
        fi
    fi
fi

# Set python3.12 as the default python3 via update-alternatives
if command -v python3.12 &>/dev/null; then
    current_python3=$(python3 --version 2>&1 | grep -oP '\d+\.\d+' || echo "none")
    if [[ "$current_python3" != "3.12" ]]; then
        if [[ "$CHECK_ONLY" == true ]]; then
            info "python3 points to $current_python3 (not 3.12)"
        else
            info "Setting python3.12 as default python3..."
            sudo update-alternatives --install /usr/bin/python3 python3 "$(command -v python3.12)" 1
            ok "python3 -> python3.12"
        fi
    else
        ok "python3 already points to 3.12"
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 3: BUILD TOOLCHAIN
# ═════════════════════════════════════════════════════════════════════════════
header "3/9  Build toolchain"

BUILD_PACKAGES=(
    build-essential
    pkg-config
    clang
    cmake
    patchelf
    libssl-dev
)

missing_build=()
for pkg in "${BUILD_PACKAGES[@]}"; do
    if ! dpkg -s "$pkg" &>/dev/null 2>&1; then
        missing_build+=("$pkg")
    fi
done

if [[ ${#missing_build[@]} -gt 0 ]]; then
    if [[ "$CHECK_ONLY" == true ]]; then
        warning "Missing build packages: ${missing_build[*]}"
    else
        info "Installing build toolchain: ${missing_build[*]}"
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing_build[@]}"
        ok "Build toolchain installed"
        INSTALLED+=("build-toolchain")
    fi
else
    ok "Build toolchain present"
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 4: FFMPEG
# ═════════════════════════════════════════════════════════════════════════════
header "4/9  FFmpeg"

FFMPEG_PACKAGES=(
    ffmpeg
    libavcodec-dev
    libavformat-dev
    libavutil-dev
    libswscale-dev
    libavdevice-dev
)

missing_ffmpeg=()
for pkg in "${FFMPEG_PACKAGES[@]}"; do
    if ! dpkg -s "$pkg" &>/dev/null 2>&1; then
        missing_ffmpeg+=("$pkg")
    fi
done

if [[ ${#missing_ffmpeg[@]} -gt 0 ]]; then
    if [[ "$CHECK_ONLY" == true ]]; then
        warning "Missing FFmpeg packages: ${missing_ffmpeg[*]}"
    else
        info "Installing FFmpeg: ${missing_ffmpeg[*]}"
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing_ffmpeg[@]}"
        ok "FFmpeg installed: $(ffmpeg -version 2>&1 | head -1)"
        INSTALLED+=("ffmpeg")
    fi
else
    ok "FFmpeg present: $(ffmpeg -version 2>&1 | head -1)"
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 5: POSTGRESQL CLIENT
# ═════════════════════════════════════════════════════════════════════════════
header "5/9  PostgreSQL client"

if dpkg -s postgresql-client &>/dev/null 2>&1 || command -v psql &>/dev/null; then
    ok "psql: $(psql --version 2>/dev/null | head -1)"
else
    if [[ "$CHECK_ONLY" == true ]]; then
        error "psql not found"
    else
        info "Installing PostgreSQL client..."
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq postgresql-client
        ok "psql installed: $(psql --version 2>/dev/null | head -1)"
        INSTALLED+=("postgresql-client")
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 6: DOCKER ENGINE + COMPOSE
# ═════════════════════════════════════════════════════════════════════════════
header "6/9  Docker Engine + Compose"

if [[ "$SKIP_DOCKER" == true ]]; then
    info "Skipped (--skip-docker)"
    SKIPPED+=("docker")
elif command -v docker &>/dev/null && docker compose version &>/dev/null 2>&1; then
    ok "Docker: $(docker --version 2>&1 | head -1)"
    ok "Compose: $(docker compose version 2>&1 | head -1)"
else
    if [[ "$CHECK_ONLY" == true ]]; then
        if ! command -v docker &>/dev/null; then
            error "Docker not found"
        fi
        if ! docker compose version &>/dev/null 2>&1; then
            error "Docker Compose plugin not found"
        fi
    else
        info "Installing Docker Engine via official apt repo..."

        # Add Docker's official GPG key
        sudo install -m 0755 -d /etc/apt/keyrings
        if [[ ! -f /etc/apt/keyrings/docker.gpg ]]; then
            curl -fsSL https://download.docker.com/linux/"$ID"/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
            sudo chmod a+r /etc/apt/keyrings/docker.gpg
        fi

        # Add Docker apt repository
        ARCH=$(dpkg --print-architecture)
        CODENAME=$(. /etc/os-release && echo "${VERSION_CODENAME:-$UBUNTU_CODENAME}")
        echo "deb [arch=$ARCH signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/$ID $CODENAME stable" \
            | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

        sudo DEBIAN_FRONTEND=noninteractive apt-get update -qq
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
            docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

        # Add current user to docker group
        if ! groups "$USER" | grep -q docker; then
            sudo usermod -aG docker "$USER"
            warn "Added $USER to docker group — log out and back in (or run 'newgrp docker') for group to take effect"
        fi

        ok "Docker installed: $(docker --version 2>&1 | head -1)"
        ok "Compose installed: $(docker compose version 2>&1 | head -1)"
        INSTALLED+=("docker")
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 7: TAURI 2 DESKTOP DEPENDENCIES
# ═════════════════════════════════════════════════════════════════════════════
header "7/9  Tauri 2 desktop dependencies"

if [[ "$SKIP_STATION" == true ]]; then
    info "Skipped (--skip-station)"
    SKIPPED+=("tauri-deps")
else
    TAURI_PACKAGES=(
        libwebkit2gtk-4.1-dev
        libayatana-appindicator3-dev
        librsvg2-dev
        libgtk-3-dev
        libsoup-3.0-dev
        libjavascriptcoregtk-4.1-dev
    )

    missing_tauri=()
    for pkg in "${TAURI_PACKAGES[@]}"; do
        if ! dpkg -s "$pkg" &>/dev/null 2>&1; then
            missing_tauri+=("$pkg")
        fi
    done

    if [[ ${#missing_tauri[@]} -gt 0 ]]; then
        if [[ "$CHECK_ONLY" == true ]]; then
            warning "Missing Tauri packages: ${missing_tauri[*]}"
        else
            info "Installing Tauri dependencies: ${missing_tauri[*]}"
            sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing_tauri[@]}"
            ok "Tauri dependencies installed"
            INSTALLED+=("tauri-deps")
        fi
    else
        ok "All Tauri dependencies present"
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 8: HARDWARE / ROBOTICS
# ═════════════════════════════════════════════════════════════════════════════
header "8/9  Hardware / robotics tools"

HW_PACKAGES=(
    can-utils
    v4l-utils
)

missing_hw=()
for pkg in "${HW_PACKAGES[@]}"; do
    if ! dpkg -s "$pkg" &>/dev/null 2>&1; then
        missing_hw+=("$pkg")
    fi
done

if [[ ${#missing_hw[@]} -gt 0 ]]; then
    if [[ "$CHECK_ONLY" == true ]]; then
        warning "Missing hardware packages: ${missing_hw[*]}"
    else
        info "Installing hardware tools: ${missing_hw[*]}"
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing_hw[@]}"
        ok "Hardware tools installed"
        INSTALLED+=("hw-tools")
    fi
else
    ok "Hardware tools present"
fi

# ═════════════════════════════════════════════════════════════════════════════
# STEP 9: LANGUAGE RUNTIMES (user-space)
# ═════════════════════════════════════════════════════════════════════════════
header "9/9  Language runtimes"

# ── uv ──────────────────────────────────────────────────────────────────────
if command -v uv &>/dev/null; then
    ok "uv: $(uv --version 2>&1 | head -1)"
else
    if [[ "$CHECK_ONLY" == true ]]; then
        error "uv not found"
    else
        info "Installing uv..."
        curl -LsSf https://astral.sh/uv/install.sh | sh
        export PATH="$HOME/.local/bin:$PATH"
        ok "uv installed: $(uv --version 2>&1 | head -1)"
        INSTALLED+=("uv")
    fi
fi

# ── Rust ────────────────────────────────────────────────────────────────────
if command -v rustc &>/dev/null; then
    ok "Rust: $(rustc --version 2>&1)"
else
    if [[ "$CHECK_ONLY" == true ]]; then
        error "Rust not found"
    else
        info "Installing Rust toolchain..."
        curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
        # shellcheck source=/dev/null
        source "$HOME/.cargo/env"
        export PATH="$HOME/.cargo/bin:$PATH"
        ok "Rust installed: $(rustc --version 2>&1)"
        INSTALLED+=("rust")
    fi
fi

# ── Bun ─────────────────────────────────────────────────────────────────────
if command -v bun &>/dev/null; then
    ok "Bun: $(bun --version 2>/dev/null)"
else
    if [[ "$CHECK_ONLY" == true ]]; then
        error "Bun not found"
    else
        info "Installing Bun..."
        curl -fsSL https://bun.sh/install | bash
        export PATH="$HOME/.bun/bin:$PATH"
        ok "Bun installed: $(bun --version 2>/dev/null)"
        INSTALLED+=("bun")
    fi
fi

# ═════════════════════════════════════════════════════════════════════════════
# SUMMARY
# ═════════════════════════════════════════════════════════════════════════════
header "Summary"

echo ""
printf "  ${BOLD}%-28s %-10s${NC}\n" "Component" "Version"
printf "  %-28s %-10s\n"    "────────────────────────────" "──────────"

# Python
if command -v python3.12 &>/dev/null; then
    printf "  %-28s ${GREEN}%s${NC}\n" "Python" "$(python3.12 --version 2>&1)"
elif command -v python3 &>/dev/null; then
    printf "  %-28s ${YELLOW}%s${NC}\n" "Python" "$(python3 --version 2>&1) (not 3.12)"
else
    printf "  %-28s ${RED}%s${NC}\n" "Python" "not found"
fi

# Build tools
if dpkg -s build-essential &>/dev/null 2>&1; then
    printf "  %-28s ${GREEN}%s${NC}\n" "Build toolchain" "installed"
else
    printf "  %-28s ${RED}%s${NC}\n" "Build toolchain" "missing"
fi

# FFmpeg
if command -v ffmpeg &>/dev/null; then
    printf "  %-28s ${GREEN}%s${NC}\n" "FFmpeg" "$(ffmpeg -version 2>&1 | head -1 | cut -d' ' -f1-3)"
else
    printf "  %-28s ${RED}%s${NC}\n" "FFmpeg" "not found"
fi

# psql
if command -v psql &>/dev/null; then
    printf "  %-28s ${GREEN}%s${NC}\n" "PostgreSQL client" "$(psql --version 2>/dev/null | head -1)"
else
    printf "  %-28s ${RED}%s${NC}\n" "PostgreSQL client" "not found"
fi

# Docker
if [[ "$SKIP_DOCKER" == true ]]; then
    printf "  %-28s ${DIM}%s${NC}\n" "Docker" "skipped"
elif command -v docker &>/dev/null; then
    printf "  %-28s ${GREEN}%s${NC}\n" "Docker" "$(docker --version 2>&1 | head -1)"
else
    printf "  %-28s ${RED}%s${NC}\n" "Docker" "not found"
fi

# Tauri deps
if [[ "$SKIP_STATION" == true ]]; then
    printf "  %-28s ${DIM}%s${NC}\n" "Tauri desktop deps" "skipped"
elif dpkg -s libwebkit2gtk-4.1-dev &>/dev/null 2>&1; then
    printf "  %-28s ${GREEN}%s${NC}\n" "Tauri desktop deps" "installed"
else
    printf "  %-28s ${RED}%s${NC}\n" "Tauri desktop deps" "missing"
fi

# uv
if command -v uv &>/dev/null; then
    printf "  %-28s ${GREEN}%s${NC}\n" "uv" "$(uv --version 2>&1 | head -1)"
else
    printf "  %-28s ${RED}%s${NC}\n" "uv" "not found"
fi

# Rust
if command -v rustc &>/dev/null; then
    printf "  %-28s ${GREEN}%s${NC}\n" "Rust" "$(rustc --version 2>&1)"
else
    printf "  %-28s ${RED}%s${NC}\n" "Rust" "not found"
fi

# Bun
if command -v bun &>/dev/null; then
    printf "  %-28s ${GREEN}%s${NC}\n" "Bun" "$(bun --version 2>/dev/null)"
else
    printf "  %-28s ${RED}%s${NC}\n" "Bun" "not found"
fi

echo ""

# Final verdict
if [[ "$CHECK_ONLY" == true ]]; then
    if (( ERRORS > 0 )); then
        fail "$ERRORS missing component(s). Run without --check to install."
        exit 1
    else
        ok "All system dependencies present. Ready for setup.sh."
    fi
elif (( ERRORS > 0 )); then
    fail "$ERRORS error(s) during bootstrap. Fix them and re-run."
    exit 1
else
    if [[ ${#INSTALLED[@]} -gt 0 ]]; then
        ok "Installed: ${INSTALLED[*]}"
    else
        ok "Everything was already present — nothing to install."
    fi

    if [[ ${#SKIPPED[@]} -gt 0 ]]; then
        info "Skipped: ${SKIPPED[*]}"
    fi

    echo ""
    info "System is ready. Next step:"
    echo "    bash scripts/dev/setup.sh"
    echo ""

    # Remind about docker group if we just added it
    if [[ " ${INSTALLED[*]} " == *" docker "* ]]; then
        warn "Remember: log out and back in (or 'newgrp docker') before using Docker without sudo."
    fi
fi
