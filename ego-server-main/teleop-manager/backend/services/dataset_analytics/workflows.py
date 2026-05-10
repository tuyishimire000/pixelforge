"""Dataset analytics workflows: aggregate QC stats and episode metrics across a dataset."""
import json
import logging
from collections import defaultdict

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import get_s3_config, get_r2_s3_config, settings, MINIO_BUCKET
from core.infrastructure.s3 import async_get_object
from core.models import DatasetEpisode, Episode, QcResult, TaskCollection, TaskDataset, User

logger = logging.getLogger(__name__)


METRIC_FIELDS = [
    "hz_variance", "alignment_score", "dropped_frames", "frozen_frame_count",
    "mean_jerk", "max_jerk", "mean_action_norm", "max_action_norm", "idle_frame_count",
]


def _compute_stats(values: list[float]) -> dict:
    """Compute aggregate stats from a list of numeric values."""
    arr = np.array(values, dtype=np.float64)
    return {
        "mean": round(float(np.mean(arr)), 4),
        "std": round(float(np.std(arr)), 4),
        "min": round(float(np.min(arr)), 4),
        "max": round(float(np.max(arr)), 4),
        "p5": round(float(np.percentile(arr, 5)), 4),
        "p95": round(float(np.percentile(arr, 95)), 4),
        "count": len(arr),
    }


def _compute_histogram(values: list[float], bin_count: int) -> list[dict]:
    """Compute histogram bins for a list of values."""
    arr = np.array(values, dtype=np.float64)
    counts, edges = np.histogram(arr, bins=bin_count)
    return [
        {"bin_start": round(float(edges[i]), 4), "bin_end": round(float(edges[i + 1]), 4), "count": int(counts[i])}
        for i in range(len(counts))
    ]


def _build_distribution(values: list[float], bin_count: int) -> dict | None:
    """Build a MetricDistribution dict from raw values."""
    if not values:
        return None
    return {
        "stats": _compute_stats(values),
        "histogram": _compute_histogram(values, bin_count),
    }


async def compute_dataset_overview(db: AsyncSession, dataset_id: str, bin_count: int = 20) -> dict | None:
    """Compute aggregate QC stats + histograms for all episodes in a dataset."""
    # Verify dataset exists
    dataset = await db.get(TaskDataset, dataset_id)
    if dataset is None:
        return None

    # Fetch all QC results + episode data for this dataset
    rows = (await db.execute(
        select(QcResult, Episode)
        .select_from(DatasetEpisode)
        .join(Episode, DatasetEpisode.episode_id == Episode.id)
        .outerjoin(QcResult, QcResult.episode_id == Episode.id)
        .where(DatasetEpisode.dataset_id == dataset_id)
    )).all()

    # Count total episodes (including those without QC)
    total_episodes = len(rows)
    episodes_with_qc = sum(1 for qc, _ in rows if qc is not None)

    # QC status breakdown
    status_counts: dict[str, int] = defaultdict(int)
    metric_values: dict[str, list[float]] = {f: [] for f in METRIC_FIELDS}
    duration_values: list[float] = []
    start_states: list[list[float]] = []
    end_states: list[list[float]] = []

    for qc, ep in rows:
        if qc is not None:
            status_counts[qc.status] += 1
            for field in METRIC_FIELDS:
                val = getattr(qc, field, None)
                if val is not None:
                    metric_values[field].append(float(val))
            if qc.start_state and isinstance(qc.start_state, list):
                start_states.append(qc.start_state)
            if qc.end_state and isinstance(qc.end_state, list):
                end_states.append(qc.end_state)
        if ep.duration_secs is not None and ep.duration_secs > 0:
            duration_values.append(ep.duration_secs)

    result = {
        "dataset_id": dataset_id,
        "dataset_status": dataset.status,
        "episode_count": total_episodes,
        "episodes_with_qc": episodes_with_qc,
        "qc_status_counts": dict(status_counts),
        "duration": _build_distribution(duration_values, bin_count),
        "start_states": start_states if start_states else None,
        "end_states": end_states if end_states else None,
    }

    for field in METRIC_FIELDS:
        result[field] = _build_distribution(metric_values[field], bin_count)

    return result


