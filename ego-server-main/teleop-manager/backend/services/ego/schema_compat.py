"""Compatibility helpers for ego episode schema drift across local dev branches."""

from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)


_ENSURE_EGO_PROXY_COLUMNS_SQL = text(
    """
    DO $$
    DECLARE
        has_proxy_status boolean;
        has_proxy_video_key boolean;
        has_failure_reason boolean;
    BEGIN
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ego_episodes'
              AND column_name = 'proxy_status'
        ) INTO has_proxy_status;

        SELECT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ego_episodes'
              AND column_name = 'proxy_video_key'
        ) INTO has_proxy_video_key;

        SELECT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ego_episodes'
              AND column_name = 'failure_reason'
        ) INTO has_failure_reason;

        IF NOT has_proxy_status THEN
            ALTER TABLE ego_episodes
            ADD COLUMN proxy_status VARCHAR(50) NOT NULL DEFAULT 'pending';
        END IF;

        IF NOT has_proxy_video_key THEN
            ALTER TABLE ego_episodes
            ADD COLUMN proxy_video_key TEXT;
        END IF;

        UPDATE ego_episodes
        SET proxy_status = CASE
            WHEN proxy_video_key IS NOT NULL THEN 'ready'
            ELSE COALESCE(proxy_status, 'pending')
        END
        WHERE proxy_status IS NULL
           OR (proxy_status = 'pending' AND proxy_video_key IS NOT NULL);

        IF NOT has_failure_reason THEN
            ALTER TABLE ego_episodes
            ADD COLUMN failure_reason TEXT;
        END IF;
    END $$;
    """
)


async def ensure_ego_proxy_schema_compat(engine: AsyncEngine) -> None:
    """Make local/dev DBs compatible with proxy-based ego playback code.

    Some local databases were migrated to the short-lived streaming schema,
    which dropped proxy_status. The reverted proxy code still needs that
    column to query episodes and render the review UI.
    """

    try:
        async with engine.begin() as conn:
            await conn.execute(_ENSURE_EGO_PROXY_COLUMNS_SQL)
        logger.info("Ego schema compatibility check complete")
    except Exception as exc:
        logger.warning("Ego schema compatibility check failed: %s", exc)
