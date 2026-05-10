#!/usr/bin/env python3
"""Run the annotation pipeline on downloaded demo episodes.

Three-stage flow:
  1. Download episodes from HuggingFace (idempotent)
  2. Generate vocabulary for each episode (idempotent, saves to benchmark/vocab/)
  3. Annotate episodes using the generated vocabulary

Stages are independent — you can generate vocab, review the JSON files,
edit them, and then run annotation separately.

Usage:
    # Full run (download + vocab + review + annotate):
    uv run python benchmark/run_demo.py

    # Generate vocab only (review before annotating):
    uv run python benchmark/run_demo.py --vocab-only

    # Annotate only (vocab already generated/reviewed):
    uv run python benchmark/run_demo.py --skip-download --skip-vocab

    # Skip the interactive review pause:
    uv run python benchmark/run_demo.py --auto-approve

    # Single episode:
    uv run python benchmark/run_demo.py --episode droid-ep-006

    # Use fewer adapters (faster, cheaper):
    uv run python benchmark/run_demo.py --min-adapters 1 --adapters gemini
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(*_args, **_kwargs):
        return False

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

# Resolve paths relative to this script
SCRIPT_DIR = Path(__file__).resolve().parent
STANDALONE_DIR = SCRIPT_DIR.parent

# Load .env from the repo root
load_dotenv(STANDALONE_DIR / ".env")

# Ensure the benchmark dir is on sys.path so sibling modules are importable
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
MANIFEST_PATH = SCRIPT_DIR / "demo_manifest.json"
DEFAULT_DATA_DIR = SCRIPT_DIR / "data"
DEFAULT_OUTPUT_DIR = SCRIPT_DIR / "output"
DEFAULT_VOCAB_DIR = SCRIPT_DIR / "vocab"


def _build_task_context_for_episode(episode: dict, data_dir: Path) -> dict:
    """Build task context dict from dataset metadata + manifest entry.

    Prefers the detailed task description from the dataset's meta/tasks.jsonl
    over the manifest's short task_description (used only as fallback).
    """
    from annotator.dataset import build_task_context

    dataset_root = data_dir / episode["id"]
    task_desc = episode.get("task_description", "")

    # Let build_task_context read the detailed description from tasks.jsonl
    # first; only pass the manifest description if no metadata exists.
    task_context = build_task_context(dataset_root)

    if not task_context.get("description") and task_desc:
        task_context["description"] = task_desc
    if not task_context.get("name"):
        task_context["name"] = task_context.get("description") or task_desc

    task_context["setup_notes"] = (
        f"Robot: {episode['robot_type']}. "
        f"{'Bimanual (two arms)' if episode.get('bimanual') else 'Single arm'}. "
        f"{episode.get('notes', '')}"
    )
    return task_context


# ── Step 1: Download ─────────────────────────────────────────────────────────


def download_episodes(manifest: dict, data_dir: Path, episode_filter: str | None = None):
    """Download episodes using the download script."""
    from download_episodes import download_episode

    episodes = manifest["episodes"]
    if episode_filter:
        episodes = [e for e in episodes if e["id"] == episode_filter]

    for i, episode in enumerate(episodes, 1):
        logger.info(
            "[%d/%d] Downloading %s ...",
            i, len(episodes), episode["id"],
        )
        result = download_episode(episode, data_dir)
        if result["errors"]:
            logger.error("  Errors: %s", result["errors"])
        else:
            logger.info("  OK (%d files)", result["downloaded"] + result["skipped"])


# ── Step 2: Vocabulary generation ────────────────────────────────────────────


async def generate_vocab_for_episode(
    episode: dict,
    data_dir: Path,
    vocab_dir: Path,
    *,
    max_labels: int = 16,
    max_extra_primitives: int = 3,
) -> Path:
    """Generate vocabulary for one episode. Returns path to vocab JSON.

    Idempotent: skips generation if the vocab file already exists.
    """
    from annotator.vocabulary_generator import (
        TaskSpec,
        VocabularyGenerationConfig,
        generate_task_vocabulary,
    )

    vocab_path = vocab_dir / f"{episode['id']}.json"
    if vocab_path.exists():
        logger.info("  %s: vocab exists, skipping", episode["id"])
        return vocab_path

    task_context = _build_task_context_for_episode(episode, data_dir)

    task_spec = TaskSpec(
        name=str(task_context.get("name") or task_context.get("description") or "Task"),
        description=str(task_context.get("description") or ""),
        objects=list(task_context.get("objects") or []),
        expected_action_sequence=list(task_context.get("expected_action_sequence") or []),
        setup_notes=str(task_context.get("setup_notes") or ""),
    )
    gen_cfg = VocabularyGenerationConfig(
        max_extra_primitives=max(0, max_extra_primitives),
        max_labels=max(1, max_labels),
    )
    groups, labels = await generate_task_vocabulary(task_spec, gen_cfg)
    vocab_data = {
        "groups": groups,
        "labels": labels,
        "config": {
            "max_extra_primitives": gen_cfg.max_extra_primitives,
            "max_labels": gen_cfg.max_labels,
        },
    }

    vocab_dir.mkdir(parents=True, exist_ok=True)
    vocab_path.write_text(json.dumps(vocab_data, indent=2, default=str), encoding="utf-8")
    logger.info("  %s: generated %d labels → %s", episode["id"], len(labels), vocab_path)
    return vocab_path


def print_vocab_summary(episodes: list[dict], vocab_dir: Path) -> None:
    """Print a table of generated vocabularies for review."""
    print("\n" + "=" * 80)
    print("GENERATED VOCABULARIES")
    print("=" * 80)

    for episode in episodes:
        ep_id = episode["id"]
        vocab_path = vocab_dir / f"{ep_id}.json"
        if not vocab_path.exists():
            print(f"\n  {ep_id}: NOT GENERATED")
            continue

        vocab = json.loads(vocab_path.read_text(encoding="utf-8"))
        labels = vocab.get("labels", [])
        print(f"\n  {ep_id} — {episode.get('task_description', '')}")
        for label in labels:
            group = label.get("group", "-")
            name = label.get("name", "?")
            print(f"    {name:40s}  [{group}]")

    print(f"\n  Vocab files: {vocab_dir}/")
    print("  Edit any JSON file above to adjust labels before annotating.")
    print("=" * 80)


# ── Step 3: Annotation ──────────────────────────────────────────────────────


async def annotate_episode(
    episode: dict,
    data_dir: Path,
    output_dir: Path,
    vocab_dir: Path,
    *,
    adapter_allowlist: set[str] | None = None,
    min_adapters: int = 2,
) -> dict | None:
    """Run the annotation pipeline on a single downloaded episode."""
    from annotator.dataset import resolve_local_episode
    from annotator.runner import run_local_pipeline

    ep_id = episode["id"]
    dataset_root = data_dir / ep_id

    try:
        ep_files = resolve_local_episode(
            dataset_root,
            episode_index=episode["episode_index"],
            chunk_index=episode.get("chunk_index", 0),
            fps_override=episode.get("fps"),
        )
    except Exception as e:
        logger.error("%s: Failed to resolve episode files: %s", ep_id, e)
        return None

    task_context = _build_task_context_for_episode(episode, data_dir)

    # Load vocabulary if available
    vocab_path = vocab_dir / f"{ep_id}.json"
    if vocab_path.exists():
        vocab_data = json.loads(vocab_path.read_text(encoding="utf-8"))
        labels = vocab_data.get("labels", [])
        task_context["vocabulary_labels"] = [
            str(label.get("name") or "").strip()
            for label in labels
            if str(label.get("name") or "").strip()
        ]
        task_context["generated_vocabulary"] = vocab_data
        logger.info("%s: Using vocabulary (%d labels) from %s", ep_id, len(labels), vocab_path)

    run_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    ep_output = output_dir / ep_id / f"run_{run_ts}"

    logger.info(
        "%s: Running pipeline (task=%r, %d frames, %dfps, %d cameras)",
        ep_id,
        episode.get("task_description", "")[:50],
        ep_files.frame_count,
        ep_files.fps,
        len(ep_files.video_paths),
    )

    try:
        summary = await run_local_pipeline(
            episode=ep_files,
            task_context=task_context,
            output_dir=ep_output,
            adapter_allowlist=adapter_allowlist,
            min_required_adapters=min_adapters,
        )
        return summary
    except Exception as e:
        logger.error("%s: Pipeline failed: %s", ep_id, e, exc_info=True)
        return None


# ── Summary ──────────────────────────────────────────────────────────────────


def print_summary(results: list[tuple[str, dict | None]]):
    """Print a nice summary of all pipeline runs."""
    print("\n" + "=" * 80)
    print("DEMO ANNOTATION RESULTS")
    print("=" * 80)

    total_cost = 0.0
    total_segments = 0
    total_episodes = 0

    for ep_id, summary in results:
        if summary is None:
            print(f"\n  {ep_id}: FAILED")
            continue

        total_episodes += 1
        segments = summary.get("segments", 0)
        total_segments += segments
        cost = summary.get("total_cost_usd", 0.0)
        total_cost += cost
        agreement = summary.get("overall_agreement", 0.0)

        print(f"\n  {ep_id}")
        print(f"   Robot: {summary.get('fps', '?')}fps, {summary.get('frame_count', '?')} frames")
        print(f"   Adapters: {', '.join(summary.get('adapters', []))}")
        print(f"   Boundaries: {summary.get('boundaries', 0)} | Segments: {segments}")
        print(f"   Agreement: {agreement:.1%}")
        print(f"   Cost: ${cost:.4f}")

        seg_lines = summary.get("segment_summary", [])
        for line in seg_lines[1:6]:  # Skip header, show first 5 segments
            print(f"   {line}")
        if len(seg_lines) > 6:
            print(f"   ... and {len(seg_lines) - 6} more segments")

    print(f"\n{'─' * 80}")
    print(f"Total: {total_episodes} episodes, {total_segments} segments, ${total_cost:.4f}")
    print(f"Avg cost per episode: ${total_cost / max(1, total_episodes):.4f}")
    print(f"Avg segments per episode: {total_segments / max(1, total_episodes):.1f}")

    return {
        "total_episodes": total_episodes,
        "total_segments": total_segments,
        "total_cost_usd": total_cost,
        "avg_cost_per_episode": total_cost / max(1, total_episodes),
        "avg_segments_per_episode": total_segments / max(1, total_episodes),
    }


# ── Main ─────────────────────────────────────────────────────────────────────


async def main_async(args):
    manifest = json.loads(MANIFEST_PATH.read_text())
    episodes = manifest["episodes"]

    if args.episode:
        episodes = [e for e in episodes if e["id"] == args.episode]
        if not episodes:
            logger.error("Episode %s not found in manifest", args.episode)
            sys.exit(1)

    data_dir = Path(args.data_dir).resolve()
    output_dir = Path(args.output_dir).resolve()
    vocab_dir = Path(args.vocab_dir).resolve()

    # Step 1: Download
    if not args.skip_download:
        logger.info("Step 1: Downloading %d episodes...", len(episodes))
        download_episodes(manifest, data_dir, args.episode)
    else:
        logger.info("Step 1: Skipping download (--skip-download)")

    # Step 2: Generate vocabulary
    if not args.skip_vocab:
        logger.info("Step 2: Generating vocabulary for %d episodes...", len(episodes))
        for i, episode in enumerate(episodes, 1):
            logger.info("[%d/%d] %s", i, len(episodes), episode["id"])
            await generate_vocab_for_episode(
                episode, data_dir, vocab_dir,
                max_labels=args.max_labels,
                max_extra_primitives=args.max_extra_primitives,
            )

        print_vocab_summary(episodes, vocab_dir)

        if args.vocab_only:
            logger.info("Done (--vocab-only). Review vocab files in %s/, then re-run with --skip-vocab.", vocab_dir)
            return

        if not args.auto_approve:
            print(f"\nReview/edit vocabulary files in: {vocab_dir}/")
            try:
                response = input("Press Enter to continue with annotation, or 'q' to quit: ")
            except (EOFError, KeyboardInterrupt):
                response = "q"
            if response.strip().lower() == "q":
                logger.info("Aborted by user.")
                return
    else:
        logger.info("Step 2: Skipping vocabulary generation (--skip-vocab)")

    # Step 3: Annotate
    logger.info("Step 3: Running annotation pipeline on %d episodes...", len(episodes))

    adapter_allowlist = None
    if args.adapters:
        adapter_allowlist = set(args.adapters.split(","))

    results = []
    for i, episode in enumerate(episodes, 1):
        logger.info("\n[%d/%d] Processing %s", i, len(episodes), episode["id"])
        t0 = time.perf_counter()
        summary = await annotate_episode(
            episode, data_dir, output_dir, vocab_dir,
            adapter_allowlist=adapter_allowlist,
            min_adapters=args.min_adapters,
        )
        elapsed = time.perf_counter() - t0
        if summary:
            logger.info("  Completed in %.1fs", elapsed)
        results.append((episode["id"], summary))

    # Step 4: Summary
    aggregate = print_summary(results)

    output_dir.mkdir(parents=True, exist_ok=True)
    results_path = output_dir / "demo_results.json"
    results_path.write_text(json.dumps({
        "timestamp": datetime.now().isoformat(),
        "manifest": str(MANIFEST_PATH),
        "vocab_dir": str(vocab_dir),
        "aggregate": aggregate,
        "episodes": [
            {"id": ep_id, "status": "ok" if s else "failed", "summary": s}
            for ep_id, s in results
        ],
    }, indent=2, default=str))
    logger.info("Results saved to %s", results_path)


def main():
    parser = argparse.ArgumentParser(
        description="Demo: download, generate vocabulary, and annotate robot episodes",
    )
    parser.add_argument(
        "--data-dir", default=str(DEFAULT_DATA_DIR),
        help="Directory for downloaded episode data",
    )
    parser.add_argument(
        "--output-dir", default=str(DEFAULT_OUTPUT_DIR),
        help="Directory for pipeline output",
    )
    parser.add_argument(
        "--vocab-dir", default=str(DEFAULT_VOCAB_DIR),
        help="Directory for vocabulary JSON files",
    )
    parser.add_argument("--skip-download", action="store_true", help="Skip download step")
    parser.add_argument("--skip-vocab", action="store_true", help="Skip vocabulary generation (use existing files)")
    parser.add_argument("--vocab-only", action="store_true", help="Stop after vocabulary generation")
    parser.add_argument("--auto-approve", action="store_true", help="Skip interactive vocab review pause")
    parser.add_argument("--episode", type=str, help="Run only this episode ID")
    parser.add_argument("--adapters", type=str, help="Comma-separated adapter names (gemini,claude,gpt)")
    parser.add_argument("--min-adapters", type=int, default=2, help="Minimum adapters required")
    parser.add_argument("--max-labels", type=int, default=16, help="Max vocabulary labels per episode")
    parser.add_argument("--max-extra-primitives", type=int, default=3, help="Max extra task-specific primitives")
    args = parser.parse_args()

    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
