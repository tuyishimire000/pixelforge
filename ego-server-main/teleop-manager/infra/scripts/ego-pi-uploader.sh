#!/usr/bin/env bash
set -euo pipefail

# Automatic .egorec uploader daemon for Raspberry Pi.
# Polls for ethernet + drive + R2 reachability, then uploads via aws s3 sync
# and notifies the central API to discover new episodes.
# Designed to run as a systemd service (deployed via Ansible).

DRIVE_LABEL="${DRIVE_LABEL:-ego-data}"
MOUNT_POINT="${MOUNT_POINT:-/mnt/ego-data}"
SRC="$MOUNT_POINT/ego-recordings/"
BUCKET="${TELEOP_R2_EGO_BUCKET_NAME:-ego-data-verlet}"
LOCKFILE="/var/run/ego-pi-uploader.lock"

POLL_INTERVAL="${POLL_INTERVAL:-30}"           # seconds between checks when idle
COOLDOWN_INTERVAL="${COOLDOWN_INTERVAL:-300}"  # seconds after successful upload before rechecking

# Source .env if not already provided via systemd EnvironmentFile
if [[ -z "${R2_ENDPOINT:-}" ]] && [[ -f "/etc/ego-pi-uploader/.env" ]]; then
    set -a
    source /etc/ego-pi-uploader/.env
    set +a
fi

export AWS_ACCESS_KEY_ID="$R2_ACCESS_KEY_ID"
export AWS_SECRET_ACCESS_KEY="$R2_SECRET_ACCESS_KEY"

UPLOAD_PID=""
MONITOR_PID=""
DID_MOUNT=false
UPLOAD_ABORTED=false
SPEED_INTERVAL=10   # seconds between speed reports
SYNC_LOG="/tmp/ego-pi-sync.log"
TOTAL_FILES=0
TOTAL_BYTES=0

# --- helpers ---

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }

get_tx_bytes() {
    # Sum TX bytes across all ethernet interfaces
    local total=0
    for iface in /sys/class/net/eth* /sys/class/net/enp*; do
        [[ -f "$iface/statistics/tx_bytes" ]] || continue
        total=$(( total + $(cat "$iface/statistics/tx_bytes") ))
    done
    echo "$total"
}

human_size() {
    # Convert bytes to human-readable size
    local b=$1
    if (( b >= 1073741824 )); then
        awk "BEGIN{printf \"%.1f GB\", $b/1073741824}"
    elif (( b >= 1048576 )); then
        awk "BEGIN{printf \"%.1f MB\", $b/1048576}"
    elif (( b >= 1024 )); then
        awk "BEGIN{printf \"%.1f KB\", $b/1024}"
    else
        echo "${b} B"
    fi
}

human_speed() {
    # Convert bytes/sec to human-readable speed
    echo "$(human_size $1)/s"
}

kill_upload() {
    if [[ -n "$UPLOAD_PID" ]] && kill -0 "$UPLOAD_PID" 2>/dev/null; then
        kill "$UPLOAD_PID" 2>/dev/null || true
    fi
}

start_speed_monitor() {
    (
        local prev_bytes elapsed_bytes speed start_bytes total_sent
        prev_bytes=$(get_tx_bytes)
        start_bytes=$prev_bytes
        while true; do
            sleep "$SPEED_INTERVAL"

            # --- watchdog: abort upload if ethernet or drive disappeared ---
            if ! check_ethernet; then
                log "WATCHDOG: Ethernet disconnected — aborting upload"
                kill_upload
                exit 0
            fi
            if ! check_drive && ! mountpoint -q "$MOUNT_POINT" 2>/dev/null; then
                log "WATCHDOG: Drive disappeared — aborting upload"
                kill_upload
                exit 0
            fi

            local now_bytes
            now_bytes=$(get_tx_bytes)
            elapsed_bytes=$(( now_bytes - prev_bytes ))
            speed=$(( elapsed_bytes / SPEED_INTERVAL ))
            total_sent=$(( now_bytes - start_bytes ))

            # Count completed files from sync log (each "upload:" line = 1 file)
            local done_files=0
            if [[ -f "$SYNC_LOG" ]]; then
                done_files=$(grep -c "^upload:" "$SYNC_LOG" 2>/dev/null || true)
            fi

            # Progress string
            local progress=""
            if (( TOTAL_FILES > 0 )); then
                local pct=$(( done_files * 100 / TOTAL_FILES ))
                progress="files: $done_files/$TOTAL_FILES ($pct%)"
            fi
            if (( TOTAL_BYTES > 0 )); then
                local size_pct=$(( total_sent * 100 / TOTAL_BYTES ))
                # Cap at 100% (TX bytes include protocol overhead)
                (( size_pct > 100 )) && size_pct=100
                progress="$progress — size: ~$(human_size $total_sent)/$(human_size $TOTAL_BYTES) (~${size_pct}%)"
            fi

            log "UPLOAD: $(human_speed $speed) — $progress"
            prev_bytes=$now_bytes
        done
    ) &
    MONITOR_PID=$!
}

