#!/usr/bin/env bash
# Station Tauri dev launcher — kills stale processes and runs cleanly.
set -euo pipefail

PORT=1420
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

cleanup() {
    echo ""
    echo "Shutting down..."

    # Kill vite dev server on the port
    pids=$(lsof -ti :"$PORT" 2>/dev/null || true)
    if [[ -n "$pids" ]]; then
        kill $pids 2>/dev/null || true
        sleep 0.3
        # Force-kill anything still hanging
        pids=$(lsof -ti :"$PORT" 2>/dev/null || true)
        if [[ -n "$pids" ]]; then
            kill -9 $pids 2>/dev/null || true
        fi
    fi

    # Kill any orphaned cargo/tauri processes from this session
    if [[ -n "${TAURI_PID:-}" ]] && kill -0 "$TAURI_PID" 2>/dev/null; then
        kill "$TAURI_PID" 2>/dev/null || true
        wait "$TAURI_PID" 2>/dev/null || true
    fi

    echo "Clean shutdown complete."
}

trap cleanup EXIT INT TERM

# --- Pre-flight: free the port ---
stale_pids=$(lsof -ti :"$PORT" 2>/dev/null || true)
if [[ -n "$stale_pids" ]]; then
    echo "Port $PORT in use — killing stale processes: $stale_pids"
    kill $stale_pids 2>/dev/null || true
    sleep 0.5
    # Check again, force-kill if needed
    stale_pids=$(lsof -ti :"$PORT" 2>/dev/null || true)
    if [[ -n "$stale_pids" ]]; then
        kill -9 $stale_pids 2>/dev/null || true
        sleep 0.3
    fi
    echo "Port $PORT freed."
fi

# --- Launch ---
cd "$SCRIPT_DIR"
PROFILE_MSG=""
if [[ -n "${TELEOP_PROFILE:-}" ]]; then
    PROFILE_MSG=" [profile: $TELEOP_PROFILE]"
fi
echo "Starting Tauri dev (vite on :$PORT)...${PROFILE_MSG}"
TELEOP_PROFILE="${TELEOP_PROFILE:-}" bun run tauri dev &
TAURI_PID=$!
wait "$TAURI_PID"
