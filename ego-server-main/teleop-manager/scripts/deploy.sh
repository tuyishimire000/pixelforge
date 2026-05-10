#!/usr/bin/env bash
# Deploy latest code to station and/or ego devices.
#
# Usage:
#   ./scripts/deploy.sh                  # deploy to all hosts
#   ./scripts/deploy.sh stations         # stations only
#   ./scripts/deploy.sh ego              # ego devices only
#   ./scripts/deploy.sh station-rw-01    # single host
#   ./scripts/deploy.sh --dry-run        # check mode (no changes)
#   ./scripts/deploy.sh --skip-tauri     # pull + dora only, skip Tauri rebuild
#   ./scripts/deploy.sh --ask-become-pass  # prompt for sudo password
#   ./scripts/deploy.sh stations --skip-tauri --dry-run

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INFRA_DIR="$SCRIPT_DIR/../infra"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

# Parse arguments
LIMIT=""
DRY_RUN=""
SKIP_TAURI=""
BECOME_PASS=""
EXTRA_ARGS=()

for arg in "$@"; do
    case "$arg" in
        --dry-run|--check)
            DRY_RUN="--check"
            ;;
        --skip-tauri)
            SKIP_TAURI="-e station_force_skip_tauri=true"
            ;;
        --ask-become-pass|-K)
            BECOME_PASS="--ask-become-pass"
            ;;
        -v|-vv|-vvv)
            EXTRA_ARGS+=("$arg")
            ;;
        stations|station)
            LIMIT="--limit station"
            ;;
        ego)
            LIMIT="--limit ego"
            ;;
        ego-*|station-*)
            LIMIT="--limit $arg"
            ;;
        *)
            echo "Unknown argument: $arg"
            echo "Usage: $0 [stations|ego|<hostname>] [--dry-run] [--skip-tauri] [--ask-become-pass] [-v|-vv|-vvv]"
            exit 1
            ;;
    esac
done

# Show what we're about to do
echo "=== Deploy ==="
echo "  repo:  $(cd "$REPO_ROOT" && git log --oneline -1)"
echo "  limit: ${LIMIT:-all hosts}"
echo "  flags: ${DRY_RUN:+dry-run }${SKIP_TAURI:+skip-tauri}"
echo ""

# Confirm unless dry-run
if [[ -z "$DRY_RUN" ]]; then
    read -rp "Proceed? [Y/n] " confirm
    if [[ "$confirm" =~ ^[Nn] ]]; then
        echo "Aborted."
        exit 0
    fi
fi

cd "$INFRA_DIR"

ansible-playbook playbooks/deploy-code.yml \
    ${LIMIT:+$LIMIT} \
    ${DRY_RUN:+$DRY_RUN} \
    ${SKIP_TAURI:+$SKIP_TAURI} \
    ${BECOME_PASS:+$BECOME_PASS} \
    "${EXTRA_ARGS[@]+"${EXTRA_ARGS[@]}"}" \
    -v

echo ""
echo "=== Deploy log ==="
tail -5 "$INFRA_DIR/deploy.log" 2>/dev/null || echo "(no log yet — first real run will create it)"
