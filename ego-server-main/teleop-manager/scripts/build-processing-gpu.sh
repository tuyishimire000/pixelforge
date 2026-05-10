#!/usr/bin/env bash
# Build the RunPod GPU Docker image for HaMeR hand-tracking.
#
# Usage: ./scripts/build-processing-gpu.sh [--no-docker]
#   --no-docker  Skip the Docker build
#
# Prereqs: docker, ego-recorder and hamer-pipeline present
# Run from teleop-manager/ root.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE_TAG="${IMAGE_TAG:-ego-gpu-hamer:latest}"

SKIP_DOCKER=false
for arg in "$@"; do
  case "$arg" in
    --no-docker) SKIP_DOCKER=true ;;
    *) echo "Unknown option: $arg"; exit 1 ;;
  esac
done

if [[ ! -d "${ROOT}/ego-recorder/rust" ]]; then
  echo "ERROR: ego-recorder/rust not found. Ensure ego-recorder is present."
  exit 1
fi
if [[ ! -d "${ROOT}/hamer-pipeline" ]]; then
  echo "ERROR: hamer-pipeline not found."
  exit 1
fi
if [[ ! -f "${ROOT}/hamer-pipeline/models/MANO_RIGHT.pkl" ]]; then
  echo "WARNING: hamer-pipeline/models/MANO_RIGHT.pkl not found. HaMeR may fail."
fi

if [[ "$SKIP_DOCKER" == true ]]; then
  echo "==> Skipping Docker build (--no-docker)"
  exit 0
fi

echo "==> Building Docker image ${IMAGE_TAG}"
echo "    Context: ego-recorder, hamer-pipeline, processing/gpu"
cd "${ROOT}"
docker build -f processing/gpu/Dockerfile -t "${IMAGE_TAG}" .
echo "==> Done. Image: ${IMAGE_TAG}"
echo "   Push with: docker push ${IMAGE_TAG}"
