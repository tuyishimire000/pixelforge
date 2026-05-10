"""RunPod pod management — launch, list, and terminate worker pods.

Ported from local-ego/runpod/deploy.py. Uses RunPod GraphQL API for GPU pods
and REST API for CPU pods. Workers connect directly to the teleop-manager DB
and poll for work using FOR UPDATE SKIP LOCKED.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

from core.infrastructure.config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

RUNPOD_GRAPHQL = "https://api.runpod.io/graphql"
RUNPOD_REST_PODS = "https://rest.runpod.io/v1/pods"

CPU_COMPONENTS = frozenset({"extract", "crop", "rrd"})
GPU_COMPONENTS = frozenset({"hamer"})
ALL_COMPONENTS = CPU_COMPONENTS | GPU_COMPONENTS

CPU_FLAVOR_IDS = ["cpu3c", "cpu5c", "cpu3g", "cpu5g"]
# CPU pods: vCPU count determines memory allocation on RunPod.
# RRD workers need more RAM (OpenCV + ffmpeg + rerun per segment).
DEFAULT_VCPU_COUNT = 4
COMPONENT_VCPU_OVERRIDE: dict[str, int] = {
    "rrd": 8,
}

GPU_FALLBACKS = [
    "NVIDIA GeForce RTX 3080 Ti",
    "NVIDIA GeForce RTX 3090",
    "NVIDIA RTX A4000",
    "NVIDIA GeForce RTX 4080",
    "NVIDIA GeForce RTX 4090",
    "NVIDIA GeForce RTX 5090",
    "NVIDIA RTX A5000",
    "NVIDIA RTX A6000",
]
CLOUD_TYPES = ["COMMUNITY", "SECURE"]

BLACKWELL_GPUS = {
    "NVIDIA GeForce RTX 5090",
    "NVIDIA GeForce RTX 5080",
    "NVIDIA GeForce RTX 5070 Ti",
    "NVIDIA GeForce RTX 5070",
}

POD_NAME_PREFIX = "ego"
VOLUME_SIZE_GB = 2000

# Env vars forwarded to pods — map env var name → settings attribute.
# Read from settings (not os.environ) so .env files work when launching locally.
_POD_ENV_FROM_SETTINGS: dict[str, str] = {
    "TELEOP_DATABASE_URL": "database_url",
    "R2_ENDPOINT": "r2_endpoint_url",
    "R2_ACCESS_KEY_ID": "r2_access_key_id",
    "R2_SECRET_ACCESS_KEY": "r2_secret_access_key",
    "TELEOP_R2_EGO_BUCKET_NAME": "r2_ego_bucket_name",
    "TELEOP_R2_EGO_OUTPUT_BUCKET_NAME": "r2_ego_output_bucket_name",
}


class RunPodError(Exception):
    pass


# ---------------------------------------------------------------------------
# GraphQL / REST helpers
# ---------------------------------------------------------------------------

async def _graphql(query: str, variables: dict | None = None) -> dict:
    if not settings.runpod_api_key:
        raise RunPodError("TELEOP_RUNPOD_API_KEY not configured")
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            RUNPOD_GRAPHQL,
            json={"query": query, "variables": variables or {}},
            headers={"Authorization": f"Bearer {settings.runpod_api_key}"},
        )
        resp.raise_for_status()
        data = resp.json()
        if "errors" in data:
            msgs = [err.get("message", str(err)) for err in data["errors"]]
            raise RunPodError("; ".join(msgs))
        return data.get("data", {})


def _pod_env_vars(component: str, workers: int, volume_id: str) -> dict[str, str]:
    """Build env vars dict for pod creation."""
    env = {
        "COMPONENT": component,
        "WORKERS": str(workers),
        "SCRATCH_DIR": "/runpod-volume",
        "SELF_TERMINATE_KEY": settings.runpod_api_key,
        "GPU_DOCKER_IMAGE": settings.runpod_gpu_docker_image,
        "NETWORK_VOLUME_ID": volume_id,
    }
    for env_key, attr in _POD_ENV_FROM_SETTINGS.items():
        env[env_key] = getattr(settings, attr, "")
    return env


# ---------------------------------------------------------------------------
# Volume management
# ---------------------------------------------------------------------------

async def find_volume() -> dict | None:
    data = await _graphql(
        "query { myself { networkVolumes { id name size dataCenterId } } }"
    )
    for vol in data.get("myself", {}).get("networkVolumes", []):
        if vol["name"] == settings.runpod_volume_name:
            return vol
    return None


async def get_or_create_volume() -> dict:
    vol = await find_volume()
    if vol:
        return vol
    data = await _graphql(
        """mutation($input: CreateNetworkVolumeInput!) {
            createNetworkVolume(input: $input) { id name size dataCenterId }
        }""",
        {"input": {
            "name": settings.runpod_volume_name,
            "size": VOLUME_SIZE_GB,
            "dataCenterId": settings.runpod_datacenter,
        }},
    )
    return data["createNetworkVolume"]


# ---------------------------------------------------------------------------
# Pod operations
# ---------------------------------------------------------------------------

async def list_all_pods() -> list[dict]:
    data = await _graphql("""
        query {
            myself {
                pods {
                    id name desiredStatus imageName
                    runtime { uptimeInSeconds }
                }
            }
        }
    """)
    return data.get("myself", {}).get("pods", [])


async def list_ego_pods() -> list[dict[str, Any]]:
    """List running ego pods with parsed component names."""
    pods = await list_all_pods()
    result = []
    for p in pods:
        name = p.get("name", "")
        if not name.startswith(POD_NAME_PREFIX):
            continue
        # Parse component from name like "ego-extract-0"
        parts = name.split("-")
        component = parts[1] if len(parts) >= 2 else "unknown"
        uptime_s = 0
        if p.get("runtime") and p["runtime"].get("uptimeInSeconds"):
            uptime_s = int(p["runtime"]["uptimeInSeconds"])
        result.append({
            "id": p["id"],
            "name": name,
            "status": p.get("desiredStatus", "UNKNOWN"),
            "component": component,
            "uptime_s": uptime_s,
            "uptime_m": uptime_s // 60,
        })
    return result


async def _create_gpu_pod(
    name: str,
    volume_id: str,
    component: str,
    workers: int,
    gpu_type: str,
    cloud_type: str,
) -> dict:
    """Create a GPU pod via GraphQL API."""
    image = settings.runpod_gpu_docker_image
    # Use CU128 image for Blackwell GPUs if needed (future-proof)
    env_vars = [{"key": k, "value": v} for k, v in
                _pod_env_vars(component, workers, volume_id).items()]

    data = await _graphql(
        """mutation($input: PodFindAndDeployOnDemandInput!) {
            podFindAndDeployOnDemand(input: $input) {
                id name desiredStatus imageName
            }
        }""",
        {"input": {
            "name": name,
            "imageName": image,
            "gpuTypeId": gpu_type,
            "cloudType": cloud_type,
            "dataCenterId": settings.runpod_datacenter,
            "gpuCount": 1,
            "volumeInGb": 0,
            "containerDiskInGb": 50,
            "networkVolumeId": volume_id,
            "volumeMountPath": "/runpod-volume",
            "env": env_vars,
            "dockerArgs": "",
        }},
    )
    return data["podFindAndDeployOnDemand"]


async def _create_cpu_pod(
    name: str,
    volume_id: str,
    component: str,
    workers: int,
    cloud_type: str,
) -> dict:
    """Create a CPU-only pod via RunPod REST API."""
    if not settings.runpod_api_key:
        raise RunPodError("TELEOP_RUNPOD_API_KEY not configured")

    body = {
        "name": name,
        "imageName": settings.runpod_cpu_docker_image,
        "computeType": "CPU",
        "cpuFlavorIds": CPU_FLAVOR_IDS,
        "cpuFlavorPriority": "availability",
        "vcpuCount": COMPONENT_VCPU_OVERRIDE.get(component, DEFAULT_VCPU_COUNT),
        "containerDiskInGb": 50,
        "volumeInGb": 0,
        "networkVolumeId": volume_id,
        "volumeMountPath": "/runpod-volume",
        "cloudType": cloud_type,
        "env": _pod_env_vars(component, workers, volume_id),
    }

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            RUNPOD_REST_PODS,
            json=body,
            headers={"Authorization": f"Bearer {settings.runpod_api_key}"},
        )
        if not resp.is_success:
            error_msg = resp.text
            try:
                error_msg = resp.json().get("error", resp.text)
            except Exception:
                pass
            raise RunPodError(error_msg)
        return resp.json()


async def launch_pods(
    component: str,
    pod_count: int = 2,
    workers_per_pod: int = 6,
) -> dict[str, Any]:
    """Launch RunPod worker pods for a pipeline component.

    Returns { launched, failed, pods: [...] }.
    """
    if component not in ALL_COMPONENTS:
        raise ValueError(f"Unknown component: {component}. Must be one of {sorted(ALL_COMPONENTS)}")

    vol = await get_or_create_volume()
    volume_id = vol["id"]
    use_cpu = component in CPU_COMPONENTS

    # Check for already-running pods of this component
    existing = await list_ego_pods()
    existing_names = {p["name"] for p in existing}
    existing_component = [p for p in existing if p["component"] == component]

    launched_pods: list[dict] = []
    failed = 0

    # Find the next free index past any existing pods of this component
    next_index = 0
    for p in existing_component:
        parts = p["name"].split("-")
        if len(parts) >= 3 and parts[-1].isdigit():
            next_index = max(next_index, int(parts[-1]) + 1)

    created = 0
    i = next_index
    max_attempts = pod_count + len(existing_names) + 10  # safety bound
    while created < pod_count and i < next_index + max_attempts:
        name = f"{POD_NAME_PREFIX}-{component}-{i}"
        i += 1
        if name in existing_names:
            continue

        pod = None
        if use_cpu:
            for cloud in CLOUD_TYPES:
                try:
                    pod = await _create_cpu_pod(name, volume_id, component, workers_per_pod, cloud)
                    break
                except RunPodError as e:
                    if "no longer any instances" in str(e).lower():
                        continue
                    logger.warning("Failed to create CPU pod %s: %s", name, e)
                    break
        else:
            for cloud in CLOUD_TYPES:
                for gpu in GPU_FALLBACKS:
                    try:
                        pod = await _create_gpu_pod(
                            name, volume_id, component, workers_per_pod, gpu, cloud
                        )
                        break
                    except RunPodError as e:
                        if "no longer any instances" in str(e).lower():
                            continue
                        logger.warning("Failed to create GPU pod %s (%s/%s): %s", name, cloud, gpu, e)
                        break
                if pod is not None:
                    break

        created += 1
        if pod is not None:
            launched_pods.append({
                "id": pod.get("id", "?"),
                "name": name,
                "status": pod.get("desiredStatus", "RUNNING"),
            })
        else:
            failed += 1
            logger.error("Failed to launch pod %s — no instances available", name)

    return {
        "component": component,
        "launched": len(launched_pods),
        "failed": failed,
        "existing": len(existing_component),
        "pods": launched_pods,
    }


async def terminate_pod(pod_id: str) -> None:
    """Terminate a single pod."""
    await _graphql(
        """mutation($input: PodTerminateInput!) { podTerminate(input: $input) }""",
        {"input": {"podId": pod_id}},
    )


async def stop_pods(component: str | None = None) -> int:
    """Terminate ego pods, optionally filtered by component. Returns count terminated."""
    pods = await list_ego_pods()
    if component:
        pods = [p for p in pods if p["component"] == component]

    terminated = 0
    for p in pods:
        if p["id"] == "existing":
            continue
        try:
            await terminate_pod(p["id"])
            terminated += 1
        except Exception as e:
            logger.warning("Failed to terminate pod %s: %s", p["id"], e)
    return terminated
