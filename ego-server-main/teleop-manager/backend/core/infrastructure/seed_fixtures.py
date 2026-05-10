"""Generate synthetic episodes with real S3 objects for fast local dev.

Runs after seed.py. For each seeded data_collection TaskCollection, generates
synthetic episodes with tiny H.264 videos, parquet files, and QC proxy videos
in MinIO — so the webapp shows playable content without touching prod.

Idempotent: uses get_or_create on (collection_id, episode_index). Safe to re-run.

No new dependencies — ffmpeg, pyarrow, boto3, numpy are already present.
"""
import asyncio
import io
import json
import math
import random
import subprocess
import tempfile
import uuid
from pathlib import Path

import boto3
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import MINIO_BUCKET, get_s3_config
from core.infrastructure.database import async_session_factory, engine
from core.infrastructure.s3_keys import parquet_key as make_parquet_key, video_key as make_video_key
from core.models import Base, DatasetUpload, Episode, QcResult, Task, TaskCollection


EPISODES_PER_COLLECTION = 5
FRAME_COUNT = 90
DURATION_SECS = 3.0
FPS = 30
VIDEO_W, VIDEO_H = 480, 320
PROXY_W, PROXY_H = 320, 240

# Distinct colors per camera so they're visually distinguishable
CAMERA_COLORS = [
    "0x3B82F6",  # blue
    "0xEF4444",  # red
    "0x22C55E",  # green
    "0xF59E0B",  # amber
]

QC_STATUSES = ["needs_review"] * 6 + ["approved"] * 2 + ["flagged"] * 1 + ["rejected"] * 1


def _s3_client():
    return boto3.client("s3", **get_s3_config())


def _ensure_bucket(client, bucket: str):
    """Create bucket if it doesn't exist (MinIO)."""
    try:
        client.head_bucket(Bucket=bucket)
    except client.exceptions.ClientError:
        try:
            client.create_bucket(Bucket=bucket)
        except Exception:
            pass  # may already exist via race


def _generate_video(width: int, height: int, fps: int, duration: float,
                    color: str, label: str) -> bytes:
    """Generate a tiny H.264 MP4 using ffmpeg lavfi (no input file needed).

    MP4 muxer requires seekable output, so we write to a temp file.
    """
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=True) as tmp:
        cmd = [
            "ffmpeg", "-y", "-f", "lavfi",
            "-i", (
                f"color=c={color}:s={width}x{height}:r={fps}:d={duration},"
                f"drawtext=text='{label}':fontsize=24:fontcolor=white"
                f":x=(w-text_w)/2:y=(h-text_h)/2"
            ),
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            tmp.name,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=30)
        if result.returncode != 0:
            # Fallback: try without drawtext (might not have freetype)
            cmd_simple = [
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", f"color=c={color}:s={width}x{height}:r={fps}:d={duration}",
                "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                tmp.name,
            ]
            result = subprocess.run(cmd_simple, capture_output=True, timeout=30)
            if result.returncode != 0:
                raise RuntimeError(f"ffmpeg failed: {result.stderr.decode()[-500:]}")
        return Path(tmp.name).read_bytes()


def _generate_parquet(frame_count: int, episode_index: int) -> bytes:
    """Generate a LeRobot v2.1 compatible parquet file with sine-wave trajectories."""
    t = np.linspace(0, 2 * math.pi, frame_count, dtype=np.float32)
    # 6-DOF state: sine waves at different phases
    state = np.column_stack([
        np.sin(t + i * math.pi / 3) for i in range(6)
    ])
    # Action: state derivative + noise
    action = np.diff(state, axis=0, prepend=state[:1]) + np.random.randn(frame_count, 6).astype(np.float32) * 0.01

    table = pa.table({
        "observation.state": [state[i].tolist() for i in range(frame_count)],
        "action": [action[i].tolist() for i in range(frame_count)],
        "episode_index": [episode_index] * frame_count,
        "frame_index": list(range(frame_count)),
        "timestamp": np.linspace(0, frame_count / 30.0, frame_count).tolist(),
    })

    buf = io.BytesIO()
    pq.write_table(table, buf)
    return buf.getvalue()


def _generate_info_json(collection_id: str, cameras: list[dict], total_episodes: int) -> bytes:
    """Generate a minimal LeRobot meta/info.json."""
    info = {
        "codebase_version": "v2.1",
        "robot_type": "teleop",
        "total_episodes": total_episodes,
        "total_frames": total_episodes * FRAME_COUNT,
        "fps": FPS,
        "features": {
            "observation.state": {"dtype": "float32", "shape": [6]},
            "action": {"dtype": "float32", "shape": [6]},
            **{
                f"observation.images.{cam['name']}": {
                    "dtype": "video",
                    "shape": [VIDEO_H, VIDEO_W, 3],
                    "video_info": {"video.fps": FPS, "video.codec": "av1"},
                }
                for cam in cameras
            },
        },
    }
    return json.dumps(info, indent=2).encode()


async def _get_data_collections(db: AsyncSession) -> list[tuple[TaskCollection, Task]]:
    """Return all data_collection task collections with their parent task."""
    stmt = (
        select(TaskCollection, Task)
        .join(Task, TaskCollection.task_id == Task.id)
        .where(Task.task_type == "data_collection")
    )
    result = await db.execute(stmt)
    return list(result.all())


