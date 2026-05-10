"""Reprocess EgoDex exports for hamer_done segments using fixed pipeline code.

Downloads existing hands.npz + .egorec from R2, fixes joints_3d scaling for
depth-refined hands, re-runs joint extraction + EgoDex export, and re-uploads.

No GPU required.

Runnable standalone:
    PYTHONPATH=. python -m services.ego.workers.reprocess
    PYTHONPATH=. python -m services.ego.workers.reprocess --workers 4
"""

import argparse
import multiprocessing
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

import numpy as np

from services.ego.workers.base import (
    SCRATCH_DIR,
    R2_BUCKET,
    get_r2_client,
    get_sync_session,
    install_signal_handlers,
    is_shutdown_requested,
)

# HaMeR pipeline location
HAMER_PIPELINE_DIR = Path(os.environ.get(
    "HAMER_PIPELINE_DIR",
    str(Path(__file__).resolve().parents[4] / "egorec-to-hamer" / "hamer-pipeline"),
))

HAMER_FPS = float(os.environ.get("HAMER_FPS", "10"))
HAMER_TASK = os.environ.get("HAMER_TASK", "manipulation")


def download_from_r2(r2_key: str, local_path: str):
    Path(local_path).parent.mkdir(parents=True, exist_ok=True)
    get_r2_client().download_file(R2_BUCKET, r2_key, local_path)


def upload_directory(local_dir: Path, r2_prefix: str, skip_dirs: set | None = None):
    skip_dirs = skip_dirs or set()
    s3 = get_r2_client()
    uploaded = 0
    for local_file in sorted(local_dir.rglob("*")):
        if not local_file.is_file():
            continue
        rel = local_file.relative_to(local_dir)
        if any(part in skip_dirs for part in rel.parts):
            continue
        r2_key = r2_prefix + str(rel)
        print(f"    [upload] {r2_key}")
        s3.upload_file(str(local_file), R2_BUCKET, r2_key)
        uploaded += 1
    return uploaded


def fix_hands_npz_joints(hands_npz_path: str) -> str:
    """Fix joints_3d scaling for depth-refined hands in a hands.npz file."""
    data = dict(np.load(hands_npz_path, allow_pickle=True))

    cam_t = data['hand_cam_t']
    joints_3d = data['hand_joints_3d'].copy()
    refined = data['hand_depth_refined']
    correction_mm = data['hand_depth_correction_mm']

    n_fixed = 0
    for i in range(len(refined)):
        if not refined[i]:
            continue
        wrist_z_new = joints_3d[i, 0, 2] + cam_t[i, 2]
        wrist_z_orig = wrist_z_new - correction_mm[i] / 1000.0
        if abs(wrist_z_orig) < 1e-6:
            continue
        scale = wrist_z_new / wrist_z_orig
        joints_3d[i] = joints_3d[i] * scale
        n_fixed += 1

    data['hand_joints_3d'] = joints_3d
    fixed_path = hands_npz_path.replace('.npz', '.fixed.npz')
    np.savez(fixed_path, **data)
    print(f"    [fix] scaled joints_3d for {n_fixed}/{refined.sum()} depth-refined hands")
    return fixed_path


def reprocess_segment(segment_id: str, clean_key: str, hamer_key: str):
    """Download data, fix it, re-run EgoDex export, upload results."""
    sys.path.insert(0, str(HAMER_PIPELINE_DIR))

    with tempfile.TemporaryDirectory(dir=str(SCRATCH_DIR), prefix="reprocess_") as tmp_dir:
        work_dir = Path(tmp_dir) / "work"
        output_dir = Path(tmp_dir) / "output"
        work_dir.mkdir()
        output_dir.mkdir()

        # 1. Download hands.npz
        hands_r2_key = hamer_key + "hands.npz"
        hands_local = str(work_dir / "hands.npz")
        print(f"    [download] {hands_r2_key}")
        download_from_r2(hands_r2_key, hands_local)

        # 2. Download .egorec
        egorec_local = str(work_dir / Path(clean_key).name)
        print(f"    [download] {clean_key}")
        download_from_r2(clean_key, egorec_local)

        # 3. Fix joints_3d scaling
        fixed_hands_path = fix_hands_npz_joints(hands_local)

        # 4. Extract frames
        from egorec_loader import extract_from_egorec
        rgb_paths, depth_paths, timestamps, camera_info = extract_from_egorec(
            egorec_local, work_dir / "frames", target_fps=HAMER_FPS,
        )
        print(f"    [extract] {len(rgb_paths)} frames, camera fx={camera_info.get('fx', '?')}")

        # 5. Load fixed hand results
        from hand_result import load_hands_npz
        frame_results = load_hands_npz(fixed_hands_path)

        # 6. Run EgoDex export
        from run_pipeline import export_egodex
        export_egodex(
            rgb_paths=rgb_paths, depth_paths=depth_paths, timestamps=timestamps,
            frame_results=frame_results, camera_info=camera_info,
            output_dir=output_dir, task=HAMER_TASK, fps=HAMER_FPS,
            no_body=True, device="cpu",
        )

        # 7. Save fixed hands.npz to output
        shutil.copy2(fixed_hands_path, str(output_dir / "hands.npz"))

        # 8. Upload results
        uploaded = upload_directory(output_dir, hamer_key, skip_dirs={"_work"})
        print(f"    [uploaded] {uploaded} files to {hamer_key}")


