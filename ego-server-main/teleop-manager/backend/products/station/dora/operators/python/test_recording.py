#!/usr/bin/env python3
"""
Diagnostic script: test the full recording → finalize pipeline outside of dora.

Bypasses the dora event loop and calls the Rust recorder directly, timing every
step. Use this to pin down where finalization gets slow.

Usage (from teleop-manager/backend/products/station/dora/operators/python/):

    # Synthetic data (no hardware needed):
    python test_recording.py

    # Bimanual synthetic:
    python test_recording.py --bimanual

    # Longer recording:
    python test_recording.py --bimanual --seconds 10

    # With real cameras (requires pyrealsense2 + opencv):
    python test_recording.py --bimanual --real-cameras

    # With real cameras + real arms (requires i2rt SDK):
    python test_recording.py --bimanual --real-cameras --real-arms

    # Real cameras only, no arms:
    python test_recording.py --bimanual --real-cameras --seconds 5
"""

import argparse
import math
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

# Add the Rust extension to the path
RECORDER_ROOT = Path(__file__).resolve().parent.parent / "rust" / "teleop_recorder"
sys.path.insert(0, str(RECORDER_ROOT / "python"))

try:
    from teleop_recorder import RecordingSession
    RUST_AVAILABLE = True
except ImportError as e:
    RUST_AVAILABLE = False
    RUST_ERROR = str(e)


# ── RealSense Camera Capture ─────────────────────────────────────────────

class RealSenseCapture:
    """Manages RealSense camera pipelines for real frame capture."""

    def __init__(self, camera_names: list, width: int = 640, height: int = 480, fps: int = 30):
        import pyrealsense2 as rs
        import cv2
        self.rs = rs
        self.cv2 = cv2
        self.width = width
        self.height = height
        self.fps = fps
        self.camera_names = camera_names
        self.pipelines = {}
        self.encode_params = [cv2.IMWRITE_JPEG_QUALITY, 85]

        ctx = rs.context()
        devices = ctx.query_devices()
        serials = []
        for dev in devices:
            name = dev.get_info(rs.camera_info.name)
            serial = dev.get_info(rs.camera_info.serial_number)
            serials.append((name, serial))
            print(f"    Found: {name} (serial: {serial})")

        if len(serials) < len(camera_names):
            print(f"    WARNING: Only {len(serials)} cameras found, need {len(camera_names)}")
            print("    Will duplicate frames from available cameras")

        # Map camera names to serials (round-robin if fewer cameras than names)
        for i, cam_name in enumerate(camera_names):
            serial_idx = i % len(serials)
            _, serial = serials[serial_idx]

            pipeline = rs.pipeline()
            config = rs.config()
            config.enable_device(serial)
            config.enable_stream(rs.stream.color, width, height, rs.format.bgr8, fps)

            try:
                pipeline.start(config)
                self.pipelines[cam_name] = pipeline
                print(f"    {cam_name} → serial {serial}")
            except Exception as e:
                print(f"    ERROR starting {cam_name}: {e}")

        # Let auto-exposure settle
        print("    Waiting 1s for auto-exposure...")
        time.sleep(1.0)
        # Flush initial frames
        for pipeline in self.pipelines.values():
            for _ in range(5):
                try:
                    pipeline.wait_for_frames(500)
                except:
                    pass

    def capture_frame(self, camera_name: str) -> bytes:
        """Capture a JPEG frame from the named camera. Returns JPEG bytes."""
        import numpy as np
        pipeline = self.pipelines.get(camera_name)
        if pipeline is None:
            return None

        frames = pipeline.wait_for_frames(1000)
        color_frame = frames.get_color_frame()
        if not color_frame:
            return None

        bgr = np.asanyarray(color_frame.get_data())
        success, jpeg_data = self.cv2.imencode('.jpg', bgr, self.encode_params)
        if not success:
            return None
        return jpeg_data.tobytes()

    def stop(self):
        """Stop all pipelines."""
        for name, pipeline in self.pipelines.items():
            try:
                pipeline.stop()
            except:
                pass
        self.pipelines.clear()


# ── Robot Arm Reading ─────────────────────────────────────────────────────

