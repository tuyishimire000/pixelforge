"""Allow running workers via: python -m services.ego.workers.<name>

This file is for `python -m services.ego.workers` (no sub-module),
which lists available workers.
"""

print("""Ego pipeline workers. Run a specific worker:

  PYTHONPATH=. python -m services.ego.workers.extract       # MP4 preview generation
  PYTHONPATH=. python -m services.ego.workers.intervals     # Hand + activity interval detection
  PYTHONPATH=. python -m services.ego.workers.crop          # Segment extraction from .egorec
  PYTHONPATH=. python -m services.ego.workers.hamer         # HaMeR hand pose estimation (GPU)
  PYTHONPATH=. python -m services.ego.workers.rrd           # Rerun .rrd export
  PYTHONPATH=. python -m services.ego.workers.reprocess     # Re-export EgoDex (CPU, fix-only)

Deploy to RunPod:
  PYTHONPATH=. python -m services.ego.deploy build --target cpu
  PYTHONPATH=. python -m services.ego.deploy launch --component extract --pods 2
""")
