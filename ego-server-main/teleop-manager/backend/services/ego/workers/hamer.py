# Set OpenGL platform early, before any imports that touch pyrender/OpenGL.
import os as _os
_os.environ.setdefault('PYOPENGL_PLATFORM', 'egl')

"""HaMeR worker: run HaMeR inference on cropped .egorec segments and upload results to R2.

Pipelined architecture: CPU stages (frame extraction, post-processing, upload)
run on background threads while the GPU processes the current segment.

Runnable standalone:
    PYTHONPATH=. python -m services.ego.workers.hamer
    PYTHONPATH=. python -m services.ego.workers.hamer --workers 2
"""

import argparse
import multiprocessing
import os
import shutil
import sys
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, Future
from pathlib import Path
from typing import Optional

from services.ego.workers.base import (
    SCRATCH_DIR,
    R2_BUCKET,
    R2_OUTPUT_BUCKET,
    get_r2_client,
    get_sync_session,
    install_signal_handlers,
    is_shutdown_requested,
    r2_key_to_local_path,
    upload_to_output,
)
from services.ego.paths import (
    r2_key_to_hamer_prefix,
    clean_key_to_output_prefix,
)

# HaMeR pipeline location
HAMER_PIPELINE_DIR = Path(os.environ.get(
    "HAMER_PIPELINE_DIR",
    str(Path(__file__).resolve().parents[4] / "egorec-to-hamer" / "hamer-pipeline"),
))

# HaMeR options (configurable via env)
HAMER_FPS = float(os.environ.get("HAMER_FPS", "30"))
HAMER_TASK = os.environ.get("HAMER_TASK", "manipulation")
HAMER_DEVICE = os.environ.get("HAMER_DEVICE", "cuda")
HAMER_DETECT_EVERY = int(os.environ.get("HAMER_DETECT_EVERY", "1"))
MAX_GAP_SECONDS = float(os.environ.get("HAMER_MAX_GAP_SECONDS", "0.667"))


def _init_pipeline_imports():
    """Add HaMeR pipeline to sys.path and import pipeline functions."""
    pipeline_dir = str(HAMER_PIPELINE_DIR)
    if pipeline_dir not in sys.path:
        sys.path.insert(0, pipeline_dir)


def ensure_local_egorec(r2_key: str) -> str:
    """Find .egorec segment locally, downloading from R2 if not present."""
    local_path = r2_key_to_local_path(r2_key)
    if local_path.exists():
        print(f"  [local] {local_path} ({local_path.stat().st_size} bytes)")
        return str(local_path)
    print(f"  [download] {r2_key} -> {local_path}")
    local_path.parent.mkdir(parents=True, exist_ok=True)
    get_r2_client().download_file(R2_BUCKET, r2_key, str(local_path))
    print(f"  [downloaded] {local_path.stat().st_size} bytes")
    return str(local_path)


def upload_directory(local_dir: Path, r2_prefix: str, output_prefix: str | None = None,
                     skip_dirs: set | None = None):
    """Upload all files in a directory to R2 under the given prefix."""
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
        print(f"  [upload] {r2_key}")
        s3.upload_file(str(local_file), R2_BUCKET, r2_key)

        if output_prefix and R2_OUTPUT_BUCKET:
            output_key = output_prefix + str(rel)
            print(f"  [output] {output_key}")
            upload_to_output(str(local_file), output_key)

        uploaded += 1
    return uploaded


# ---------------------------------------------------------------------------
# Pipeline stages
# ---------------------------------------------------------------------------

