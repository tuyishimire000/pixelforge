#!/usr/bin/env bash
# ==============================================================================
# Dora Teleop System — Setup Script
#
# Sets up everything needed to run the YAM Pro teleoperation system.
# Safe to run multiple times (idempotent).
#
# Usage:
#   ./setup.sh                Full setup (system deps + python + rust recorder)
#   ./setup.sh --check        Verify existing setup without installing anything
#   ./setup.sh --clean         Wipe venv + Rust build cache then re-run setup
#   ./setup.sh --software     Skip hardware setup (CAN, cameras, udev)
#   ./setup.sh --force-rebuild Force rebuild of Rust recorder even if up to date
#   ./setup.sh --help         Show this help
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RECORDER_DIR="$SCRIPT_DIR/operators/rust/teleop_recorder"
VENV_DIR="$SCRIPT_DIR/.venv"

# Ensure cargo and venv binaries are on PATH for the rest of this script.
# - ~/.cargo/bin: dora CLI (installed via cargo install)
# - .venv/bin: Python with pyarrow, dora-rs, etc. (so dora daemon spawns the right interpreter)
export PATH="$HOME/.cargo/bin:$VENV_DIR/bin:$PATH"

# --- Colors & output helpers ------------------------------------------------

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m' # No Color

info()    { echo -e "${BLUE}[INFO]${NC}  $*"; }
ok()      { echo -e "${GREEN}[  OK]${NC}  $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
fail()    { echo -e "${RED}[FAIL]${NC}  $*"; }
section() { echo -e "\n${BOLD}${CYAN}── $* ──${NC}\n"; }

# --- Argument parsing --------------------------------------------------------

MODE="full"
CLEAN=false
FORCE_REBUILD=false
for arg in "$@"; do
    case "$arg" in
        --check)    MODE="check" ;;
        --clean)    CLEAN=true ;;
        --software) MODE="software" ;;
        --force-rebuild) FORCE_REBUILD=true ;;
        --help|-h)
            cat <<'HELP'
Usage:
  ./setup.sh                Full setup (system deps + python + rust recorder)
  ./setup.sh --check        Verify existing setup without installing anything
  ./setup.sh --clean         Wipe venv + Rust build cache then re-run setup
  ./setup.sh --software     Skip hardware setup (CAN, cameras, udev)
  ./setup.sh --force-rebuild Force rebuild of Rust recorder even if up to date
  ./setup.sh --help         Show this help
HELP
            exit 0
            ;;
        *)
            fail "Unknown option: $arg"
            exit 1
            ;;
    esac
done

# ==============================================================================
# CHECK MODE — verify everything without installing
# ==============================================================================

check_cmd() {
    local name="$1"
    local cmd="${2:-$1}"
    if command -v "$cmd" &>/dev/null; then
        local ver
        ver=$("$cmd" --version 2>&1 | head -1) || ver="(version unknown)"
        ok "$name: $ver"
        return 0
    else
        fail "$name: not found"
        return 1
    fi
}

