"""RRD export worker: convert HaMeR outputs to .rrd files and upload to R2.

Processes segments with status 'hamer_done', downloading the EgoDex HDF5 + MP4
from R2, building a Rerun recording with hand/body skeletons + video, and
uploading the .rrd + overlay video to R2.

Runnable standalone:
    PYTHONPATH=. python -m services.ego.workers.rrd
    PYTHONPATH=. python -m services.ego.workers.rrd --workers 4
"""

import argparse
import json
import multiprocessing
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Tuple

import cv2
import h5py
import numpy as np
import rerun as rr

from services.ego.workers.base import (
    SCRATCH_DIR,
    R2_BUCKET,
    R2_OUTPUT_BUCKET,
    get_r2_client,
    get_sync_session,
    install_signal_handlers,
    is_shutdown_requested,
    upload_to_output,
)
from services.ego.paths import hamer_prefix_to_rrd_key, hamer_key_to_output_prefix


# -- Joint topology --

EGODEX_JOINT_ORDER = [
    'Hand',
    'IndexFingerMetacarpal', 'IndexFingerKnuckle',
    'IndexFingerIntermediateBase', 'IndexFingerIntermediateTip', 'IndexFingerTip',
    'MiddleFingerMetacarpal', 'MiddleFingerKnuckle',
    'MiddleFingerIntermediateBase', 'MiddleFingerIntermediateTip', 'MiddleFingerTip',
    'RingFingerMetacarpal', 'RingFingerKnuckle',
    'RingFingerIntermediateBase', 'RingFingerIntermediateTip', 'RingFingerTip',
    'LittleFingerMetacarpal', 'LittleFingerKnuckle',
    'LittleFingerIntermediateBase', 'LittleFingerIntermediateTip', 'LittleFingerTip',
    'ThumbKnuckle', 'ThumbIntermediateBase', 'ThumbIntermediateTip', 'ThumbTip',
]

_JOINT_IDX = {name: i for i, name in enumerate(EGODEX_JOINT_ORDER)}

HAND_EDGES = [
    (_JOINT_IDX['Hand'], _JOINT_IDX['IndexFingerMetacarpal']),
    (_JOINT_IDX['IndexFingerMetacarpal'], _JOINT_IDX['IndexFingerKnuckle']),
    (_JOINT_IDX['IndexFingerKnuckle'], _JOINT_IDX['IndexFingerIntermediateBase']),
    (_JOINT_IDX['IndexFingerIntermediateBase'], _JOINT_IDX['IndexFingerIntermediateTip']),
    (_JOINT_IDX['IndexFingerIntermediateTip'], _JOINT_IDX['IndexFingerTip']),
    (_JOINT_IDX['Hand'], _JOINT_IDX['MiddleFingerMetacarpal']),
    (_JOINT_IDX['MiddleFingerMetacarpal'], _JOINT_IDX['MiddleFingerKnuckle']),
    (_JOINT_IDX['MiddleFingerKnuckle'], _JOINT_IDX['MiddleFingerIntermediateBase']),
    (_JOINT_IDX['MiddleFingerIntermediateBase'], _JOINT_IDX['MiddleFingerIntermediateTip']),
    (_JOINT_IDX['MiddleFingerIntermediateTip'], _JOINT_IDX['MiddleFingerTip']),
    (_JOINT_IDX['Hand'], _JOINT_IDX['RingFingerMetacarpal']),
    (_JOINT_IDX['RingFingerMetacarpal'], _JOINT_IDX['RingFingerKnuckle']),
    (_JOINT_IDX['RingFingerKnuckle'], _JOINT_IDX['RingFingerIntermediateBase']),
    (_JOINT_IDX['RingFingerIntermediateBase'], _JOINT_IDX['RingFingerIntermediateTip']),
    (_JOINT_IDX['RingFingerIntermediateTip'], _JOINT_IDX['RingFingerTip']),
    (_JOINT_IDX['Hand'], _JOINT_IDX['LittleFingerMetacarpal']),
    (_JOINT_IDX['LittleFingerMetacarpal'], _JOINT_IDX['LittleFingerKnuckle']),
    (_JOINT_IDX['LittleFingerKnuckle'], _JOINT_IDX['LittleFingerIntermediateBase']),
    (_JOINT_IDX['LittleFingerIntermediateBase'], _JOINT_IDX['LittleFingerIntermediateTip']),
    (_JOINT_IDX['LittleFingerIntermediateTip'], _JOINT_IDX['LittleFingerTip']),
    (_JOINT_IDX['Hand'], _JOINT_IDX['ThumbKnuckle']),
    (_JOINT_IDX['ThumbKnuckle'], _JOINT_IDX['ThumbIntermediateBase']),
    (_JOINT_IDX['ThumbIntermediateBase'], _JOINT_IDX['ThumbIntermediateTip']),
    (_JOINT_IDX['ThumbIntermediateTip'], _JOINT_IDX['ThumbTip']),
]

