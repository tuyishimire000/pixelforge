"""Backfill existing overlay MP4s with -movflags +faststart.

Re-muxes overlay videos in R2 to move the moov atom to the beginning of the
file, enabling instant playback and seeking in browsers without downloading
the entire file first.  No re-encoding — just copies codec data and
reorganises the container structure (seconds per file).

Usage:
    cd teleop-manager/backend
    PYTHONPATH=. python scripts/seed/backfill_overlay_faststart.py
    PYTHONPATH=. python scripts/seed/backfill_overlay_faststart.py --dry-run
"""

import argparse
import subprocess
import tempfile
from pathlib import Path

import boto3
from sqlalchemy import text

from core.infrastructure.config import settings
from services.ego.workers.base import get_sync_session


def _is_faststart(path: Path) -> bool:
    """Check if an MP4 already has moov before mdat (faststart)."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "trace", str(path)],
            capture_output=True, text=True, timeout=10,
        )
        trace = result.stderr
        moov_pos = trace.find("moov")
        mdat_pos = trace.find("mdat")
        if moov_pos == -1 or mdat_pos == -1:
            return False
        return moov_pos < mdat_pos
    except Exception:
        return False


def _remux_faststart(input_path: Path, output_path: Path) -> bool:
    """Re-mux MP4 with faststart (no re-encode)."""
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(input_path),
             "-c", "copy", "-movflags", "+faststart",
             str(output_path)],
            capture_output=True, check=True, timeout=120,
        )
        return True
    except subprocess.CalledProcessError as e:
        print(f"    ffmpeg error: {e.stderr[:200] if e.stderr else 'unknown'}")
        return False


def main():
    parser = argparse.ArgumentParser(description="Backfill overlay MP4s with faststart")
    parser.add_argument("--dry-run", action="store_true", help="List files without modifying")
    args = parser.parse_args()

    bucket = settings.r2_ego_output_bucket_name
    if not bucket:
        print("ERROR: r2_ego_output_bucket_name not configured in settings/.env.")
        return

    s3 = boto3.client(
        "s3",
        endpoint_url=settings.r2_endpoint_url,
        aws_access_key_id=settings.r2_access_key_id,
        aws_secret_access_key=settings.r2_secret_access_key,
        region_name="auto",
    )

    # Query segments with overlay keys
    with get_sync_session() as db:
        result = db.execute(text("""
            SELECT id, overlay_key
            FROM ego_segments
            WHERE overlay_key IS NOT NULL
            ORDER BY created_at DESC
        """))
        rows = result.fetchall()

    if not rows:
        print("No segments with overlay keys found.")
        return

    print(f"Found {len(rows)} overlay(s) to check in bucket '{bucket}'")
    if args.dry_run:
        print("DRY RUN — no files will be modified\n")

    processed = 0
    skipped = 0
    failed = 0
    already_ok = 0

    for seg_id, overlay_key in rows:
        print(f"  [{processed + skipped + already_ok + failed + 1}/{len(rows)}] {overlay_key}")

        if args.dry_run:
            processed += 1
            continue

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            input_path = tmp / "input.mp4"
            output_path = tmp / "output.mp4"

            # Download from R2
            try:
                s3.download_file(bucket, overlay_key, str(input_path))
            except Exception as e:
                print(f"    SKIP (download failed): {e}")
                failed += 1
                continue

            # Check if already faststart
            if _is_faststart(input_path):
                print(f"    already faststart, skipping")
                already_ok += 1
                continue

            # Re-mux
            if not _remux_faststart(input_path, output_path):
                failed += 1
                continue

            # Upload back
            try:
                s3.upload_file(str(output_path), bucket, overlay_key)
                processed += 1
                size_mb = output_path.stat().st_size / 1e6
                print(f"    OK ({size_mb:.1f} MB)")
            except Exception as e:
                print(f"    SKIP (upload failed): {e}")
                failed += 1

    print(f"\n=== Summary ===")
    print(f"  Processed:      {processed}")
    print(f"  Already OK:     {already_ok}")
    print(f"  Failed/skipped: {failed}")
    print(f"  Total:          {len(rows)}")


if __name__ == "__main__":
    main()