stop_speed_monitor() {
    if [[ -n "$MONITOR_PID" ]] && kill -0 "$MONITOR_PID" 2>/dev/null; then
        kill "$MONITOR_PID" 2>/dev/null || true
        wait "$MONITOR_PID" 2>/dev/null || true
        MONITOR_PID=""
    fi
}

check_ethernet() {
    # Check if any ethernet interface is up via sysfs
    for iface in /sys/class/net/eth* /sys/class/net/enp*; do
        [[ -f "$iface/operstate" ]] || continue
        if [[ "$(cat "$iface/operstate" 2>/dev/null)" == "up" ]]; then
            return 0
        fi
    done
    return 1
}

check_drive() {
    blkid -L "$DRIVE_LABEL" &>/dev/null
}

check_r2() {
    # Extract hostname from R2_ENDPOINT, TCP probe port 443
    local host
    host=$(echo "$R2_ENDPOINT" | sed 's|https\?://||' | sed 's|/.*||')
    timeout 5 bash -c "echo >/dev/tcp/$host/443" 2>/dev/null
}

mount_drive() {
    if mountpoint -q "$MOUNT_POINT" 2>/dev/null; then
        log "Drive already mounted at $MOUNT_POINT"
        return 0
    fi

    local dev
    dev=$(blkid -L "$DRIVE_LABEL" 2>/dev/null || true)
    if [[ -z "$dev" ]]; then
        log "ERROR: Drive label '$DRIVE_LABEL' not found"
        return 1
    fi

    log "Mounting $dev at $MOUNT_POINT (read-only) ..."
    mkdir -p "$MOUNT_POINT"
    mount -o ro "$dev" "$MOUNT_POINT"
    DID_MOUNT=true
    log "Mounted."
}

unmount_drive() {
    if [[ "$DID_MOUNT" == true ]] && mountpoint -q "$MOUNT_POINT" 2>/dev/null; then
        log "Unmounting $MOUNT_POINT ..."
        sync
        umount "$MOUNT_POINT" 2>/dev/null || umount -l "$MOUNT_POINT" 2>/dev/null || true
        DID_MOUNT=false
        log "Unmounted."
    fi
}

cleanup() {
    local exit_code=$?
    log "Shutting down (exit code $exit_code) ..."

    stop_speed_monitor

    if [[ -n "$UPLOAD_PID" ]] && kill -0 "$UPLOAD_PID" 2>/dev/null; then
        log "Stopping upload (PID $UPLOAD_PID) ..."
        kill "$UPLOAD_PID" 2>/dev/null || true
        wait "$UPLOAD_PID" 2>/dev/null || true
        log "Upload stopped. Will resume from where it left off next run."
    fi

    unmount_drive
    log "Cleanup complete."
    exit "$exit_code"
}

trap cleanup EXIT INT TERM

