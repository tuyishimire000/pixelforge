#!/usr/bin/env bash
# Build ego-qc, copy to processing/cpu/bin/, and build the RunPod CPU Docker image.
#
# Usage: ./scripts/build-processing-cpu.sh [--no-docker]
#   --no-docker  Skip the Docker build (only build and copy ego-qc)
#
# Prereqs: rust toolchain (cargo), docker (for --no-docker)
# Run from teleop-manager/ root.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EGO_RUST="${ROOT}/ego-recorder/rust"
BIN_DIR="${ROOT}/processing/cpu/bin"
DOCKER_CONTEXT="${ROOT}/processing/cpu"
IMAGE_TAG="${IMAGE_TAG:-ego-cpu-processing:latest}"

SKIP_DOCKER=false
for arg in "$@"; do
  case "$arg" in
    --no-docker) SKIP_DOCKER=true ;;
    *) echo "Unknown option: $arg"; exit 1 ;;
  esac
done

echo "==> Building ego-qc (from ${EGO_RUST})"
if [[ ! -d "${EGO_RUST}" ]]; then
  echo "ERROR: ego-recorder/rust not found at ${EGO_RUST}"
  echo "Ensure ego-recorder is cloned and contains the rust workspace."
  exit 1
fi

cd "${EGO_RUST}"
cargo build -p ego-qc --release
RELEASE_BIN="${EGO_RUST}/target/release/ego-qc"

if [[ ! -f "${RELEASE_BIN}" ]]; then
  echo "ERROR: ego-qc binary not found after build at ${RELEASE_BIN}"
  exit 1
fi

echo "==> Copying ego-qc to ${BIN_DIR}"
mkdir -p "${BIN_DIR}"
cp -f "${RELEASE_BIN}" "${BIN_DIR}/ego-qc"
chmod +x "${BIN_DIR}/ego-qc"
echo "   ${BIN_DIR}/ego-qc ($(du -h "${BIN_DIR}/ego-qc" | cut -f1))"

if [[ "$SKIP_DOCKER" == true ]]; then
  echo "==> Skipping Docker build (--no-docker)"
  exit 0
fi

echo "==> Building Docker image ${IMAGE_TAG}"
echo "    (multi-stage: ego-qc from source, minimal context)"
BUILD_DIR=$(mktemp -d)
trap "rm -rf ${BUILD_DIR}" EXIT
mkdir -p "${BUILD_DIR}/ego-recorder/rust" "${BUILD_DIR}/processing/cpu"
rsync -a --exclude=target "${EGO_RUST}/" "${BUILD_DIR}/ego-recorder/rust/"
cp "${DOCKER_CONTEXT}/requirements.txt" "${DOCKER_CONTEXT}/common.py" "${DOCKER_CONTEXT}/handler.py" "${BUILD_DIR}/processing/cpu/"
cp -r "${DOCKER_CONTEXT}/stages" "${BUILD_DIR}/processing/cpu/"
# Dockerfile expects paths from repo root
cat "${DOCKER_CONTEXT}/Dockerfile" | sed 's|^COPY processing/cpu/|COPY processing/cpu/|' > "${BUILD_DIR}/Dockerfile"
cd "${BUILD_DIR}"
docker build -t "${IMAGE_TAG}" .
echo "==> Done. Image: ${IMAGE_TAG}"
echo "   Push with: docker push ${IMAGE_TAG}"