BODY_JOINTS = ['Head', 'Neck', 'leftShoulder', 'rightShoulder', 'leftElbow', 'rightElbow']

BODY_EDGES = [
    ('Head', 'Neck'),
    ('Neck', 'leftShoulder'),
    ('Neck', 'rightShoulder'),
    ('leftShoulder', 'leftElbow'),
    ('rightShoulder', 'rightElbow'),
    ('leftElbow', 'leftHand'),
    ('rightElbow', 'rightHand'),
]

RIGHT_COLOR = [255, 140, 50]
LEFT_COLOR = [50, 180, 255]
BODY_COLOR = [230, 230, 230]

EGODEX_HAND_EDGE_NAMES = [
    ('Hand', 'IndexFingerMetacarpal'),
    ('IndexFingerMetacarpal', 'IndexFingerKnuckle'),
    ('IndexFingerKnuckle', 'IndexFingerIntermediateBase'),
    ('IndexFingerIntermediateBase', 'IndexFingerIntermediateTip'),
    ('IndexFingerIntermediateTip', 'IndexFingerTip'),
    ('Hand', 'MiddleFingerMetacarpal'),
    ('MiddleFingerMetacarpal', 'MiddleFingerKnuckle'),
    ('MiddleFingerKnuckle', 'MiddleFingerIntermediateBase'),
    ('MiddleFingerIntermediateBase', 'MiddleFingerIntermediateTip'),
    ('MiddleFingerIntermediateTip', 'MiddleFingerTip'),
    ('Hand', 'RingFingerMetacarpal'),
    ('RingFingerMetacarpal', 'RingFingerKnuckle'),
    ('RingFingerKnuckle', 'RingFingerIntermediateBase'),
    ('RingFingerIntermediateBase', 'RingFingerIntermediateTip'),
    ('RingFingerIntermediateTip', 'RingFingerTip'),
    ('Hand', 'LittleFingerMetacarpal'),
    ('LittleFingerMetacarpal', 'LittleFingerKnuckle'),
    ('LittleFingerKnuckle', 'LittleFingerIntermediateBase'),
    ('LittleFingerIntermediateBase', 'LittleFingerIntermediateTip'),
    ('LittleFingerIntermediateTip', 'LittleFingerTip'),
    ('Hand', 'ThumbKnuckle'),
    ('ThumbKnuckle', 'ThumbIntermediateBase'),
    ('ThumbIntermediateBase', 'ThumbIntermediateTip'),
    ('ThumbIntermediateTip', 'ThumbTip'),
]


# -- Data loading --

def get_video_dimensions(mp4_path: Path) -> Tuple[int, int]:
    result = subprocess.run(
        ['ffprobe', '-v', 'quiet', '-print_format', 'json',
         '-show_streams', str(mp4_path)],
        capture_output=True, text=True,
    )
    info = json.loads(result.stdout)
    for stream in info.get('streams', []):
        if stream.get('codec_type') == 'video':
            return int(stream['width']), int(stream['height'])
    raise RuntimeError(f'No video stream in {mp4_path}')


