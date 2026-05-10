#!/bin/bash
set -euo pipefail

# ============================================================================
# RunPod Pod Entrypoint — Selects component and starts workers
# Monorepo layout: workers at backend/services/ego/workers/
# ============================================================================

COMPONENT="${COMPONENT:-}"
WORKERS="${WORKERS:-6}"
SCRATCH="${SCRATCH_DIR:-/runpod-volume}"

if [ -z "$COMPONENT" ]; then
    echo "ERROR: COMPONENT env var is required (extract, intervals, crop, hamer, rrd, re-export, cleanup)"
    exit 1
fi

echo "=== ego-worker pod ==="
echo "  component: $COMPONENT"
echo "  workers:   $WORKERS"
echo "  scratch:   $SCRATCH"
echo "  pod id:    ${RUNPOD_POD_ID:-unknown}"
echo ""

mkdir -p "$SCRATCH"

export TMPDIR="$SCRATCH"
export PYTHONUNBUFFERED=1
export PYOPENGL_PLATFORM=osmesa
export PYTHONPATH=/app/backend

# --- Ensure HaMeR model weights are available (GPU pods only) ---
ensure_hamer_weights() {
    HAMER_DATA_DIR="/opt/hamer/_DATA"
    HAMER_CKPT="$HAMER_DATA_DIR/hamer_ckpts/checkpoints/hamer.ckpt"
    WEIGHTS_CACHE="$SCRATCH/.hamer-weights"

    if [ -f "$HAMER_CKPT" ]; then
        echo "  HaMeR weights: already in image"
        return 0
    fi

    if [ -f "$WEIGHTS_CACHE/hamer_ckpts/checkpoints/hamer.ckpt" ]; then
        echo "  HaMeR weights: restoring from network volume cache..."
        mkdir -p "$WEIGHTS_CACHE/data/mano"
        cp -n /opt/hamer/_DATA/data/mano/MANO_RIGHT.pkl "$WEIGHTS_CACHE/data/mano/" 2>/dev/null || true
        for d in "$WEIGHTS_CACHE"/*/; do
            name=$(basename "$d")
            rm -rf "$HAMER_DATA_DIR/$name"
            ln -sfn "$d" "$HAMER_DATA_DIR/$name"
        done
        echo "  HaMeR weights: ready"
        return 0
    fi

    echo "  HaMeR weights: downloading (~5.7 GB)..."
    mkdir -p "$WEIGHTS_CACHE" /tmp/hamer_extract
    wget -q --show-progress \
        "https://www.cs.utexas.edu/~pavlakos/hamer/data/hamer_demo_data.tar.gz" \
        -O /tmp/hamer_data.tar.gz
    echo "  HaMeR weights: extracting..."
    tar --no-same-owner --warning=no-unknown-keyword --exclude=".*" \
        -xf /tmp/hamer_data.tar.gz -C /tmp/hamer_extract
    cp -r /tmp/hamer_extract/_DATA/* "$WEIGHTS_CACHE/" 2>/dev/null || \
        cp -r /tmp/hamer_extract/* "$WEIGHTS_CACHE/" 2>/dev/null || true
    rm -rf /tmp/hamer_data.tar.gz /tmp/hamer_extract
    mkdir -p "$WEIGHTS_CACHE/data/mano"
    cp -n /opt/hamer/_DATA/data/mano/MANO_RIGHT.pkl "$WEIGHTS_CACHE/data/mano/" 2>/dev/null || true
    for d in "$WEIGHTS_CACHE"/*/; do
        name=$(basename "$d")
        rm -rf "$HAMER_DATA_DIR/$name"
        ln -sfn "$d" "$HAMER_DATA_DIR/$name"
    done
    echo "  HaMeR weights: downloaded and cached on network volume"
}