def pre_stage(segment_id: str, clean_key: str) -> dict:
    """CPU/IO stage: download .egorec + extract frames to disk."""
    from run_pipeline import extract_frames

    local_egorec = ensure_local_egorec(clean_key)

    scratch_dir = SCRATCH_DIR / "hamer_work"
    scratch_dir.mkdir(parents=True, exist_ok=True)
    output_dir = Path(tempfile.mkdtemp(dir=str(scratch_dir), prefix="hamer_"))
    work_dir = output_dir / "_work"
    work_dir.mkdir()

    t0 = time.time()
    rgb_paths, depth_paths, timestamps, camera_info = extract_frames(
        Path(local_egorec), work_dir, HAMER_FPS,
    )
    extract_time = time.time() - t0
    print(f"  [pre] extracted {len(rgb_paths)} frames in {extract_time:.1f}s")

    return {
        "segment_id": segment_id,
        "clean_key": clean_key,
        "local_egorec": local_egorec,
        "output_dir": output_dir,
        "work_dir": work_dir,
        "rgb_paths": rgb_paths,
        "depth_paths": depth_paths,
        "timestamps": timestamps,
        "camera_info": camera_info,
    }


def ego_motion_stage(pre_result: dict) -> dict | None:
    """Run ego motion estimation on GPU, concurrent with HaMeR inference."""
    from ego_motion import EgoMotionEstimator

    depth_paths = pre_result["depth_paths"]
    camera_info = pre_result["camera_info"]

    if not depth_paths or 'fx' not in camera_info:
        return None

    import cv2
    sample = cv2.imread(pre_result["rgb_paths"][0])
    img_h, img_w = sample.shape[:2]

    t0 = time.time()
    estimator = EgoMotionEstimator(
        fx=camera_info['fx'], fy=camera_info['fy'],
        ppx=camera_info['ppx'], ppy=camera_info['ppy'],
        width=img_w, height=img_h,
        depth_scale=camera_info.get('depth_scale', 0.001),
        device=HAMER_DEVICE,
    )
    ego_result = estimator.estimate(
        pre_result["rgb_paths"], depth_paths, pre_result["timestamps"],
    )
    ego_time = time.time() - t0
    print(f"  [ego] {len(ego_result['camera_poses'])} poses in {ego_time:.1f}s "
          f"(mean quality: {ego_result['quality'].mean():.2f})")
    return ego_result


def gpu_stage(pre_result: dict, engine) -> dict:
    """GPU stage: run HaMeR inference using a persistent engine."""
    from run_pipeline import run_hamer_inference

    t0 = time.time()
    frame_results = run_hamer_inference(
        pre_result["rgb_paths"],
        pre_result["timestamps"],
        detect_every_n=HAMER_DETECT_EVERY,
        engine=engine,
    )
    gpu_time = time.time() - t0
    total_hands = sum(len(fr.hands) for fr in frame_results)
    print(f"  [gpu] {len(pre_result['rgb_paths'])} frames, "
          f"{total_hands} hands in {gpu_time:.1f}s "
          f"({len(pre_result['rgb_paths'])/gpu_time:.1f} fps)")

    pre_result["frame_results"] = frame_results
    return pre_result


