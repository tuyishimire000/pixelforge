"""Dataset insights computation — autocorrelation, variance, PCA.

Computed over ALL episodes in a dataset for full representativeness.
Called during aggregation (primary) or as arq fallback for legacy datasets.
"""
import io
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import numpy as np
import pyarrow.parquet as pq

from core.infrastructure.s3_keys import parquet_key as make_parquet_key

logger = logging.getLogger(__name__)

_MAX_WORKERS = 12
_MAX_LAGS = 50
_PCA_DOWNSAMPLE_FRAMES = 100


# ── Public API ────────────────────────────────────────────────────────────────


def compute_and_upload_insights(
    s3,
    bucket: str,
    s3_prefix: str,
    total_episodes: int,
) -> None:
    """Download all episode parquets, compute insights, upload result JSON.

    Called from the aggregation pipeline after metadata is regenerated.
    All episodes live at {s3_prefix}/data/chunk-000/episode_{idx:06d}.parquet.
    """
    t0 = time.monotonic()

    # 1. Download and extract state/action arrays in parallel
    episode_data = _download_episode_columns(s3, bucket, s3_prefix, total_episodes)
    if not episode_data:
        logger.warning("No episode data extracted for insights, skipping")
        return

    # 2. Compute insights
    result: dict = {"computed_at": datetime.now(timezone.utc).isoformat()}

    state_arrays = [d["state"] for d in episode_data if d["state"] is not None]
    action_arrays = [d["action"] for d in episode_data if d["action"] is not None]

    if action_arrays:
        result["action_autocorrelation"] = _compute_autocorrelation_all(action_arrays)
        result["action_dimension_variance"] = _compute_dimension_variance(action_arrays)

    if state_arrays:
        result["state_autocorrelation"] = _compute_autocorrelation_all(state_arrays)
        result["state_dimension_variance"] = _compute_dimension_variance(state_arrays)

    if state_arrays:
        pca_result = _compute_pca(state_arrays, [d["index"] for d in episode_data if d["state"] is not None])
        if pca_result:
            result["state_pca"] = pca_result["points"]
            result["explained_variance"] = pca_result["explained_variance"]

    # 3. Upload to S3
    insights_key = f"{s3_prefix}/meta/analytics_insights.json"
    s3.put_object(
        Bucket=bucket,
        Key=insights_key,
        Body=json.dumps(result, default=str).encode(),
        ContentType="application/json",
    )

    elapsed = time.monotonic() - t0
    logger.info(
        "Dataset insights computed: %d episodes, %.1fs",
        len(episode_data), elapsed,
    )


# ── Download & extract ────────────────────────────────────────────────────────


def _download_episode_columns(
    s3, bucket: str, s3_prefix: str, total_episodes: int,
) -> list[dict]:
    """Download parquets and extract observation.state + action columns."""
    results: list[dict] = []

    def _read_one(episode_index: int) -> dict | None:
        parquet_key = make_parquet_key(s3_prefix, episode_index)
        try:
            resp = s3.get_object(Bucket=bucket, Key=parquet_key)
            raw = io.BytesIO(resp["Body"].read())
            # Only request columns that exist in the file
            schema = pq.read_schema(raw)
            raw.seek(0)
            available = set(schema.names)
            wanted = [c for c in ("observation.state", "action") if c in available]
            if not wanted:
                logger.warning(
                    "Episode %d has no observation.state or action columns (has: %s)",
                    episode_index, sorted(available),
                )
                return None
            table = pq.read_table(raw, columns=wanted)
            state = _extract_list_column(table, "observation.state")
            action = _extract_list_column(table, "action")
            return {"index": episode_index, "state": state, "action": action}
        except Exception:
            logger.warning("Could not read parquet for episode %d: %s", episode_index, parquet_key, exc_info=True)
            return None

    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        futures = {pool.submit(_read_one, i): i for i in range(total_episodes)}
        for future in as_completed(futures):
            result = future.result()
            if result and (result["state"] is not None or result["action"] is not None):
                results.append(result)

    results.sort(key=lambda d: d["index"])
    return results


def _extract_list_column(table, col_name: str) -> np.ndarray | None:
    """Extract a list<float> column as a 2D numpy array (frames × dims)."""
    if col_name not in table.column_names:
        return None
    col = table.column(col_name)
    try:
        data = [row.as_py() for row in col]
        if not data or data[0] is None:
            return None
        return np.array(data, dtype=np.float64)
    except Exception:
        logger.warning("Failed to extract column %s (%d rows): %s", col_name, len(col), col.type, exc_info=True)
        return None


