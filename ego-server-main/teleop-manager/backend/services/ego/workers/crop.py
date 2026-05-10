"""Crop worker: extract reviewed segments from .egorec files and upload clean data to R2.

Runnable standalone:
    PYTHONPATH=. python -m services.ego.workers.crop
    PYTHONPATH=. python -m services.ego.workers.crop --workers 4
"""

import argparse
import json
import multiprocessing
import os
import subprocess
import sys
import tempfile
import traceback

from services.ego.workers.base import (
    SCRATCH_DIR,
    R2_BUCKET,
    R2_OUTPUT_BUCKET,
    get_r2_client,
    get_sync_session,
    get_ego_qc,
    install_signal_handlers,
    is_shutdown_requested,
    r2_key_to_local_path,
    upload_to_output,
)
from services.ego.paths import (
    r2_key_to_clean_key,
    r2_key_to_meta_key,
    clean_key_to_output_prefix,
)


def ensure_local_egorec(r2_key: str) -> str:
    """Ensure .egorec is on local disk. Downloads from R2 if missing or size mismatches."""
    s3 = get_r2_client()
    local_path = r2_key_to_local_path(r2_key)
    if local_path.exists():
        head = s3.head_object(Bucket=R2_BUCKET, Key=r2_key)
        remote_size = head["ContentLength"]
        if local_path.stat().st_size == remote_size:
            print(f"  [local] {local_path} ({remote_size} bytes)")
            return str(local_path)
        print(f"  [size mismatch] local={local_path.stat().st_size} remote={remote_size}, re-downloading")

    local_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"  [download] {r2_key} -> {local_path}")
    s3.download_file(R2_BUCKET, r2_key, str(local_path))
    return str(local_path)


def load_episode_meta(r2_key: str) -> dict | None:
    """Download and parse the .meta.json for an episode from R2."""
    meta_key = r2_key_to_meta_key(r2_key)
    try:
        resp = get_r2_client().get_object(Bucket=R2_BUCKET, Key=meta_key)
        return json.loads(resp["Body"].read())
    except Exception:
        return None


def mp4_time_to_egorec_time(t: float, meta: dict) -> float:
    """Convert a timestamp from MP4 video time to egorec file time."""
    fps = meta["fps"]
    total_frames = meta["total_frames"]
    duration_s = meta["duration_s"]
    mp4_duration = total_frames / fps
    return t * (duration_s / mp4_duration)


def clip_segment(source_path: str, start_sec: float, end_sec: float, output_path: str):
    """Run ego-qc clip to extract a time range from .egorec."""
    cmd = [
        get_ego_qc(), "clip", source_path,
        "--start", str(start_sec),
        "--end", str(end_sec),
        "-o", output_path,
    ]
    print(f"  [clip] {start_sec:.2f}s - {end_sec:.2f}s -> {output_path}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ego-qc clip failed (exit {result.returncode}):\n{result.stderr}")


def upload_file(local_path: str, r2_key: str):
    print(f"  [upload] {r2_key}")
    get_r2_client().upload_file(local_path, R2_BUCKET, r2_key)