def load_egodex(hdf5_path: Path) -> dict:
    with h5py.File(str(hdf5_path), 'r') as hf:
        transforms = {
            name: hf[f'transforms/{name}'][:]
            for name in hf['transforms']
        }
        confidences = {}
        if 'confidences' in hf:
            confidences = {
                name: hf[f'confidences/{name}'][:]
                for name in hf['confidences']
            }
        has_body = any(name in transforms for name in BODY_JOINTS)
        sides = [s for s in ('left', 'right') if f'{s}Hand' in transforms]

        return {
            'intrinsic': hf['camera/intrinsic'][:],
            'timestamps': hf['timestamps'][:],
            'transforms': transforms,
            'confidences': confidences,
            'fps': float(hf.attrs.get('fps', 10.0)),
            'task_name': str(hf.attrs.get('task_name', 'unknown')),
            'n_frames': int(hf.attrs.get('n_frames', len(hf['timestamps']))),
            'has_body': has_body,
            'sides': sides,
            'description': str(hf.attrs.get('llm_description', '')),
        }


def _camera_is_static(camera_poses: np.ndarray) -> bool:
    if camera_poses is None or len(camera_poses) == 0:
        return True
    return np.allclose(camera_poses, np.eye(4)[np.newaxis], atol=1e-6)


# -- Rerun logging --

def log_static(data: dict, mp4_path: Path, width: int, height: int):
    rr.log('world', rr.ViewCoordinates.RIGHT_HAND_Y_DOWN, static=True)
    K = data['intrinsic']
    rr.log('world/camera', rr.Pinhole(
        image_from_camera=K, resolution=[width, height],
        camera_xyz=rr.ViewCoordinates.RDF,
    ), static=True)
    video = rr.AssetVideo(path=mp4_path)
    rr.log('world/camera/rgb', video, static=True)
    frame_ts_ns = video.read_frame_timestamps_nanos()
    if frame_ts_ns is not None and len(frame_ts_ns) > 0:
        timestamps = data['timestamps']
        n = min(len(timestamps), len(frame_ts_ns))
        rr.send_columns(
            'world/camera/rgb',
            indexes=[rr.TimeColumn('time', duration=timestamps[:n])],
            columns=rr.VideoFrameReference.columns_nanos(frame_ts_ns[:n]),
        )
    camera_poses = data['transforms'].get('camera')
    if camera_poses is not None and not _camera_is_static(camera_poses):
        positions = camera_poses[:, :3, 3]
        n = len(positions)
        alphas = np.linspace(60, 220, n).astype(np.uint8)
        colors = np.column_stack([
            np.full(n, 180, dtype=np.uint8), np.full(n, 180, dtype=np.uint8),
            np.full(n, 80, dtype=np.uint8), alphas,
        ])
        rr.log('world/trajectory/points',
               rr.Points3D(positions, colors=colors, radii=0.003), static=True)
        rr.log('world/trajectory/path',
               rr.LineStrips3D([positions], colors=[[180, 180, 80, 120]], radii=0.001), static=True)
    meta_lines = [
        f'Task: {data["task_name"]}', f'Frames: {data["n_frames"]}',
        f'FPS: {data["fps"]:.0f}', f'Duration: {data["timestamps"][-1]:.1f}s',
        f'Hands: {", ".join(data["sides"]) or "none"}',
    ]
    if data['description']:
        meta_lines.append(f'Description: {data["description"]}')
    rr.log('metadata', rr.TextDocument('\n'.join(meta_lines)), static=True)


def log_hand(data: dict, frame_idx: int, side: str):
    color = RIGHT_COLOR if side == 'right' else LEFT_COLOR
    prefix = f'world/{side}_hand'
    positions = np.zeros((25, 3), dtype=np.float64)
    valid = np.zeros(25, dtype=bool)
    for i, joint_name in enumerate(EGODEX_JOINT_ORDER):
        key = f'{side}{joint_name}'
        transforms = data['transforms'].get(key)
        if transforms is None or frame_idx >= len(transforms):
            continue
        conf = 1.0
        if key in data['confidences']:
            confs = data['confidences'][key]
            if frame_idx < len(confs):
                conf = float(confs[frame_idx])
        if conf <= 0:
            continue
        pos = transforms[frame_idx, :3, 3]
        if not np.isfinite(pos).all():
            continue
        if np.linalg.norm(pos) == 0 and joint_name != 'Hand':
            continue
        positions[i] = pos
        valid[i] = True
    if not valid.any():
        rr.log(f'{prefix}/joints', rr.Clear(recursive=False))
        rr.log(f'{prefix}/skeleton', rr.Clear(recursive=False))
        return
    valid_pos = positions[valid]
    rr.log(f'{prefix}/joints', rr.Points3D(valid_pos, colors=[color] * len(valid_pos), radii=0.004))
    strips = []
    for i, j in HAND_EDGES:
        if valid[i] and valid[j]:
            strips.append([positions[i].tolist(), positions[j].tolist()])
    if strips:
        rr.log(f'{prefix}/skeleton', rr.LineStrips3D(strips, colors=[color] * len(strips), radii=0.002))
    else:
        rr.log(f'{prefix}/skeleton', rr.Clear(recursive=False))


