"""arq worker — re-exports from worker.arq_worker for backward compatibility.

The worker now lives in the top-level ``worker/`` package because it
orchestrates across multiple service boundaries.  This stub keeps the old
import path ``services.ingestion.worker.WorkerSettings`` working.

Start with:  arq worker.arq_worker.WorkerSettings
"""

from worker.arq_worker import WorkerSettings  # noqa: F401
