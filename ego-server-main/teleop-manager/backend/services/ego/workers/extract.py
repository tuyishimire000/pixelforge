"""Extract worker: download .egorec from R2, convert to MP4 previews, upload back.

Runnable standalone:
    PYTHONPATH=. python -m services.ego.workers.extract
"""

import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

from services.ego.workers.base import (
    SCRATCH_DIR,
    R2_BUCKET,
    get_r2_client,
    get_sync_session,
    get_ego_convert,
    get_ffmpeg_env,
    install_signal_handlers,
    is_shutdown_requested,
    r2_key_to_local_path,
)
from services.ego.paths import r2_key_to_preview_key, r2_key_to_browse_key
from services.ego.proxy import transcode_mp4_to_browse_proxy


def download_egorec(r2_key: str) -> str:
    """Download .egorec from R2 to local scratch. Skips if already present and size matches."""
    s3 = get_r2_client()
    local_path = r2_key_to_local_path(r2_key)
    local_path.parent.mkdir(parents=True, exist_ok=True)

    if local_path.exists():
        head = s3.head_object(Bucket=R2_BUCKET, Key=r2_key)
        remote_size = head["ContentLength"]
        if local_path.stat().st_size == remote_size:
            print(f"  [skip download] {local_path} already exists ({remote_size} bytes)")
            return str(local_path)

    print(f"  [download] {r2_key} -> {local_path}")
    s3.download_file(R2_BUCKET, r2_key, str(local_path))
    return str(local_path)


def convert_to_mp4(local_egorec: str, output_dir: str):
    """Run ego-convert proxy to remux H.264 stream into browser-playable MP4.

    Uses fast remux (no decode/encode) — produces .mp4 only, no depth.
    """
    cmd = [get_ego_convert(), "proxy", local_egorec, "--output", output_dir, "--quiet"]
    print(f"  [convert] {' '.join(cmd)}")
    env = get_ffmpeg_env()
    result = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if result.returncode != 0:
        raise RuntimeError(f"ego-convert proxy failed (exit {result.returncode}):\n{result.stderr}")


def upload_file(local_path: str, r2_key: str):
    """Upload a single file to R2."""
    print(f"  [upload] {r2_key}")
    get_r2_client().upload_file(local_path, R2_BUCKET, r2_key)


def process_episode(episode) -> None:
    """Download, convert, upload previews, and update DB for one episode."""
    r2_key = episode.s3_key
    if not r2_key:
        raise ValueError(f"Episode {episode.id} has no s3_key")

    # 1. Download
    local_egorec = download_egorec(r2_key)

    # 2. Remux H.264 into browser-playable MP4 (no decode/encode)
    browse_key = None
    with tempfile.TemporaryDirectory(dir=str(SCRATCH_DIR), prefix="convert_") as tmp_dir:
        convert_to_mp4(local_egorec, tmp_dir)

        stem = Path(local_egorec).stem
        mp4_file = os.path.join(tmp_dir, f"{stem}.proxy.mp4")

        # 3. Upload full-res proxy to R2
        preview_key = r2_key_to_preview_key(r2_key)
        upload_file(mp4_file, preview_key)

        # 4. Generate and upload browse proxy (low-res for fast triage)
        browse_mp4 = os.path.join(tmp_dir, f"{stem}.browse.mp4")
        try:
            transcode_mp4_to_browse_proxy(Path(mp4_file), Path(browse_mp4))
            browse_key = r2_key_to_browse_key(r2_key)
            upload_file(browse_mp4, browse_key)
            print(f"  [browse proxy] uploaded {browse_key}")
        except Exception as exc:
            print(f"  [browse proxy] failed (non-fatal): {exc}", file=sys.stderr)

    # 5. Update DB — mark proxy as ready
    with get_sync_session() as session:
        from core.domains.ego_episode.model import EgoEpisode
        ep = session.get(EgoEpisode, episode.id)
        if ep:
            ep.proxy_status = "ready"
            ep.proxy_video_key = preview_key
            if browse_key:
                ep.browse_proxy_status = "ready"
                ep.browse_proxy_key = browse_key
            else:
                ep.browse_proxy_status = "failed"
            session.commit()
    print(f"  [done] episode {episode.id} -> proxy ready")

    # 5. Free disk space
    local_path = Path(local_egorec)
    if local_path.exists():
        local_path.unlink()
        print(f"  [cleanup] deleted {local_path}")


def main():
    install_signal_handlers()

    print("Extract worker starting...")
    print(f"  ego-convert: {get_ego_convert()}")
    print(f"  scratch dir: {SCRATCH_DIR}")
    print(f"  R2 bucket:   {R2_BUCKET}")
    print()

    from core.domains.ego_episode.repository import EgoEpisodeRepo

    processed = 0
    while not is_shutdown_requested():
        with get_sync_session() as session:
            episode = EgoEpisodeRepo.claim_for_extract_sync(session)
            if episode is None:
                print("No more pending episodes. Done.")
                break

            print(f"Processing episode {episode.id}: {episode.s3_key}")
            # Detach episode data before closing session
            ep_id = episode.id
            ep_s3_key = episode.s3_key
            session.commit()  # Release the lock, keep proxy_status = "generating"

        # Process outside the session (long-running)
        try:
            # Create a lightweight object with the needed fields
            class _Ep:
                pass
            ep = _Ep()
            ep.id = ep_id
            ep.s3_key = ep_s3_key
            process_episode(ep)
            processed += 1
        except Exception:
            tb = traceback.format_exc()
            print(f"  [error] {tb}", file=sys.stderr)
            try:
                with get_sync_session() as session:
                    from core.domains.ego_episode.model import EgoEpisode
                    ep = session.get(EgoEpisode, ep_id)
                    if ep:
                        ep.proxy_status = "failed"
                        ep.failure_reason = tb[-1000:]
                        session.commit()
            except Exception:
                pass

    print(f"\nExtract worker finished. Processed {processed} episodes.")


if __name__ == "__main__":
    main()
