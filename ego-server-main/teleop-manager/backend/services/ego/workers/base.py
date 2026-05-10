"""Shared infrastructure for ego pipeline workers.

Provides sync SQLAlchemy engine/sessions, R2 client, binary locators,
scratch directory config, and signal handling. Workers are blocking
(ffmpeg, HaMeR inference, etc.) so they use sync sessions — never async.
"""

import os
import shutil
import signal
import sys
from contextlib import contextmanager
from pathlib import Path

import boto3
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.infrastructure.config import settings
import core.models  # noqa: F401 — register all ORM models so FK resolution works

# ---------------------------------------------------------------------------
# Sync database engine (workers only — FastAPI uses async)
# ---------------------------------------------------------------------------

_sync_engine = None


def _async_url_to_sync(url: str) -> str:
    """Convert async DB URL to sync: asyncpg -> psycopg2."""
    url = url.replace("postgresql+asyncpg://", "postgresql+psycopg2://")
    # asyncpg uses ssl=require, psycopg2 uses sslmode=require
    url = url.replace("?ssl=require", "?sslmode=require")
    url = url.replace("&ssl=require", "&sslmode=require")
    return url


def get_sync_engine():
    """Lazy singleton sync engine. Workers share one engine per process."""
    global _sync_engine
    if _sync_engine is None:
        sync_url = _async_url_to_sync(settings.database_url)
        _sync_engine = create_engine(
            sync_url,
            pool_size=2,
            max_overflow=3,
            pool_recycle=300,
            pool_pre_ping=True,
        )
    return _sync_engine


@contextmanager
def get_sync_session():
    """Yield a sync Session, auto-closing on exit. Caller owns commit/rollback."""
    engine = get_sync_engine()
    session = Session(engine)
    try:
        yield session
    finally:
        session.close()


# ---------------------------------------------------------------------------
# R2 / S3 client
# ---------------------------------------------------------------------------

_r2_client = None

R2_BUCKET = os.environ.get("TELEOP_R2_EGO_BUCKET_NAME", settings.r2_ego_bucket_name)
R2_OUTPUT_BUCKET = os.environ.get("TELEOP_R2_EGO_OUTPUT_BUCKET_NAME", "")


def get_r2_client():
    """Lazy singleton boto3 S3 client for R2."""
    global _r2_client
    if _r2_client is None:
        from botocore.config import Config as BotoConfig
        _r2_client = boto3.client(
            "s3",
            endpoint_url=settings.r2_endpoint_url,
            aws_access_key_id=settings.r2_access_key_id,
            aws_secret_access_key=settings.r2_secret_access_key,
            region_name="auto",
            config=BotoConfig(
                connect_timeout=30,
                read_timeout=900,
                retries={"max_attempts": 3, "mode": "adaptive"},
            ),
        )
    return _r2_client


def upload_to_output(local_path: str, output_key: str):
    """Upload a file to the output bucket. No-op if output bucket is not configured."""
    if not R2_OUTPUT_BUCKET:
        return
    get_r2_client().upload_file(local_path, R2_OUTPUT_BUCKET, output_key)


# ---------------------------------------------------------------------------
# Scratch directory
# ---------------------------------------------------------------------------

SCRATCH_DIR = Path(os.environ.get("SCRATCH_DIR", "/mnt/scratch"))


def r2_key_to_local_path(r2_key: str) -> Path:
    """Map an R2 key to a local scratch path."""
    return SCRATCH_DIR / r2_key


# ---------------------------------------------------------------------------
# Binary locators (ego-convert, ego-qc)
# ---------------------------------------------------------------------------

# Monorepo layout: ego-recorder/rust/target/release/
_MONOREPO_RUST_BIN = Path(__file__).resolve().parents[4] / "ego-recorder" / "rust" / "target" / "release"


def _find_binary(name: str) -> str:
    """Locate a Rust binary. Check monorepo build first, then PATH."""
    local = _MONOREPO_RUST_BIN / name
    if local.exists():
        return str(local)
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(
        f"{name} binary not found. Build with: "
        f"cargo build --release -p {name} (in ego-recorder/rust/)"
    )


_binary_cache: dict[str, str] = {}


def get_binary_path(name: str) -> str:
    """Lazy lookup — only resolves on first call per binary name."""
    if name not in _binary_cache:
        _binary_cache[name] = _find_binary(name)
    return _binary_cache[name]


def get_ego_convert() -> str:
    return get_binary_path("ego-convert")


def get_ego_qc() -> str:
    return get_binary_path("ego-qc")


# ---------------------------------------------------------------------------
# Signal handling
# ---------------------------------------------------------------------------

shutdown_requested = False


def handle_shutdown_signal(signum, frame):
    """Graceful shutdown — finish current item then exit."""
    global shutdown_requested
    print(f"\nReceived signal {signum}, finishing current item then exiting...")
    shutdown_requested = True


def install_signal_handlers():
    """Install SIGINT/SIGTERM handlers for graceful shutdown."""
    signal.signal(signal.SIGINT, handle_shutdown_signal)
    signal.signal(signal.SIGTERM, handle_shutdown_signal)


def is_shutdown_requested() -> bool:
    return shutdown_requested


# ---------------------------------------------------------------------------
# FFmpeg library path helper
# ---------------------------------------------------------------------------

def get_ffmpeg_env() -> dict:
    """Return an env dict with LD_LIBRARY_PATH set for ffmpeg."""
    env = os.environ.copy()
    if sys.platform == "darwin":
        ffmpeg7_lib = "/opt/homebrew/opt/ffmpeg@7/lib"
        if os.path.isdir(ffmpeg7_lib):
            env["DYLD_LIBRARY_PATH"] = ffmpeg7_lib + ":" + env.get("DYLD_LIBRARY_PATH", "")
    else:
        for lib_path in ["/usr/local/lib", "/usr/lib/x86_64-linux-gnu"]:
            if os.path.isdir(lib_path):
                env["LD_LIBRARY_PATH"] = lib_path + ":" + env.get("LD_LIBRARY_PATH", "")
    return env