run_upload_cycle() {
    log "=== Starting upload cycle ==="

    # Mount drive read-only
    mount_drive

    if [[ ! -d "$SRC" ]]; then
        log "ERROR: Source directory $SRC not found on mounted drive."
        unmount_drive
        return 1
    fi

    # Count files and total size on drive
    TOTAL_FILES=$(find "$SRC" -name '*.egorec' | wc -l)
    TOTAL_BYTES=$(find "$SRC" -name '*.egorec' -printf '%s\n' | awk '{s+=$1} END{printf "%d", s}')
    log "Found $TOTAL_FILES .egorec files on drive ($(human_size $TOTAL_BYTES) total)"

    # Configure AWS CLI for fast transfers
    aws configure set default.s3.max_concurrent_requests 20
    aws configure set default.s3.multipart_chunksize 67108864
    aws configure set default.s3.multipart_threshold 67108864
    aws configure set default.s3.max_queue_size 10000

    log "Uploading .egorec files to s3://$BUCKET/ ..."

    # Clear sync log for progress tracking
    > "$SYNC_LOG"

    # Start speed/progress monitor
    start_speed_monitor

    # Run upload in background so we can kill it on shutdown
    # Pipe output to sync log so monitor can count completed files
    UPLOAD_ABORTED=false
    aws s3 sync \
        "$SRC" \
        "s3://$BUCKET/" \
        --endpoint-url "$R2_ENDPOINT" \
        --region auto \
        --exclude "*" --include "*.egorec" \
        --cli-read-timeout 300 --cli-connect-timeout 30 \
        2>&1 | tee -a "$SYNC_LOG" &
    UPLOAD_PID=$!
    wait "$UPLOAD_PID" || UPLOAD_ABORTED=true
    UPLOAD_PID=""

    # Stop speed/progress monitor
    stop_speed_monitor

    # Always unmount drive as soon as upload finishes/aborts
    unmount_drive

    if [[ "$UPLOAD_ABORTED" == true ]]; then
        log "Upload aborted (ethernet/drive lost). Will retry next cycle."
        rm -f "$SYNC_LOG"
        return 1
    fi

    # Final summary
    local uploaded_files
    uploaded_files=$(grep -c "^upload:" "$SYNC_LOG" 2>/dev/null || echo "0")
    log "Upload complete. $uploaded_files files uploaded this cycle (${TOTAL_FILES} total on drive)."
    rm -f "$SYNC_LOG"

    # Notify central API to discover new uploads (non-fatal)
    log "Triggering R2 discovery ..."
    if curl -sS -f -X POST \
        "${TELEOP_API_URL}/ego/internal/discover-r2" \
        -H "X-Worker-Secret: ${WORKER_API_SECRET}" \
        -H "Content-Type: application/json" \
        --connect-timeout 10 \
        --max-time 120; then
        log "R2 discovery triggered."
    else
        log "WARNING: R2 discovery call failed (will retry next cycle)"
    fi

    log "=== Upload cycle complete ==="
    return 0
}

# --- main loop ---

# Single-instance lock
exec 9>"$LOCKFILE"
if ! flock -n 9; then
    log "ERROR: Another instance is already running (lockfile: $LOCKFILE)"
    exit 1
fi

log "ego-pi-uploader started (polling every ${POLL_INTERVAL}s)"

while true; do
    # Check all three conditions
    # Safety: unmount drive if it's still mounted while idle
    if mountpoint -q "$MOUNT_POINT" 2>/dev/null; then
        log "Drive still mounted while idle — unmounting for safety"
        unmount_drive
    fi

    if ! check_ethernet; then
        log "Ethernet not connected — waiting ..."
        sleep "$POLL_INTERVAL"
        continue
    fi

    if ! check_drive; then
        log "Drive '$DRIVE_LABEL' not detected — waiting ..."
        sleep "$POLL_INTERVAL"
        continue
    fi

    if ! check_r2; then
        log "R2 endpoint unreachable — waiting ..."
        sleep "$POLL_INTERVAL"
        continue
    fi

    # All conditions met — run upload
    if run_upload_cycle; then
        log "Cooling down for ${COOLDOWN_INTERVAL}s before next check ..."
        sleep "$COOLDOWN_INTERVAL"
    else
        log "Upload cycle failed — retrying in ${POLL_INTERVAL}s ..."
        sleep "$POLL_INTERVAL"
    fi
done
