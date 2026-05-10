"""Backfill camera_config on episodes from task robot_config.

For each completed/flagged episode that has no camera_config, derives it from
the parent task's robot_config.cameras list. Only populates the fields available
in robot_config (role, type, width, height, fps); hardware-specific fields
(device_id, serial, vendor_id, etc.) are set to null since that data was not
captured at recording time.

Idempotent: only updates episodes where camera_config IS NULL.

Usage:
    cd teleop-manager/backend
    PYTHONPATH=. python scripts/seed/backfill_camera_config.py [--dry-run]
"""

import asyncio
import json
import sys

from sqlalchemy import text

from core.infrastructure.database import async_session_factory, engine


def build_camera_config(robot_config: dict) -> list[dict] | None:
    """Transform robot_config.cameras into camera_config list."""
    cameras = robot_config.get("cameras")
    if not cameras:
        return None
    return [
        {
            "role": cam.get("name"),
            "type": cam.get("type", "generic"),
            "width": cam.get("width"),
            "height": cam.get("height"),
            "fps": cam.get("fps"),
            "device_id": None,
            "serial": None,
            "name": None,
            "vendor_id": None,
            "product_id": None,
            "max_width": None,
            "max_height": None,
            "max_fps": None,
            "exposure": None,
            "white_balance": None,
            "auto_exposure": None,
            "auto_white_balance": None,
            "realsense_serial": None,
            "intrinsics": None,
        }
        for cam in cameras
    ]


async def main() -> None:
    dry_run = "--dry-run" in sys.argv

    async with async_session_factory() as db:
        # Fetch episodes needing backfill, joined to their task's robot_config
        rows = (await db.execute(text("""
            SELECT e.id, t.robot_config
            FROM episodes e
            JOIN task_collections tc ON e.collection_id = tc.id
            JOIN tasks t ON tc.task_id = t.id
            WHERE e.camera_config IS NULL
              AND e.status IN ('completed', 'flagged')
              AND t.robot_config IS NOT NULL
            ORDER BY e.created_at
        """))).all()

        print(f"Found {len(rows)} episodes to backfill")

        if not rows:
            return

        # Group by robot_config to avoid rebuilding the same config repeatedly
        config_cache: dict[str, list[dict] | None] = {}
        updates: list[tuple[str, str]] = []

        for episode_id, robot_config in rows:
            rc = robot_config if isinstance(robot_config, dict) else {}
            cache_key = json.dumps(rc.get("cameras", []), sort_keys=True)

            if cache_key not in config_cache:
                config_cache[cache_key] = build_camera_config(rc)

            camera_config = config_cache[cache_key]
            if camera_config is None:
                continue

            updates.append((episode_id, json.dumps(camera_config)))

        print(f"Will update {len(updates)} episodes ({len(rows) - len(updates)} skipped — no cameras in robot_config)")

        if dry_run:
            print("[DRY RUN] No changes made")
            for eid, cfg in updates[:5]:
                print(f"  {eid}: {cfg[:120]}...")
            return

        # Batch update
        for episode_id, config_json in updates:
            await db.execute(
                text("UPDATE episodes SET camera_config = CAST(:config AS jsonb) WHERE id = :id"),
                {"config": config_json, "id": episode_id},
            )

        await db.commit()
        print(f"Backfilled {len(updates)} episodes")

    # Summary
    async with engine.connect() as conn:
        result = await conn.execute(text("""
            SELECT
                COUNT(*) AS total,
                COUNT(camera_config) AS with_config,
                COUNT(*) - COUNT(camera_config) AS without_config
            FROM episodes
            WHERE status IN ('completed', 'flagged')
        """))
        row = result.one()
        print(f"\nSummary: {row.with_config}/{row.total} completed/flagged episodes have camera_config "
              f"({row.without_config} remaining)")


if __name__ == "__main__":
    asyncio.run(main())
