#!/usr/bin/env bash
# install.sh — Build and install teleop_recorder into the Dora venv.
#
# Usage:
#   ./install.sh            # release build (optimised, ~2 min first time)
#   ./install.sh --debug    # debug build (faster compile, slower runtime)
#
# Requirements: Rust toolchain, maturin (>= 1.5), FFmpeg dev libs.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DORA_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
VENV_DIR="$DORA_ROOT/.venv"

# --- Colours ------------------------------------------------------------------
red()   { printf '\033[0;31m%s\033[0m\n' "$*"; }
green() { printf '\033[0;32m%s\033[0m\n' "$*"; }
dim()   { printf '\033[0;90m%s\033[0m\n' "$*"; }

# --- Pre-flight checks -------------------------------------------------------
if ! command -v cargo &>/dev/null; then
  red "Error: Rust toolchain not found. Install via https://rustup.rs"
  exit 1
fi

if ! command -v maturin &>/dev/null; then
  red "Error: maturin not found. Install with: uv tool install maturin"
  exit 1
fi

if [ ! -d "$VENV_DIR" ]; then
  red "Error: Dora venv not found at $VENV_DIR"
  dim "Run 'uv sync' from $DORA_ROOT first."
  exit 1
fi

# Check FFmpeg dev headers
if ! pkg-config --exists libavcodec libavformat libavutil 2>/dev/null; then
  red "Warning: FFmpeg dev libraries not detected by pkg-config."
  dim "If the build fails, install them:"
  dim "  sudo apt install libavcodec-dev libavformat-dev libavutil-dev libswscale-dev"
fi

# --- Parse args ---------------------------------------------------------------
PROFILE="--release"
PROFILE_LABEL="release"
if [[ "${1:-}" == "--debug" ]]; then
  PROFILE=""
  PROFILE_LABEL="debug"
fi

# --- Build & install ----------------------------------------------------------
echo "Building teleop_recorder ($PROFILE_LABEL) …"
dim "  source:  $SCRIPT_DIR"
dim "  venv:    $VENV_DIR"

cd "$SCRIPT_DIR"
VIRTUAL_ENV="$VENV_DIR" maturin develop $PROFILE

# --- Verify -------------------------------------------------------------------
if "$VENV_DIR/bin/python" -c "from teleop_recorder import RecordingSession" 2>/dev/null; then
  green "✓ teleop_recorder installed into $VENV_DIR"
else
  red "✗ Build succeeded but import failed — check the output above."
  exit 1
fi