class ArmReader:
    """Reads joint positions from real I2RT YAM Pro arms."""

    def __init__(self, bimanual: bool):
        from robot_interface import RobotInterface, GripperType
        self.bimanual = bimanual
        self.arms = {}

        if bimanual:
            # Bimanual: left follower on can0, right follower on can2
            print("    Connecting to left arm (can0)...")
            self.arms["left"] = RobotInterface(
                can_channel="can0",
                gripper_type=GripperType.CRANK_4310,
                enable_on_init=False,
            )
            print("    Connecting to right arm (can2)...")
            self.arms["right"] = RobotInterface(
                can_channel="can2",
                gripper_type=GripperType.CRANK_4310,
                enable_on_init=False,
            )
        else:
            print("    Connecting to arm (can0)...")
            self.arms["single"] = RobotInterface(
                can_channel="can0",
                gripper_type=GripperType.CRANK_4310,
                enable_on_init=False,
            )
        print("    Arms connected.")

    def read_state(self) -> list:
        """Read current joint positions. Returns list of floats (7 or 14 DOF)."""
        if self.bimanual:
            left_state = self.arms["left"].get_state()
            right_state = self.arms["right"].get_state()
            return list(left_state.joint_positions) + list(right_state.joint_positions)
        else:
            state = self.arms["single"].get_state()
            return list(state.joint_positions)

    def read_velocities(self) -> list:
        """Read current joint velocities."""
        if self.bimanual:
            left_state = self.arms["left"].get_state()
            right_state = self.arms["right"].get_state()
            return list(left_state.joint_velocities) + list(right_state.joint_velocities)
        else:
            state = self.arms["single"].get_state()
            return list(state.joint_velocities)


# ── Synthetic Data Generators ─────────────────────────────────────────────

def make_jpeg(width: int = 640, height: int = 480) -> bytes:
    """Generate a minimal valid JPEG (solid gray). ~2KB at 640x480."""
    try:
        from PIL import Image
        import io
        img = Image.new("RGB", (width, height), (128, 128, 128))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=50)
        return buf.getvalue()
    except ImportError:
        pass

    # Fallback: raw BGR + let Rust do the JPEG encoding via push_frame_raw
    return None


def make_bgr(width: int = 640, height: int = 480) -> bytes:
    """Generate a solid gray BGR frame."""
    return bytes([128] * (width * height * 3))


def bimanual_state(frame: int) -> list:
    """Generate realistic 14-DOF bimanual joint positions."""
    t = frame * 0.033  # ~30fps timing
    left = [
        math.sin(t * 0.5) * 0.3,
        math.cos(t * 0.3) * 0.2 + 0.5,
        math.sin(t * 0.7) * 0.1,
        -0.8 + math.sin(t * 0.2) * 0.1,
        math.cos(t * 0.4) * 0.15,
        0.3 + math.sin(t * 0.6) * 0.05,
        0.0,
    ]
    right = [
        -math.sin(t * 0.5) * 0.3,
        math.cos(t * 0.3) * 0.2 + 0.5,
        -math.sin(t * 0.7) * 0.1,
        -0.8 + math.sin(t * 0.2) * 0.1,
        -math.cos(t * 0.4) * 0.15,
        0.3 + math.sin(t * 0.6) * 0.05,
        0.0,
    ]
    return left + right


def single_arm_state(frame: int) -> list:
    """Generate realistic 7-DOF joint positions."""
    t = frame * 0.033
    return [
        math.sin(t * 0.5) * 0.3,
        math.cos(t * 0.3) * 0.2 + 0.5,
        math.sin(t * 0.7) * 0.1,
        -0.8 + math.sin(t * 0.2) * 0.1,
        math.cos(t * 0.4) * 0.15,
        0.3 + math.sin(t * 0.6) * 0.05,
        0.0,
    ]


# ── Utilities ─────────────────────────────────────────────────────────────

def try_get_realsense_cameras():
    """Try to discover connected RealSense cameras."""
    try:
        import pyrealsense2 as rs
        ctx = rs.context()
        devices = ctx.query_devices()
        names = []
        for dev in devices:
            name = dev.get_info(rs.camera_info.name)
            serial = dev.get_info(rs.camera_info.serial_number)
            names.append((name, serial))
        return names
    except ImportError:
        return None
    except Exception as e:
        print(f"  RealSense error: {e}")
        return []


def timed(label: str):
    """Context manager that prints elapsed time."""
    class Timer:
        def __init__(self):
            self.elapsed = 0.0
        def __enter__(self):
            self.start = time.perf_counter()
            return self
        def __exit__(self, *args):
            self.elapsed = time.perf_counter() - self.start
            print(f"  {label}: {self.elapsed:.3f}s")
    return Timer()


# ── Main Test ─────────────────────────────────────────────────────────────

