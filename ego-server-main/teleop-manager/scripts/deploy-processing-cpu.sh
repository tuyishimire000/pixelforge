#!/usr/bin/env bash
# Build and push the RunPod CPU Docker image to a registry.
#
# Usage:
#   ./scripts/deploy-processing-cpu.sh
#   # Uses TELEOP_DOCKER_IMAGE or prompts
#
#   ./scripts/deploy-processing-cpu.sh docker.io/USERNAME/ego-cpu-processing:latest
#
#   TELEOP_DOCKER_IMAGE=docker.io/verletrobotics/ego-cpu-processing:v1 ./scripts/deploy-processing-cpu.sh
#
# Prereqs:
#   - docker (logged in: docker login)
#   - RunPod accepts Docker Hub and other registries
#
# After push:
#   RunPod Console → Serverless → Your CPU endpoint → Edit → Container Image → paste image URL

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCAL_IMAGE="ego-cpu-processing:latest"

# Load TELEOP_DOCKER_IMAGE from .env if not already set
if [[ -f "${ROOT}/.env" ]]; then
  # shellcheck source=/dev/null
  set -a
  source "${ROOT}/.env"
  set +a
fi

TARGET="${1:-${TELEOP_DOCKER_IMAGE:-}}"

if [[ -z "$TARGET" ]]; then
  echo "Usage: $0 <docker-image-url>"
  echo "   e.g. docker.io/YOUR_DOCKERHUB_USER/ego-cpu-processing:latest"
  echo ""
  echo "Or set TELEOP_DOCKER_IMAGE in .env or environment."
  exit 1
fi

echo "==> Building image (if needed)"
"${ROOT}/scripts/build-processing-cpu.sh"

echo "==> Tagging ${LOCAL_IMAGE} -> ${TARGET}"
docker tag "${LOCAL_IMAGE}" "${TARGET}"

echo "==> Pushing to registry"
docker push "${TARGET}"

echo ""
echo "==> Done. Update your RunPod Serverless CPU endpoint:"
echo "    Container Image: ${TARGET}"
echo "    https://www.runpod.io/console/serverless"