def process_episode(episode_id: str, r2_key: str):
    """Crop all pending segments for one reviewed episode."""
    source_path = ensure_local_egorec(r2_key)

    from core.domains.ego_segment.repository import EgoSegmentRepo

    with get_sync_session() as session:
        segments = EgoSegmentRepo.list_pending_for_episode_sync(session, episode_id)

    if not segments:
        print("  [skip] no pending segments")
        return

    # Snapshot segment data
    seg_data = [(s.id, s.start_s, s.end_s) for s in segments]

    # Load meta to correct MP4-time -> egorec-time drift
    meta = load_episode_meta(r2_key)
    if meta:
        mp4_dur = meta["total_frames"] / meta["fps"]
        scale = meta["duration_s"] / mp4_dur
        if abs(scale - 1.0) > 0.001:
            print(f"  [time-correction] scale={scale:.4f} (mp4 {mp4_dur:.1f}s vs egorec {meta['duration_s']:.1f}s)")
    else:
        print("  [warn] meta.json not found, using raw times (may drift)")

    for seg_id, start, end in seg_data:
        if is_shutdown_requested():
            return

        clean_key = r2_key_to_clean_key(r2_key, seg_id)

        try:
            # Correct segment times
            if meta:
                start = mp4_time_to_egorec_time(start, meta)
                end = mp4_time_to_egorec_time(end, meta)

            with tempfile.TemporaryDirectory(dir=str(SCRATCH_DIR), prefix="crop_") as tmp_dir:
                output_path = os.path.join(tmp_dir, os.path.basename(clean_key))
                clip_segment(source_path, start, end, output_path)
                upload_file(output_path, clean_key)

                if R2_OUTPUT_BUCKET:
                    output_prefix = clean_key_to_output_prefix(clean_key)
                    output_key = output_prefix + "segment.egorec"
                    print(f"  [output] {output_key}")
                    upload_to_output(output_path, output_key)

            # Update segment status
            with get_sync_session() as session:
                from core.domains.ego_segment.model import EgoSegment
                seg = session.get(EgoSegment, seg_id)
                if seg:
                    seg.status = "cropped"
                    seg.clean_key = clean_key
                    session.commit()
            print(f"  [done] segment {seg_id} -> {clean_key}")

        except Exception:
            tb = traceback.format_exc()
            print(f"  [error] segment {seg_id}: {tb}", file=sys.stderr)
            try:
                with get_sync_session() as session:
                    from core.domains.ego_segment.model import EgoSegment
                    seg = session.get(EgoSegment, seg_id)
                    if seg:
                        seg.status = "error"
                        session.commit()
            except Exception:
                pass

    # Free disk space
    local_path = r2_key_to_local_path(r2_key)
    if local_path.exists():
        local_path.unlink()
        print(f"  [cleanup] deleted {local_path}")


def worker_loop(worker_id: int):
    """Claim-and-process loop for a single worker."""
    install_signal_handlers()
    pid = os.getpid()
    print(f"[worker {worker_id}] started (pid {pid})")

    from core.domains.ego_episode.repository import EgoEpisodeRepo

    processed = 0
    while not is_shutdown_requested():
        with get_sync_session() as session:
            episode = EgoEpisodeRepo.claim_for_review_sync(session)
            if episode is None:
                print(f"[worker {worker_id}] no more reviewed episodes")
                break

            ep_id = episode.id
            ep_s3_key = episode.s3_key
            session.commit()

        print(f"[worker {worker_id}] episode {ep_id}: {ep_s3_key}")
        try:
            process_episode(ep_id, ep_s3_key)
            processed += 1
        except Exception:
            tb = traceback.format_exc()
            print(f"[worker {worker_id}] error on episode {ep_id}: {tb}", file=sys.stderr)

    print(f"[worker {worker_id}] finished. Processed {processed} episodes.")


def main():
    parser = argparse.ArgumentParser(description="Crop reviewed .egorec segments and upload to R2")
    parser.add_argument("--workers", type=int, default=1, help="Number of parallel workers (default: 1)")
    args = parser.parse_args()

    print("Crop worker starting...")
    print(f"  ego-qc:      {get_ego_qc()}")
    print(f"  scratch dir: {SCRATCH_DIR}")
    print(f"  R2 bucket:   {R2_BUCKET}")
    print(f"  workers:     {args.workers}")
    print()

    if args.workers == 1:
        worker_loop(0)
    else:
        processes = []
        for i in range(args.workers):
            p = multiprocessing.Process(target=worker_loop, args=(i,))
            p.start()
            processes.append(p)
        for p in processes:
            p.join()

    print("\nAll crop workers finished.")


if __name__ == "__main__":
    main()