def log_body(data: dict, frame_idx: int):
    if not data['has_body']:
        return
    joint_positions = {}
    for name in BODY_JOINTS + ['leftHand', 'rightHand']:
        transforms = data['transforms'].get(name)
        if transforms is None or frame_idx >= len(transforms):
            continue
        conf = 1.0
        if name in data['confidences']:
            confs = data['confidences'][name]
            if frame_idx < len(confs):
                conf = float(confs[frame_idx])
        if conf <= 0:
            continue
        pos = transforms[frame_idx, :3, 3]
        if np.isfinite(pos).all():
            joint_positions[name] = pos
    if not joint_positions:
        rr.log('world/body/joints', rr.Clear(recursive=False))
        rr.log('world/body/skeleton', rr.Clear(recursive=False))
        return
    positions = np.array(list(joint_positions.values()))
    rr.log('world/body/joints', rr.Points3D(positions, colors=[BODY_COLOR] * len(positions), radii=0.006))
    strips = []
    edge_colors = []
    for start, end in BODY_EDGES:
        if start in joint_positions and end in joint_positions:
            strips.append([joint_positions[start].tolist(), joint_positions[end].tolist()])
            if 'left' in end.lower():
                edge_colors.append(LEFT_COLOR)
            elif 'right' in end.lower():
                edge_colors.append(RIGHT_COLOR)
            else:
                edge_colors.append(BODY_COLOR)
    if strips:
        rr.log('world/body/skeleton', rr.LineStrips3D(strips, colors=edge_colors, radii=0.003))


# -- Core conversion --

def build_rrd(data: dict, mp4_path: Path, rrd_path: Path):
    width, height = get_video_dimensions(mp4_path)
    n_frames = data['n_frames']
    camera_poses = data['transforms'].get('camera')
    app_id = f'egodex-{rrd_path.stem}'
    rr.init(app_id, spawn=False)
    rr.save(str(rrd_path))
    log_static(data, mp4_path, width, height)
    for frame_idx in range(n_frames):
        rr.set_time('time', duration=float(data['timestamps'][frame_idx]))
        if camera_poses is not None and frame_idx < len(camera_poses):
            T = camera_poses[frame_idx]
            rr.log('world/camera', rr.Transform3D(mat3x3=T[:3, :3], translation=T[:3, 3]))
        for side in data['sides']:
            log_hand(data, frame_idx, side)
        log_body(data, frame_idx)
    print(f"  [rrd] {rrd_path.name}: {n_frames} frames, {rrd_path.stat().st_size / 1e6:.1f} MB")


# -- Overlay video --

_RIGHT_BGR = (80, 220, 255)
_LEFT_BGR = (255, 180, 80)
_BODY_BGR = (230, 230, 230)