# ── Autocorrelation ───────────────────────────────────────────────────────────


def _autocorrelation_fft(signal: np.ndarray) -> np.ndarray:
    """FFT-based normalized autocorrelation of a 1D signal."""
    n = len(signal)
    if n < 2:
        return np.array([1.0])
    signal = signal - np.mean(signal)
    var = np.var(signal)
    if var < 1e-12:
        return np.ones(min(n, _MAX_LAGS + 1))
    fft = np.fft.fft(signal, n=2 * n)
    power = np.abs(fft) ** 2
    autocorr = np.fft.ifft(power)[:n].real
    autocorr /= autocorr[0]
    return autocorr[: _MAX_LAGS + 1]


def _compute_autocorrelation_all(arrays: list[np.ndarray]) -> list[dict]:
    """Average autocorrelation across all episodes, per dimension."""
    if not arrays:
        return []
    dims = arrays[0].shape[1]
    per_dim: list[list[np.ndarray]] = [[] for _ in range(dims)]

    for arr in arrays:
        if arr.shape[1] != dims:
            continue
        for d in range(dims):
            ac = _autocorrelation_fft(arr[:, d])
            per_dim[d].append(ac)

    results = []
    for d in range(dims):
        if not per_dim[d]:
            continue
        # Pad to same length and average
        max_len = max(len(ac) for ac in per_dim[d])
        padded = np.zeros((len(per_dim[d]), max_len))
        for i, ac in enumerate(per_dim[d]):
            padded[i, : len(ac)] = ac
        avg = np.mean(padded, axis=0)
        results.append({
            "dimension_index": d,
            "lags": list(range(max_len)),
            "values": [round(float(v), 4) for v in avg],
        })

    return results


# ── Variance ──────────────────────────────────────────────────────────────────


def _compute_dimension_variance(arrays: list[np.ndarray]) -> list[dict]:
    """Compute cross-episode variance per dimension (variance of per-episode means)."""
    if not arrays:
        return []
    dims = arrays[0].shape[1]
    per_dim_means: list[list[float]] = [[] for _ in range(dims)]

    for arr in arrays:
        if arr.shape[1] != dims:
            continue
        for d in range(dims):
            per_dim_means[d].append(float(np.mean(arr[:, d])))

    return [
        {"dimension_index": d, "mean_variance": round(float(np.var(per_dim_means[d])), 6)}
        for d in range(dims)
        if per_dim_means[d]
    ]


# ── PCA ───────────────────────────────────────────────────────────────────────


def _compute_pca(
    arrays: list[np.ndarray],
    episode_indices: list[int],
) -> dict | None:
    """PCA on downsampled state trajectories → 2D coordinates per episode."""
    if len(arrays) < 3:
        return None

    dims = arrays[0].shape[1]
    features = []

    for arr in arrays:
        if arr.shape[1] != dims:
            return None
        # Downsample to fixed number of frames
        n = len(arr)
        if n <= _PCA_DOWNSAMPLE_FRAMES:
            downsampled = arr
        else:
            indices = np.linspace(0, n - 1, _PCA_DOWNSAMPLE_FRAMES, dtype=int)
            downsampled = arr[indices]
        # Flatten to 1D feature vector (frames × dims)
        features.append(downsampled.flatten())

    # Pad/truncate to same length (in case episodes have different frame counts)
    max_len = max(len(f) for f in features)
    feature_matrix = np.zeros((len(features), max_len))
    for i, f in enumerate(features):
        feature_matrix[i, : len(f)] = f

    # Center
    centered = feature_matrix - np.mean(feature_matrix, axis=0)

    # SVD for PCA
    try:
        U, S, Vt = np.linalg.svd(centered, full_matrices=False)
        # Project onto first 2 components
        coords = centered @ Vt[:2].T
        total_var = np.sum(S ** 2)
        explained = [(float(S[i] ** 2) / total_var) if total_var > 0 else 0.0 for i in range(min(2, len(S)))]
    except np.linalg.LinAlgError:
        return None

    points = [
        {"episode_index": idx, "x": round(float(coords[i, 0]), 4), "y": round(float(coords[i, 1]), 4)}
        for i, idx in enumerate(episode_indices)
    ]

    return {
        "points": points,
        "explained_variance": [round(v, 4) for v in explained],
    }