def worker_loop(worker_id: int):
    install_signal_handlers()
    pid = os.getpid()
    print(f"[worker {worker_id}] started (pid {pid})")

    from core.domains.ego_segment.repository import EgoSegmentRepo

    processed = 0
    while not is_shutdown_requested():
        with get_sync_session() as session:
            segment = EgoSegmentRepo.claim_for_stage_sync(session, "hamer_done", "reprocessing")
        if segment is None:
            print(f"[worker {worker_id}] no more segments to reprocess")
            break

        seg_id = segment.id
        seg_clean_key = segment.clean_key
        seg_hamer_key = segment.hamer_key

        print(f"[worker {worker_id}] segment {seg_id}: {seg_clean_key}")

        # Skip segments without hands.npz on R2
        hands_r2_key = seg_hamer_key + "hands.npz"
        try:
            get_r2_client().head_object(Bucket=R2_BUCKET, Key=hands_r2_key)
        except Exception:
            print(f"  [skip] no hands.npz on R2 at {hands_r2_key}")
            with get_sync_session() as session:
                from core.domains.ego_segment.model import EgoSegment
                seg = session.get(EgoSegment, seg_id)
                if seg:
                    seg.status = "hamer_done"
                    session.commit()
            continue

        try:
            reprocess_segment(seg_id, seg_clean_key, seg_hamer_key)
            # Mark back as hamer_done
            with get_sync_session() as session:
                from core.domains.ego_segment.model import EgoSegment
                seg = session.get(EgoSegment, seg_id)
                if seg:
                    seg.status = "hamer_done"
                    session.commit()
            processed += 1
            print(f"  [done] segment {seg_id}")
        except Exception:
            tb = traceback.format_exc()
            print(f"[worker {worker_id}] error on segment {seg_id}: {tb}", file=sys.stderr)
            try:
                with get_sync_session() as session:
                    from core.domains.ego_segment.model import EgoSegment
                    seg = session.get(EgoSegment, seg_id)
                    if seg:
                        seg.status = "hamer_done"
                        session.commit()
            except Exception:
                pass

    print(f"[worker {worker_id}] finished. Reprocessed {processed} segments.")


def main():
    parser = argparse.ArgumentParser(
        description="Reprocess EgoDex exports with fixed pipeline code (CPU only)"
    )
    parser.add_argument("--workers", type=int, default=1, help="Number of parallel workers (default: 1)")
    args = parser.parse_args()

    print("EgoDex reprocessor starting...")
    print(f"  pipeline:    {HAMER_PIPELINE_DIR}")
    print(f"  scratch dir: {SCRATCH_DIR}")
    print(f"  R2 bucket:   {R2_BUCKET}")
    print(f"  fps:         {HAMER_FPS}")
    print(f"  task:        {HAMER_TASK}")
    print(f"  workers:     {args.workers}")
    print()

    if args.workers == 1:
        install_signal_handlers()
        worker_loop(0)
    else:
        processes = []
        for i in range(args.workers):
            p = multiprocessing.Process(target=worker_loop, args=(i,))
            p.start()
            processes.append(p)
        for p in processes:
            p.join()

    print("\nAll reprocessing workers finished.")


if __name__ == "__main__":
    main()