def _project_to_2d(points_cam: np.ndarray, K: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    z = points_cam[:, 2]
    valid = z > 1e-6
    safe_z = np.where(valid, z, 1.0)
    u = K[0, 0] * points_cam[:, 0] / safe_z + K[0, 2]
    v = K[1, 1] * points_cam[:, 1] / safe_z + K[1, 2]
    return np.stack([u, v], axis=-1), valid


def _draw_skeleton(img, points_2d, valid, edges, color, label):
    h, w = img.shape[:2]
    for i, j in edges:
        if not (valid[i] and valid[j]):
            continue
        p1 = tuple(np.round(points_2d[i]).astype(int))
        p2 = tuple(np.round(points_2d[j]).astype(int))
        if not (-80 < p1[0] < w + 80 and -80 < p1[1] < h + 80):
            continue
        if not (-80 < p2[0] < w + 80 and -80 < p2[1] < h + 80):
            continue
        cv2.line(img, p1, p2, color, 2, cv2.LINE_AA)
    for idx, ok in enumerate(valid):
        if not ok:
            continue
        p = tuple(np.round(points_2d[idx]).astype(int))
        if not (-80 < p[0] < w + 80 and -80 < p[1] < h + 80):
            continue
        radius = 4 if idx == 0 else 3
        cv2.circle(img, p, radius, color, -1, cv2.LINE_AA)
        cv2.circle(img, p, radius, (24, 24, 24), 1, cv2.LINE_AA)
    if label and valid.any():
        p = tuple(np.round(points_2d[np.argmax(valid)]).astype(int))
        cv2.putText(img, label, (p[0] + 8, p[1] - 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2, cv2.LINE_AA)
        cv2.putText(img, label, (p[0] + 8, p[1] - 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (20, 20, 20), 1, cv2.LINE_AA)


def build_overlay_video(data: dict, mp4_path: Path, output_path: Path):
    K = data['intrinsic']
    camera_poses = data['transforms'].get('camera')
    n_frames = data['n_frames']
    sides = data['sides']
    hand_edge_indices = [(_JOINT_IDX[s], _JOINT_IDX[e]) for s, e in EGODEX_HAND_EDGE_NAMES]

    cap = cv2.VideoCapture(str(mp4_path))
    if not cap.isOpened():
        raise RuntimeError(f'Failed to open {mp4_path}')

    video_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or n_frames)
    n = min(video_frames, n_frames)
    fps = cap.get(cv2.CAP_PROP_FPS) or data['fps']
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    raw_path = output_path.with_suffix('.raw.mp4')
    writer = cv2.VideoWriter(str(raw_path), cv2.VideoWriter_fourcc(*'mp4v'), fps, (width, height))
    if not writer.isOpened():
        raise RuntimeError(f'Failed to open video writer: {raw_path}')

    for frame_idx in range(n):
        ok, img = cap.read()
        if not ok:
            break
        if camera_poses is not None and frame_idx < len(camera_poses):
            T_world_cam = np.linalg.inv(camera_poses[frame_idx])
        else:
            T_world_cam = np.eye(4)

        for side in sides:
            color = _RIGHT_BGR if side == 'right' else _LEFT_BGR
            pts_2d = np.zeros((len(EGODEX_JOINT_ORDER), 2), dtype=np.float64)
            valid = np.zeros(len(EGODEX_JOINT_ORDER), dtype=bool)
            for i, joint_name in enumerate(EGODEX_JOINT_ORDER):
                key = f'{side}{joint_name}'
                transforms = data['transforms'].get(key)
                if transforms is None or frame_idx >= len(transforms):
                    continue
                conf = 1.0
                if key in data['confidences']:
                    confs = data['confidences'][key]
                    if frame_idx < len(confs):
                        conf = float(confs[frame_idx])
                if conf <= 0:
                    continue
                pos_world = transforms[frame_idx, :3, 3]
                if not np.isfinite(pos_world).all():
                    continue
                if np.linalg.norm(pos_world) == 0 and joint_name != 'Hand':
                    continue
                pos_cam = (T_world_cam @ np.append(pos_world, 1.0))[:3]
                proj, proj_valid = _project_to_2d(pos_cam[None, :], K)
                if proj_valid[0]:
                    pts_2d[i] = proj[0]
                    valid[i] = True
            if valid.any():
                label = 'R' if side == 'right' else 'L'
                _draw_skeleton(img, pts_2d, valid, hand_edge_indices, color, label)

        if data['has_body']:
            body_projected = {}
            for name in BODY_JOINTS + ['leftHand', 'rightHand']:
                transforms = data['transforms'].get(name)
                if transforms is None or frame_idx >= len(transforms):
                    continue
                conf = 1.0
                if name in data['confidences']:
                    confs = data['confidences'][name]
                    if frame_idx < len(confs):
                        conf = float(confs[frame_idx])
                if conf <= 0:
                    continue
                pos_world = transforms[frame_idx, :3, 3]
                if not np.isfinite(pos_world).all():
                    continue
                pos_cam = (T_world_cam @ np.append(pos_world, 1.0))[:3]
                proj, proj_valid = _project_to_2d(pos_cam[None, :], K)
                if proj_valid[0]:
                    body_projected[name] = proj[0]
            for start, end in BODY_EDGES:
                if start in body_projected and end in body_projected:
                    p1 = tuple(np.round(body_projected[start]).astype(int))
                    p2 = tuple(np.round(body_projected[end]).astype(int))
                    edge_color = _BODY_BGR
                    if 'left' in end.lower():
                        edge_color = _LEFT_BGR
                    elif 'right' in end.lower():
                        edge_color = _RIGHT_BGR
                    cv2.line(img, p1, p2, edge_color, 2, cv2.LINE_AA)
            for name in BODY_JOINTS:
                if name in body_projected:
                    p = tuple(np.round(body_projected[name]).astype(int))
                    cv2.circle(img, p, 4, _BODY_BGR, -1, cv2.LINE_AA)
                    cv2.circle(img, p, 4, (24, 24, 24), 1, cv2.LINE_AA)

        writer.write(img)

    cap.release()
    writer.release()

    subprocess.run(
        ['ffmpeg', '-y', '-i', str(raw_path), '-c:v', 'libx264',
         '-preset', 'fast', '-crf', '23', '-pix_fmt', 'yuv420p',
         '-movflags', '+faststart',
         str(output_path)],
        capture_output=True, check=True,
    )
    raw_path.unlink(missing_ok=True)
    print(f"  [overlay] {output_path.name}: {n} frames, {output_path.stat().st_size / 1e6:.1f} MB")


# -- R2 helpers --

def download_hamer_outputs(hamer_prefix: str, local_dir: Path) -> dict:
    """Download EgoDex outputs, using the network volume as a cache."""
    # Check if outputs are already cached on the network volume
    cached_dir = SCRATCH_DIR / hamer_prefix
    if cached_dir.exists():
        hdf5_files = list(cached_dir.rglob('*.hdf5'))
        mp4_files = list(cached_dir.rglob('*.mp4'))
        if hdf5_files and mp4_files:
            print(f"  [cached] {cached_dir}")
            return {'hdf5': hdf5_files[0], 'mp4': mp4_files[0]}

    # Download from R2 to the local_dir (temp)
    s3 = get_r2_client()
    paginator = s3.get_paginator('list_objects_v2')
    downloaded = 0
    for page in paginator.paginate(Bucket=R2_BUCKET, Prefix=hamer_prefix):
        for obj in page.get('Contents', []):
            key = obj['Key']
            rel = key[len(hamer_prefix):]
            if not rel:
                continue
            local_path = local_dir / rel
            local_path.parent.mkdir(parents=True, exist_ok=True)
            print(f"  [download] {key}")
            s3.download_file(R2_BUCKET, key, str(local_path))
            downloaded += 1
    if downloaded == 0:
        raise FileNotFoundError(f"No files found under R2 prefix {hamer_prefix}")
    hdf5_files = list(local_dir.rglob('*.hdf5'))
    mp4_files = list(local_dir.rglob('*.mp4'))
    if not hdf5_files:
        raise FileNotFoundError(f"No .hdf5 file found in {hamer_prefix}")
    if not mp4_files:
        raise FileNotFoundError(f"No .mp4 file found in {hamer_prefix}")
    return {'hdf5': hdf5_files[0], 'mp4': mp4_files[0]}


# -- Worker --

def process_segment(segment_id: str, episode_id: str, hamer_key: str):
    with tempfile.TemporaryDirectory(dir=str(SCRATCH_DIR), prefix="rrd_") as tmp_dir:
        tmp_path = Path(tmp_dir)

        # 1. Download EgoDex outputs from R2
        inputs = download_hamer_outputs(hamer_key, tmp_path / "input")

        # 2. Load EgoDex data
        data = load_egodex(inputs['hdf5'])

        # 3. Build .rrd
        rrd_r2_key = hamer_prefix_to_rrd_key(hamer_key)
        rrd_local = tmp_path / "output" / Path(rrd_r2_key).name
        rrd_local.parent.mkdir(parents=True, exist_ok=True)
        build_rrd(data, inputs['mp4'], rrd_local)

        # 4. Build overlay video
        overlay_local = tmp_path / "output" / "overlay.mp4"
        overlay_local.parent.mkdir(parents=True, exist_ok=True)
        build_overlay_video(data, inputs['mp4'], overlay_local)

        # 5. Upload .rrd to R2
        s3 = get_r2_client()
        print(f"  [upload] {rrd_r2_key}")
        s3.upload_file(str(rrd_local), R2_BUCKET, rrd_r2_key)

        overlay_r2_key = None
        if R2_OUTPUT_BUCKET:
            output_prefix = hamer_key_to_output_prefix(hamer_key)
            rrd_output_key = output_prefix + "recording.rrd"
            overlay_output_key = output_prefix + "overlay.mp4"
            print(f"  [output] {rrd_output_key}")
            upload_to_output(str(rrd_local), rrd_output_key)
            print(f"  [output] {overlay_output_key}")
            upload_to_output(str(overlay_local), overlay_output_key)
            overlay_r2_key = overlay_output_key

    # 6. Save camera intrinsics to episode
    K = data['intrinsic']
    cam_info = {
        "fx": float(K[0, 0]), "fy": float(K[1, 1]),
        "ppx": float(K[0, 2]), "ppy": float(K[1, 2]),
    }
    with get_sync_session() as session:
        from core.domains.ego_episode.repository import EgoEpisodeRepo
        EgoEpisodeRepo.set_camera_info_sync(session, episode_id, cam_info)
        session.commit()

    # 7. Update segment DB
    with get_sync_session() as session:
        from core.domains.ego_segment.model import EgoSegment
        seg = session.get(EgoSegment, segment_id)
        if seg:
            seg.status = "rrd_done"
            seg.rrd_key = rrd_r2_key
            if overlay_r2_key:
                seg.overlay_key = overlay_r2_key
            if not seg.camera_info:
                seg.camera_info = cam_info
            session.commit()
    print(f"  [done] segment {segment_id} -> rrd_done ({rrd_r2_key})")


def worker_loop(worker_id: int):
    install_signal_handlers()
    pid = os.getpid()
    print(f"[worker {worker_id}] started (pid {pid})")

    from core.domains.ego_segment.repository import EgoSegmentRepo

    processed = 0
    while not is_shutdown_requested():
        with get_sync_session() as session:
            segment = EgoSegmentRepo.claim_for_stage_sync(session, "hamer_done", "rrd_processing")
            if segment is None:
                print(f"[worker {worker_id}] no more hamer_done segments")
                break
            # Read attributes inside session before it closes
            seg_id = segment.id
            seg_episode_id = segment.episode_id
            seg_hamer_key = segment.hamer_key
        if seg_id is None:
            break

        print(f"[worker {worker_id}] segment {seg_id}: {seg_hamer_key}")
        try:
            process_segment(seg_id, seg_episode_id, seg_hamer_key)
            processed += 1
        except Exception:
            tb = traceback.format_exc()
            print(f"[worker {worker_id}] error on segment {seg_id}: {tb}", file=sys.stderr)
            try:
                with get_sync_session() as session:
                    from core.domains.ego_segment.model import EgoSegment
                    seg = session.get(EgoSegment, seg_id)
                    if seg:
                        seg.status = "rrd_error"
                        session.commit()
            except Exception:
                print(f"[worker {worker_id}] failed to record error for segment {seg_id}", file=sys.stderr)

    print(f"[worker {worker_id}] finished. Processed {processed} segments.")


def main():
    parser = argparse.ArgumentParser(
        description="Convert HaMeR outputs to .rrd files and upload to R2"
    )
    parser.add_argument("--workers", type=int, default=1, help="Number of parallel workers (default: 1)")
    args = parser.parse_args()

    print("RRD export worker starting...")
    print(f"  scratch dir: {SCRATCH_DIR}")
    print(f"  R2 bucket:   {R2_BUCKET}")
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

    print("\nAll RRD export workers finished.")


if __name__ == "__main__":
    main()
