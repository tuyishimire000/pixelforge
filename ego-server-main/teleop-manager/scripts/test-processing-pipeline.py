#!/usr/bin/env python3
"""Test the R2 proxy and processing pipeline end-to-end.

Run from teleop-manager root. Use backend venv for DB commands:
  cd backend && uv run python ../scripts/test-processing-pipeline.py <cmd> [args]

Commands:
  proxy <object_key> [--bucket ego]  — Test R2 proxy (use --bucket ego for ego bucket keys)
  episodes [-n N]      — List ego episodes with s3_key for pipeline test
  pipeline <episode_id> — Create processing job (requires Redis + arq worker)
  webhook <job_id>     — Simulate RunPod completion callback (needs deployed API)
  all [episode_id]    — Run full test sequence: episodes -> proxy -> pipeline -> webhook
"""

from __future__ import annotations

import argparse
import base64
import hmac
import hashlib
import json
import os
import sys
import time
from pathlib import Path

# Add backend to path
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


def sign_token(object_key: str, expires: int, secret: str, bucket: str | None = None) -> str:
    """Generate HMAC-SHA256 token for R2 proxy.

    For ego bucket keys (no ego/ prefix), pass bucket='ego' to match backend signing.
    """
    message = f"{bucket}:{object_key}:{expires}" if bucket else f"{object_key}:{expires}"
    sig = hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).rstrip(b"=").decode()


def test_proxy(
    object_key: str, base_url: str, secret: str, bucket: str | None = None
) -> bool:
    """Test the R2 proxy by fetching an object (or header).

    For ego bucket keys (e.g. DavidJenga/2026/03/10/foo.egorec), use --bucket ego.
    """
    expires = int(time.time()) + 3600
    token = sign_token(object_key, expires, secret, bucket=bucket)
    params = f"token={token}&expires={expires}"
    if bucket:
        params += f"&bucket={bucket}"
    url = f"{base_url.rstrip('/')}/{object_key}?{params}"

    try:
        import httpx

        with httpx.Client(timeout=30) as client:
            resp = client.get(
                url,
                headers={"User-Agent": "Teleop-Manager-Test/1.0", "Range": "bytes=0-471"},
            )
        if resp.status_code == 200:
            print(f"[OK] R2 proxy: got {len(resp.content)} bytes (status {resp.status_code})")
            return True
        if resp.status_code == 404:
            print(f"[OK] R2 proxy: auth passed, object not found (404)")
            return True
        print(f"[FAIL] R2 proxy: {resp.status_code} — {resp.text[:200]}")
        return False
    except Exception as e:
        print(f"[FAIL] R2 proxy: {e}")
        return False


async def test_pipeline_create(episode_id: str) -> str | None:
    """Create a processing job and return job_id."""
    from sqlalchemy import select

    from core.domains.ego_episode.model import EgoEpisode
    from core.infrastructure.database import async_session_factory
    from services.ego.processing import create_processing_job

    async with async_session_factory() as db:
        result = await db.execute(select(EgoEpisode).where(EgoEpisode.id == episode_id))
        episode = result.scalar_one_or_none()
        if not episode:
            print(f"[FAIL] Episode {episode_id} not found")
            return None
        if not episode.s3_key:
            print(f"[FAIL] Episode {episode_id} has no s3_key")
            return None

        print(f"[OK] Episode found: s3_key={episode.s3_key}")
        job = await create_processing_job(db, episode_id, "intervals", {})
        print(f"[OK] Created job {job.id} (status={job.status})")
        return str(job.id)