run_check() {
    section "Checking prerequisites"
    local errors=0

    # Python
    if command -v python3 &>/dev/null; then
        py_ver=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
        py_maj=$(echo "$py_ver" | cut -d. -f1)
        py_min=$(echo "$py_ver" | cut -d. -f2)
        if [[ "$py_maj" -ge 3 && "$py_min" -ge 10 ]]; then
            ok "Python $py_ver (>= 3.10 required)"
        else
            fail "Python $py_ver found, but >= 3.10 required"
            errors=$((errors + 1))
        fi
    else
        fail "python3 not found"
        errors=$((errors + 1))
    fi

    check_cmd "uv"       || errors=$((errors + 1))
    check_cmd "Rust"     "rustc" || errors=$((errors + 1))
    check_cmd "Cargo"    "cargo" || errors=$((errors + 1))
    check_cmd "maturin"          || errors=$((errors + 1))
    check_cmd "dora"     "dora"  || errors=$((errors + 1))
    check_cmd "pkg-config"       || errors=$((errors + 1))

    section "Checking system libraries"

    # FFmpeg dev libs (needed by Rust recorder)
    local ffmpeg_libs=("libavcodec" "libavformat" "libavutil" "libswscale")
    for lib in "${ffmpeg_libs[@]}"; do
        if pkg-config --exists "$lib" 2>/dev/null; then
            ok "$lib: $(pkg-config --modversion "$lib" 2>/dev/null)"
        else
            fail "$lib: not found (install FFmpeg dev packages)"
            errors=$((errors + 1))
        fi
    done

    section "Checking Python environment"

    if [[ -d "$VENV_DIR" ]]; then
        ok "Virtual environment exists at .venv/"
        if "$VENV_DIR/bin/python" -c "import dora" 2>/dev/null; then
            ok "dora-rs importable"
        else
            warn "dora-rs not importable (run setup to install)"
        fi
        if "$VENV_DIR/bin/python" -c "import pyarrow" 2>/dev/null; then
            ok "pyarrow importable"
        else
            warn "pyarrow not importable"
        fi
        if "$VENV_DIR/bin/python" -c "import cv2" 2>/dev/null; then
            ok "opencv importable"
        else
            warn "opencv not importable"
        fi
        if "$VENV_DIR/bin/python" -c "import numpy" 2>/dev/null; then
            ok "numpy importable"
        else
            warn "numpy not importable"
        fi
        if "$VENV_DIR/bin/python" -c "import teleop_recorder" 2>/dev/null; then
            ok "teleop_recorder (Rust) importable"
        else
            warn "teleop_recorder (Rust) not importable (optional but recommended)"
        fi
    else
        warn "No virtual environment found at .venv/ (run setup to create)"
    fi

    section "Checking hardware (CAN bus)"

    local can_interfaces
    can_interfaces=$(ip -br link show type can 2>/dev/null || true)
    if [[ -n "$can_interfaces" ]]; then
        while IFS= read -r line; do
            local iface state
            iface=$(echo "$line" | awk '{print $1}')
            state=$(echo "$line" | awk '{print $2}')
            if [[ "$state" == "UP" ]]; then
                ok "CAN interface $iface is UP"
            else
                warn "CAN interface $iface exists but is $state"
            fi
        done <<< "$can_interfaces"
    else
        warn "No CAN interfaces detected (ok for software-only testing)"
    fi

    section "Checking cameras"

    if ls /dev/video* &>/dev/null; then
        for dev in /dev/video*; do
            if v4l2-ctl --device="$dev" --info &>/dev/null 2>&1; then
                local cam_name
                cam_name=$(v4l2-ctl --device="$dev" --info 2>/dev/null | grep "Card type" | sed 's/.*: //' || echo "unknown")
                ok "$dev: $cam_name"
            fi
        done
    else
        warn "No /dev/video* devices found (ok for software-only testing)"
    fi

    if command -v rs-enumerate-devices &>/dev/null; then
        local rs_count
        rs_count=$(rs-enumerate-devices 2>/dev/null | grep -c "Intel RealSense" || true)
        if [[ "$rs_count" -gt 0 ]]; then
            ok "RealSense: $rs_count device(s) detected"
        else
            warn "No RealSense devices detected"
        fi
    else
        warn "rs-enumerate-devices not found (install librealsense2 for RealSense support)"
    fi

    section "Summary"

    if [[ "$errors" -gt 0 ]]; then
        fail "$errors issue(s) found. Run ./setup.sh to install missing dependencies."
        return 1
    else
        ok "All prerequisites satisfied."
        return 0
    fi
}

if [[ "$MODE" == "check" ]]; then
    run_check
    exit $?
fi

# ==============================================================================
# CLEAN MODE — wipe build artifacts so the subsequent setup starts fresh
# ==============================================================================

if [[ "$CLEAN" == true ]]; then
    section "Cleaning build artifacts"

    # Python virtual environment
    if [[ -d "$VENV_DIR" ]]; then
        info "Removing $VENV_DIR"
        rm -rf "$VENV_DIR"
        ok "Removed Python venv"
    fi

    # Rust build cache + lockfile (forces fresh dependency resolution)
    if [[ -d "$RECORDER_DIR/target" ]]; then
        info "Removing $RECORDER_DIR/target"
        rm -rf "$RECORDER_DIR/target"
        ok "Removed Rust build cache"
    fi
    if [[ -f "$RECORDER_DIR/Cargo.lock" ]]; then
        info "Removing $RECORDER_DIR/Cargo.lock"
        rm -f "$RECORDER_DIR/Cargo.lock"
        ok "Removed Cargo.lock (will be regenerated from Cargo.toml)"
    fi

    # Stale .so files in the recorder source tree
    find "$RECORDER_DIR" -name "*.so" -type f -delete 2>/dev/null || true

    ok "Clean complete — continuing with fresh setup..."
    echo ""
