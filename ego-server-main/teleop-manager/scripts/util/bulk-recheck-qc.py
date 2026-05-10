#!/usr/bin/env python3
"""Bulk recheck QC results that failed with a specific error.

Uses the API only — no direct DB access needed.

Usage:
    # Dry run (default) — just list affected QC results
    TELEOP_API_TOKEN="your-jwt" python scripts/util/bulk-recheck-qc.py

    # Actually recheck
    TELEOP_API_TOKEN="your-jwt" python scripts/util/bulk-recheck-qc.py --run

    # Custom API base URL
    TELEOP_API_TOKEN="your-jwt" python scripts/util/bulk-recheck-qc.py --run --api https://app.verlet.co
"""
import argparse
import asyncio
import os
import sys
import time

import httpx


async def get_failed_qc_ids(client: httpx.AsyncClient, base_url: str, pattern: str,
                            statuses: list[str] | None = None) -> list[dict]:
    """Fetch QC results from the API and filter by pattern in notes."""
    url = f"{base_url}/api/v1/qc/queue"
    all_results = []
    for status in (statuses or ["flagged"]):
        resp = await client.get(url, params={"status": status}, timeout=120.0)
        if resp.status_code != 200:
            print(f"  API error: HTTP {resp.status_code}")
            print(f"  {resp.text[:500]}")
            sys.exit(1)
        all_results.extend(resp.json())
    return [r for r in all_results if r.get("notes") and pattern in r["notes"]]


async def recheck_one(client: httpx.AsyncClient, base_url: str, qc_id: str) -> tuple[str, bool, str]:
    """Hit the recheck endpoint for a single QC result."""
    url = f"{base_url}/api/v1/qc/{qc_id}/recheck"
    try:
        resp = await client.post(url, timeout=300.0)
        if resp.status_code == 200:
            data = resp.json()
            return qc_id, True, f"status={data.get('status', '?')}"
        else:
            return qc_id, False, f"HTTP {resp.status_code}: {resp.text[:200]}"
    except Exception as e:
        return qc_id, False, str(e)[:200]


async def main():
    parser = argparse.ArgumentParser(description="Bulk recheck failed QC results")
    parser.add_argument("--run", action="store_true", help="Actually run rechecks (default is dry run)")
    parser.add_argument("--api", default="https://app.verlet.co", help="API base URL")
    parser.add_argument("--token", default=os.environ.get("TELEOP_API_TOKEN", ""), help="JWT token")
    parser.add_argument("--pattern", default="Invalid endpoint", help="Error pattern to match in notes")
    parser.add_argument("--status", nargs="+", default=["flagged"],
                        help="QC statuses to search (default: flagged)")
    parser.add_argument("--concurrency", type=int, default=5, help="Max concurrent rechecks")
    args = parser.parse_args()

    if not args.token:
        print("Error: No token provided. Set TELEOP_API_TOKEN or use --token.")
        sys.exit(1)

    headers = {"Authorization": f"Bearer {args.token}"}

    async with httpx.AsyncClient(headers=headers) as client:
        print(f"Fetching QC results ({', '.join(args.status)}) from {args.api}...")
        failed = await get_failed_qc_ids(client, args.api, args.pattern, args.status)
        print(f"Found {len(failed)} QC results matching '{args.pattern}'.\n")

        if not failed:
            return

        for i, r in enumerate(failed[:10]):
            print(f"  [{i+1}] QC {r['id']} — episode #{r.get('episode_index', '?')}")
            print(f"       {(r.get('notes') or '')[:100]}")
        if len(failed) > 10:
            print(f"  ... and {len(failed) - 10} more\n")

        if not args.run:
            print("\nDry run — pass --run to actually recheck these.")
            return

        print(f"\nRechecking {len(failed)} QC results (concurrency={args.concurrency})...\n")

        sem = asyncio.Semaphore(args.concurrency)
        ok_count = 0
        fail_count = 0

        async def bounded_recheck(qc_id: str):
            async with sem:
                return await recheck_one(client, args.api, qc_id)

        tasks = [bounded_recheck(r["id"]) for r in failed]
        start = time.monotonic()

        for coro in asyncio.as_completed(tasks):
            qc_id, success, detail = await coro
            if success:
                ok_count += 1
                print(f"  OK  {qc_id} — {detail}")
            else:
                fail_count += 1
                print(f"  ERR {qc_id} — {detail}")

        elapsed = time.monotonic() - start
        print(f"\nDone in {elapsed:.1f}s — {ok_count} succeeded, {fail_count} failed.")


if __name__ == "__main__":
    asyncio.run(main())