async def seed_fixtures():
    """Generate synthetic episodes + S3 objects for all data_collection collections."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    s3 = _s3_client()
    _ensure_bucket(s3, MINIO_BUCKET)

    created_episodes = 0
    created_uploads = 0
    created_qc = 0

    async with async_session_factory() as db:
        pairs = await _get_data_collections(db)
        if not pairs:
            print("No data_collection task collections found — run seed.py first.")
            return

        for collection, task in pairs:
            cameras = (task.robot_config or {}).get("cameras", [{"name": "top", "type": "generic"}])

            for ep_idx in range(EPISODES_PER_COLLECTION):
                # Idempotent: check if episode already exists
                existing = (await db.execute(
                    select(Episode).where(
                        Episode.collection_id == collection.id,
                        Episode.episode_index == ep_idx,
                        Episode.status != "discarded",
                    )
                )).scalar_one_or_none()

                if existing:
                    continue

                episode_id = str(uuid.uuid4())
                s3_prefix = f"datasets/{collection.id}"

                # ── Generate and upload S3 objects ──────────────────────
                video_paths = {}
                for cam_i, cam in enumerate(cameras):
                    cam_name = cam.get("name", f"cam_{cam_i}")
                    color = CAMERA_COLORS[cam_i % len(CAMERA_COLORS)]
                    label = f"{cam_name} ep{ep_idx}"

                    video_data = _generate_video(VIDEO_W, VIDEO_H, FPS, DURATION_SECS, color, label)
                    vkey = make_video_key(s3_prefix, ep_idx, cam_name)
                    s3.put_object(Bucket=MINIO_BUCKET, Key=vkey, Body=video_data, ContentType="video/mp4")
                    video_paths[cam_name] = vkey

                # Parquet
                parquet_data = _generate_parquet(FRAME_COUNT, ep_idx)
                pkey = make_parquet_key(s3_prefix, ep_idx)
                s3.put_object(Bucket=MINIO_BUCKET, Key=pkey, Body=parquet_data,
                              ContentType="application/octet-stream")

                # QC proxy video (smaller resolution, first camera color)
                proxy_color = CAMERA_COLORS[0]
                proxy_label = f"proxy ep{ep_idx}"
                proxy_data = _generate_video(PROXY_W, PROXY_H, FPS, DURATION_SECS, proxy_color, proxy_label)
                proxy_key = f"proxy/{episode_id}.proxy.mp4"
                s3.put_object(Bucket=MINIO_BUCKET, Key=proxy_key, Body=proxy_data, ContentType="video/mp4")

                # ── DB records ──────────────────────────────────────────
                episode = Episode(
                    id=episode_id,
                    collection_id=collection.id,
                    station_id=collection.assigned_station_id,
                    operator_id=collection.assigned_operator_id,
                    episode_index=ep_idx,
                    status="completed",
                    frame_count=FRAME_COUNT,
                    duration_secs=DURATION_SECS,
                    video_paths=video_paths,
                    parquet_path=pkey,
                )
                db.add(episode)
                await db.flush()
                created_episodes += 1

                upload = DatasetUpload(
                    id=str(uuid.uuid4()),
                    episode_id=episode_id,
                    station_id=collection.assigned_station_id,
                    s3_bucket=MINIO_BUCKET,
                    s3_prefix=s3_prefix,
                    status="verified",
                    cloud_sync_status="local_only",
                    total_bytes=sum(len(_generate_video(1, 1, 1, 0.1, "0x000000", "")) for _ in [0]) if False else None,
                )
                db.add(upload)
                await db.flush()
                created_uploads += 1

                # QC result with mixed statuses and plausible metrics
                qc_status = random.choice(QC_STATUSES)
                qc = QcResult(
                    id=str(uuid.uuid4()),
                    episode_id=episode_id,
                    status=qc_status,
                    manifest_verified=True,
                    hz_variance=round(random.uniform(0.01, 0.15), 4),
                    dropped_frames=random.randint(0, 3),
                    alignment_score=round(random.uniform(0.85, 1.0), 4),
                    frozen_frame_count=random.randint(0, 2),
                    mean_jerk=round(random.uniform(0.5, 3.0), 4),
                    max_jerk=round(random.uniform(2.0, 8.0), 4),
                    mean_action_norm=round(random.uniform(0.1, 0.5), 4),
                    max_action_norm=round(random.uniform(0.3, 1.5), 4),
                    idle_frame_count=random.randint(0, 5),
                    duration_zscore=round(random.uniform(-1.5, 1.5), 4),
                    video_frame_aligned=True,
                    video_frame_count=FRAME_COUNT,
                    parquet_frame_count=FRAME_COUNT,
                    proxy_video_key=proxy_key,
                )
                db.add(qc)
                await db.flush()
                created_qc += 1

        # Upload meta/info.json per collection
        for collection, task in pairs:
            cameras = (task.robot_config or {}).get("cameras", [{"name": "top", "type": "generic"}])
            s3_prefix = f"datasets/{collection.id}"
            info_data = _generate_info_json(collection.id, cameras, EPISODES_PER_COLLECTION)
            s3.put_object(
                Bucket=MINIO_BUCKET,
                Key=f"{s3_prefix}/meta/info.json",
                Body=info_data,
                ContentType="application/json",
            )

        # Update completed_episodes counts
        for collection, _task in pairs:
            ep_count_result = await db.execute(
                select(Episode)
                .where(Episode.collection_id == collection.id, Episode.status == "completed")
            )
            count = len(ep_count_result.scalars().all())
            collection.completed_episodes = count

        await db.commit()

    if created_episodes > 0:
        print(f"Fixtures created: {created_episodes} episodes, {created_uploads} uploads, {created_qc} QC results")
        print(f"  S3 objects in MinIO bucket '{MINIO_BUCKET}'")
    else:
        print("Fixtures already exist — nothing to do.")


if __name__ == "__main__":
    asyncio.run(seed_fixtures())