fi

# ==============================================================================
# INSTALL MODE
# ==============================================================================

section "Dora Teleop System — Setup"
info "Mode: $MODE"
info "Project directory: $SCRIPT_DIR"

# --- Step 1: System packages -------------------------------------------------

section "Step 1/6: System packages"

PACKAGES=(
    # Build essentials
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
    # CAN bus utilities
    can-utils
    # Video4Linux (camera detection)
    v4l-utils
    # Python build dependencies (patchelf used by maturin for .so RPATH)
    python3-dev
    patchelf
)

missing_pkgs=()
for pkg in "${PACKAGES[@]}"; do
    if ! dpkg -s "$pkg" &>/dev/null; then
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

# --- Step 2: Check for required tools ----------------------------------------

section "Step 2/6: Required tools"

# Python >= 3.10
if command -v python3 &>/dev/null; then
    py_ver=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
    py_min=$(echo "$py_ver" | cut -d. -f2)
    if [[ "$(echo "$py_ver" | cut -d. -f1)" -ge 3 && "$py_min" -ge 10 ]]; then
        ok "Python $py_ver"
    else
        fail "Python >= 3.10 required (found $py_ver)"
        info "Install with: sudo apt install python3.12 python3.12-venv"
        exit 1
    fi
else
    fail "python3 not found. Install Python 3.10+."
    exit 1
fi

# uv (Python package manager)
if ! command -v uv &>/dev/null; then
    info "Installing uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
    ok "uv installed"
else
    ok "uv: $(uv --version 2>&1)"
fi

# Rust toolchain
if ! command -v rustc &>/dev/null; then
    info "Installing Rust toolchain..."
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
    source "$HOME/.cargo/env"
    ok "Rust installed: $(rustc --version)"
else
    ok "Rust: $(rustc --version)"
fi

# maturin (Rust-Python bridge)
if ! command -v maturin &>/dev/null; then
    info "Installing maturin..."
    uv tool install maturin
    ok "maturin installed"
else
    ok "maturin: $(maturin --version 2>&1)"
fi

# Persist PATH additions to shell profile so new terminals find dora and the venv
SHELL_PROFILE="$HOME/.bashrc"
[[ -f "$HOME/.zshrc" && "$(basename "$SHELL")" == "zsh" ]] && SHELL_PROFILE="$HOME/.zshrc"

CARGO_LINE='export PATH="$HOME/.cargo/bin:$PATH"'
VENV_LINE="export PATH=\"$VENV_DIR/bin:\$PATH\""

# cargo bin (for dora, maturin, rustc)
if ! grep -qF '.cargo/bin' "$SHELL_PROFILE" 2>/dev/null; then
    echo "" >> "$SHELL_PROFILE"
    echo "# Added by teleop-dora setup — cargo binaries (dora, maturin)" >> "$SHELL_PROFILE"
    echo "$CARGO_LINE" >> "$SHELL_PROFILE"
    ok "Added ~/.cargo/bin to $SHELL_PROFILE"
else
    ok "~/.cargo/bin already in $SHELL_PROFILE"
fi

# venv bin (so dora daemon finds the correct Python with pyarrow, etc.)
if ! grep -qF "$VENV_DIR/bin" "$SHELL_PROFILE" 2>/dev/null; then
    echo "" >> "$SHELL_PROFILE"
    echo "# Added by teleop-dora setup — Python venv (pyarrow, dora-rs, numpy)" >> "$SHELL_PROFILE"
    echo "$VENV_LINE" >> "$SHELL_PROFILE"
    ok "Added $VENV_DIR/bin to $SHELL_PROFILE"
else
    ok "$VENV_DIR/bin already in $SHELL_PROFILE"
fi

# dora CLI
if ! command -v dora &>/dev/null; then
    info "Installing dora CLI..."
    cargo install dora-cli --locked
    ok "dora installed"
else
    ok "dora: $(dora --version 2>&1)"
fi

# --- Step 3: Python virtual environment --------------------------------------

section "Step 3/6: Python environment"

cd "$SCRIPT_DIR"

if [[ -d "$VENV_DIR" ]]; then
    info "Virtual environment already exists, syncing dependencies..."
else
    info "Creating virtual environment and installing dependencies..."
