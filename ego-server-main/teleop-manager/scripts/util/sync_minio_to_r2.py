#!/usr/bin/env python3
"""Sync MinIO objects to Cloudflare R2.

Mirrors every object in the local MinIO bucket to R2 under a
``teleop-sync/`` prefix, preserving the original key structure.
A local JSON state file tracks what has already been synced (by ETag)
so only new or changed objects are uploaded on each run.

Usage:
    # One-shot run
    python scripts/util/sync_minio_to_r2.py

    # Loop mode (Docker / launchd)
    python scripts/util/sync_minio_to_r2.py --loop

Environment variables:
    MINIO_ENDPOINT, MINIO_ACCESS_KEY, MINIO_SECRET_KEY, MINIO_BUCKET
    R2_ENDPOINT_URL, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET_NAME

Optional path overrides (useful in Docker):
    SYNC_STATE_FILE  — path to state JSON  (default: scripts/.minio_r2_sync_state.json)
    SYNC_LOCK_FILE   — path to lock file   (default: scripts/.minio_r2_sync.lock)
    SYNC_LOG_FILE    — path to log file    (default: /tmp/minio-r2-sync.log)

When running locally, a .env file at the repo root is loaded automatically.
In Docker, env vars are injected directly — no .env file needed.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

import boto3
from botocore.config import Config

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent.parent          # repo root (contains .env)
R2_PREFIX = "teleop-sync"

# Load .env from repo root when running locally (file may not exist in Docker)
_env_file = ROOT_DIR / ".env"
if _env_file.is_file():
    try:
        from dotenv import load_dotenv
        load_dotenv(_env_file)
    except ImportError:
        pass  # dotenv not installed (e.g. Docker) — env vars already set

# Paths configurable via env vars for Docker; default to local dev paths
STATE_FILE = Path(os.environ.get("SYNC_STATE_FILE", str(SCRIPT_DIR / ".minio_r2_sync_state.json")))
LOCK_FILE = Path(os.environ.get("SYNC_LOCK_FILE", str(SCRIPT_DIR / ".minio_r2_sync.lock")))
LOG_FILE = Path(os.environ.get("SYNC_LOG_FILE", "/tmp/minio-r2-sync.log"))

log = logging.getLogger("minio-r2-sync")
log.setLevel(logging.INFO)
_fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
# Log to file when path is writable (local dev / launchd)
try:
    _fh = logging.FileHandler(LOG_FILE)
    _fh.setFormatter(_fmt)
    log.addHandler(_fh)
except OSError:
    pass  # Docker container may not have /tmp writable — stdout is enough
# Also log to stdout for interactive use and Docker logs
_sh = logging.StreamHandler(sys.stdout)
_sh.setFormatter(_fmt)
log.addHandler(_sh)


def _require_env(key: str) -> str:
    val = os.environ.get(key)
    if not val:
        log.error("Missing required environment variable: %s", key)
        sys.exit(1)
    return val


# MinIO (source)
MINIO_ENDPOINT = _require_env("MINIO_ENDPOINT")
MINIO_ACCESS_KEY = _require_env("MINIO_ACCESS_KEY")
MINIO_SECRET_KEY = _require_env("MINIO_SECRET_KEY")
MINIO_BUCKET = _require_env("MINIO_BUCKET")

# R2 (destination)
R2_ENDPOINT_URL = _require_env("R2_ENDPOINT_URL")
R2_ACCESS_KEY_ID = _require_env("R2_ACCESS_KEY_ID")
R2_SECRET_ACCESS_KEY = _require_env("R2_SECRET_ACCESS_KEY")
R2_BUCKET_NAME = _require_env("R2_BUCKET_NAME")


# ---------------------------------------------------------------------------
# Clients
# ---------------------------------------------------------------------------

def make_minio_client():
    return boto3.client(
        "s3",
        endpoint_url=MINIO_ENDPOINT,
        aws_access_key_id=MINIO_ACCESS_KEY,
        aws_secret_access_key=MINIO_SECRET_KEY,
        region_name="us-east-1",
        config=Config(signature_version="s3v4"),
    )


def make_r2_client():
    return boto3.client(
        "s3",
        endpoint_url=R2_ENDPOINT_URL,
        aws_access_key_id=R2_ACCESS_KEY_ID,
        aws_secret_access_key=R2_SECRET_ACCESS_KEY,
    )


# ---------------------------------------------------------------------------
# State management
# ---------------------------------------------------------------------------

def load_state() -> dict[str, str]:
    """Return {minio_key: etag} of previously synced objects."""
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except (json.JSONDecodeError, ValueError):
            log.warning("Corrupt state file %s — starting fresh", STATE_FILE)
    return {}


def save_state(state: dict[str, str]) -> None:
    # Atomic write via temp file
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.rename(STATE_FILE)


# ---------------------------------------------------------------------------
# Sync logic
# ---------------------------------------------------------------------------

def list_minio_objects(minio) -> list[dict]:
    """List all objects in the MinIO bucket."""
    objects = []
    paginator = minio.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=MINIO_BUCKET):
        for obj in page.get("Contents", []):
            objects.append(obj)
    return objects


def sync(minio, r2, state: dict[str, str]) -> dict[str, str]:
    """Sync new/changed MinIO objects to R2. Returns updated state."""
    objects = list_minio_objects(minio)
    if not objects:
        log.info("MinIO bucket %s is empty — nothing to sync", MINIO_BUCKET)
        return state

    uploaded = 0
    skipped = 0
    errors = 0

    for obj in objects:
        key = obj["Key"]
        etag = obj["ETag"]

        # Skip if already synced with same ETag
        if state.get(key) == etag:
            skipped += 1
            continue

        r2_key = f"{R2_PREFIX}/{key}"

        try:
            # Stream via a temp file to avoid holding entire objects in memory
            with tempfile.NamedTemporaryFile(delete=True) as tmp:
                minio.download_file(MINIO_BUCKET, key, tmp.name)
                r2.upload_file(tmp.name, R2_BUCKET_NAME, r2_key)

            state[key] = etag
            uploaded += 1
            size_mb = obj.get("Size", 0) / (1024 * 1024)
            log.info("Synced %s (%.1f MB) → %s", key, size_mb, r2_key)

        except Exception:
            errors += 1
            log.exception("Failed to sync %s", key)

    log.info(
        "Sync complete: %d uploaded, %d skipped (unchanged), %d errors",
        uploaded, skipped, errors,
    )
    return state


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

SYNC_INTERVAL = 60  # seconds


def run_once() -> None:
    """Run a single sync cycle."""
    t0 = time.monotonic()
    log.info("Starting MinIO → R2 sync")

    minio = make_minio_client()
    r2 = make_r2_client()
    state = load_state()

    state = sync(minio, r2, state)
    save_state(state)

    elapsed = time.monotonic() - t0
    log.info("Finished in %.1fs", elapsed)


def main() -> None:
    # Acquire exclusive lock so overlapping runs are safe
    lock_fp = open(LOCK_FILE, "w")
    try:
        fcntl.flock(lock_fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log.info("Another sync is already running — skipping")
        return

    loop = "--loop" in sys.argv

    try:
        if loop:
            log.info("Running in loop mode (every %ds)", SYNC_INTERVAL)
            while True:
                run_once()
                time.sleep(SYNC_INTERVAL)
        else:
            run_once()
    finally:
        fcntl.flock(lock_fp, fcntl.LOCK_UN)
        lock_fp.close()


if __name__ == "__main__":
    main()
