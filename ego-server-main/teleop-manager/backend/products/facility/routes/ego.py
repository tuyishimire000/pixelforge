"""Ego data collection endpoints — register datasets/episodes, update upload status.

These endpoints are called by the ego-uploader daemon running on collection computers.
Data is cached locally in SQLite and queued for cloud sync via CloudSync.
"""

import json

from fastapi import APIRouter, HTTPException, Request, status

from products.facility.models import (
    EgoDatasetRegister,
    EgoDatasetRegisterResponse,
    EgoEpisodeComplete,
    EgoEpisodeRegister,
    EgoEpisodeRegisterResponse,
)

router = APIRouter()


@router.post("/facility/ego/datasets", response_model=EgoDatasetRegisterResponse)
async def register_ego_dataset(
    request: Request,
    body: EgoDatasetRegister,
) -> EgoDatasetRegisterResponse:
    """Register a new ego dataset from a collector device.

    Idempotent: if a dataset with the same name exists, returns the existing one.
    """
    store = request.app.state.store
    settings = request.app.state.settings
    cloud_sync = request.app.state.cloud_sync

    # Check for existing dataset with same name
    existing = await store.run(store.get_ego_dataset_by_name, body.name)
    if existing:
        s3_prefix = f"ego/{settings.facility_id}/{body.name}"
        return EgoDatasetRegisterResponse(
            dataset_id=existing["id"],
            s3_prefix=s3_prefix,
            created=False,
        )

    # Create new dataset
    s3_prefix = f"ego/{settings.facility_id}/{body.name}"
    result = await store.run(
        store.create_ego_dataset,
        name=body.name,
        description=body.description,
        tags=body.tags,
        device_id=body.device_id,
        s3_prefix=s3_prefix,
        metadata=body.extra_metadata,
    )

    # Queue for cloud sync
    idem_key = f"ego-ds-{result['id']}"
    payload = {
        "name": body.name,
        "description": body.description,
        "tags": body.tags,
        "device_id": body.device_id,
        "facility_id": settings.facility_id,
        "s3_bucket": settings.minio_bucket,
        "s3_prefix": s3_prefix,
        "metadata": body.extra_metadata,
    }
    await store.run(
        store.enqueue_sync,
        op="ego_dataset_created",
        station_id="ego-collector",
        payload=payload,
        idempotency_key=idem_key,
    )
    await cloud_sync.push_now("ego_dataset_created", "ego-collector", payload, idem_key)

    return EgoDatasetRegisterResponse(
        dataset_id=result["id"],
        s3_prefix=s3_prefix,
        created=True,
    )


@router.post(
    "/facility/ego/datasets/{dataset_id}/episodes",
    response_model=EgoEpisodeRegisterResponse,
    status_code=201,
)
async def register_ego_episode(
    request: Request,
    dataset_id: str,
    body: EgoEpisodeRegister,
) -> EgoEpisodeRegisterResponse:
    """Register a new ego episode before uploading.

    Returns the episode_id and S3 key to use for the upload.
    """
    store = request.app.state.store
    settings = request.app.state.settings

    # Verify dataset exists
    dataset = await store.run(store.get_ego_dataset, dataset_id)
    if not dataset:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ego dataset not found",
        )

    s3_prefix = dataset.get("s3_prefix") or f"ego/{settings.facility_id}/{dataset['name']}"
    s3_key = f"{s3_prefix}/{body.filename}"

    result = await store.run(
        store.create_ego_episode,
        dataset_id=dataset_id,
        filename=body.filename,
        session_name=body.session_name,
        status="uploading",
        frame_count=body.frame_count,
        duration_s=body.duration_s,
        resolution_w=body.resolution_w,
        resolution_h=body.resolution_h,
        fps=body.fps,
        file_size_bytes=body.file_size_bytes,
        recorded_at=body.recorded_at,
        camera_serial=body.camera_serial,
        has_depth=body.has_depth,
        has_imu=body.has_imu,
        intrinsics=body.intrinsics,
        rgb_codec=body.rgb_codec,
        depth_codec=body.depth_codec,
        video_streamable=body.video_streamable,
        video_stream_error=body.video_stream_error,
        s3_key=s3_key,
    )

    return EgoEpisodeRegisterResponse(
        episode_id=result["id"],
        s3_key=s3_key,
    )


@router.patch("/facility/ego/episodes/{episode_id}")
async def complete_ego_episode(
    request: Request,
    episode_id: str,
    body: EgoEpisodeComplete,
) -> dict:
    """Update episode status after upload completes.

    Called by ego-uploader after successfully uploading the .egorec file to S3.
    Triggers cloud sync to register the episode in PostgreSQL.
    """
    store = request.app.state.store
    settings = request.app.state.settings
    cloud_sync = request.app.state.cloud_sync

    episode = await store.run(store.get_ego_episode, episode_id)
    if not episode:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ego episode not found",
        )

    # Update local state
    updates: dict = {"status": body.status}
    if body.sha256:
        updates["sha256"] = body.sha256
    if body.file_size_bytes:
        updates["file_size_bytes"] = body.file_size_bytes
    await store.run(store.update_ego_episode, episode_id, **updates)

    # Refresh episode data for sync payload
    episode = await store.run(store.get_ego_episode, episode_id)

    # Queue cloud sync
    idem_key = f"ego-ep-{episode_id}"
    payload = {
        "dataset_id": episode["dataset_id"],
        "filename": episode["filename"],
        "session_name": episode["session_name"],
        "status": body.status,
        "frame_count": episode["frame_count"],
        "duration_s": episode["duration_s"],
        "resolution_w": episode["resolution_w"],
        "resolution_h": episode["resolution_h"],
        "fps": episode["fps"],
        "file_size_bytes": episode.get("file_size_bytes") or body.file_size_bytes,
        "sha256": episode.get("sha256") or body.sha256,
        "s3_key": episode["s3_key"],
        "recorded_at": episode["recorded_at"],
        "camera_serial": episode["camera_serial"],
        "has_depth": bool(episode["has_depth"]),
        "has_imu": bool(episode["has_imu"]),
        "intrinsics": json.loads(episode["intrinsics_json"]) if episode.get("intrinsics_json") else None,
        "rgb_codec": episode.get("rgb_codec"),
        "depth_codec": episode.get("depth_codec"),
        "video_streamable": (
            bool(episode["video_streamable"])
            if episode.get("video_streamable") is not None
            else None
        ),
        "video_stream_error": episode.get("video_stream_error"),
        "facility_id": settings.facility_id,
    }
    await store.run(
        store.enqueue_sync,
        op="ego_episode_uploaded",
        station_id="ego-collector",
        payload=payload,
        idempotency_key=idem_key,
    )
    await cloud_sync.push_now("ego_episode_uploaded", "ego-collector", payload, idem_key)

    return {"episode_id": episode_id, "status": body.status, "cloud_sync_queued": True}
