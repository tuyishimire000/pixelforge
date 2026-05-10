"""Shared types and helpers for RunPod CPU stages — breaks circular import."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

STAGE_REGISTRY: dict[str, type] = {}


def register_stage(name: str):
    def decorator(cls):
        STAGE_REGISTRY[name] = cls
        return cls
    return decorator


class StageContext:
    """Shared context passed to every stage."""

    def __init__(self, job_input: dict) -> None:
        self.job_id: str = job_input["job_id"]
        self.stage: str = job_input["stage"]
        self.input_url: str = job_input["input_url"]
        self.input_key: str = job_input.get("input_key", "")
        self.output_prefix: str = job_input["output_prefix"]
        self.config: dict = job_input.get("config", {})

        self.r2_endpoint: str = job_input.get("r2_endpoint", "")
        self.r2_access_key_id: str = job_input.get("r2_access_key_id", "")
        self.r2_secret_access_key: str = job_input.get("r2_secret_access_key", "")
        self.r2_bucket: str = job_input.get("r2_bucket", "robotics-datasets")

        # Deterministic shared-volume paths (when both CPU and GPU mount same volume)
        self.volume_raw_path: str | None = job_input.get("volume_raw_path")
        self.volume_segment_path: str | None = job_input.get("volume_segment_path")

        import tempfile

        # Use /runpod-volume if attached (larger than default container disk)
        _work_root = Path("/runpod-volume") if Path("/runpod-volume").exists() else None
        self.tmp_dir = Path(tempfile.mkdtemp(prefix=f"ego-{self.stage}-", dir=_work_root))
        self.local_input = self.tmp_dir / "input.egorec"

    def get_s3_client(self):
        import boto3
        return boto3.client(
            "s3",
            endpoint_url=self.r2_endpoint,
            aws_access_key_id=self.r2_access_key_id,
            aws_secret_access_key=self.r2_secret_access_key,
        )

    def _download_to(self, dest: Path) -> None:
        """Download .egorec to dest. Creates parent dirs."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        if self.r2_endpoint and self.r2_access_key_id and self.r2_secret_access_key and self.input_key:
            s3 = self.get_s3_client()
            logger.info("Downloading from R2: %s (direct)", self.input_key[:80])
            s3.download_file(self.r2_bucket, self.input_key, str(dest))
        else:
            import requests
            logger.info("Downloading from URL: %s", self.input_url[:80])
            resp = requests.get(self.input_url, stream=True, timeout=600)
            resp.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8 * 1024 * 1024):
                    f.write(chunk)

    def download_input(self) -> Path:
        """Download the .egorec; use shared volume cache when available.

        If volume_raw_path is set and file exists, use it. Otherwise download
        (to volume_raw_path when set for cache reuse, else to tmp local_input).
        """
        raw_path = Path(self.volume_raw_path) if self.volume_raw_path else None
        if raw_path and raw_path.exists():
            logger.info("Using cached raw at %s", raw_path)
            return raw_path
        dest = raw_path if raw_path else self.local_input
        self._download_to(dest)
        size_mb = dest.stat().st_size / 1e6
        logger.info("Downloaded %.1f MB to %s", size_mb, dest)
        return dest

    def upload_file(self, local_path: Path, suffix: str, content_type: str | None = None) -> str:
        """Upload a file to R2 under the job's output prefix. Returns the R2 key."""
        key = f"{self.output_prefix}{suffix}"
        s3 = self.get_s3_client()
        extra_args = {}
        if content_type:
            extra_args["ContentType"] = content_type
        s3.upload_file(str(local_path), self.r2_bucket, key, ExtraArgs=extra_args or None)
        logger.info("Uploaded %s (%.1f MB)", key, local_path.stat().st_size / 1e6)
        return key

    def cleanup(self) -> None:
        import shutil
        shutil.rmtree(self.tmp_dir, ignore_errors=True)


EGO_QC_BIN = "/usr/local/bin/ego-qc"


def run_ego_qc(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run the ego-qc CLI binary."""
    cmd = [EGO_QC_BIN, *args]
    logger.info("$ %s", " ".join(cmd))
    try:
        return subprocess.run(
            cmd, cwd=str(cwd) if cwd else None, check=True, text=True, capture_output=True
        )
    except subprocess.CalledProcessError as e:
        extra = []
        if e.stderr:
            extra.append(f"stderr: {e.stderr.strip()}")
        if e.stdout:
            extra.append(f"stdout: {e.stdout.strip()}")
        raise RuntimeError(
            f"{e}. {'; '.join(extra)}" if extra else str(e)
        ) from e