# --- Launch a hamer GPU pod via RunPod REST API ---
launch_hamer_pod() {
    local API_KEY="${SELF_TERMINATE_KEY:-}"
    local GPU_IMAGE="${GPU_DOCKER_IMAGE:-}"
    local VOL_ID="${NETWORK_VOLUME_ID:-}"

    if [ -z "$API_KEY" ] || [ -z "$GPU_IMAGE" ] || [ -z "$VOL_ID" ]; then
        echo "WARNING: Cannot auto-launch hamer pod (missing SELF_TERMINATE_KEY, GPU_DOCKER_IMAGE, or NETWORK_VOLUME_ID)"
        return 1
    fi

    echo "--- Auto-launching hamer GPU pod ---"

    ENV_JSON=$(python3 -c "
import json, os
env = [
    {'key': 'COMPONENT', 'value': 'hamer'},
    {'key': 'WORKERS', 'value': '1'},
    {'key': 'SCRATCH_DIR', 'value': '/runpod-volume'},
    {'key': 'SELF_TERMINATE_KEY', 'value': os.environ.get('SELF_TERMINATE_KEY', '')},
]
for k in ['TELEOP_DATABASE_URL', 'R2_ENDPOINT', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY', 'TELEOP_R2_EGO_BUCKET_NAME']:
    env.append({'key': k, 'value': os.environ.get(k, '')})
print(json.dumps(env))
")

    QUERY=$(cat <<'GRAPHQL'
mutation($input: PodFindAndDeployOnDemandInput!) {
    podFindAndDeployOnDemand(input: $input) { id name desiredStatus }
}
GRAPHQL
)

    for GPU_TYPE in "NVIDIA GeForce RTX 4090" "NVIDIA GeForce RTX 3090" "NVIDIA RTX A5000"; do
        for CLOUD in "COMMUNITY" "SECURE"; do
            PAYLOAD=$(python3 -c "
import json
q = '''$QUERY'''
env = $ENV_JSON
inp = {
    'name': 'ego-hamer-0',
    'imageName': '$GPU_IMAGE',
    'gpuTypeId': '$GPU_TYPE',
    'cloudType': '$CLOUD',
    'gpuCount': 1,
    'volumeInGb': 0,
    'containerDiskInGb': 50,
    'networkVolumeId': '$VOL_ID',
    'volumeMountPath': '/runpod-volume',
    'env': env,
    'dockerArgs': '',
}
print(json.dumps({'query': q, 'variables': {'input': inp}}))
")

            HTTP_CODE=$(curl -s -o /tmp/launch_resp.json -w "%{http_code}" \
                -X POST "https://api.runpod.io/graphql" \
                -H "Content-Type: application/json" \
                -H "Authorization: Bearer $API_KEY" \
                -d "$PAYLOAD")

            if [ "$HTTP_CODE" = "200" ]; then
                if python3 -c "import json; d=json.load(open('/tmp/launch_resp.json')); exit(0 if 'errors' not in d else 1)" 2>/dev/null; then
                    POD_ID=$(python3 -c "import json; d=json.load(open('/tmp/launch_resp.json')); print(d['data']['podFindAndDeployOnDemand']['id'])" 2>/dev/null || echo "?")
                    echo "  Launched hamer pod: $GPU_TYPE ($CLOUD), id: $POD_ID"
                    return 0
                fi
            fi
        done
    done

    echo "  WARNING: Failed to launch hamer pod (no GPU instances available)"
    return 1
}

# --- Clean up stale files from the shared volume ---
cleanup_raw_egorecs() {
    echo "--- Cleaning up stale files from volume ---"
    local count=0
    local freed=0
    for f in "$SCRATCH"/*/*.egorec; do
        [ -f "$f" ] || continue
        case "$f" in */clean/*) continue ;; esac
        local size=$(stat -c%s "$f" 2>/dev/null || echo 0)
        rm -f "$f"
        count=$((count + 1))
        freed=$((freed + size))
    done
    if [ "$COMPONENT" != "hamer" ] && [ -d "$SCRATCH/clean" ]; then
        local clean_size=$(du -sb "$SCRATCH/clean" 2>/dev/null | cut -f1)
        rm -rf "$SCRATCH/clean"
        freed=$((freed + ${clean_size:-0}))
        echo "  Deleted clean/ directory"
    fi
    if [ $count -gt 0 ]; then
        local freed_gb=$((freed / 1073741824))
        echo "  Deleted $count raw .egorec files (~${freed_gb}GB freed)"
    else
        echo "  No stale raw .egorec files found"
    fi
}

# --- Run the worker ---
case "$COMPONENT" in
    extract)
        echo "--- Starting extract workers ---"
        python3 -m services.ego.workers.extract
        ;;
    intervals)
        echo "--- Starting intervals workers ---"
        python3 -m services.ego.workers.intervals
        ;;
    crop)
        echo "--- Starting crop workers ---"
        python3 -m services.ego.workers.crop --workers "$WORKERS"
        echo ""
        launch_hamer_pod || true
        ;;
    hamer)
        echo "--- Setting up HaMeR ---"
        ensure_hamer_weights
        echo "--- Starting HaMeR workers ---"
        python3 -m services.ego.workers.hamer --workers "$WORKERS"
        echo ""
        echo "--- Starting RRD export (post-HaMeR) ---"
        python3 -m services.ego.workers.rrd --workers "$WORKERS"
        ;;
    rrd)
        echo "--- Starting RRD export workers ---"
        python3 -m services.ego.workers.rrd --workers "$WORKERS"
        ;;
    re-export)
        echo "--- Starting EgoDex re-export ---"
        python3 -m services.ego.workers.reprocess --workers "$WORKERS"
        ;;
    cleanup)
        echo "--- Volume cleanup ---"
        echo ""
        echo "Before:"
        du -h --max-depth=2 "$SCRATCH" 2>/dev/null | sort -rh | head -30
        echo ""
        cleanup_raw_egorecs
        if [ -d "$SCRATCH/previews" ]; then
            prev_size=$(du -sh "$SCRATCH/previews" 2>/dev/null | cut -f1)
            rm -rf "$SCRATCH/previews"
            echo "  Deleted previews/ cache (~${prev_size})"
        fi
        if [ -d "$SCRATCH/hamer" ]; then
            hamer_size=$(du -sh "$SCRATCH/hamer" 2>/dev/null | cut -f1)
            rm -rf "$SCRATCH/hamer"
            echo "  Deleted hamer/ cache (~${hamer_size})"
        fi
        echo ""
        echo "After:"
        du -h --max-depth=2 "$SCRATCH" 2>/dev/null | sort -rh | head -30
        ;;
    *)
        echo "ERROR: Unknown COMPONENT=$COMPONENT"
        exit 1
        ;;
esac

# --- Auto-terminate pod when work is done ---
echo ""
echo "=== All workers finished ==="

if [ -n "${RUNPOD_POD_ID:-}" ] && [ -n "${SELF_TERMINATE_KEY:-}" ]; then
    echo "Auto-terminating pod ${RUNPOD_POD_ID}..."
    HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" \
        -X DELETE "https://rest.runpod.io/v1/pods/${RUNPOD_POD_ID}" \
        -H "Authorization: Bearer ${SELF_TERMINATE_KEY}")
    if [ "$HTTP_CODE" = "200" ] || [ "$HTTP_CODE" = "204" ]; then
        echo "Pod terminated successfully."
    else
        echo "ERROR: Terminate failed (HTTP $HTTP_CODE)"
    fi
    sleep 5
else
    echo "WARNING: RUNPOD_POD_ID or SELF_TERMINATE_KEY not set — pod will stay running."
    sleep infinity
fi