async def compute_dataset_episodes(db: AsyncSession, dataset_id: str) -> dict | None:
    """Fetch per-episode metrics + operator aggregates for a dataset."""
    dataset = await db.get(TaskDataset, dataset_id)
    if dataset is None:
        return None

    rows = (await db.execute(
        select(
            DatasetEpisode.dataset_index,
            Episode.id.label("episode_id"),
            Episode.episode_index,
            Episode.duration_secs,
            Episode.created_at,
            TaskCollection.name.label("collection_name"),
            TaskCollection.assigned_operator_id,
            User.display_name.label("operator_name"),
            QcResult.status.label("qc_status"),
            QcResult.hz_variance,
            QcResult.alignment_score,
            QcResult.mean_jerk,
            QcResult.mean_action_norm,
            QcResult.frozen_frame_count,
            QcResult.idle_frame_count,
        )
        .select_from(DatasetEpisode)
        .join(Episode, DatasetEpisode.episode_id == Episode.id)
        .join(TaskCollection, Episode.collection_id == TaskCollection.id)
        .outerjoin(User, TaskCollection.assigned_operator_id == User.id)
        .outerjoin(QcResult, QcResult.episode_id == Episode.id)
        .where(DatasetEpisode.dataset_id == dataset_id)
        .order_by(DatasetEpisode.dataset_index)
    )).all()

    episodes = []
    operator_data: dict[str, dict] = defaultdict(lambda: {
        "episode_count": 0, "durations": [], "jerks": [], "alignments": [],
        "approved": 0, "rejected": 0,
    })

    for row in rows:
        ep = {
            "episode_id": row.episode_id,
            "episode_index": row.episode_index,
            "dataset_index": row.dataset_index,
            "collection_name": row.collection_name,
            "operator_name": row.operator_name,
            "duration_secs": row.duration_secs or 0.0,
            "qc_status": row.qc_status,
            "hz_variance": row.hz_variance,
            "alignment_score": row.alignment_score,
            "mean_jerk": row.mean_jerk,
            "mean_action_norm": row.mean_action_norm,
            "frozen_frame_count": row.frozen_frame_count,
            "idle_frame_count": row.idle_frame_count,
            "recorded_at": row.created_at.isoformat() if row.created_at else None,
        }
        episodes.append(ep)

        op_name = row.operator_name or "Unknown"
        op = operator_data[op_name]
        op["episode_count"] += 1
        if row.duration_secs:
            op["durations"].append(row.duration_secs)
        if row.mean_jerk is not None:
            op["jerks"].append(row.mean_jerk)
        if row.alignment_score is not None:
            op["alignments"].append(row.alignment_score)
        if row.qc_status == "approved":
            op["approved"] += 1
        elif row.qc_status == "rejected":
            op["rejected"] += 1

    operators = []
    for name, data in sorted(operator_data.items(), key=lambda x: -x[1]["episode_count"]):
        operators.append({
            "operator_name": name,
            "episode_count": data["episode_count"],
            "mean_duration": round(float(np.mean(data["durations"])), 2) if data["durations"] else 0.0,
            "mean_jerk": round(float(np.mean(data["jerks"])), 4) if data["jerks"] else None,
            "mean_alignment": round(float(np.mean(data["alignments"])), 4) if data["alignments"] else None,
            "approved_count": data["approved"],
            "rejected_count": data["rejected"],
        })

    return {
        "dataset_id": dataset_id,
        "total_count": len(episodes),
        "episodes": episodes,
        "operators": operators,
    }


async def get_dataset_insights(db: AsyncSession, dataset_id: str) -> dict | None:
    """Return pre-computed insights from S3, or status indicating they need computation."""
    dataset = await db.get(TaskDataset, dataset_id)
    if dataset is None:
        return None

    if not dataset.s3_prefix:
        return {"dataset_id": dataset_id, "status": "not_computed"}

    # Try to read cached insights from S3
    insights_key = f"{dataset.s3_prefix}/meta/analytics_insights.json"
    s3_config = get_r2_s3_config() if settings.r2_bucket_name else get_s3_config()
    bucket = dataset.s3_bucket or (settings.r2_bucket_name if settings.r2_bucket_name else MINIO_BUCKET)

    try:
        data = await async_get_object(s3_config, bucket, insights_key)
        if data is not None:
            raw = json.loads(data)
            # Map S3 JSON keys to the frontend schema
            insights: dict = {
                "dataset_id": dataset_id,
                "status": "ready",
                "action_autocorrelation": raw.get("action_autocorrelation"),
                "state_autocorrelation": raw.get("state_autocorrelation"),
                "action_variance": raw.get("action_dimension_variance"),
                "state_variance": raw.get("state_dimension_variance"),
                "pca_start_states": raw.get("state_pca"),
                "pca_end_states": None,
                "pca_explained_variance": raw.get("explained_variance"),
                "error_message": None,
            }
            return insights
    except Exception:
        logger.debug("No cached insights for dataset %s", dataset_id)

    return {"dataset_id": dataset_id, "status": "not_computed"}