def run_test(args):
    if not RUST_AVAILABLE:
        print(f"ERROR: Rust recorder not available: {RUST_ERROR}")
        print(f"Build with: cd {RECORDER_ROOT} && maturin develop --release")
        sys.exit(1)

    bimanual = args.bimanual
    seconds = args.seconds
    fps = args.fps
    num_frames = int(seconds * fps)
    state_dim = 14 if bimanual else 7
    action_dim = 14 if bimanual else 7
    cameras = (
        ["left_wrist", "right_wrist", "env"] if bimanual
        else ["wrist", "env"]
    )
    width, height = 640, 480

    mode = "BIMANUAL" if bimanual else "SINGLE-ARM"
    hw_cameras = "REAL" if args.real_cameras else "SYNTHETIC"
    hw_arms = "REAL" if args.real_arms else "SYNTHETIC"
    print(f"\n{'='*60}")
    print(f"  Recording Test — {mode}")
    print(f"  {num_frames} frames @ {fps}fps = {seconds}s")
    print(f"  {state_dim}-DOF, {len(cameras)} cameras ({', '.join(cameras)})")
    print(f"  Resolution: {width}x{height}")
    print(f"  Cameras: {hw_cameras}  |  Arms: {hw_arms}")
    print(f"{'='*60}\n")

    # ── Initialize real cameras ──────────────────────────────────
    rs_capture = None
    if args.real_cameras:
        try:
            print("  Initializing RealSense cameras...")
            rs_capture = RealSenseCapture(cameras, width, height, fps)
            if not rs_capture.pipelines:
                print("  WARNING: No cameras started, falling back to synthetic")
                rs_capture = None
                args.real_cameras = False
            else:
                # Test capture
                for cam in cameras:
                    test_jpeg = rs_capture.capture_frame(cam)
                    if test_jpeg:
                        print(f"    Test frame from {cam}: {len(test_jpeg)} bytes")
                    else:
                        print(f"    WARNING: No frame from {cam}")
        except ImportError:
            print("  WARNING: pyrealsense2 or cv2 not installed, using synthetic frames")
            args.real_cameras = False
        except Exception as e:
            print(f"  WARNING: Camera init failed: {e}")
            args.real_cameras = False

    # ── Initialize real arms ─────────────────────────────────────
    arm_reader = None
    if args.real_arms:
        try:
            print("  Initializing arms...")
            arm_reader = ArmReader(bimanual)
            # Test read
            test_state = arm_reader.read_state()
            print(f"    Test state read: {len(test_state)} DOF = {[f'{v:.3f}' for v in test_state]}")
        except ImportError:
            print("  WARNING: robot_interface not available, using synthetic state")
            args.real_arms = False
        except Exception as e:
            print(f"  WARNING: Arm init failed: {e}")
            args.real_arms = False

    # ── Prepare synthetic fallbacks ──────────────────────────────
    jpeg = None
    use_raw = False
    raw_frame = None
    if not args.real_cameras:
        jpeg = make_jpeg(width, height)
        use_raw = jpeg is None
        if use_raw:
            print("  Using raw BGR frames (Pillow not installed)")
            raw_frame = make_bgr(width, height)
        else:
            print(f"  Using synthetic JPEG frames ({len(jpeg)} bytes each)")

    gen_state = bimanual_state if bimanual else single_arm_state

    # Create temp directory
    tmpdir = tempfile.mkdtemp(prefix="recorder_test_")
    dataset_path = os.path.join(tmpdir, "test_dataset")
    print(f"  Dataset path: {dataset_path}\n")

    try:
        _run_recording(
            args, session_params=dict(
                dataset_path=dataset_path,
                cameras=cameras,
                fps=fps,
                state_dim=state_dim,
                action_dim=action_dim,
                bimanual=bimanual,
            ),
            num_frames=num_frames,
            rs_capture=rs_capture,
            arm_reader=arm_reader,
            gen_state=gen_state,
            jpeg=jpeg,
            use_raw=use_raw,
            raw_frame=raw_frame,
            width=width,
            height=height,
        )
    finally:
        if rs_capture:
            rs_capture.stop()
        if not args.keep:
            shutil.rmtree(tmpdir, ignore_errors=True)
            print(f"  Cleaned up {tmpdir}")
        else:
            print(f"  Output kept at: {dataset_path}")


