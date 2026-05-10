#!/usr/bin/env python3
"""Backfill missing QC metrics and re-apply task-level z-score flags.

Two modes:
  1. Re-run full QC analysis for episodes where key metrics are NULL
     (mean_jerk, alignment_score, etc.) — typically because the QC result
     was created before v2 metrics existed or edge stats were incomplete.
  2. Retroactive z-score pass across all tasks to normalize flags using
     task-level (not collection-level) statistics.

Idempotent: episodes that already have metrics are skipped in mode 1.
Mode 2 always runs after mode 1 to ensure z-scores reflect the latest data.

Run from teleop-manager root with backend venv:
  cd backend && PYTHONPATH=. uv run python ../scripts/backfill-qc-metrics.py [--dry-run] [--task ID] [--concurrency N]

Options:
  --dry-run              List episodes that need re-analysis without modifying
  --task ID              Limit to a specific task ID
  --collection ID        Limit to a specific collection ID
  --zscore-only          Skip re-analysis, only re-apply z-score flags
  --concurrency N        Parallel S3 analyses (default 16)
  --batch-size N         DB commit batch size (default 50)
  --database-url URL     Override TELEOP_DATABASE_URL
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

_env_path = ROOT / ".env"
if _env_path.exists():
    for line in _env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, val = line.partition("=")
            val = val.strip().strip("'\"")
            os.environ.setdefault(key, val)


def _apply_cli_overrides() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Backfill missing QC metrics and re-apply task-level z-score flags."
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--task", default=None, help="Limit to a specific task ID")
    parser.add_argument("--collection", default=None, help="Limit to a specific collection ID")
    parser.add_argument("--zscore-only", action="store_true", help="Skip re-analysis, only re-apply z-scores")
    parser.add_argument("--concurrency", type=int, default=16)
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args()

    if args.database_url:
        url = args.database_url.replace("sslmode=", "ssl=")
        os.environ["TELEOP_DATABASE_URL"] = url

    return args


async def run(
    dry_run: bool,
    task_id: str | None,
    collection_id: str | None,
    zscore_only: bool,
    concurrency: int,
    batch_size: int,
) -> None:
    import asyncio
    import json
    import time
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import dataclass
    from datetime import datetime, timezone

    import boto3
    from sqlalchemy import select, distinct

    from core.domains.episode.model import Episode
    from core.domains.collection.model import TaskCollection
    from core.domains.upload.model import DatasetUpload, QcResult
    from core.infrastructure.database import async_session_factory
    from core.infrastructure.config import (
        MINIO_BUCKET,
        get_r2_s3_config,
        get_s3_config,
        get_s3_config_for_facility,
        settings,
    )
    from core.domains.qc.analysis import (
        QcMetrics,
        run_qc_analysis,
        try_load_edge_qc_stats,
        edge_stats_to_metrics,
    )
    from core.domains.episode.lifecycle import retroactive_zscore_pass

    t0 = time.monotonic()

    # ---- Phase 1: Re-run analysis for QC results with missing metrics ----
    reanalyzed = 0
    failed = 0
    affected_task_ids: set[str] = set()

    if not zscore_only:
        # Find QC results where key metrics are NULL
        query = (
            select(QcResult.id, Episode.id, Episode.episode_index,
                   Episode.frame_count, Episode.duration_secs,
                   DatasetUpload.id, DatasetUpload.s3_prefix,
                   DatasetUpload.s3_bucket, DatasetUpload.cloud_sync_status,
                   DatasetUpload.facility_id,
                   TaskCollection.task_id)
            .join(Episode, QcResult.episode_id == Episode.id)
            .join(TaskCollection, Episode.collection_id == TaskCollection.id)
            .join(DatasetUpload, DatasetUpload.episode_id == Episode.id)
            .where(Episode.status == "completed")
            .where(DatasetUpload.status.in_(("completed", "verified")))
            .where(QcResult.status.in_(("pending", "needs_review", "flagged")))
            .where(QcResult.mean_jerk.is_(None))
            .order_by(Episode.created_at)
        )

        if task_id:
            query = query.where(TaskCollection.task_id == task_id)
        if collection_id:
            query = query.where(Episode.collection_id == collection_id)

        async with async_session_factory() as db:
            result = await db.execute(query)
            rows = result.all()

        total = len(rows)
        print(f"Phase 1: Found {total} QC result(s) with missing metrics.")

        if dry_run:
            tasks_breakdown: dict[str, int] = {}
            for row in rows:
                tid = row[10]  # task_id
                tasks_breakdown[tid] = tasks_breakdown.get(tid, 0) + 1
            if tasks_breakdown:
                print("\nBreakdown by task:")
                for tid, count in sorted(tasks_breakdown.items(), key=lambda x: -x[1]):
                    print(f"  {tid}: {count} episodes")
        elif total > 0:
            # Build S3 clients once
            r2_client = boto3.client("s3", **get_r2_s3_config())
            minio_client = None
            try:
                minio_client = boto3.client("s3", **get_s3_config())
            except Exception:
                pass

            # Resolve facility S3 configs upfront
            facility_s3_clients: dict[str, object] = {}

            @dataclass
            class AnalysisJob:
                qc_id: str
                ep_id: str
                ep_index: int
                ep_frames: int
                ep_duration: float
                s3_prefix: str
                s3_bucket: str | None
                cloud_sync_status: str
                facility_id: str | None
                task_id: str

            @dataclass
            class AnalysisResult:
                qc_id: str
                task_id: str
                metrics: QcMetrics | None
                error: str | None

            def _run_s3_analysis(job: AnalysisJob) -> AnalysisResult:
                """Run QC analysis (S3 reads + numpy) — called in thread pool."""
                try:
                    if job.cloud_sync_status == "direct":
                        s3_client = r2_client
                        bucket = job.s3_bucket or settings.r2_bucket_name
                    elif minio_client:
                        s3_client = minio_client
                        bucket = job.s3_bucket or MINIO_BUCKET
                    else:
                        return AnalysisResult(job.qc_id, job.task_id, None, "No S3 client")

                    # Try edge stats first
                    edge = try_load_edge_qc_stats(s3_client, bucket, job.s3_prefix)
                    if edge is not None and edge.mean_jerk is not None:
                        m = edge_stats_to_metrics(edge)
                        existing = m.notes or ""
                        m.notes = (
                            f"edge_computed; backfill; {existing}".strip("; ")
                            if existing else "edge_computed; backfill"
                        )
                        m.finalize()
                        return AnalysisResult(job.qc_id, job.task_id, m, None)

                    # Read target fps
                    target_fps = None
                    try:
                        resp = s3_client.get_object(
                            Bucket=bucket,
                            Key=f"{job.s3_prefix}/meta/info.json",
                        )
                        info = json.loads(resp["Body"].read())
                        fps = info.get("fps")
                        if fps is not None:
                            target_fps = int(fps)
                    except Exception:
                        pass

                    metrics = run_qc_analysis(
                        s3_client=s3_client,
                        bucket=bucket,
                        s3_prefix=job.s3_prefix,
                        episode_index=job.ep_index,
                        frame_count=job.ep_frames,
                        duration_secs=job.ep_duration,
                        target_fps=target_fps,
                    )
                    # Tag as backfill
                    existing = metrics.notes or ""
                    if "backfill" not in existing:
                        metrics.notes = f"{existing}; backfill".strip("; ")
                    metrics.finalize()
                    return AnalysisResult(job.qc_id, job.task_id, metrics, None)

                except Exception as e:
                    return AnalysisResult(job.qc_id, job.task_id, None, str(e)[:200])

            # Build all jobs from query results
            jobs = [
                AnalysisJob(
                    qc_id=row[0], ep_id=row[1], ep_index=row[2],
                    ep_frames=row[3], ep_duration=row[4],
                    s3_prefix=row[6], s3_bucket=row[7],
                    cloud_sync_status=row[8], facility_id=row[9],
                    task_id=row[10],
                )
                for row in rows
            ]

            # Phase 1a: Run S3 analysis in thread pool (high concurrency, no DB)
            print(f"  Running S3 analysis with {concurrency} threads...")
            analysis_results: list[AnalysisResult] = []
            executor = ThreadPoolExecutor(max_workers=concurrency)
            loop = asyncio.get_event_loop()

            for start in range(0, total, batch_size):
                chunk = jobs[start : start + batch_size]
                futures = [
                    loop.run_in_executor(executor, _run_s3_analysis, job)
                    for job in chunk
                ]
                results = await asyncio.gather(*futures)
                analysis_results.extend(results)
                done = min(start + batch_size, total)
                elapsed = time.monotonic() - t0
                rate = done / elapsed if elapsed > 0 else 0
                eta = (total - done) / rate if rate > 0 else 0
                ok_count = sum(1 for r in results if r.metrics is not None)
                err_count = sum(1 for r in results if r.error is not None)
                print(f"  Analyzed {done}/{total}  ({rate:.1f} ep/s, ~{eta:.0f}s remaining, batch: {ok_count} ok, {err_count} err)")

            executor.shutdown(wait=False)

            # Phase 1b: Write results to DB (single session, sequential)
            successful = [r for r in analysis_results if r.metrics is not None]
            errors = [r for r in analysis_results if r.error is not None]

            if errors:
                print(f"\n  {len(errors)} analysis failures:")
                for r in errors[:10]:
                    print(f"    QC {r.qc_id}: {r.error}")
                if len(errors) > 10:
                    print(f"    ... and {len(errors) - 10} more")

            print(f"\n  Writing {len(successful)} results to DB...")
            now = datetime.now(timezone.utc)
            async with async_session_factory() as db:
                for i, r in enumerate(successful):
                    try:
                        qc = await db.get(QcResult, r.qc_id)
                        if not qc:
                            failed += 1
                            continue
                        m = r.metrics
                        qc.status = m.status
                        qc.manifest_verified = m.manifest_verified
                        qc.hz_variance = m.hz_variance
                        qc.dropped_frames = m.dropped_frames
                        qc.frozen_frame_count = m.frozen_frame_count
                        qc.alignment_score = m.alignment_score
                        qc.mean_jerk = m.mean_jerk
                        qc.max_jerk = m.max_jerk
                        qc.mean_action_norm = m.mean_action_norm
                        qc.max_action_norm = m.max_action_norm
                        qc.idle_frame_count = m.idle_frame_count
                        qc.start_state = m.start_state
                        qc.end_state = m.end_state
                        qc.video_frame_aligned = m.video_frame_aligned
                        qc.video_frame_count = m.video_frame_count
                        qc.parquet_frame_count = m.parquet_frame_count
                        qc.notes = m.notes
                        qc.auto_checked_at = now
                        affected_task_ids.add(r.task_id)
                        reanalyzed += 1
                    except Exception as e:
                        print(f"    DB write failed for QC {r.qc_id}: {e}")
                        failed += 1

                    # Commit in batches
                    if (i + 1) % batch_size == 0:
                        await db.commit()
                        print(f"    Committed {i + 1}/{len(successful)}")

                await db.commit()
                print(f"    Committed {len(successful)}/{len(successful)}")

            failed += len(errors)

    # ---- Phase 2: Task-level retroactive z-score pass ----
    if not dry_run:
        async with async_session_factory() as db:
            if task_id:
                all_task_ids = {task_id}
            elif collection_id:
                result = await db.execute(
                    select(TaskCollection.task_id)
                    .where(TaskCollection.id == collection_id)
                )
                row = result.scalar_one_or_none()
                all_task_ids = {row} if row else set()
            else:
                result = await db.execute(
                    select(distinct(TaskCollection.task_id))
                    .join(Episode, Episode.collection_id == TaskCollection.id)
                    .join(QcResult, QcResult.episode_id == Episode.id)
                    .where(QcResult.mean_jerk.isnot(None))
                )
                all_task_ids = {r[0] for r in result.all()}

        all_task_ids |= affected_task_ids

        print(f"\nPhase 2: Re-applying task-level z-score flags for {len(all_task_ids)} task(s)...")

        async with async_session_factory() as db:
            zscore_updated = 0
            for tid in all_task_ids:
                result = await db.execute(
                    select(TaskCollection.id)
                    .where(TaskCollection.task_id == tid)
                    .limit(1)
                )
                cid = result.scalar_one_or_none()
                if not cid:
                    continue
                try:
                    updated = await retroactive_zscore_pass(db, cid)
                    zscore_updated += updated
                    if updated:
                        print(f"  Task {tid}: {updated} episode(s) updated")
                except Exception as e:
                    print(f"  Z-score failed for task {tid}: {e}")
                    await db.rollback()

            if zscore_updated:
                await db.commit()

        elapsed = time.monotonic() - t0
        print(
            f"\nDone in {elapsed:.0f}s: {reanalyzed} re-analyzed, {failed} failed, "
            f"{zscore_updated} z-score updates across {len(all_task_ids)} task(s)."
        )
    else:
        print("\nDry run — no changes made.")


def main() -> None:
    args = _apply_cli_overrides()

    db_url = os.environ.get("TELEOP_DATABASE_URL", "")
    if db_url:
        from urllib.parse import urlparse
        parsed = urlparse(db_url)
        safe = f"{parsed.scheme}://{parsed.username}:***@{parsed.hostname}:{parsed.port}{parsed.path}"
        print(f"Target database: {safe}")

    import asyncio
    asyncio.run(run(
        dry_run=args.dry_run,
        task_id=args.task,
        collection_id=args.collection,
        zscore_only=args.zscore_only,
        concurrency=args.concurrency,
        batch_size=args.batch_size,
    ))


if __name__ == "__main__":
    main()