def post_stage(gpu_result: dict, ego_motion_result: dict | None = None) -> None:
    """CPU stage: depth refinement, smoothing, egodex export, upload, DB update."""
    from run_pipeline import (
        apply_depth_refinement,
        correct_chirality_retroactive,
        apply_temporal_smoothing,
        interpolate_gaps,
        normalize_betas,
        export_egodex,
    )
    from hand_result import save_hands_npz

    segment_id = gpu_result["segment_id"]
    output_dir = gpu_result["output_dir"]

    try:
        frame_results = gpu_result["frame_results"]
        depth_paths = gpu_result["depth_paths"]
        camera_info = gpu_result["camera_info"]
        rgb_paths = gpu_result["rgb_paths"]

        t0 = time.time()

        if depth_paths:
            apply_depth_refinement(frame_results, depth_paths, camera_info, rgb_paths)
        correct_chirality_retroactive(frame_results, fps=HAMER_FPS)
        apply_temporal_smoothing(frame_results, fps=HAMER_FPS)
        normalize_betas(frame_results)
        interpolate_gaps(frame_results, max_gap=round(MAX_GAP_SECONDS * HAMER_FPS), fps=HAMER_FPS)

        save_hands_npz(frame_results, str(output_dir / "hands.npz"))

        export_egodex(
            rgb_paths, depth_paths, gpu_result["timestamps"],
            frame_results, camera_info, output_dir, HAMER_TASK, HAMER_FPS,
            no_body=True, device="cpu",
            ego_motion_result=ego_motion_result,
        )

        post_time = time.time() - t0
        print(f"  [post] post-processed in {post_time:.1f}s")

        # Upload results to R2
        t0 = time.time()
        clean_key = gpu_result["clean_key"]
        hamer_prefix = r2_key_to_hamer_prefix(clean_key)
        output_prefix = clean_key_to_output_prefix(clean_key) if R2_OUTPUT_BUCKET else None
        uploaded = upload_directory(
            output_dir, hamer_prefix,
            output_prefix=output_prefix,
            skip_dirs={"_work"},
        )
        upload_time = time.time() - t0
        print(f"  [upload] {uploaded} files in {upload_time:.1f}s")

        # Update DB
        with get_sync_session() as session:
            from core.domains.ego_segment.model import EgoSegment
            seg = session.get(EgoSegment, segment_id)
            if seg:
                seg.status = "hamer_done"
                seg.hamer_key = hamer_prefix
                session.commit()

        print(f"  [done] segment {segment_id} -> hamer_done")

        # Cleanup downloaded .egorec
        egorec_path = Path(gpu_result["local_egorec"])
        if egorec_path.exists():
            egorec_path.unlink()
            print(f"  [cleanup] deleted {egorec_path}")
    except Exception:
        tb = traceback.format_exc()
        print(f"  [post] error on segment {segment_id}: {tb}", file=sys.stderr)
        _record_error(segment_id, tb)
        raise
    finally:
        shutil.rmtree(str(output_dir), ignore_errors=True)


