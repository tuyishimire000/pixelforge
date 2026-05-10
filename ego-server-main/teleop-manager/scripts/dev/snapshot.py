#!/usr/bin/env python3
"""Pull a subset of production data into the local dev environment.

Connects to prod Neon DB (read-only), copies a subset of records following
the FK graph, streams matching R2 objects to local MinIO, and loads everything
into the local PostgreSQL.

Requires PROD_DATABASE_URL env var pointing to the production Neon database.
R2 credentials come from the standard .env (R2_ACCESS_KEY_ID etc).

Usage:
    export PROD_DATABASE_URL="postgresql+asyncpg://user:pass@ep-xxx.neon.tech/neondb?sslmode=require"

    # Full snapshot (5 episodes per collection)
    python scripts/dev/snapshot.py

    # Custom episode count
    python scripts/dev/snapshot.py --episodes-per-collection 10

    # DB only (skip R2 → MinIO copy)
    python scripts/dev/snapshot.py --db-only

    # Skip confirmation prompt
    python scripts/dev/snapshot.py --force
"""
import argparse
import asyncio
import os
import sys

import boto3
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from core.domains.user.auth import hash_password
from core.infrastructure.config import MINIO_BUCKET, get_r2_s3_config, get_s3_config, settings
from core.infrastructure.database import async_session_factory, engine
from core.models import (
    Base,
    CameraModule,
    CollectionOperator,
    DatasetUpload,
    Episode,
    Model,
    QcResult,
    SavedRobotConfig,
    ShiftAssignment,
    ShiftCollectionLink,
    ShiftTemplate,
    ShiftTemplateEntry,
    Station,
    Task,
    TaskCollection,
    User,
)


DEV_PASSWORD_HASH = hash_password("dev123")

# Tables to snapshot, in FK-safe insertion order
SNAPSHOT_TABLES = [
    User,
    CameraModule,
    SavedRobotConfig,
    Station,
    Model,
    Task,
    TaskCollection,
    CollectionOperator,
    ShiftTemplate,
    ShiftTemplateEntry,
    ShiftAssignment,
    ShiftCollectionLink,
    Episode,
    DatasetUpload,
    QcResult,
]

# Tables where we take ALL rows (reference/config data)
FULL_TABLES = {User, CameraModule, SavedRobotConfig, Station, Model, Task, TaskCollection,
               CollectionOperator, ShiftTemplate, ShiftTemplateEntry, ShiftAssignment,
               ShiftCollectionLink}


def _r2_client():
    cfg = get_r2_s3_config()
    if not cfg.get("endpoint_url"):
        return None
    return boto3.client("s3", **cfg)


def _minio_client():
    return boto3.client("s3", **get_s3_config())


def _ensure_bucket(client, bucket: str):
    try:
        client.head_bucket(Bucket=bucket)
    except client.exceptions.ClientError:
        try:
            client.create_bucket(Bucket=bucket)
        except Exception:
            pass


async def _fetch_prod_data(prod_session: AsyncSession, episodes_per_collection: int):
    """Fetch a subset of production data following the FK graph."""
    data: dict[type, list] = {t: [] for t in SNAPSHOT_TABLES}

    # Full tables: users, stations, cameras, models, tasks, collections, etc.
    for model_cls in FULL_TABLES:
        result = await prod_session.execute(select(model_cls))
        rows = result.scalars().all()
        data[model_cls] = [_detach(r) for r in rows]
        print(f"  {model_cls.__tablename__}: {len(data[model_cls])} rows")

    # Episodes: first N per data_collection collection
    collection_ids = [c.id for c in data[TaskCollection]]
    for coll_id in collection_ids:
        result = await prod_session.execute(
            select(Episode)
            .where(Episode.collection_id == coll_id)
            .where(Episode.status.in_(["completed", "flagged"]))
            .order_by(Episode.episode_index)
            .limit(episodes_per_collection)
        )
        episodes = result.scalars().all()
        data[Episode].extend(_detach(e) for e in episodes)
    print(f"  episodes: {len(data[Episode])} rows")

    # Uploads + QC for selected episodes
    episode_ids = [e.id for e in data[Episode]]
    if episode_ids:
        for model_cls in [DatasetUpload, QcResult]:
            result = await prod_session.execute(
                select(model_cls).where(model_cls.episode_id.in_(episode_ids))
            )
            rows = result.scalars().all()
            data[model_cls] = [_detach(r) for r in rows]
            print(f"  {model_cls.__tablename__}: {len(data[model_cls])} rows")

    return data


def _detach(obj):
    """Make a detached copy of an ORM instance (expunge from session)."""
    from sqlalchemy import inspect as sa_inspect
    state = sa_inspect(obj)
    state.session.expunge(obj)
    return obj


def _sanitize_users(users: list):
    """Reset passwords and clear secrets."""
    for u in users:
        u.password_hash = DEV_PASSWORD_HASH
    return users


def _rewrite_uploads(uploads: list):
    """Point uploads to local MinIO."""
    for u in uploads:
        u.s3_bucket = MINIO_BUCKET
        u.cloud_sync_status = "local_only"
    return uploads


