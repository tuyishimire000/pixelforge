#!/usr/bin/env python3
"""Deploy ego workers to RunPod with network volumes.

Usage (from backend/):
    PYTHONPATH=. python -m services.ego.deploy build --target cpu
    PYTHONPATH=. python -m services.ego.deploy launch --component extract --pods 10
    PYTHONPATH=. python -m services.ego.deploy status
    PYTHONPATH=. python -m services.ego.deploy pods
    PYTHONPATH=. python -m services.ego.deploy stop
    PYTHONPATH=. python -m services.ego.deploy cleanup
    PYTHONPATH=. python -m services.ego.deploy teardown
"""

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import requests

from core.infrastructure.config import settings

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

# Monorepo root: teleop-manager/
REPO_ROOT = Path(__file__).resolve().parents[3]

RUNPOD_API = "https://api.runpod.io/graphql"
RUNPOD_REST_API = "https://rest.runpod.io/v1/pods"
RUNPOD_API_KEY = settings.runpod_api_key

# v2 image names — coexist with old local-ego images (ego-worker, ego-worker-gpu)
DOCKER_IMAGE_CPU = "docker.io/verletrobotics/ego-worker-v2:latest"
DOCKER_IMAGE_GPU_TAG = "20260318-monorepo"
DOCKER_IMAGE_GPU_CU128_TAG = "20260318-monorepo"
DOCKER_IMAGE_GPU = f"docker.io/verletrobotics/ego-worker-gpu-v2:{DOCKER_IMAGE_GPU_TAG}"
DOCKER_IMAGE_GPU_CU128 = f"docker.io/verletrobotics/ego-worker-gpu-v2-cu128:{DOCKER_IMAGE_GPU_CU128_TAG}"

BLACKWELL_GPUS = {"NVIDIA GeForce RTX 5090", "NVIDIA GeForce RTX 5080", "NVIDIA GeForce RTX 5070 Ti", "NVIDIA GeForce RTX 5070"}
VOLUME_NAME = "enchanting_amethyst_rook"
VOLUME_SIZE_GB = 2000
DATACENTER = "EU-RO-1"
DEFAULT_WORKERS_PER_POD = 6
DEFAULT_POD_COUNT = 2
POD_NAME_PREFIX = "ego-v2"

CPU_COMPONENTS = {"extract", "crop", "rrd"}
CPU_FLAVOR_IDS = ["cpu3c", "cpu5c", "cpu3g", "cpu5g"]
DEFAULT_VCPU_COUNT = 4

DEFAULT_GPU_TYPE = "NVIDIA GeForce RTX 4090"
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

POD_ENV_KEYS = [
    "TELEOP_DATABASE_URL",
    "R2_ENDPOINT",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "TELEOP_R2_EGO_BUCKET_NAME",
    "TELEOP_R2_EGO_OUTPUT_BUCKET_NAME",
]


# ---------------------------------------------------------------------------
# RunPod GraphQL helpers
# ---------------------------------------------------------------------------

class RunPodError(Exception):
    pass