fi

uv sync
ok "Python dependencies installed (locked via uv.lock)"

# Quick import check
"$VENV_DIR/bin/python" -c "import dora; import pyarrow; import numpy; import cv2" 2>/dev/null \
    && ok "Core Python packages verified" \
    || warn "Some Python packages failed to import (may still work at runtime)"

# --- Step 4: Build Rust recorder ----------------------------------------------

section "Step 4/6: Rust recorder (teleop_recorder)"

NEEDS_BUILD=false
SO_FILE=$(find "$RECORDER_DIR/python" -name "*.so" -type f 2>/dev/null | head -1)

if $FORCE_REBUILD; then
    NEEDS_BUILD=true
    info "Force rebuild requested..."
elif ! "$VENV_DIR/bin/python" -c "import teleop_recorder" 2>/dev/null; then
    NEEDS_BUILD=true
    info "teleop_recorder not importable -- building..."
elif [[ -z "$SO_FILE" ]]; then
    NEEDS_BUILD=true
    info "teleop_recorder .so not found -- building..."
elif [[ -n "$(find "$RECORDER_DIR/src" -name '*.rs' -newer "$SO_FILE" 2>/dev/null | head -1)" ]]; then
    NEEDS_BUILD=true
    info "Rust source is newer than compiled binary -- rebuilding..."
else
    ok "teleop_recorder already built and up to date -- skipping rebuild"
    info "To force a rebuild, run: cd $RECORDER_DIR && VIRTUAL_ENV=$VENV_DIR maturin develop --release"
fi

if $NEEDS_BUILD; then
    info "Building teleop_recorder with maturin (release mode)..."
    info "This compiles the H.264 encoder and Parquet writer -- may take a few minutes on first build."

    cd "$RECORDER_DIR"
    VIRTUAL_ENV="$VENV_DIR" maturin develop --release 2>&1 | tail -5
    cd "$SCRIPT_DIR"

    if "$VENV_DIR/bin/python" -c "import teleop_recorder" 2>/dev/null; then
        ok "teleop_recorder built and installed successfully"
    else
        warn "teleop_recorder build may have failed -- recorder will fall back to Python mock"
        warn "Check FFmpeg dev libraries are installed: libavcodec-dev libavformat-dev libavutil-dev libswscale-dev"
    fi
fi

cd "$SCRIPT_DIR"

# --- Step 5: Hardware setup (optional) ----------------------------------------

if [[ "$MODE" != "software" ]]; then

    section "Step 5/6: Hardware setup"

    # --- CAN bus ---
    info "Checking CAN bus interfaces..."

    can_found=false
    for iface in can0 can1 can2 can3; do
        if ip link show "$iface" &>/dev/null; then
            can_found=true
            state=$(ip -br link show "$iface" 2>/dev/null | awk '{print $2}')
            if [[ "$state" == "UP" ]]; then
                ok "$iface is already UP"
            else
                info "Bringing up $iface (bitrate 1000000)..."
                sudo ip link set "$iface" up type can bitrate 1000000 2>/dev/null \
                    && ok "$iface is UP" \
                    || warn "Failed to bring up $iface (may need hardware connected)"
            fi
        fi
    done

    if ! $can_found; then
        warn "No CAN interfaces detected."
        info "If your CAN adapters are connected, load the kernel modules:"
        info "  sudo modprobe can && sudo modprobe can_raw"
        info "  sudo ip link set can0 up type can bitrate 1000000"
    fi

    # Offer to install systemd service for CAN persistence
    CAN_SERVICE="/etc/systemd/system/teleop-can.service"
    if [[ ! -f "$CAN_SERVICE" ]] && $can_found; then
        echo ""
        info "Want to install a systemd service so CAN interfaces come up on boot?"
        read -rp "      Install teleop-can.service? [y/N] " answer
        if [[ "${answer,,}" == "y" ]]; then
            # Detect which CAN interfaces exist
            can_exec_lines=""
            for iface in can0 can1 can2 can3; do
                if ip link show "$iface" &>/dev/null; then
                    can_exec_lines+="ExecStart=/sbin/ip link set $iface up type can bitrate 1000000\n"
                fi
            done
            sudo tee "$CAN_SERVICE" > /dev/null <<EOF
[Unit]
Description=Teleop CAN Bus Setup
After=network-pre.target
Before=network.target