async def _copy_r2_to_minio(data: dict, r2_bucket: str):
    """Stream R2 objects to local MinIO for selected episodes."""
    r2 = _r2_client()
    if r2 is None:
        print("  [warn] R2 not configured — skipping object copy")
        return

    minio = _minio_client()
    _ensure_bucket(minio, MINIO_BUCKET)

    uploads_by_episode = {u.episode_id: u for u in data[DatasetUpload]}
    episodes = data[Episode]
    total_objects = 0

    for ep in episodes:
        upload = uploads_by_episode.get(ep.id)
        if not upload or not upload.s3_prefix:
            continue

        # List all objects under the episode's S3 prefix
        prefix = upload.s3_prefix
        paginator = r2.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=r2_bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                # Stream R2 → MinIO (no temp file)
                try:
                    response = r2.get_object(Bucket=r2_bucket, Key=key)
                    minio.put_object(
                        Bucket=MINIO_BUCKET,
                        Key=key,
                        Body=response["Body"].read(),
                        ContentLength=obj["Size"],
                    )
                    total_objects += 1
                except Exception as e:
                    print(f"  [warn] Failed to copy {key}: {e}")

        # Copy proxy video if QC result exists
        qc_results = [q for q in data[QcResult] if q.episode_id == ep.id]
        for qc in qc_results:
            if qc.proxy_video_key:
                try:
                    response = r2.get_object(Bucket=r2_bucket, Key=qc.proxy_video_key)
                    body = response["Body"].read()
                    minio.put_object(
                        Bucket=MINIO_BUCKET,
                        Key=qc.proxy_video_key,
                        Body=body,
                        ContentLength=len(body),
                    )
                    total_objects += 1
                except Exception as e:
                    print(f"  [warn] Failed to copy proxy {qc.proxy_video_key}: {e}")

        sys.stdout.write(f"\r  Copied objects for episode {ep.episode_index} ({total_objects} total)")
        sys.stdout.flush()

    print(f"\n  Total objects copied: {total_objects}")


async def _load_into_local(data: dict, force: bool):
    """Truncate local DB and insert snapshot data."""
    async with async_session_factory() as db:
        if not force:
            result = await db.execute(text("SELECT count(*) FROM users"))
            count = result.scalar()
            if count and count > 0:
                answer = input(
                    f"\n  Local DB has {count} users. Truncate and replace? [y/N] "
                )
                if answer.lower() != "y":
                    print("  Aborted.")
                    return

        # Truncate in reverse FK order
        print("  Truncating local tables...")
        for model_cls in reversed(SNAPSHOT_TABLES):
            await db.execute(text(f"TRUNCATE TABLE {model_cls.__tablename__} CASCADE"))
        await db.commit()

    # Insert in FK order
    async with async_session_factory() as db:
        for model_cls in SNAPSHOT_TABLES:
            rows = data[model_cls]
            if not rows:
                continue
            for row in rows:
                # Make a new instance from the column values
                mapper = type(row).__table__
                values = {c.name: getattr(row, c.name) for c in mapper.columns}
                new_obj = type(row)(**values)
                db.add(new_obj)
            await db.flush()
            print(f"  Inserted {len(rows)} rows into {model_cls.__tablename__}")

        await db.commit()
    print("  Local DB loaded successfully.")


async def snapshot(episodes_per_collection: int, db_only: bool, force: bool):
    """Main snapshot workflow."""
    prod_url = os.environ.get("PROD_DATABASE_URL")
    if not prod_url:
        print("Error: PROD_DATABASE_URL environment variable not set.")
        print("  export PROD_DATABASE_URL='postgresql+asyncpg://user:pass@host/db?sslmode=require'")
        sys.exit(1)

    # Ensure local DB schema is up to date
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Connect to prod
    print(f"\n  Connecting to production database...")
    prod_engine = create_async_engine(
        prod_url,
        echo=False,
        pool_size=2,
        max_overflow=0,
        connect_args={"statement_cache_size": 0, "prepared_statement_cache_size": 0},
    )
    prod_session_factory = async_sessionmaker(prod_engine, expire_on_commit=False)

    # Fetch data
    print(f"  Fetching snapshot ({episodes_per_collection} episodes/collection)...\n")
    async with prod_session_factory() as prod_session:
        data = await _fetch_prod_data(prod_session, episodes_per_collection)

    await prod_engine.dispose()

    # Sanitize
    print("\n  Sanitizing sensitive data...")
    _sanitize_users(data[User])
    _rewrite_uploads(data[DatasetUpload])
    print("  All passwords reset to 'dev123'")

    # Copy R2 → MinIO
    if not db_only:
        r2_bucket = settings.r2_bucket_name
        print(f"\n  Copying R2 objects (bucket: {r2_bucket}) → MinIO ({MINIO_BUCKET})...")
        await _copy_r2_to_minio(data, r2_bucket)
    else:
        print("\n  Skipping R2 copy (--db-only)")

    # Load into local DB
    print("\n  Loading into local PostgreSQL...")
    await _load_into_local(data, force)

    print("\n  Snapshot complete!")
    print(f"  Login: any email from prod / password: dev123")


def main():
    parser = argparse.ArgumentParser(description="Snapshot prod data into local dev environment")
    parser.add_argument(
        "--episodes-per-collection", type=int, default=5,
        help="Number of episodes to pull per collection (default: 5)",
    )
    parser.add_argument(
        "--db-only", action="store_true",
        help="Skip R2 → MinIO copy (DB records only)",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Skip confirmation prompt before truncating local DB",
    )
    args = parser.parse_args()
    asyncio.run(snapshot(args.episodes_per_collection, args.db_only, args.force))


if __name__ == "__main__":
    main()
