#!/usr/bin/env python3
"""Backfill session_id for existing episodes using temporal clustering.

Groups episodes by (station_id, operator_id) and splits into sessions
whenever the gap between consecutive episodes exceeds a threshold
(default 30 minutes). Each inferred session gets a unique UUID.

Episodes that already have a session_id are skipped.

Run from teleop-manager root with backend venv:
  cd backend && PYTHONPATH=. uv run python ../scripts/backfill-session-ids.py [--dry-run] [--gap-minutes 30]

Options:
  --dry-run              Show what would be updated without modifying
  --gap-minutes N        Gap threshold to split sessions (default 30)
  --database-url URL     Override TELEOP_DATABASE_URL
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

_env_path = ROOT / ".env"
if _env_path.exists():
    for line in _env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            val = val.strip().strip("'\"")
            os.environ.setdefault(key, val)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Backfill session_id for existing episodes via temporal clustering."
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--gap-minutes", type=int, default=30,
                        help="Gap threshold in minutes to split sessions (default 30)")
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args()

    if args.database_url:
        url = args.database_url.replace("sslmode=", "ssl=")
        os.environ["TELEOP_DATABASE_URL"] = url

    return args


async def run(dry_run: bool, gap_minutes: int) -> None:
    from datetime import timedelta

    from sqlalchemy import select, update
    from sqlalchemy.ext.asyncio import AsyncSession

    from core.domains.episode.model import Episode
    from core.infrastructure.database import async_session_factory

    gap_threshold = timedelta(minutes=gap_minutes)

    async with async_session_factory() as db:
        # Fetch all episodes without a session_id, ordered for clustering
        result = await db.execute(
            select(Episode)
            .where(Episode.session_id.is_(None))
            .where(Episode.status != "discarded")
            .order_by(Episode.station_id, Episode.operator_id, Episode.created_at)
        )
        episodes = list(result.scalars().all())

        if not episodes:
            print("No episodes need backfill — all have session_id or are discarded.")
            return

        print(f"Found {len(episodes)} episodes without session_id")

        # Group into sessions by (station_id, operator_id) with gap detection
        sessions: list[list[Episode]] = []
        current_session: list[Episode] = []
        prev_key = None
        prev_time = None

        for ep in episodes:
            key = (ep.station_id, ep.operator_id)
            is_new_session = (
                key != prev_key
                or prev_time is None
                or (ep.created_at - prev_time) > gap_threshold
            )

            if is_new_session and current_session:
                sessions.append(current_session)
                current_session = []

            current_session.append(ep)
            prev_key = key
            prev_time = ep.created_at

        if current_session:
            sessions.append(current_session)

        print(f"Inferred {len(sessions)} sessions (gap threshold: {gap_minutes}min)")
        print()

        # Assign UUIDs
        total_updated = 0
        for session_eps in sessions:
            session_id = str(uuid.uuid4())
            first = session_eps[0]
            station = first.station_id or "no-station"
            operator = first.operator_id or "no-operator"

            print(f"  Session {session_id[:8]}..  "
                  f"station={station[:8]}..  operator={operator[:8]}..  "
                  f"episodes={len(session_eps)}  "
                  f"span={first.created_at.strftime('%H:%M')}"
                  f"-{session_eps[-1].created_at.strftime('%H:%M')} "
                  f"on {first.created_at.date()}")

            if not dry_run:
                ep_ids = [ep.id for ep in session_eps]
                await db.execute(
                    update(Episode)
                    .where(Episode.id.in_(ep_ids))
                    .values(session_id=session_id)
                )
                total_updated += len(ep_ids)

        if dry_run:
            print(f"\n[DRY RUN] Would update {len(episodes)} episodes across {len(sessions)} sessions")
        else:
            await db.commit()
            print(f"\nUpdated {total_updated} episodes across {len(sessions)} sessions")


def main() -> None:
    import asyncio

    args = _parse_args()
    asyncio.run(run(dry_run=args.dry_run, gap_minutes=args.gap_minutes))


if __name__ == "__main__":
    main()
