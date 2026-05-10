# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Standalone local annotation pipeline for robot manipulation episodes in LeRobot v2.1 format. Runs an 8-stage ensemble VLM pipeline that extracts proprioception, samples frames, sends them to multiple VLM adapters (Gemini, Claude, GPT) concurrently, detects segment boundaries via embedding-based changepoint detection, scores inter-model agreement, synthesizes narrations, and optionally runs a factual review pass.

This is a standalone extraction of the annotation subsystem from the Teleop Manager platform — it operates directly on local parquet + video files with no database or S3 dependencies.

## Commands

```bash
# Setup
uv sync            # install dependencies
uv sync --dev      # install with dev deps (pytest)

# Run annotation
uv run annotate-local --dataset-root /path/to/dataset --episode-index 0 --task-context-file examples/task_context.example.json

# Run tests
uv run pytest -q

# Run a single test
uv run pytest tests/test_primitives.py -v
uv run pytest tests/test_primitives.py::test_build_vocabulary_from_pairings -v

# Compile check (same as CI)
uv run python -m compileall annotator

# Review/editor apps
uv run annotate-review --output-dir output/
uv run annotate-editor --run-dir output/<dataset>/episode_000000/run_<timestamp>
```

## CI

Defined in `.github/workflows/ci.yml`. Runs on every push/PR:
1. `uv run pytest -q` — test suite
2. `uv run python -m compileall annotator` — syntax/import validation

## Architecture

### Pipeline Stages (sequential, orchestrated by `runner.py`)

```
cli.py (argparse entry) → runner.run_local_pipeline()
  1. proprioception.py    → PELT changepoints on joint speed + gripper signals
  2. frame_sampler.py     → Adaptive description grid (dense near transitions, sparse elsewhere)
  3. adapters/*           → Concurrent VLM calls (gemini, claude, gpt) via asyncio.gather
  4. boundary.py          → Per-arm embedding similarity → PELT → cross-arm merge → tier assignment
  5. consensus.py         → Per-frame inter-model agreement via pairwise cosine similarity
  6. narration.py         → LLM synthesis of segment narrations + label assignment
  7. factual_review.py    → Visual evidence review pass (reads video frames for verification)
  8. runner.py            → Confidence scoring, final artifact dump
```

### Key Module Roles

- **`schemas.py`** — All shared types: `PipelineConfig` (Pydantic, 80+ fields), `FrameAnnotation`, `ProprioceptionResult`, `ArmConfig`, `BoundaryCandidate`. Central data contract for the entire pipeline.
- **`adapters/registry.py`** — Auto-discovers adapters from env vars (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`). Minimum 2 adapters required by default (configurable via `ANNOTATION_MIN_REQUIRED_ADAPTERS`).
- **`adapters/base.py`** — `VLMAdapter` ABC with shared retry logic (exponential backoff) and frame extraction via PyAV.
- **`embedding.py`** — Lazy singleton `SentenceTransformer` (all-mpnet-base-v2) for text embeddings. Used by both boundary detection and consensus scoring.
- **`dataset.py`** — `EpisodeFiles` dataclass and LeRobot v2.1 path resolution (`data/chunk-NNN/*.parquet`, `videos/chunk-NNN/observation.images.<camera>/*.mp4`).
- **`primitives.py`** — Standard manipulation verb vocabulary and label generation helpers.
- **`vocabulary_generator.py`** — GPT-powered label vocabulary generation from task descriptions.

### Output Artifacts

Each run produces numbered JSON files in `output/<dataset>/episode_<idx>/run_<timestamp>/`:
`00_context.json` through `09_summary.json` (see README for full list).

## Environment

- Requires Python >= 3.11
- API keys set in `.env` (loaded via python-dotenv): `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`
- At least 2 of the 3 API keys must be set for the ensemble pipeline to run
- Heavy dependencies: `sentence-transformers` (embedding model), `av` (video decoding), `ruptures` (changepoint detection)

## Adapter Pattern

Each VLM adapter in `annotator/adapters/` subclasses `VLMAdapter` and implements `annotate_episode()`. The adapter handles its own prompt construction, API call, and response parsing. The registry instantiates adapters whose API keys are present in `os.environ`. All adapters receive the same description grid and return `AdapterResult` with per-frame `FrameAnnotation` lists.

## Dataset Format

LeRobot v2.1 layout expected:
```
<root>/data/chunk-000/episode_000000.parquet
<root>/videos/chunk-000/observation.images.<camera>/episode_000000.mp4
<root>/meta/info.json
<root>/meta/tasks.jsonl
```

Supports both single-arm (7-DOF) and bimanual (14-DOF) configurations, auto-detected from the `observation.state` column width.
