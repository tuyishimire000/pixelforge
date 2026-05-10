"""Volume cleanup stage — delete episode cache dirs from /runpod-volume."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any

from common import register_stage, StageContext

logger = logging.getLogger(__name__)

VOLUME_ROOT = Path("/runpod-volume/ego")


@register_stage("volume_cleanup")
class VolumeCleanupStage:
    """Delete cached raw and segment files for completed episodes."""

    def run(self, ctx: StageContext) -> dict[str, Any]:
        """Remove /runpod-volume/ego/{episode_id}/ for each episode_id in config."""
        episode_ids = ctx.config.get("episode_ids", [])
        if not episode_ids:
            return {"deleted_count": 0, "episode_ids": []}

        deleted = 0
        for ep_id in episode_ids:
            path = VOLUME_ROOT / str(ep_id)
            if path.exists():
                try:
                    shutil.rmtree(path)
                    deleted += 1
                    logger.info("Deleted cache for episode %s", ep_id)
                except OSError as e:
                    logger.warning("Failed to delete %s: %s", path, e)

        return {
            "output_key": "volume_cleanup",
            "deleted_count": deleted,
            "episode_ids": episode_ids,
        }