def graphql(query: str, variables: dict | None = None) -> dict:
    if not RUNPOD_API_KEY:
        print("ERROR: TELEOP_RUNPOD_API_KEY not set")
        sys.exit(1)
    resp = requests.post(
        RUNPOD_API,
        json={"query": query, "variables": variables or {}},
        headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if "errors" in data:
        msgs = [err.get("message", str(err)) for err in data["errors"]]
        raise RunPodError("; ".join(msgs))
    return data.get("data", {})


# ---------------------------------------------------------------------------
# Network Volume
# ---------------------------------------------------------------------------

def list_volumes() -> list[dict]:
    data = graphql("query { myself { networkVolumes { id name size dataCenterId } } }")
    return data.get("myself", {}).get("networkVolumes", [])


def find_volume(name: str = VOLUME_NAME) -> dict | None:
    for vol in list_volumes():
        if vol["name"] == name:
            return vol
    return None


def create_volume(name: str = VOLUME_NAME, size_gb: int = VOLUME_SIZE_GB,
                  datacenter: str = DATACENTER) -> dict:
    data = graphql("""
        mutation($input: CreateNetworkVolumeInput!) {
            createNetworkVolume(input: $input) { id name size dataCenterId }
        }
    """, {"input": {"name": name, "size": size_gb, "dataCenterId": datacenter}})
    return data["createNetworkVolume"]


def delete_volume(volume_id: str):
    graphql("""
        mutation($input: DeleteNetworkVolumeInput!) {
            deleteNetworkVolume(input: $input)
        }
    """, {"input": {"id": volume_id}})


def get_or_create_volume() -> dict:
    vol = find_volume()
    if vol:
        print(f"  Using existing volume: {vol['name']} ({vol['size']}GB) in {vol['dataCenterId']}")
        return vol
    print(f"  Creating network volume: {VOLUME_NAME} ({VOLUME_SIZE_GB}GB) in {DATACENTER}...")
    try:
        vol = create_volume()
    except RunPodError as e:
        print(f"  ERROR creating volume: {e}")
        sys.exit(1)
    print(f"  Created volume: {vol['id']}")
    return vol


# ---------------------------------------------------------------------------
# Pods
# ---------------------------------------------------------------------------

def list_pods() -> list[dict]:
    data = graphql("""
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


def list_ego_pods() -> list[dict]:
    return [p for p in list_pods() if p.get("name", "").startswith(POD_NAME_PREFIX)]


def _pod_env_vars() -> dict[str, str]:
    env = {}
    for key in POD_ENV_KEYS:
        val = os.environ.get(key, "")
        if not val:
            print(f"  WARNING: {key} not set in environment")
        env[key] = val
    return env


GPU_COMPONENTS = {"hamer"}


def create_gpu_pod(name: str, volume_id: str, component: str, workers: int,
                   gpu_type: str = DEFAULT_GPU_TYPE,
                   cloud_type: str = "SECURE") -> dict:
    if component in GPU_COMPONENTS and gpu_type in BLACKWELL_GPUS:
        image = DOCKER_IMAGE_GPU_CU128
    elif component in GPU_COMPONENTS:
        image = DOCKER_IMAGE_GPU
    else:
        image = DOCKER_IMAGE_CPU
    env_vars = [
        {"key": "COMPONENT", "value": component},
        {"key": "WORKERS", "value": str(workers)},
        {"key": "SCRATCH_DIR", "value": "/runpod-volume"},
        {"key": "SELF_TERMINATE_KEY", "value": RUNPOD_API_KEY},
        {"key": "GPU_DOCKER_IMAGE", "value": DOCKER_IMAGE_GPU},
        {"key": "NETWORK_VOLUME_ID", "value": volume_id},
    ]
    for k, v in _pod_env_vars().items():
        env_vars.append({"key": k, "value": v})

    data = graphql("""
        mutation($input: PodFindAndDeployOnDemandInput!) {
            podFindAndDeployOnDemand(input: $input) {
                id name desiredStatus imageName
            }
        }
    """, {"input": {
        "name": name,
        "imageName": image,
        "gpuTypeId": gpu_type,
        "cloudType": cloud_type,
        "gpuCount": 1,
        "volumeInGb": 0,
        "containerDiskInGb": 50,
        "networkVolumeId": volume_id,
        "volumeMountPath": "/runpod-volume",
        "env": env_vars,
        "dockerArgs": "",
    }})
    return data["podFindAndDeployOnDemand"]


def create_cpu_pod(name: str, volume_id: str, component: str, workers: int,
                   vcpu_count: int = DEFAULT_VCPU_COUNT,
                   cloud_type: str = "SECURE",
                   container_disk_gb: int = 50) -> dict:
    if not RUNPOD_API_KEY:
        print("ERROR: TELEOP_RUNPOD_API_KEY not set")
        sys.exit(1)

    env = {
        "COMPONENT": component,
        "WORKERS": str(workers),
        "SCRATCH_DIR": "/runpod-volume",
        "SELF_TERMINATE_KEY": RUNPOD_API_KEY,
        "GPU_DOCKER_IMAGE": DOCKER_IMAGE_GPU,
        "NETWORK_VOLUME_ID": volume_id,
        **_pod_env_vars(),
    }

    body = {
        "name": name,
        "imageName": DOCKER_IMAGE_CPU,
        "computeType": "CPU",
        "cpuFlavorIds": CPU_FLAVOR_IDS,
        "cpuFlavorPriority": "availability",
        "vcpuCount": vcpu_count,
        "containerDiskInGb": container_disk_gb,
        "volumeInGb": 0,
        "networkVolumeId": volume_id,
        "volumeMountPath": "/runpod-volume",
        "cloudType": cloud_type,
        "env": env,
    }

    resp = requests.post(
        RUNPOD_REST_API,
        json=body,
        headers={"Authorization": f"Bearer {RUNPOD_API_KEY}"},
        timeout=30,
    )
    if not resp.ok:
        error_msg = resp.text
        try:
            error_msg = resp.json().get("error", resp.text)
        except Exception:
            pass
        raise RunPodError(error_msg)
    return resp.json()


def stop_pod(pod_id: str):
    graphql("""
        mutation($input: PodStopInput!) { podStop(input: $input) { id desiredStatus } }
    """, {"input": {"podId": pod_id}})


def terminate_pod(pod_id: str):
    graphql("""
        mutation($input: PodTerminateInput!) { podTerminate(input: $input) }
    """, {"input": {"podId": pod_id}})


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_build(args):
    target = getattr(args, "target", "all")

    if target in ("all", "cpu"):
        print(f"Building {DOCKER_IMAGE_CPU}...")
        subprocess.run(
            ["docker", "build", "-f", "deploy/ego/Dockerfile.cpu", "-t", DOCKER_IMAGE_CPU, "."],
            cwd=str(REPO_ROOT), check=True,
        )
        print(f"\nPushing {DOCKER_IMAGE_CPU}...")
        subprocess.run(["docker", "push", DOCKER_IMAGE_CPU], check=True)

    if target == "gpu-base":
        base_tag = "docker.io/verletrobotics/ego-worker-gpu-base-v2:cuda118"
        print(f"\nBuilding {base_tag} (this takes a while)...")
        subprocess.run(
            ["docker", "build", "-f", "deploy/ego/Dockerfile.gpu-base", "-t", base_tag, "."],
            cwd=str(REPO_ROOT), check=True,
        )
        print(f"\nPushing {base_tag}...")
        subprocess.run(["docker", "push", base_tag], check=True)

    if target in ("all", "gpu"):
        print(f"\nBuilding {DOCKER_IMAGE_GPU}...")
        subprocess.run(
            ["docker", "build", "-f", "deploy/ego/Dockerfile.gpu", "-t", DOCKER_IMAGE_GPU, "."],
            cwd=str(REPO_ROOT), check=True,
        )
        print(f"\nPushing {DOCKER_IMAGE_GPU}...")
        subprocess.run(["docker", "push", DOCKER_IMAGE_GPU], check=True)

    print("\nDone.")


def cmd_launch(args):
    component = args.component
    pod_count = args.pods
    workers = args.workers
    use_cpu = component in CPU_COMPONENTS and not args.force_gpu

    mode = "CPU" if use_cpu else "GPU"
    print(f"Launching {pod_count} {component} pods ({workers} workers each) [{mode}]...")
    print(f"  Total parallel workers: {pod_count * workers}")
    print()

    vol = get_or_create_volume()
    volume_id = vol["id"]
    print()

    max_retries = 5
    retry_delay = 30

    for attempt in range(max_retries):
        launched = 0
        failed = 0

        for i in range(pod_count):
            name = f"{POD_NAME_PREFIX}-{component}-{i}"
            if any(p["name"] == name for p in list_ego_pods()):
                launched += 1
                continue

            print(f"  Launching {name}...", end=" ", flush=True)
            pod = None

            if use_cpu:
                for cloud in CLOUD_TYPES:
                    try:
                        pod = create_cpu_pod(name, volume_id, component, workers,
                                             args.vcpus, cloud)
                        pod_id = pod.get("id", "?")
                        flavor = pod.get("cpuFlavorId", "?")
                        print(f"OK (CPU {flavor}, {args.vcpus} vCPUs, {cloud}, id: {pod_id})")
                        launched += 1
                        break
                    except RunPodError as e:
                        if "no longer any instances" in str(e).lower():
                            continue
                        print(f"FAILED: {e}")
                        break
            else:
                gpu_types = [args.gpu_type] if args.gpu_type != DEFAULT_GPU_TYPE else GPU_FALLBACKS
                for cloud in CLOUD_TYPES:
                    for gpu in gpu_types:
                        try:
                            pod = create_gpu_pod(name, volume_id, component, workers, gpu, cloud)
                            print(f"OK ({cloud}/{gpu}, id: {pod['id']})")
                            launched += 1
                            break
                        except RunPodError as e:
                            if "no longer any instances" in str(e).lower():
                                continue
                            print(f"FAILED: {e}")
                            break
                    if pod is not None:
                        break

            if pod is None:
                print("FAILED: no instances available")
                failed += 1

        if failed == 0 or launched >= pod_count:
            break

        remaining = pod_count - launched
        if attempt < max_retries - 1:
            print(f"\n  {launched}/{pod_count} launched, retrying {remaining} in {retry_delay}s... "
                  f"(attempt {attempt + 2}/{max_retries})")
            time.sleep(retry_delay)

    print(f"\nLaunched {launched}/{pod_count} pods.")


def cmd_status(args):
    from services.ego.workers.base import get_sync_session
    from core.domains.ego_segment.model import EgoSegment
    from sqlalchemy import func, select

    with get_sync_session() as session:
        # Episode status counts
        result = session.execute(
            select(
                __import__('core.domains.ego_episode.model', fromlist=['EgoEpisode']).EgoEpisode.status,
                func.count()
            ).group_by(
                __import__('core.domains.ego_episode.model', fromlist=['EgoEpisode']).EgoEpisode.status
            )
        )
        ep_summary = dict(result.all())

        result = session.execute(
            select(EgoSegment.status, func.count()).group_by(EgoSegment.status)
        )
        seg_summary = dict(result.all())

    print("=== Pipeline Status ===\n")
    print("Episodes:")
    total = sum(ep_summary.values())
    for status in sorted(ep_summary.keys()):
        count = ep_summary[status]
        pct = count / total * 100 if total else 0
        print(f"  {status:15s} {count:6d}  ({pct:.1f}%)")
    print(f"  {'total':15s} {total:6d}")

    print("\nSegments:")
    seg_total = sum(seg_summary.values())
    for status in sorted(seg_summary.keys()):
        count = seg_summary[status]
        print(f"  {status:15s} {count:6d}")
    if seg_total:
        print(f"  {'total':15s} {seg_total:6d}")


def cmd_pods(args):
    pods = list_ego_pods()
    if not pods:
        print("No ego pods running.")
        return
    print(f"{'Name':<25s} {'Status':<12s} {'ID':<28s} {'Uptime':>10s}")
    print("-" * 78)
    for p in pods:
        uptime = ""
        rt = p.get("runtime")
        if rt and rt.get("uptimeInSeconds"):
            mins = int(rt["uptimeInSeconds"]) // 60
            uptime = f"{mins}m"
        print(f"{p['name']:<25s} {p.get('desiredStatus', '?'):<12s} {p['id']:<28s} {uptime:>10s}")


def cmd_stop(args):
    pods = list_ego_pods()
    if not pods:
        print("No ego pods to stop.")
        return
    print(f"Terminating {len(pods)} pods...")
    for p in pods:
        print(f"  Terminating {p['name']} ({p['id']})...", end=" ", flush=True)
        try:
            terminate_pod(p["id"])
            print("OK")
        except Exception as e:
            print(f"FAILED: {e}")
    print("Done.")


def cmd_cleanup(args):
    vol = find_volume()
    if not vol:
        print("No network volume found.")
        return
    name = f"{POD_NAME_PREFIX}-cleanup-0"
    for p in list_ego_pods():
        if p["name"] == name:
            print(f"  Terminating previous cleanup pod ({p['id']})...")
            terminate_pod(p["id"])
    print(f"Launching cleanup pod on volume {vol['name']}...")
    for cloud in CLOUD_TYPES:
        try:
            pod = create_cpu_pod(name, vol["id"], "cleanup", workers=1,
                                 vcpu_count=2, cloud_type=cloud, container_disk_gb=10)
            pod_id = pod.get("id", "?")
            print(f"  Launched: {name} (id: {pod_id})")
            return
        except RunPodError as e:
            if "no longer any instances" in str(e).lower():
                continue
            print(f"  FAILED: {e}")
            return
    print("  No CPU instances available.")


def cmd_teardown(args):
    cmd_stop(args)
    print()
    vol = find_volume()
    if vol:
        if not args.yes:
            resp = input(f"Delete network volume '{vol['name']}' ({vol['size']}GB)? [y/N] ")
            if resp.lower() != "y":
                print("Skipped volume deletion.")
                return
        print(f"Deleting volume {vol['name']}...", end=" ", flush=True)
        delete_volume(vol["id"])
        print("OK")
    else:
        print("No network volume found.")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Deploy ego workers to RunPod")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="Build and push Docker images")
    build.add_argument("--target", choices=["all", "cpu", "gpu", "gpu-base"], default="all")

    launch = sub.add_parser("launch", help="Launch worker pods")
    launch.add_argument("--component", required=True,
                        choices=["extract", "intervals", "crop", "hamer", "rrd"])
    launch.add_argument("--pods", type=int, default=DEFAULT_POD_COUNT)
    launch.add_argument("--workers", type=int, default=DEFAULT_WORKERS_PER_POD)
    launch.add_argument("--gpu-type", default=DEFAULT_GPU_TYPE)
    launch.add_argument("--vcpus", type=int, default=DEFAULT_VCPU_COUNT)
    launch.add_argument("--force-gpu", action="store_true")

    sub.add_parser("status", help="Show pipeline progress from DB")
    sub.add_parser("pods", help="List running ego pods")
    sub.add_parser("stop", help="Terminate all ego pods")
    sub.add_parser("cleanup", help="Launch a one-off pod to purge cached files")

    td = sub.add_parser("teardown", help="Stop pods + delete network volume")
    td.add_argument("-y", "--yes", action="store_true")

    args = parser.parse_args()

    commands = {
        "build": cmd_build,
        "launch": cmd_launch,
        "status": cmd_status,
        "pods": cmd_pods,
        "stop": cmd_stop,
        "cleanup": cmd_cleanup,
        "teardown": cmd_teardown,
    }
    commands[args.command](args)


if __name__ == "__main__":
    main()
