#!/usr/bin/env python3
"""Test RunPod GPU serverless HaMeR (hand tracking) end-to-end.

Dispatches a real job to your RunPod GPU endpoint, polls until complete,
and reports the hands.npz output key and metadata.

Requires:
  - TELEOP_RUNPOD_API_KEY
  - TELEOP_RUNPOD_GPU_ENDPOINT_ID
  - R2 + proxy credentials (for input_url)
  - An episode ID from backfill (or use first available)

Run from teleop-manager root:
  cd backend && PYTHONPATH=. uv run python ../scripts/test-runpod-hamer.py [episode_id]
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

# Load .env from project root
_env_path = ROOT / ".env"
if _env_path.exists():
    for line in _env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            val = val.strip().strip("'\"")
            os.environ.setdefault(key, val)


async def run(episode_id: str | None, preset: str = "fast", short: bool = False) -> None:
    import httpx

    from core.infrastructure.config import settings
    from core.infrastructure.database import async_session_factory
    from core.infrastructure.runpod import build_r2_proxy_url
    from core.repository import EgoEpisodeRepo
    from services.ego.storage import get_ego_dataset_r2_bucket

    if not settings.runpod_api_key or not settings.runpod_gpu_endpoint_id:
        print(
            "[FAIL] TELEOP_RUNPOD_API_KEY and TELEOP_RUNPOD_GPU_ENDPOINT_ID required. "
            "Set them in root .env"
        )
        sys.exit(1)

    async with async_session_factory() as db:
        if episode_id:
            episode = await EgoEpisodeRepo.get(db, episode_id)
        else:
            from sqlalchemy import select
            from core.domains.ego_episode.model import EgoEpisode

            order = (
                EgoEpisode.duration_s.asc() if short else EgoEpisode.duration_s.desc()
            )
            result = await db.execute(
                select(EgoEpisode)
                .where(EgoEpisode.s3_key.isnot(None))
                .order_by(order)
                .limit(1)
            )
            episode = result.scalar_one_or_none()

        if not episode or not episode.s3_key:
            print("[FAIL] No episode with s3_key found. Run backfill-ego-from-r2.py first.")
            sys.exit(1)

        bucket = await get_ego_dataset_r2_bucket(db, episode.dataset_id)
        input_url = build_r2_proxy_url(episode.s3_key, bucket=bucket)
        # RunPod runs in the cloud — r2-proxy.verlet.co often doesn't resolve there.
        if input_url and "r2-proxy.verlet.co" in input_url:
            input_url = input_url.replace(
                "https://r2-proxy.verlet.co",
                "https://r2-proxy.verletrobotics.workers.dev",
            )
        if not input_url:
            from core.infrastructure.r2 import R2Client

            r2 = R2Client()
            input_url = await r2.presigned_get(episode.s3_key, expires_in=7200, bucket=bucket)

    job_id = f"test-hamer-{int(time.time())}"
    payload = {
        "job_id": job_id,
        "stage": "hand_tracking",
        "input_url": input_url,
        "input_key": episode.s3_key,
        "output_prefix": f"processing/{job_id}/",
        "r2_endpoint": settings.r2_endpoint_url,
        "r2_access_key_id": settings.r2_access_key_id,
        "r2_secret_access_key": settings.r2_secret_access_key,
        "r2_bucket": bucket,
        "config": {"preset": preset},
    }

    print(f"Episode: {episode.id} — {episode.s3_key}")
    print(f"Duration: {episode.duration_s:.1f}s, Frames: {episode.frame_count}")
    print(f"Preset: {preset} (fast=10fps, balanced=15fps, quality=30fps)")
    print(f"Input URL: {input_url[:80]}...")
    print()

    url = f"https://api.runpod.ai/v2/{settings.runpod_gpu_endpoint_id}/run"
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            url,
            json={"input": payload},
            headers={"Authorization": f"Bearer {settings.runpod_api_key}"},
        )
    resp.raise_for_status()
    data = resp.json()
    runpod_id = data.get("id", "")
    status = data.get("status", "")
    print(f"[OK] Job dispatched: RunPod id={runpod_id} status={status}")

    # Poll for completion (HaMeR can take 5–15+ minutes on long videos)
    status_url = f"https://api.runpod.ai/v2/{settings.runpod_gpu_endpoint_id}/status/{runpod_id}"
    for i in range(120):
        await asyncio.sleep(5)
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(
                status_url,
                headers={"Authorization": f"Bearer {settings.runpod_api_key}"},
            )
        r.raise_for_status()
        out = r.json()
        s = out.get("status", "")
        print(f"  Poll {i+1}: status={s}")

        if s == "COMPLETED":
            output = out.get("output", {})
            print()
            print("=== RunPod HaMeR completed ===")
            print(json.dumps(output, indent=2))
            meta = output.get("metadata", {})
            output_key = meta.get("output_key", output.get("output_key", ""))
            size_bytes = meta.get("size_bytes", 0)
            frame_count = meta.get("frame_count", 0)
            fps = meta.get("fps", "?")
            detect_every = meta.get("detect_every", "?")
            print()
            print(f"Output key: {output_key}")
            print(f"Size: {size_bytes:,} bytes, Frames: {frame_count}, fps={fps}, detect_every={detect_every}")
            return

        if s in ("FAILED", "CANCELLED", "TIMED_OUT"):
            err = out.get("error", out.get("output", {}).get("error", "Unknown"))
            print(f"[FAIL] RunPod job {s}: {err}")
            sys.exit(1)

    print("[FAIL] Timed out waiting for RunPod job")
    sys.exit(1)


def main():
    args = [a for a in sys.argv[1:] if a != "--short"]
    short = "--short" in sys.argv[1:]
    presets = {"fast", "balanced", "quality"}
    ep_id = next((a for a in args if a not in presets), None)
    preset = next((a for a in args if a in presets), "fast")
    asyncio.run(run(ep_id, preset, short))


if __name__ == "__main__":
    main()
