# Standalone Local Annotation Pipeline

This folder contains a standalone end-to-end annotation runner that works directly on local LeRobot episode files (parquet + videos), without DB/S3 dependencies.

## What it runs

1. Proprioception extraction from `observation.state`
2. Adaptive description grid sampling
3. Concurrent VLM adapter annotation (Gemini / Claude / GPT)
4. Boundary detection (per-arm + merged timeline)
5. Inter-model agreement scoring
6. Narration synthesis + label assignment
7. Factual review pass (optional, enabled by default)
8. Segment confidence scoring and final artifact dump

## Expected dataset layout

LeRobot v2.1 layout:

```text
<dataset_root>/
  data/chunk-000/episode_000000.parquet
  videos/chunk-000/observation.images.<camera>/episode_000000.mp4
  meta/info.json
  meta/tasks.jsonl
```

If your videos still use nested `observation/images/<camera>/...`, run:

```bash
python scripts/fix_lerobot_dirs.py <dataset_root> --apply
```

## Setup

```bash
cp .env.example .env
# fill API keys in .env
uv sync
```

## Run

```bash
uv run annotate-local \
  --dataset-root /path/to/lerobot/dataset \
  --episode-index 0 \
  --task-context-file examples/task_context.example.json
```

### Two-stage workflow: generate vocabulary, then annotate

The recommended flow is to generate vocabulary first, review it, then annotate:

```bash
# Stage 1: Generate vocabulary and save to a file
uv run annotate-local \
  --dataset-root /path/to/lerobot/dataset \
  --episode-index 0 \
  --task-context-file examples/task_context.example.json \
  --generate-vocabulary \
  --vocabulary-file vocab.json \
  --max-labels 12 \
  --max-extra-primitives 3

# Review/edit vocab.json — adjust labels, remove bad ones, etc.

# Stage 2: Annotate using the approved vocabulary
uv run annotate-local \
  --dataset-root /path/to/lerobot/dataset \
  --episode-index 0 \
  --task-context-file examples/task_context.example.json \
  --vocabulary-file vocab.json
```

Both stages are **idempotent** — `--generate-vocabulary` skips regeneration if the vocab file already exists, and `--vocabulary-file` loads a previously saved file directly.

### Useful options

- `--config-json /path/to/config.json`: override `PipelineConfig` fields.
- `--disable-factual-review`: skip the factual review stage.
- `--adapters gemini,claude,gpt`: restrict which adapters run.
- `--objects a,b,c`: override task objects.
- `--vocabulary-labels x,y,z`: override label vocabulary inline.
- `--vocabulary-file path.json`: load vocabulary from a JSON file.
- `--generate-vocabulary`: auto-generate labels from task context via GPT.
- `--max-labels N`: cap generated labels (default 12).
- `--max-extra-primitives N`: cap non-standard generated verbs (default 3).
- `--fps 50`: force FPS if metadata is missing or wrong.

## Review App

Browse and inspect annotated episodes across a dataset in a two-column layout styled after the webapp annotation editor.

```bash
uv run annotate-review --output-dir output/
```

Features:

- Episode list with prev/next navigation
- Video player with horizontal camera tabs (strips `observation.images.` prefix)
- Colored timeline bar with segment blocks proportional to duration, opacity scaled by confidence
- Segment inspector panel: label, time/frame range, confidence breakdown, arm actions, narration
- Vocabulary legend with color dots and per-label segment counts
- Episode info grid (duration, frames, FPS, cameras, segments, agreement, cost, adapters)

## Segment Editor

The standalone app includes a local Streamlit editor for timeline visualization and JSON segment editing.

```bash
uv run annotate-editor --run-dir output/<dataset>/episode_000000/run_<timestamp>
```

What it supports:

- Timeline view of segments (Plotly)
- Primary video preview
- Editable segment table (`start_seconds`, `end_seconds`, `label_text`, `narration`, arm labels)
- Split segment at a timestamp
- Merge segment with next
- Validation for ordering/overlap
- Save edited segments to `10_segments_edited.json` (or custom path)

## Output artifacts

Each run writes a timestamped folder under:

```text
output/<dataset>/episode_<index>/run_<timestamp>/
```

Main files:

- `00_context.json`
- `00a_generated_vocabulary.json` (only when `--generate-vocabulary` is used)
- `01_proprioception.json`
- `02_description_grid.json`
- `03_adapter_results.json`
- `04_boundaries.json`
- `05_agreement.json`
- `06_segments_pre_review.json`
- `07_factual_review_report.json`
- `08_segments_final.json`
- `09_summary.json`

## License

MIT - see [LICENSE](LICENSE) for details.