def _record_error(segment_id: str, tb: str):
    try:
        with get_sync_session() as session:
            from core.domains.ego_segment.model import EgoSegment
            seg = session.get(EgoSegment, segment_id)
            if seg:
                seg.status = "hamer_error"
                session.commit()
    except Exception:
        print(f"  failed to record error for segment {segment_id}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Worker loop
# ---------------------------------------------------------------------------

def worker_loop(worker_id: int):
    """Pipelined worker: overlaps CPU and GPU stages across segments."""
    install_signal_handlers()
    pid = os.getpid()
    print(f"[worker {worker_id}] started (pid {pid})")

    _init_pipeline_imports()

    from run_pipeline import load_engine
    from core.domains.ego_segment.repository import EgoSegmentRepo

    print(f"[worker {worker_id}] loading HaMeR models (one-time)...")
    engine = load_engine(device=HAMER_DEVICE, fps=HAMER_FPS)
    print(f"[worker {worker_id}] models loaded, starting pipeline")

    cpu_pool = ThreadPoolExecutor(max_workers=3)
    post_future: Optional[Future] = None
    pre_future: Optional[Future] = None
    processed = 0

    # Claim first segment
    with get_sync_session() as session:
        segment = EgoSegmentRepo.claim_for_stage_sync(session, "cropped", "hamer_processing")
        if segment is None:
            print(f"[worker {worker_id}] no cropped segments available")
            cpu_pool.shutdown(wait=False)
            return
        seg_id = segment.id
        seg_clean_key = segment.clean_key
    print(f"[worker {worker_id}] segment {seg_id}: {seg_clean_key}")

    try:
        pre_result = pre_stage(seg_id, seg_clean_key)
    except Exception:
        tb = traceback.format_exc()
        print(f"[worker {worker_id}] pre-stage error on segment {seg_id}: {tb}", file=sys.stderr)
        _record_error(seg_id, tb)
        pre_result = None

    next_segment = None

    while not is_shutdown_requested():
        if pre_result is None:
            with get_sync_session() as session:
                segment = EgoSegmentRepo.claim_for_stage_sync(session, "cropped", "hamer_processing")
                if segment is None:
                    break
                seg_id = segment.id
                seg_clean_key = segment.clean_key
            print(f"[worker {worker_id}] segment {seg_id}: {seg_clean_key}")
            try:
                pre_result = pre_stage(seg_id, seg_clean_key)
            except Exception:
                tb = traceback.format_exc()
                print(f"[worker {worker_id}] pre-stage error: {tb}", file=sys.stderr)
                _record_error(seg_id, tb)
                continue

        # Claim next segment and start its pre-stage in background
        with get_sync_session() as session:
            next_segment = EgoSegmentRepo.claim_for_stage_sync(session, "cropped", "hamer_processing")
            if next_segment is not None:
                next_seg_id = next_segment.id
                next_seg_clean_key = next_segment.clean_key
        if next_segment is not None:
            pre_future = cpu_pool.submit(pre_stage, next_seg_id, next_seg_clean_key)
            print(f"[worker {worker_id}] prefetching segment {next_seg_id}")

        # GPU + ego motion (concurrent)
        ego_future = cpu_pool.submit(ego_motion_stage, pre_result)

        try:
            gpu_result = gpu_stage(pre_result, engine)
        except Exception:
            tb = traceback.format_exc()
            print(f"[worker {worker_id}] GPU error on segment {pre_result['segment_id']}: {tb}", file=sys.stderr)
            _record_error(pre_result["segment_id"], tb)
            shutil.rmtree(str(pre_result["output_dir"]), ignore_errors=True)
            gpu_result = None

        ego_motion_result = None
        try:
            ego_motion_result = ego_future.result()
        except Exception:
            tb = traceback.format_exc()
            print(f"  [ego] ego motion failed (non-fatal): {tb}", file=sys.stderr)

        # Wait for previous post-stage
        if post_future is not None:
            try:
                post_future.result()
            except Exception:
                pass

        # Start post-stage for current segment
        if gpu_result is not None:
            post_future = cpu_pool.submit(post_stage, gpu_result, ego_motion_result)
            processed += 1
        else:
            post_future = None

        # Get next segment's pre-stage result
        if pre_future is not None:
            try:
                pre_result = pre_future.result()
            except Exception:
                tb = traceback.format_exc()
                print(f"[worker {worker_id}] pre-stage error: {tb}", file=sys.stderr)
                if next_segment:
                    _record_error(next_seg_id, tb)
                pre_result = None
            pre_future = None
        elif next_segment is None:
            break
        else:
            pre_result = None

    # Drain: wait for final post-stage
    if post_future is not None:
        try:
            post_future.result()
        except Exception:
            pass

    cpu_pool.shutdown(wait=True)
    print(f"[worker {worker_id}] finished. Processed {processed} segments.")


def main():
    parser = argparse.ArgumentParser(
        description="Run HaMeR on cropped .egorec segments and upload to R2"
    )
    parser.add_argument(
        "--workers", type=int, default=1,
        help="Number of parallel workers (default: 1, use >1 for multi-GPU)",
    )
    args = parser.parse_args()

    print("HaMeR worker starting (pipelined)...")
    print(f"  pipeline dir:  {HAMER_PIPELINE_DIR}")
    print(f"  scratch dir:   {SCRATCH_DIR}")
    print(f"  R2 bucket:     {R2_BUCKET}")
    print(f"  fps:           {HAMER_FPS}")
    print(f"  task:          {HAMER_TASK}")
    print(f"  device:        {HAMER_DEVICE}")
    print(f"  detect-every:  {HAMER_DETECT_EVERY}")
    print(f"  max-gap-sec:   {MAX_GAP_SECONDS}")
    print(f"  workers:       {args.workers}")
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

    print("\nAll HaMeR workers finished.")


if __name__ == "__main__":
    main()
