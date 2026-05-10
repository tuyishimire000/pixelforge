#!/usr/bin/env bash
# Build and push the RunPod GPU Docker image to a registry.
#
# Usage:
#   ./scripts/deploy-processing-gpu.sh
#   # Uses TELEOP_DOCKER_IMAGE_GPU or prompts
#
#   ./scripts/deploy-processing-gpu.sh docker.io/USERNAME/ego-gpu-hamer:latest
#
# Prereqs: docker (logged in)
# After push: RunPod Console → Serverless → GPU endpoint → Container Image

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCAL_IMAGE="ego-gpu-hamer:latest"

if [[ -f "${ROOT}/.env" ]]; then
  set -a
  source "${ROOT}/.env"
  set +a
fi

TARGET="${1:-${TELEOP_DOCKER_IMAGE_GPU:-}}"

if [[ -z "$TARGET" ]]; then
  echo "Usage: $0 <docker-image-url>"
  echo "   e.g. docker.io/YOUR_DOCKERHUB_USER/ego-gpu-hamer:latest"
  echo ""
  echo "Or set TELEOP_DOCKER_IMAGE_GPU in .env"
  exit 1
fi

echo "==> Building image (if needed)"
bash "${ROOT}/scripts/build-processing-gpu.sh"

echo "==> Tagging ${LOCAL_IMAGE} -> ${TARGET}"
docker tag "${LOCAL_IMAGE}" "${TARGET}"

echo "==> Pushing to registry"
docker push "${TARGET}"

echo ""
echo "==> Done. Update your RunPod Serverless GPU endpoint:"
echo "    Container Image: ${TARGET}"
echo "    https://www.runpod.io/console/serverless"