async def test_webhook(job_id: str) -> bool:
    """Simulate RunPod webhook callback."""
    import httpx

    api_url = os.environ.get("TELEOP_APP_URL", "https://api.verlet.co").rstrip("/")
    worker_secret = os.environ.get("WORKER_API_SECRET", "")
    if not worker_secret:
        print("[FAIL] WORKER_API_SECRET not set")
        return False

    payload = {
        "status": "COMPLETED",
        "output": {
            "job_id": job_id,
            "output_key": f"processing/{job_id}/intervals.json",
            "metadata": {"interval_count": 5, "test": True},
        },
    }
    url = f"{api_url}/api/v1/ego/internal/processing-callback"
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(
            url,
            json=payload,
            headers={"X-Worker-Secret": worker_secret, "Content-Type": "application/json"},
        )
    if resp.status_code == 200:
        print(f"[OK] Webhook accepted for job {job_id}")
        return True
    print(f"[FAIL] Webhook: {resp.status_code} {resp.text}")
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    proxy_p = sub.add_parser("proxy", help="Test R2 proxy with an object key")
    proxy_p.add_argument("object_key", help="R2 object key (e.g. DavidJenga/2026/03/10/foo.egorec)")
    proxy_p.add_argument(
        "--bucket",
        choices=["ego", "teleop"],
        default=None,
        help="Bucket alias for routing (use 'ego' for keys like DavidJenga/... in ego-data-verlet)",
    )

    pipeline_p = sub.add_parser("pipeline", help="Create processing job for an episode")
    pipeline_p.add_argument("episode_id", help="Ego episode ID")

    webhook_p = sub.add_parser("webhook", help="Simulate RunPod webhook callback")
    webhook_p.add_argument("job_id", help="Processing job ID")

    list_p = sub.add_parser("episodes", help="List ego episodes with s3_key (for pipeline test)")
    list_p.add_argument("-n", type=int, default=5, help="Max episodes to show")

    all_p = sub.add_parser("all", help="Run full test sequence: episodes, proxy, pipeline, webhook")
    all_p.add_argument(
        "episode_id",
        nargs="?",
        default=None,
        help="Episode ID to use (default: first from episodes list)",
    )

    args = parser.parse_args()

    base_url = os.environ.get("TELEOP_R2_PROXY_BASE_URL", "https://r2-proxy.verletrobotics.workers.dev")
    secret = os.environ.get("TELEOP_R2_PROXY_HMAC_SECRET", "")

    if args.cmd == "proxy":
        if not secret:
            print("[FAIL] TELEOP_R2_PROXY_HMAC_SECRET not set")
            sys.exit(1)
        ok = test_proxy(args.object_key, base_url, secret, bucket=args.bucket)
        sys.exit(0 if ok else 1)

    if args.cmd == "pipeline":
        import asyncio
        job_id = asyncio.run(test_pipeline_create(args.episode_id))
        sys.exit(0 if job_id else 1)

    if args.cmd == "webhook":
        import asyncio
        ok = asyncio.run(test_webhook(args.job_id))
        sys.exit(0 if ok else 1)

    if args.cmd == "episodes":
        import asyncio
        asyncio.run(list_episodes(args.n))

    if args.cmd == "all":
        import asyncio
        asyncio.run(run_all_tests(args.episode_id))


async def run_all_tests(episode_id: str | None) -> None:
    """Run full test sequence: list episodes -> proxy -> pipeline -> webhook."""
    from sqlalchemy import select

    from core.domains.ego_episode.model import EgoEpisode
    from core.infrastructure.database import async_session_factory
    from core.repository import EgoEpisodeRepo

    print("=== 1. List episodes ===\n")
    async with async_session_factory() as db:
        if episode_id:
            episode = await EgoEpisodeRepo.get(db, episode_id)
            if not episode or not episode.s3_key:
                print(f"[FAIL] Episode {episode_id} not found or has no s3_key")
                sys.exit(1)
            ep_id = str(episode.id)
            s3_key = episode.s3_key
        else:
            result = await db.execute(
                select(EgoEpisode.id, EgoEpisode.s3_key)
                .where(EgoEpisode.s3_key.isnot(None))
                .order_by(EgoEpisode.created_at.desc())
                .limit(1)
            )
            row = result.first()
            if not row:
                print("[FAIL] No ego episodes with s3_key. Run backfill-ego-from-r2.py first.")
                sys.exit(1)
            ep_id, s3_key = str(row[0]), row[1] or ""
    print(f"  Using episode {ep_id}: {s3_key[:60]}...")

    print("\n=== 2. R2 proxy (ego bucket) ===\n")
    base_url = os.environ.get("TELEOP_R2_PROXY_BASE_URL", "https://r2-proxy.verletrobotics.workers.dev")
    secret = os.environ.get("TELEOP_R2_PROXY_HMAC_SECRET", "")
    if not secret:
        print("[FAIL] TELEOP_R2_PROXY_HMAC_SECRET not set")
        sys.exit(1)
    if not test_proxy(s3_key, base_url, secret, bucket="ego"):
        print("[FAIL] R2 proxy test failed")
        sys.exit(1)

    print("\n=== 3. Create processing job ===\n")
    job_id = await test_pipeline_create(ep_id)
    if not job_id:
        print("[FAIL] Pipeline job creation failed (Redis running? arq worker?)")
        sys.exit(1)

    print("\n=== 4. Simulate webhook callback ===\n")
    if not await test_webhook(job_id):
        print("[WARN] Webhook failed (TELEOP_APP_URL + WORKER_API_SECRET must match deployed API)")
        sys.exit(1)

    print("\n=== All tests passed ===\n")


async def list_episodes(limit: int) -> None:
    """List ego episodes that have s3_key, for use with pipeline test."""
    from sqlalchemy import select
    from core.infrastructure.database import async_session_factory
    from core.domains.ego_episode.model import EgoEpisode

    async with async_session_factory() as db:
        result = await db.execute(
            select(EgoEpisode.id, EgoEpisode.s3_key)
            .where(EgoEpisode.s3_key.isnot(None))
            .order_by(EgoEpisode.created_at.desc())
            .limit(limit)
        )
        episodes = result.all()
    if not episodes:
        print("No ego episodes with s3_key found. Upload some ego data first.")
        return
    print(f"Ego episodes with s3_key (use one for: python ... pipeline <id>):\n")
    for row in episodes:
        ep_id, s3_key = row
        sk = s3_key or ""
        print(f"  {ep_id}  {sk[:70]}{'...' if len(sk) > 70 else ''}")


if __name__ == "__main__":
    main()
