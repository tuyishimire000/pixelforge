"""CLI for standalone local LeRobot annotation runs."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional at runtime
    def load_dotenv(*_args, **_kwargs):  # type: ignore[no-redef]
        return False

_DEFAULT_MIN_ADAPTERS = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run standalone end-to-end annotation on a local LeRobot episode."
    )
    parser.add_argument("--dataset-root", required=True, help="Path to LeRobot dataset root.")
    parser.add_argument(
        "--episode-index",
        required=True,
        type=int,
        help="Episode index (e.g. 0 for episode_000000.*).",
    )
    parser.add_argument(
        "--chunk-index",
        type=int,
        default=None,
        help="Optional chunk index. Auto-detected when omitted.",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=None,
        help="Optional FPS override. Defaults to meta/info.json fps or inferred fallback.",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Output directory. Defaults to annotation/standalone/output/<dataset>/episode_xxxxxx/run_YYYYmmdd_HHMMSS.",
    )
    parser.add_argument(
        "--config-json",
        default=None,
        help="JSON file with PipelineConfig overrides.",
    )
    parser.add_argument(
        "--task-context-file",
        default=None,
        help="JSON file with task context {description, objects, vocabulary_labels}.",
    )
    parser.add_argument(
        "--task-description",
        default=None,
        help="Task description override.",
    )
    parser.add_argument(
        "--objects",
        default=None,
        help="Comma-separated objects override.",
    )
    parser.add_argument(
        "--vocabulary-labels",
        default=None,
        help="Comma-separated vocabulary label override.",
    )
    parser.add_argument(
        "--generate-vocabulary",
        action="store_true",
        help="Generate vocabulary labels from task context using the webapp-style LLM flow.",
    )
    parser.add_argument(
        "--vocabulary-file",
        default=None,
        help="Path to a previously generated vocabulary JSON file. Skips generation if provided.",
    )
    parser.add_argument(
        "--max-extra-primitives",
        type=int,
        default=3,
        help="Max extra task-specific primitives during vocabulary generation.",
    )
    parser.add_argument(
        "--max-labels",
        type=int,
        default=16,
        help="Max generated vocabulary labels.",
    )
    parser.add_argument(
        "--adapters",
        default=None,
        help="Comma-separated adapter allowlist (gemini,claude,gpt).",
    )
    parser.add_argument(
        "--min-adapters",
        type=int,
        default=_DEFAULT_MIN_ADAPTERS,
        help=f"Minimum successful adapters required (default: {_DEFAULT_MIN_ADAPTERS}).",
    )
    parser.add_argument(
        "--disable-factual-review",
        action="store_true",
        help="Disable factual review stage.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log verbosity.",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    from annotator.dataset import (
        build_task_context,
        parse_csv_list,
        resolve_local_episode,
    )
    from annotator.runner import run_local_pipeline
    from annotator.schemas import PipelineConfig
    from annotator.vocabulary_generator import (
        TaskSpec,
        VocabularyGenerationConfig,
        generate_task_vocabulary,
    )

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )

    # Load from cwd/.env and annotation/standalone/.env if present.
    load_dotenv()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")

    config_payload: dict = {}
    if args.config_json:
        config_path = Path(args.config_json).expanduser().resolve()
        config_payload = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(config_payload, dict):
            raise ValueError(f"Config JSON must contain an object: {config_path}")
    if args.disable_factual_review:
        config_payload["narration_factual_review_enabled"] = False
    config = PipelineConfig(**config_payload)

    episode = resolve_local_episode(
        args.dataset_root,
        episode_index=args.episode_index,
        chunk_index=args.chunk_index,
        fps_override=args.fps,
    )
    task_context = build_task_context(
        args.dataset_root,
        context_file=args.task_context_file,
        description=args.task_description,
        objects=parse_csv_list(args.objects),
        vocabulary_labels=parse_csv_list(args.vocabulary_labels),
    )

    adapter_allowlist = set(parse_csv_list(args.adapters)) if args.adapters else None
    output_dir = (
        Path(args.output_dir).expanduser().resolve()
        if args.output_dir
        else _default_output_dir(Path(args.dataset_root), args.episode_index)
    )

    vocab_file = Path(args.vocabulary_file).expanduser().resolve() if args.vocabulary_file else None

    def _apply_vocab(vocab_data: dict) -> None:
        """Inject loaded/generated vocabulary into task_context."""
        labels = vocab_data.get("labels", [])
        task_context["vocabulary_labels"] = [
            str(label.get("name") or "").strip()
            for label in labels
            if str(label.get("name") or "").strip()
        ]
        task_context["generated_vocabulary"] = vocab_data

    async def _run() -> dict:
        log = logging.getLogger(__name__)

        if vocab_file and vocab_file.exists():
            vocab_data = json.loads(vocab_file.read_text(encoding="utf-8"))
            _apply_vocab(vocab_data)
            log.info(
                "Loaded vocabulary from %s: %d labels",
                vocab_file,
                len(vocab_data.get("labels", [])),
            )
        elif args.generate_vocabulary:
            # Check for existing vocab in the output dir (idempotent)
            cached_vocab_path = output_dir / "00a_generated_vocabulary.json"
            if cached_vocab_path.exists():
                vocab_data = json.loads(cached_vocab_path.read_text(encoding="utf-8"))
                _apply_vocab(vocab_data)
                log.info(
                    "Reusing cached vocabulary from %s: %d labels",
                    cached_vocab_path,
                    len(vocab_data.get("labels", [])),
                )
            else:
                task_spec = TaskSpec(
                    name=str(task_context.get("name") or task_context.get("description") or "Task"),
                    description=str(task_context.get("description") or ""),
                    objects=list(task_context.get("objects") or []),
                    expected_action_sequence=list(task_context.get("expected_action_sequence") or []),
                    setup_notes=str(task_context.get("setup_notes") or ""),
                )
                gen_cfg = VocabularyGenerationConfig(
                    max_extra_primitives=max(0, int(args.max_extra_primitives)),
                    max_labels=max(1, int(args.max_labels)),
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
                _apply_vocab(vocab_data)

                # Save to vocab_file if specified, otherwise to output dir
                save_path = vocab_file or cached_vocab_path
                save_path.parent.mkdir(parents=True, exist_ok=True)
                save_path.write_text(
                    json.dumps(vocab_data, indent=2, default=str),
                    encoding="utf-8",
                )
                log.info(
                    "Generated vocabulary: %d labels, %d groups → %s",
                    len(labels),
                    len(groups),
                    save_path,
                )

        return await run_local_pipeline(
            episode=episode,
            task_context=task_context,
            output_dir=output_dir,
            config=config,
            adapter_allowlist=adapter_allowlist,
            min_required_adapters=max(1, int(args.min_adapters)),
        )

    summary = asyncio.run(_run())

    logging.getLogger(__name__).info(
        "Pipeline completed: segments=%d boundaries=%d agreement=%.4f output=%s",
        int(summary.get("segments", 0) or 0),
        int(summary.get("boundaries", 0) or 0),
        float(summary.get("overall_agreement", 0.0) or 0.0),
        summary.get("output_dir"),
    )
    return 0


def _default_output_dir(dataset_root: Path, episode_index: int) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dataset_name = dataset_root.expanduser().resolve().name
    return (
        Path(__file__).resolve().parents[1]
        / "output"
        / dataset_name
        / f"episode_{episode_index:06d}"
        / f"run_{stamp}"
    )
