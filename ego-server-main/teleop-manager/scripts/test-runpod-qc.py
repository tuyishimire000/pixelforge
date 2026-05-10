#!/usr/bin/env python3
"""Test RunPod CPU serverless QC (intervals stage) end-to-end.

Dispatches a real job to your RunPod CPU endpoint, polls until complete,
and reports the intervals/QC output.

Requires:
  - TELEOP_RUNPOD_API_KEY
  - TELEOP_RUNPOD_CPU_ENDPOINT_ID
  - R2 + proxy credentials (for input_url)
  - An episode ID from backfill (or use first available)

Run from teleop-manager root:
  cd backend && PYTHONPATH=. uv run python ../scripts/test-runpod-qc.py [episode_id]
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


async def run(episode_id: str | None) -> None:
    import httpx

    from core.infrastructure.config import settings
    from core.infrastructure.database import async_session_factory
    from core.infrastructure.runpod import build_r2_proxy_url
    from core.repository import EgoEpisodeRepo, EgoDatasetRepo
    from services.ego.storage import get_ego_dataset_r2_bucket

    if not settings.runpod_api_key or not settings.runpod_cpu_endpoint_id:
        print(
            "[FAIL] TELEOP_RUNPOD_API_KEY and TELEOP_RUNPOD_CPU_ENDPOINT_ID required. "
            "Set them in root .env"
        )
        sys.exit(1)

    async with async_session_factory() as db:
        if episode_id:
            episode = await EgoEpisodeRepo.get(db, episode_id)
        else:
            from sqlalchemy import select
            from core.domains.ego_episode.model import EgoEpisode

            result = await db.execute(
                select(EgoEpisode)
                .where(EgoEpisode.s3_key.isnot(None))
                .order_by(EgoEpisode.duration_s.desc())
                .limit(1)
            )
            episode = result.scalar_one_or_none()

        if not episode or not episode.s3_key:
            print("[FAIL] No episode with s3_key found. Run backfill-ego-from-r2.py first.")
            sys.exit(1)

        bucket = await get_ego_dataset_r2_bucket(db, episode.dataset_id)
        input_url = build_r2_proxy_url(episode.s3_key, bucket=bucket)
        # RunPod runs in the cloud — r2-proxy.verlet.co often doesn't resolve there.
        # Use workers.dev if base contains verlet.co (override via TELEOP_R2_PROXY_BASE_URL in .env).
        if input_url and "r2-proxy.verlet.co" in input_url:
            input_url = input_url.replace(
                "https://r2-proxy.verlet.co",
                "https://r2-proxy.verletrobotics.workers.dev",
            )
        if not input_url:
            from core.infrastructure.r2 import R2Client

            r2 = R2Client()
            input_url = await r2.presigned_get(episode.s3_key, expires_in=7200, bucket=bucket)

    job_id = f"test-qc-{int(time.time())}"
    payload = {
        "job_id": job_id,
        "stage": "intervals",
        "input_url": input_url,
        "input_key": episode.s3_key,
        "output_prefix": f"processing/{job_id}/",
        "r2_endpoint": settings.r2_endpoint_url,
        "r2_access_key_id": settings.r2_access_key_id,
        "r2_secret_access_key": settings.r2_secret_access_key,
        "r2_bucket": bucket,
        "config": {},
    }

    print(f"Episode: {episode.id} — {episode.s3_key}")
    print(f"Duration: {episode.duration_s:.1f}s, Frames: {episode.frame_count}")
    print(f"Input URL: {input_url[:80]}...")
    print()

    url = f"https://api.runpod.ai/v2/{settings.runpod_cpu_endpoint_id}/run"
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

    # Poll for completion
    status_url = f"https://api.runpod.ai/v2/{settings.runpod_cpu_endpoint_id}/status/{runpod_id}"
    for i in range(60):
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
            print("=== RunPod QC completed ===")
            print(json.dumps(output, indent=2))
            meta = output.get("metadata", {})
            interval_count = meta.get("interval_count", 0)
            proposal_count = meta.get("proposal_count", 0)
            hand_sample_count = meta.get("hand_sample_count", 0)
            print()
            print(
                f"Intervals: {interval_count}, Proposals: {proposal_count}, "
                f"Hand samples: {hand_sample_count}"
            )
            return

        if s in ("FAILED", "CANCELLED", "TIMED_OUT"):
            err = out.get("error", out.get("output", {}).get("error", "Unknown"))
            print(f"[FAIL] RunPod job {s}: {err}")
            sys.exit(1)

    print("[FAIL] Timed out waiting for RunPod job")
    sys.exit(1)


def main():
    ep_id = sys.argv[1] if len(sys.argv) > 1 else None
    asyncio.run(run(ep_id))


if __name__ == "__main__":
    main()