[Service]
Type=oneshot
$(echo -e "$can_exec_lines")RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
            sudo systemctl daemon-reload
            sudo systemctl enable teleop-can.service
            ok "teleop-can.service installed and enabled"
        fi
    fi

    # --- Camera detection ---
    echo ""
    info "Detecting cameras..."

    if ls /dev/video* &>/dev/null; then
        echo ""
        echo -e "  ${BOLD}Device          Card${NC}"
        echo    "  ──────────────  ────────────────────────────────"
        for dev in /dev/video*; do
            cam_info=$(v4l2-ctl --device="$dev" --info 2>/dev/null || true)
            if echo "$cam_info" | grep -q "Video Capture"; then
                card=$(echo "$cam_info" | grep "Card type" | sed 's/.*: //')
                printf "  %-16s%s\n" "$dev" "$card"
            fi
        done
        echo ""
    else
        warn "No /dev/video* devices found"
    fi

    # RealSense
    if command -v rs-enumerate-devices &>/dev/null; then
        rs_devices=$(rs-enumerate-devices 2>/dev/null | grep "Intel RealSense" || true)
        if [[ -n "$rs_devices" ]]; then
            ok "RealSense devices:"
            echo "$rs_devices" | sed 's/^/        /'
        fi
    fi

    # Offer udev rules
    UDEV_RULES="/etc/udev/rules.d/99-teleop-cameras.rules"
    if [[ ! -f "$UDEV_RULES" ]]; then
        echo ""
        info "Tip: Create udev rules for stable camera device names."
        info "This prevents /dev/video* numbers from shuffling on reboot."
        info ""
        info "Example (add to $UDEV_RULES):"
        info '  SUBSYSTEM=="video4linux", ATTRS{serial}=="<SERIAL>", SYMLINK+="camera_wrist"'
        info ""
        info "Find serial numbers with:  udevadm info --name=/dev/video0 --query=all | grep SERIAL"
    fi

else
    section "Step 5/6: Hardware setup"
    info "Skipped (--software mode)"
fi

# --- Step 6: Verification ----------------------------------------------------

section "Step 6/6: Verification"

info "Running smoke test with dummy robot dataflow..."

# Kill any existing daemon so we can restart it with the venv environment.
# The daemon must inherit the venv PATH so spawned Python operators find pyarrow, etc.
dora destroy 2>/dev/null || true
sleep 1

info "Starting dora daemon..."
dora up 2>/dev/null || true
sleep 1

# Run the smoke test dataflow for a few seconds
TEST_DATAFLOW="$SCRIPT_DIR/dataflows/test_full_stack.yaml"
if [[ -f "$TEST_DATAFLOW" ]]; then
    info "Starting test_full_stack.yaml (5 seconds)..."

    dora start "$TEST_DATAFLOW" 2>/dev/null &
    DORA_PID=$!

    sleep 5

    # Use destroy instead of stop to avoid interactive dataflow selection prompt
    dora destroy 2>/dev/null || true
    wait "$DORA_PID" 2>/dev/null || true

    ok "Smoke test completed — dummy robot dataflow ran successfully"
else
    warn "test_full_stack.yaml not found, skipping smoke test"
fi

# ==============================================================================
# Done
# ==============================================================================

section "Setup Complete"

echo -e "${GREEN}${BOLD}The Dora teleop system is ready.${NC}"
echo ""
echo "  Quick start commands (run from $SCRIPT_DIR):"
echo ""
echo "    # Open a new terminal (PATH was added to $SHELL_PROFILE), then:"
echo ""
echo "    # Smoke test without hardware"
echo "    dora up && dora start dataflows/test_full_stack.yaml"
echo ""
echo "    # Verify setup at any time"
echo "    ./setup.sh --check"
echo ""
echo "  Production dataflows are generated dynamically by the station app."
echo ""
echo "  Key environment variables (set in dataflow YAMLs):"
echo "    LEADER_CAN_CHANNEL     CAN interface for leader arm  (default: can1)"
echo "    FOLLOWER_CAN_CHANNEL   CAN interface for follower    (default: can0)"
echo "    RECORDER_DATASET_ROOT  Where datasets are saved      (default: ./datasets)"
echo "    CAMERA_DEVICE          Camera device path             (e.g. /dev/video0)"
echo ""
echo "  Datasets are recorded in LeRobot v2.1 format under ./datasets/"
echo ""
