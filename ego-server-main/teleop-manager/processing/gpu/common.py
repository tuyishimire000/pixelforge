"""Shared types and helpers for RunPod GPU stages."""

from __future__ import annotations

import logging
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
        self.volume_segment_path: str | None = job_input.get("volume_segment_path")

        import tempfile
        _work_root = Path("/runpod-volume") if Path("/runpod-volume").exists() else None
        self.tmp_dir = Path(tempfile.mkdtemp(prefix=f"ego-gpu-{self.stage}-", dir=_work_root))
        self.local_input = self.tmp_dir / "input.egorec"

    def get_s3_client(self):
        import boto3
        return boto3.client(
            "s3",
            endpoint_url=self.r2_endpoint,
            aws_access_key_id=self.r2_access_key_id,
            aws_secret_access_key=self.r2_secret_access_key,
        )

    def download_input(self) -> Path:
        """Use shared-volume segment when present; else download from R2 or URL."""
        vol_path = Path(self.volume_segment_path) if self.volume_segment_path else None
        if vol_path and vol_path.exists():
            logger.info("Using cached segment at %s", vol_path)
            return vol_path
        if self.r2_endpoint and self.r2_access_key_id and self.r2_secret_access_key and self.input_key:
            s3 = self.get_s3_client()
            logger.info("Downloading from R2: %s (direct)", self.input_key[:80])
            s3.download_file(self.r2_bucket, self.input_key, str(self.local_input))
        else:
            import requests
            logger.info("Downloading %s", self.input_url[:120])
            resp = requests.get(self.input_url, stream=True, timeout=900)
            resp.raise_for_status()
            with open(self.local_input, "wb") as f:
                for chunk in resp.iter_content(chunk_size=16 * 1024 * 1024):
                    f.write(chunk)
        size_mb = self.local_input.stat().st_size / 1e6
        logger.info("Downloaded %.1f MB to %s", size_mb, self.local_input)
        return self.local_input

    def upload_file(
        self,
        local_path: Path,
        suffix: str,
        content_type: str | None = None,
    ) -> str:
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
