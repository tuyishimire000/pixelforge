"""RunPod CPU Serverless handler for ego curation pipeline stages.

Dispatches to stage-specific logic based on the ``stage`` field in the job
input. Each stage downloads the .egorec from R2 (via proxy URL or direct),
processes it, uploads results to R2, and returns output metadata.
"""

from __future__ import annotations

import logging

import runpod

from common import STAGE_REGISTRY, StageContext

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# Import stages (register themselves via @register_stage decorator)
from stages.proxy import ProxyStage  # noqa: E402, F401
from stages.segments import SegmentsStage  # noqa: E402, F401
from stages.volume_cleanup import VolumeCleanupStage  # noqa: E402, F401


def handler(event: dict) -> dict:
    """RunPod serverless handler entry point."""
    job_input = event["input"]
    stage_name = job_input.get("stage")

    if not stage_name or stage_name not in STAGE_REGISTRY:
        return {"error": f"Unknown stage: {stage_name}. Available: {list(STAGE_REGISTRY)}"}

    ctx = StageContext(job_input)
    try:
        stage_cls = STAGE_REGISTRY[stage_name]
        stage = stage_cls()
        result = stage.run(ctx)
        return {
            "job_id": ctx.job_id,
            "status": "completed",
            "output_key": result.get("output_key", ctx.output_prefix),
            "metadata": result,
        }
    except Exception as exc:
        logger.exception("Stage %s failed for job %s", stage_name, ctx.job_id)
        return {
            "job_id": ctx.job_id,
            "status": "failed",
            "error": str(exc),
        }
    finally:
        ctx.cleanup()


runpod.serverless.start({"handler": handler})
