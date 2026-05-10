#!/usr/bin/env python3
"""Download specific episodes from HuggingFace for annotation benchmarking.

Downloads only the files needed for each episode (parquet + videos + metadata),
not the full datasets. Supports resume via file existence check.

Usage:
    python benchmark/download_episodes.py --manifest benchmark/demo_manifest.json --output benchmark/data
    python benchmark/download_episodes.py --manifest benchmark/demo_manifest.json --output benchmark/data --verify
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from huggingface_hub import hf_hub_download

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


def download_episode(
    episode: dict,
    output_root: Path,
    *,
    force: bool = False,
) -> dict:
    """Download all files for a single episode.

    Returns dict with download status and file paths.
    """
    dataset = episode["dataset"]
    ep_idx = episode["episode_index"]
    chunk_idx = episode.get("chunk_index", 0)
    camera_names = episode.get("camera_names", [])
    revision = episode.get("revision", None)
    ep_id = episode["id"]

    # Local directory: output_root/<ep_id>/
    ep_dir = output_root / ep_id
    ep_dir.mkdir(parents=True, exist_ok=True)

    # Files to download
    ep_file = f"episode_{ep_idx:06d}"
    chunk_dir = f"chunk-{chunk_idx:03d}"

    files_to_download = {
        "parquet": f"data/{chunk_dir}/{ep_file}.parquet",
        "meta_info": "meta/info.json",
        "meta_tasks": "meta/tasks.jsonl",
        "meta_episodes": "meta/episodes.jsonl",
    }

    # Video files — one per camera
    for cam in camera_names:
        files_to_download[f"video_{cam}"] = (
            f"videos/{chunk_dir}/{cam}/{ep_file}.mp4"
        )

    results = {"id": ep_id, "dataset": dataset, "files": {}, "errors": []}
    downloaded = 0
    skipped = 0

    for key, repo_path in files_to_download.items():
        # Determine local path
        local_path = ep_dir / repo_path

        if local_path.exists() and not force:
            results["files"][key] = str(local_path)
            skipped += 1
            continue

        try:
            # Download to HF cache, then symlink/copy to our structure
            cached = hf_hub_download(
                repo_id=dataset,
                filename=repo_path,
                repo_type="dataset",
                revision=revision,
            )

            # Copy to local structure
            local_path.parent.mkdir(parents=True, exist_ok=True)
            import shutil
            shutil.copy2(cached, local_path)

            results["files"][key] = str(local_path)
            downloaded += 1

        except Exception as e:
            err_msg = f"{key}: {e}"
            # meta/tasks.jsonl might not exist for single-task datasets — not fatal
            if key in ("meta_tasks", "meta_episodes"):
                logger.debug("Optional file missing for %s: %s", ep_id, err_msg)
            else:
                results["errors"].append(err_msg)
                logger.error("Failed to download %s for %s: %s", key, ep_id, e)

    results["downloaded"] = downloaded
    results["skipped"] = skipped
    results["status"] = "ok" if not results["errors"] else "partial"

    return results


def verify_episode(episode: dict, output_root: Path) -> list[str]:
    """Verify downloaded episode files are readable."""
    issues = []
    ep_dir = output_root / episode["id"]

    # Check parquet
    parquet_path = (
        ep_dir / "data" / f"chunk-{episode.get('chunk_index', 0):03d}"
        / f"episode_{episode['episode_index']:06d}.parquet"
    )
    if not parquet_path.exists():
        issues.append(f"Missing parquet: {parquet_path}")
    else:
        try:
            import pyarrow.parquet as pq
            pf = pq.ParquetFile(parquet_path)
            n_rows = pf.metadata.num_rows
            if n_rows == 0:
                issues.append(f"Empty parquet: {parquet_path}")
            else:
                logger.info("  Parquet OK: %d rows", n_rows)
        except Exception as e:
            issues.append(f"Corrupt parquet: {e}")

    # Check videos
    for cam in episode.get("camera_names", []):
        video_path = (
            ep_dir / "videos" / f"chunk-{episode.get('chunk_index', 0):03d}"
            / cam / f"episode_{episode['episode_index']:06d}.mp4"
        )
        if not video_path.exists():
            issues.append(f"Missing video: {cam}")
        else:
            try:
                import av
                container = av.open(str(video_path))
                stream = container.streams.video[0]
                n_frames = stream.frames
                container.close()
                logger.info("  Video %s OK: %s frames", cam, n_frames or "unknown")
            except Exception as e:
                issues.append(f"Corrupt video {cam}: {e}")

    return issues


def main():
    parser = argparse.ArgumentParser(description="Download episodes for annotation benchmarking")
    parser.add_argument(
        "--manifest", required=True, type=Path,
        help="Path to episode manifest JSON file",
    )
    parser.add_argument(
        "--output", required=True, type=Path,
        help="Output directory for downloaded data",
    )
    parser.add_argument("--force", action="store_true", help="Re-download existing files")
    parser.add_argument("--verify", action="store_true", help="Verify downloaded files")
    parser.add_argument("--episode", type=str, help="Download only this episode ID")
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text())
    episodes = manifest["episodes"]

    if args.episode:
        episodes = [e for e in episodes if e["id"] == args.episode]
        if not episodes:
            logger.error("Episode %s not found in manifest", args.episode)
            sys.exit(1)

    output = args.output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)

    logger.info("Downloading %d episodes to %s", len(episodes), output)
    total_downloaded = 0
    total_skipped = 0
    errors = []

    for i, episode in enumerate(episodes, 1):
        ep_id = episode["id"]
        logger.info(
            "[%d/%d] %s — %s (%s, %dfps, %d cams)",
            i, len(episodes), ep_id, episode.get("task_description", "")[:60],
            episode["robot_type"], episode["fps"], len(episode.get("camera_names", [])),
        )

        result = download_episode(episode, output, force=args.force)
        total_downloaded += result["downloaded"]
        total_skipped += result["skipped"]

        if result["errors"]:
            errors.extend(result["errors"])
            logger.warning("  %s: %d errors", ep_id, len(result["errors"]))
        else:
            logger.info(
                "  %s: %d downloaded, %d skipped",
                ep_id, result["downloaded"], result["skipped"],
            )

        if args.verify:
            issues = verify_episode(episode, output)
            if issues:
                for issue in issues:
                    logger.warning("  VERIFY: %s", issue)
            else:
                logger.info("  VERIFY: all files OK")

        # Rate limit between datasets
        if i < len(episodes):
            time.sleep(0.5)

    logger.info("Done: %d downloaded, %d skipped, %d errors", total_downloaded, total_skipped, len(errors))
    if errors:
        logger.error("Errors encountered:")
        for err in errors:
            logger.error("  %s", err)
        sys.exit(1)


if __name__ == "__main__":
    main()
