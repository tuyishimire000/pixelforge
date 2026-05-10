# Annotation Pipeline Benchmark

Cross-embodiment benchmark for evaluating the Verlet annotation pipeline on diverse real-world robot manipulation datasets.

## Quick Demo (6 episodes)

The demo runs a three-stage pipeline:

1. **Download** — fetch episodes from HuggingFace (idempotent, cached)
2. **Generate vocabulary** — use GPT to create annotation labels per episode (idempotent, saved to `benchmark/vocab/`)
3. **Annotate** — run the full VLM ensemble pipeline using the approved vocabulary

```bash
# Install dependencies
uv sync

# Set API keys (need at least 2 of 3)
export GEMINI_API_KEY=...
export ANTHROPIC_API_KEY=...
export OPENAI_API_KEY=...

# Full run: download → generate vocab → review → annotate
uv run python benchmark/run_demo.py
```

### Step-by-step workflow

```bash
# Step 1: Generate vocab only (review before spending on annotation)
uv run python benchmark/run_demo.py --vocab-only

# Step 2: Review and edit the generated vocab files
ls benchmark/vocab/
# Edit any JSON file to adjust labels, remove bad ones, add missing ones

# Step 3: Run annotation with approved vocab
uv run python benchmark/run_demo.py --skip-download --skip-vocab
```

### What's in the demo?

| Episode | Robot | Arms | Cameras | FPS | Task |
|---------|-------|------|---------|-----|------|
| `droid-ep-006` | Franka (DROID) | Single | 3 (2 ext + wrist) | 15 | Pick bottle, place in tray |
| `aloha-tape-ep-005` | ALOHA | Bimanual | 4 (2 ext + 2 wrist) | 50 | Apply tape to surface |
| `aloha-coffee-ep-000` | ALOHA | Bimanual | 4 (2 ext + 2 wrist) | 50 | Place capsule, cup, push buttons |
| `aloha-towel-ep-000` | ALOHA | Bimanual | 4 (2 ext + 2 wrist) | 50 | Pick paper towel, cover spill |
| `aloha-candy-ep-000` | ALOHA | Bimanual | 4 (2 ext + 2 wrist) | 50 | Pick up candy, unwrap it |
| `aloha-cups-ep-000` | ALOHA | Bimanual | 4 (2 ext + 2 wrist) | 50 | Pick up cup, open lid |

### Options

```bash
# Run a single episode
uv run python benchmark/run_demo.py --episode droid-ep-006

# Use only one adapter (faster, cheaper)
uv run python benchmark/run_demo.py --min-adapters 1 --adapters gemini

# Skip the interactive review pause
uv run python benchmark/run_demo.py --auto-approve

# Custom vocab settings
uv run python benchmark/run_demo.py --max-labels 8 --max-extra-primitives 2

# Regenerate vocab (delete the file first)
rm benchmark/vocab/droid-ep-006.json
uv run python benchmark/run_demo.py --vocab-only --episode droid-ep-006
```

### Output

```
benchmark/
├── vocab/                                # Generated vocabulary (review these)
│   ├── droid-ep-006.json
│   ├── aloha-tape-ep-005.json
│   └── ...
├── output/                               # Annotation results
│   ├── demo_results.json
│   ├── droid-ep-006/run_<timestamp>/
│   │   ├── 00_context.json
│   │   ├── 00a_generated_vocabulary.json
│   │   ├── 01_proprioception.json
│   │   ├── 02_description_grid.json
│   │   ├── 03_adapter_results.json
│   │   ├── 04_boundaries.json
│   │   ├── 05_agreement.json
│   │   ├── 06_segments_pre_review.json
│   │   ├── 07_factual_review_report.json
│   │   ├── 08_segments_final.json
│   │   └── 09_summary.json
│   └── ...
└── data/                                 # Downloaded episodes (cached)
```

### View + edit segments

```bash
uv run annotate-editor --run-dir benchmark/output/droid-ep-006/run_<timestamp>
```

## Full Benchmark (260 episodes)

See `../../../benchmark-plan.md` for the full-scale benchmark covering 14 datasets, 9 robot embodiments, and ~260 episodes with human-in-the-loop correction tracking.

## Datasets Used

All episodes come from publicly available LeRobot v2.0 format datasets on HuggingFace:

- [DROID](https://huggingface.co/datasets/IPEC-COMMUNITY/droid_lerobot) — 92K episodes, Franka, in-the-wild
- [ALOHA Static Tape](https://huggingface.co/datasets/lerobot/aloha_static_tape) — Bimanual, 50fps, Stanford
- [ALOHA Static Coffee](https://huggingface.co/datasets/lerobot/aloha_static_coffee) — Bimanual, 50fps, Stanford
- [ALOHA Static Towel](https://huggingface.co/datasets/lerobot/aloha_static_towel) — Bimanual, 50fps, Stanford
- [ALOHA Static Candy](https://huggingface.co/datasets/lerobot/aloha_static_candy) — Bimanual, 50fps, Stanford
- [ALOHA Static Cups Open](https://huggingface.co/datasets/lerobot/aloha_static_cups_open) — Bimanual, 50fps, Stanford