def _run_recording(
    args,
    session_params: dict,
    num_frames: int,
    rs_capture,
    arm_reader,
    gen_state,
    jpeg,
    use_raw: bool,
    raw_frame,
    width: int,
    height: int,
):
    fps = session_params["fps"]
    state_dim = session_params["state_dim"]
    action_dim = session_params["action_dim"]
    cameras = session_params["cameras"]
    dataset_path = session_params["dataset_path"]

    # ── Step 1: Create session ──────────────────────────────────
    with timed("1. Create RecordingSession") as t_create:
        session = RecordingSession(
            dataset_path,
            cameras,
            fps=fps,
            state_dim=state_dim,
            action_dim=action_dim,
            task_description="diagnostic test recording",
            bimanual=session_params["bimanual"],
        )

    # ── Step 2: Start episode ───────────────────────────────────
    with timed("2. Start episode") as t_start:
        session.start_episode(0)

    # ── Step 3: Push initial state + action (prime the latches) ──
    if arm_reader:
        state_0 = arm_reader.read_state()
    else:
        state_0 = gen_state(0)
    action_0 = state_0[:]  # action = same shape
    session.push_state(state_0, [0.0] * state_dim, 0)
    session.push_action(action_0, 0)

    # ── Step 4: Recording loop ──────────────────────────────────
    print(f"\n  3. Recording {num_frames} frames (real-time pacing: {'YES' if args.real_cameras else 'NO'})...")
    frame_times = []
    capture_times = []
    encode_times = []
    push_times = []
    jpeg_sizes = []
    status_interval = max(1, num_frames // 5)
    frame_period = 1.0 / fps

    recording_start = time.perf_counter()
    next_frame_time = recording_start

    for i in range(num_frames):
        t_ns = int(i * (1e9 / fps))
        frame_start = time.perf_counter()

        # Read state from arms or generate synthetic
        t_state_start = time.perf_counter()
        if arm_reader:
            state = arm_reader.read_state()
            velocities = arm_reader.read_velocities()
        else:
            state = gen_state(i)
            velocities = [0.0] * state_dim
        action = state[:]  # In test mode, action mirrors state
        session.push_state(state, velocities, t_ns)
        session.push_action(action, t_ns)

        # Capture and push camera frames
        for cam in cameras:
            t_cap_start = time.perf_counter()

            if rs_capture:
                cam_jpeg = rs_capture.capture_frame(cam)
                if cam_jpeg is None:
                    # Fallback to synthetic if capture fails
                    if jpeg:
                        cam_jpeg = jpeg
                    else:
                        session.push_frame_raw(cam, make_bgr(width, height), width, height, t_ns)
                        continue
                jpeg_sizes.append(len(cam_jpeg))
                t_cap_end = time.perf_counter()
                capture_times.append(t_cap_end - t_cap_start)

                t_push_start = time.perf_counter()
                session.push_frame(cam, cam_jpeg, t_ns)
                push_times.append(time.perf_counter() - t_push_start)
            else:
                if use_raw:
                    session.push_frame_raw(cam, raw_frame, width, height, t_ns)
                else:
                    session.push_frame(cam, jpeg, t_ns)

        frame_elapsed = time.perf_counter() - frame_start
        frame_times.append(frame_elapsed)

        if (i + 1) % status_interval == 0:
            status = session.get_status()
            extra = ""
            if jpeg_sizes:
                avg_jpeg = sum(jpeg_sizes[-status_interval*len(cameras):]) / max(1, len(jpeg_sizes[-status_interval*len(cameras):]))
                extra = f", jpeg_avg={avg_jpeg/1024:.1f}KB"
            print(f"    [{i+1}/{num_frames}] frames={status.frame_count}, "
                  f"states={status.state_count}, actions={status.action_count}, "
                  f"mem={status.memory_mb:.1f}MB{extra}")

        # Real-time pacing when using real cameras
        if args.real_cameras:
            next_frame_time += frame_period
            sleep_time = next_frame_time - time.perf_counter()
            if sleep_time > 0:
                time.sleep(sleep_time)

    recording_elapsed = time.perf_counter() - recording_start
    avg_frame = sum(frame_times) / len(frame_times) * 1000
    max_frame = max(frame_times) * 1000
    p99_frame = sorted(frame_times)[int(len(frame_times) * 0.99)] * 1000

    print(f"\n  Recording complete: {recording_elapsed:.3f}s total")
    print(f"  Frame timing: avg={avg_frame:.2f}ms, p99={p99_frame:.2f}ms, max={max_frame:.2f}ms")

    if capture_times:
        avg_cap = sum(capture_times) / len(capture_times) * 1000
        max_cap = max(capture_times) * 1000
        print(f"  Capture timing: avg={avg_cap:.2f}ms, max={max_cap:.2f}ms")
    if push_times:
        avg_push = sum(push_times) / len(push_times) * 1000
        max_push = max(push_times) * 1000
        print(f"  Push timing: avg={avg_push:.2f}ms, max={max_push:.2f}ms")
    if jpeg_sizes:
        avg_jpeg = sum(jpeg_sizes) / len(jpeg_sizes)
        min_jpeg = min(jpeg_sizes)
        max_jpeg = max(jpeg_sizes)
        print(f"  JPEG sizes: avg={avg_jpeg/1024:.1f}KB, min={min_jpeg/1024:.1f}KB, max={max_jpeg/1024:.1f}KB")

    # ── Step 5: Pre-finalize status ──────────────────────────────
    status = session.get_status()
    print("\n  Pre-finalize status:")
    print(f"    frame_count:  {status.frame_count}")
    print(f"    state_count:  {status.state_count}")
    print(f"    action_count: {status.action_count}")
    print(f"    duration:     {status.duration_secs:.2f}s")
    print(f"    memory:       {status.memory_mb:.1f}MB")

    # ── Step 6: Finalize ────────────────────────────────────────
    print("\n  4. Finalizing episode...")
    print("     (Rust timing will print to stderr below)")
    sys.stdout.flush()
    finalize_start = time.perf_counter()
    try:
        task = session.prepare_finalize()
        metadata = task.run(0)
        finalize_elapsed = time.perf_counter() - finalize_start
        print(f"\n  Finalize completed: {finalize_elapsed:.3f}s")
        print("\n  Episode metadata:")
        print(f"    episode_index: {metadata.episode_index}")
        print(f"    frame_count:   {metadata.frame_count}")
        print(f"    duration:      {metadata.duration_secs:.2f}s")
        print(f"    fps:           {metadata.fps}")
        print(f"    dropped:       {metadata.dropped_frames}")
        print(f"    timestamp:     {metadata.timestamp}")
    except Exception as e:
        finalize_elapsed = time.perf_counter() - finalize_start
        print(f"  FINALIZE FAILED after {finalize_elapsed:.3f}s: {e}")
        import traceback
        traceback.print_exc()

    # ── Step 7: Check output files ──────────────────────────────
    print("\n  5. Output files:")
    total_bytes = 0
    for root, dirs, files in os.walk(dataset_path):
        for f in sorted(files):
            fpath = os.path.join(root, f)
            size = os.path.getsize(fpath)
            total_bytes += size
            rel = os.path.relpath(fpath, dataset_path)
            status_str = "OK" if size > 0 else "EMPTY!"
            print(f"    [{status_str:5}] {rel:60} {size:>10,} bytes")

    print(f"\n  Total: {total_bytes:,} bytes ({total_bytes / 1024 / 1024:.1f} MB)")

    # Check for the specific 0-byte parquet issue
    parquet_files = list(Path(dataset_path).rglob("*.parquet"))
    for pf in parquet_files:
        size = pf.stat().st_size
        if size == 0:
            print(f"\n  *** BUG REPRODUCED: {pf.name} is 0 bytes! ***")
        elif size < 100:
            print(f"\n  *** WARNING: {pf.name} is only {size} bytes (header-only, no data?) ***")

    # ── Summary ─────────────────────────────────────────────────
    print(f"\n{'='*60}")
    print("  TIMING SUMMARY")
    print(f"  Create session: {t_create.elapsed:.3f}s")
    print(f"  Recording:      {recording_elapsed:.3f}s ({num_frames} frames)")
    print(f"  Finalize:       {finalize_elapsed:.3f}s")
    print(f"  Total:          {t_create.elapsed + recording_elapsed + finalize_elapsed:.3f}s")
    if finalize_elapsed > 5.0:
        print(f"\n  *** SLOW FINALIZE: {finalize_elapsed:.1f}s — this is the bug ***")
    elif finalize_elapsed > 2.0:
        print(f"\n  ** Finalize somewhat slow ({finalize_elapsed:.1f}s) — monitor this **")
    else:
        print(f"\n  Finalize looks healthy ({finalize_elapsed:.3f}s)")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Test recording pipeline outside dora")
    parser.add_argument("--bimanual", action="store_true", help="Use bimanual 14-DOF config")
    parser.add_argument("--seconds", type=float, default=5.0, help="Recording duration (default: 5)")
    parser.add_argument("--fps", type=int, default=30, help="Frames per second (default: 30)")
    parser.add_argument("--real-cameras", action="store_true", help="Use real RealSense cameras")
    parser.add_argument("--real-arms", action="store_true", help="Use real I2RT YAM Pro arms via CAN")
    parser.add_argument("--keep", action="store_true", help="Keep output files (don't clean up)")
    args = parser.parse_args()
    run_test(args)
