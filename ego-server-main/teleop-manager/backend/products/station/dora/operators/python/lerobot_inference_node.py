#!/usr/bin/env python3
"""
LeRobot Inference Operator - runs VLA model inference via three backends.

This Dora node receives camera frames + robot state, runs VLA model inference
(or dummy/custom backend), and emits action chunks in the same Arrow format
as the existing DummyVla node. It replaces timer-driven DummyVla with
camera-triggered, real model inference.

Three inference modes:
    1. LeRobot mode (default): loads any LeRobot policy via PreTrainedConfig +
       get_policy_class + from_pretrained. Covers SmolVLA, ACT, PI0, Diffusion,
       GR00T, and any future LeRobot-compatible policy without code changes.
    2. Custom backend mode: loads a customer-provided Python module with an
       InferenceBackend class implementing load/predict/unload.
    3. Dummy mode: sinusoidal test actions, no ML deps.

Design principle: ZERO model-specific code. LeRobot handles standard models;
customers handle their own models via the custom backend protocol.

Inputs:
    vla_control: Control commands (load_model, unload_model, reset_policy)
    camera_*: Camera frames (JPEG-encoded) from camera nodes
    follower_joints: Robot joint state from follower arm

Outputs:
    action_chunk: Arrow array with action chunk data (DummyVla format)
    inference_status: Inference metrics and loading stage
    teleop_control: E-stop on inference failure

Environment variables:
    LEROBOT_POLICY_PATH: HF repo ID or local path. "dummy" for test mode. Default: "dummy"
    CUSTOM_BACKEND_MODULE: Dotted Python module path for custom backend. Overrides policy path.
    LEROBOT_DEVICE: PyTorch device string. Default: "cuda" if available, else "cpu"
    LEROBOT_TASK_INSTRUCTION: Text task instruction for VLA models. Default: ""
    LEROBOT_JOINT_LIMITS: JSON string for action clamping. Default: "" (no clamping)
    LEROBOT_JOINT_COUNT: Number of robot joints. Default: "7"
    LEROBOT_CAMERA_NAMES: Comma-separated camera names. Default: "wrist,env1"
    LEROBOT_CAMERA_MAPPING: Comma-separated station_name:obs_key pairs. Default: auto-mapped
"""
import importlib
import json
import math
import os
import time
import traceback

import cv2
import numpy as np
import pyarrow as pa
from dora import Node


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------


def sample_gpu_metrics() -> dict:
    """Sample GPU utilization via nvidia-ml-py. Returns empty dict on failure."""
    try:
        import pynvml

        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        util = pynvml.nvmlDeviceGetUtilizationRates(handle)
        mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
        pynvml.nvmlShutdown()
        return {
            "gpu_utilization_pct": util.gpu,
            "vram_used_mb": mem.used // (1024 * 1024),
            "vram_total_mb": mem.total // (1024 * 1024),
        }
    except Exception:
        return {}


def clamp_actions(
    actions: list, joint_limits: dict
) -> tuple:
    """Clamp action values to joint limits.

    Args:
        actions: list[list[float]] - action chunk
        joint_limits: dict[int, tuple[float, float]] - joint index -> (lo, hi)

    Returns:
        (clamped_actions, max_clamp_degrees)
    """
    if not joint_limits:
        return actions, 0.0

    clamped = []
    max_clamp = 0.0
    for action in actions:
        clamped_action = []
        for j, val in enumerate(action):
            if j in joint_limits:
                lo, hi = joint_limits[j]
                clamped_val = max(lo, min(hi, val))
                max_clamp = max(max_clamp, abs(val - clamped_val))
                clamped_action.append(clamped_val)
            else:
                clamped_action.append(val)
        clamped.append(clamped_action)

    max_clamp_deg = float(np.degrees(max_clamp))
    if max_clamp_deg > 10:
        print(f"[lerobot_inference] WARNING: Large action clamp: {max_clamp_deg:.1f} deg")

    return clamped, max_clamp_deg


def parse_camera_mapping(mapping_str: str) -> dict:
    """Parse camera mapping string into dict.

    Args:
        mapping_str: "wrist:observation.image,env1:observation.image2"

    Returns:
        {"wrist": "observation.image", "env1": "observation.image2"}
    """
    if not mapping_str or not mapping_str.strip():
        return {}

    result = {}
    for pair in mapping_str.split(","):
        pair = pair.strip()
        if ":" in pair:
            station_name, obs_key = pair.split(":", 1)
            result[station_name.strip()] = obs_key.strip()
    return result


def generate_dummy_chunk(
    start_time: float,
    num_joints: int,
    chunk_size: int = 10,
    amplitude: float = 0.15,
    frequency: float = 0.3,
) -> list:
    """Generate sinusoidal action chunk for dummy mode.

    Same logic as dummy_vla_node.py:64-74. Uses math.sin, not numpy.

    Returns:
        list[list[float]] - chunk_size x num_joints
    """
    elapsed = time.monotonic() - start_time
    chunk = []
    for step in range(chunk_size):
        t = elapsed + step / 5.0
        action = []
        for j in range(num_joints):
            phase = j * 0.7
            action.append(
                float(amplitude * math.sin(2 * math.pi * frequency * t + phase))
            )
        chunk.append(action)
    return chunk


def send_inference_status(node, **kwargs):
    """Build and send inference_status Arrow record.

    Args:
        node: Dora Node instance
        **kwargs: Fields for the status dict
    """
    status = {
        "inference_ms": kwargs.get("inference_ms", 0.0),
        "chunk_size": kwargs.get("chunk_size", 0),
        "actions_per_sec": kwargs.get("actions_per_sec", 0.0),
        "inference_mode": kwargs.get("inference_mode", "unknown"),
        "policy_name": kwargs.get("policy_name", ""),
        "model_loaded": kwargs.get("model_loaded", False),
        "loading_stage": kwargs.get("loading_stage", "unloaded"),
        "gpu_utilization_pct": kwargs.get("gpu_utilization_pct"),
        "vram_used_mb": kwargs.get("vram_used_mb"),
        "vram_total_mb": kwargs.get("vram_total_mb"),
        "max_clamp_deg": kwargs.get("max_clamp_deg", 0.0),
        "error_message": kwargs.get("error_message"),
    }
    node.send_output("inference_status", pa.array([status]), {})


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    """Main entry point for LeRobot inference node."""
    node = Node()

    # -----------------------------------------------------------------------
    # 1. Init phase: parse env vars and determine mode
    # -----------------------------------------------------------------------
    policy_path_env = os.environ.get("LEROBOT_POLICY_PATH", "dummy")
    custom_backend_module = os.environ.get("CUSTOM_BACKEND_MODULE", "").strip()
    task_instruction = os.environ.get("LEROBOT_TASK_INSTRUCTION", "")
    joint_limits_str = os.environ.get("LEROBOT_JOINT_LIMITS", "").strip()
    joint_count = int(os.environ.get("LEROBOT_JOINT_COUNT", "7"))
    camera_names_str = os.environ.get("LEROBOT_CAMERA_NAMES", "wrist,env1")
    camera_mapping_str = os.environ.get("LEROBOT_CAMERA_MAPPING", "").strip()

    camera_names = [c.strip() for c in camera_names_str.split(",") if c.strip()]

    # Determine device (lazy -- only check torch availability if not dummy)
    device_str_env = os.environ.get("LEROBOT_DEVICE", "").strip()

    # Determine mode
    if policy_path_env == "dummy":
        mode = "dummy"
    elif custom_backend_module:
        mode = "custom"
    else:
        mode = "lerobot"

    # Parse joint limits
    joint_limits = {}
    if joint_limits_str:
        try:
            raw = json.loads(joint_limits_str)
            for k, v in raw.items():
                joint_limits[int(k)] = (float(v[0]), float(v[1]))
        except (json.JSONDecodeError, ValueError, TypeError) as e:
            print(f"[lerobot_inference] WARNING: Failed to parse LEROBOT_JOINT_LIMITS: {e}")

    # Parse camera mapping
    camera_mapping = parse_camera_mapping(camera_mapping_str)

    print(
        f"[lerobot_inference] Init: mode={mode}, cameras={camera_names}, "
        f"joints={joint_count}"
    )

    # -----------------------------------------------------------------------
    # 2. State tracking
    # -----------------------------------------------------------------------
    policy = None
    custom_backend = None
    preprocessor = None
    postprocessor = None

    loaded = False
    loading = False

    latest_frames = {}  # camera_name -> decoded BGR numpy array
    latest_state = None  # list[float] -- current joint positions from follower

    chunk_count = 0
    dummy_start_time = 0.0

    policy_path_override = ""  # from load_model command, overrides env var
    device_str = ""  # resolved device string

    # -----------------------------------------------------------------------
    # 3. Event loop
    # -----------------------------------------------------------------------
    for event in node:
        event_type = event["type"]

        if event_type == "STOP":
            # Cleanup
            if policy is not None:
                try:
                    import torch

                    del policy
                    del preprocessor
                    del postprocessor
                    policy = None
                    preprocessor = None
                    postprocessor = None
                    torch.cuda.empty_cache()
                except Exception:
                    pass
            if custom_backend is not None:
                try:
                    custom_backend.unload()
                except Exception:
                    pass
            print(f"[lerobot_inference] Stopped ({chunk_count} chunks produced)")
            break

        elif event_type == "INPUT":
            input_id = event["id"]
            data = event.get("value")

            # -----------------------------------------------------------
            # INPUT: vla_control
            # -----------------------------------------------------------
            if input_id == "vla_control" and data is not None:
                try:
                    record = data[0].as_py()
                except Exception:
                    continue

                record_type = record.get("type", "")

                # ---- unload_model ----
                if record_type == "unload_model":
                    if custom_backend is not None:
                        try:
                            custom_backend.unload()
                        except Exception:
                            pass
                        custom_backend = None

                    if policy is not None:
                        try:
                            import torch

                            del policy
                            del preprocessor
                            del postprocessor
                            policy = None
                            preprocessor = None
                            postprocessor = None
                            torch.cuda.empty_cache()
                        except Exception:
                            policy = None
                            preprocessor = None
                            postprocessor = None

                    loaded = False
                    latest_frames = {}
                    latest_state = None

                    send_inference_status(
                        node,
                        loading_stage="unloaded",
                        inference_mode=mode,
                        policy_name="",
                        model_loaded=False,
                    )
                    print("[lerobot_inference] Model unloaded")

                # ---- reset_policy ----
                elif record_type == "reset_policy":
                    if mode == "lerobot" and policy is not None:
                        try:
                            policy.reset()
                            print("[lerobot_inference] Policy state reset")
                        except Exception as e:
                            print(f"[lerobot_inference] Policy reset error: {e}")
                    # Custom and dummy modes: no-op

                # ---- load_model ----
                elif record_type == "load_model":
                    cmd_policy_path = record.get("policy_path", "")
                    cmd_device = record.get("device", "")
                    cmd_model_config = record.get("model_config", {})
                    cmd_task = record.get("task_instruction", "")

                    if cmd_policy_path:
                        policy_path_override = cmd_policy_path
                    if cmd_device:
                        device_str = cmd_device
                    if cmd_task:
                        task_instruction = cmd_task

                    loading = True

                    # Resolve effective policy path
                    effective_policy_path = policy_path_override or policy_path_env

                    # Resolve device
                    if not device_str:
                        if device_str_env:
                            device_str = device_str_env
                        elif mode != "dummy":
                            try:
                                import torch

                                device_str = "cuda" if torch.cuda.is_available() else "cpu"
                            except ImportError:
                                device_str = "cpu"
                        else:
                            device_str = "cpu"

                    # ----- DUMMY MODE -----
                    if mode == "dummy":
                        dummy_start_time = time.monotonic()
                        loaded = True
                        loading = False
                        send_inference_status(
                            node,
                            loading_stage="ready",
                            inference_mode="dummy",
                            policy_name="dummy",
                            model_loaded=True,
                        )
                        print("[lerobot_inference] Dummy mode ready")

                    # ----- CUSTOM BACKEND MODE -----
                    elif mode == "custom":
                        try:
                            send_inference_status(
                                node,
                                loading_stage="loading_weights",
                                inference_mode="custom",
                                policy_name=custom_backend_module,
                                model_loaded=False,
                            )

                            mod = importlib.import_module(custom_backend_module)

                            if not hasattr(mod, "InferenceBackend"):
                                raise AttributeError(
                                    f"Module '{custom_backend_module}' has no 'InferenceBackend' class"
                                )

                            custom_backend = mod.InferenceBackend()

                            config = {
                                "policy_path": effective_policy_path,
                                "task_instruction": task_instruction,
                                "joint_count": joint_count,
                                "camera_names": camera_names,
                                "model_config": cmd_model_config or {},
                            }

                            send_inference_status(
                                node,
                                loading_stage="loading_model",
                                inference_mode="custom",
                                policy_name=custom_backend_module,
                                model_loaded=False,
                            )

                            custom_backend.load(config, device_str)

                            send_inference_status(
                                node,
                                loading_stage="warming_up",
                                inference_mode="custom",
                                policy_name=custom_backend_module,
                                model_loaded=False,
                            )

                            # Warm-up pass
                            dummy_frames = {
                                cam: np.zeros((480, 640, 3), dtype=np.uint8)
                                for cam in camera_names
                            }
                            custom_backend.predict(
                                dummy_frames, np.zeros(joint_count)
                            )

                            loaded = True
                            loading = False

                            send_inference_status(
                                node,
                                loading_stage="ready",
                                inference_mode="custom",
                                policy_name=custom_backend_module,
                                model_loaded=True,
                            )
                            print(
                                f"[lerobot_inference] Custom backend loaded: {custom_backend_module}"
                            )

                        except Exception as e:
                            send_inference_status(
                                node,
                                loading_stage="error",
                                inference_mode="custom",
                                policy_name=custom_backend_module,
                                model_loaded=False,
                                error_message=str(e),
                            )
                            node.send_output(
                                "teleop_control",
                                pa.array([{"type": "emergency_stop"}]),
                                {},
                            )
                            loading = False
                            print("[lerobot_inference] Custom backend load failed:")
                            traceback.print_exc()

                    # ----- LEROBOT MODE -----
                    elif mode == "lerobot":
                        try:
                            send_inference_status(
                                node,
                                loading_stage="loading_weights",
                                inference_mode="lerobot",
                                policy_name=effective_policy_path,
                                model_loaded=False,
                            )

                            # Lazy imports (NOT at module top level)
                            import torch
                            from lerobot.configs.policies import PreTrainedConfig
                            from lerobot.policies.factory import get_policy_class, make_pre_post_processors

                            # Load config (auto-resolves subclass via draccus)
                            config = PreTrainedConfig.from_pretrained(
                                effective_policy_path
                            )

                            # Get policy class (lazy imports, model-agnostic)
                            policy_cls = get_policy_class(config.type)

                            # Load pretrained weights
                            policy = policy_cls.from_pretrained(
                                effective_policy_path, config=config
                            )

                            send_inference_status(
                                node,
                                loading_stage="moving_to_gpu",
                                inference_mode="lerobot",
                                policy_name=effective_policy_path,
                                model_loaded=False,
                            )

                            device = torch.device(device_str)
                            policy = policy.to(device).eval()

                            # CRITICAL device override (Pitfall 12)
                            preprocessor, postprocessor = make_pre_post_processors(
                                policy.config,
                                effective_policy_path,
                                preprocessor_overrides={
                                    "device_processor": {"device": device_str}
                                },
                            )

                            # Build camera mapping (default: observation.images.{cam_name})
                            if not camera_mapping:
                                for cam in camera_names:
                                    camera_mapping[cam] = f"observation.images.{cam}"

                            send_inference_status(
                                node,
                                loading_stage="warming_up",
                                inference_mode="lerobot",
                                policy_name=effective_policy_path,
                                model_loaded=False,
                            )

                            # Warm-up: 2 dummy inferences to prime GPU kernels
                            for _warmup_pass in range(2):
                                warmup_obs = {}
                                for cam in camera_names:
                                    obs_key = camera_mapping.get(
                                        cam, f"observation.images.{cam}"
                                    )
                                    warmup_obs[obs_key] = torch.zeros(
                                        (3, 480, 640), dtype=torch.float32
                                    )
                                warmup_obs["observation.state"] = torch.zeros(
                                    joint_count, dtype=torch.float32
                                )

                                # Add batch dimension
                                warmup_obs = {
                                    k: v.unsqueeze(0) for k, v in warmup_obs.items()
                                }

                                if task_instruction:
                                    warmup_obs["task"] = task_instruction

                                warmup_obs = preprocessor(warmup_obs)
                                with torch.inference_mode():
                                    warmup_actions = policy.predict_action_chunk(
                                        warmup_obs
                                    )
                                warmup_actions = postprocessor(warmup_actions)

                            # Reset policy state after warm-up
                            policy.reset()

                            loaded = True
                            loading = False

                            send_inference_status(
                                node,
                                loading_stage="ready",
                                inference_mode="lerobot",
                                policy_name=effective_policy_path,
                                model_loaded=True,
                            )
                            print(
                                f"[lerobot_inference] Loaded {effective_policy_path} "
                                f"on {device_str} (type={config.type})"
                            )

                        except Exception as e:
                            send_inference_status(
                                node,
                                loading_stage="error",
                                inference_mode="lerobot",
                                policy_name=effective_policy_path,
                                model_loaded=False,
                                error_message=str(e),
                            )
                            node.send_output(
                                "teleop_control",
                                pa.array([{"type": "emergency_stop"}]),
                                {},
                            )
                            loading = False
                            # Cleanup partial load
                            if policy is not None:
                                try:
                                    import torch

                                    del policy
                                    policy = None
                                    torch.cuda.empty_cache()
                                except Exception:
                                    pass
                            preprocessor = None
                            postprocessor = None
                            print(
                                "[lerobot_inference] LeRobot load failed:"
                            )
                            traceback.print_exc()

            # -----------------------------------------------------------
            # INPUT: camera_* (camera frames)
            # -----------------------------------------------------------
            elif input_id.startswith("camera_") and data is not None:
                camera_name = input_id[len("camera_"):]

                try:
                    record = data[0].as_py()
                    jpeg_bytes = record.get("data")
                    if jpeg_bytes is not None:
                        if not isinstance(jpeg_bytes, bytes):
                            jpeg_bytes = bytes(jpeg_bytes)
                        frame = cv2.imdecode(
                            np.frombuffer(jpeg_bytes, np.uint8), cv2.IMREAD_COLOR
                        )
                        if frame is not None:
                            latest_frames[camera_name] = frame
                except Exception:
                    pass

                # Trigger inference if ready
                if (
                    loaded
                    and latest_state is not None
                    and set(camera_names).issubset(latest_frames.keys())
                ):
                    _run_inference(
                        node=node,
                        mode=mode,
                        latest_frames=latest_frames,
                        latest_state=latest_state,
                        camera_names=camera_names,
                        camera_mapping=camera_mapping,
                        joint_count=joint_count,
                        joint_limits=joint_limits,
                        task_instruction=task_instruction,
                        policy=policy,
                        preprocessor=preprocessor,
                        postprocessor=postprocessor,
                        custom_backend=custom_backend,
                        custom_backend_module=custom_backend_module,
                        policy_path_override=policy_path_override,
                        policy_path_env=policy_path_env,
                        device_str=device_str,
                        dummy_start_time=dummy_start_time,
                    )
                    chunk_count = chunk_count + 1

                    if chunk_count % 50 == 0:
                        print(
                            f"[lerobot_inference] {chunk_count} chunks produced"
                        )

            # -----------------------------------------------------------
            # INPUT: follower_joints
            # -----------------------------------------------------------
            elif input_id == "follower_joints" and data is not None:
                try:
                    record = data[0].as_py()
                except Exception:
                    continue

                record_type = record.get("type", "")

                # Store joint positions
                positions = record.get("position", [])
                if positions:
                    latest_state = list(positions)

                # Do NOT trigger inference on follower_joints
                # (cameras arrive at 30fps, follower at 60fps --
                #  camera-triggered gives ~30Hz max which is far above
                #  typical VLA inference speed of 2-10Hz)

    print("[lerobot_inference] Exited")


def _run_inference(
    *,
    node,
    mode,
    latest_frames,
    latest_state,
    camera_names,
    camera_mapping,
    joint_count,
    joint_limits,
    task_instruction,
    policy,
    preprocessor,
    postprocessor,
    custom_backend,
    custom_backend_module,
    policy_path_override,
    policy_path_env,
    device_str,
    dummy_start_time,
):
    """Run a single inference pass and send action chunk + status outputs."""
    start = time.perf_counter()
    actions = None
    inference_ms = 0.0
    max_clamp_deg = 0.0
    effective_policy_path = policy_path_override or policy_path_env

    # ----- DUMMY MODE -----
    if mode == "dummy":
        actions = generate_dummy_chunk(
            start_time=dummy_start_time,
            num_joints=joint_count,
        )
        inference_ms = (time.perf_counter() - start) * 1000

    # ----- CUSTOM BACKEND MODE -----
    elif mode == "custom":
        try:
            raw_actions = custom_backend.predict(
                latest_frames, np.array(latest_state)
            )
            inference_ms = (time.perf_counter() - start) * 1000

            # Convert to list-of-lists if needed
            if hasattr(raw_actions, "tolist"):
                actions = raw_actions.tolist()
            else:
                actions = [list(a) for a in raw_actions]

            # Clamp
            actions, max_clamp_deg = clamp_actions(actions, joint_limits)

            # DOF padding if needed
            if actions and len(actions[0]) < joint_count:
                for i, action in enumerate(actions):
                    pad_count = joint_count - len(action)
                    # Pad with current state values (gripper passthrough)
                    pad_values = latest_state[-pad_count:] if latest_state else [0.0] * pad_count
                    actions[i] = action + list(pad_values)

        except Exception as e:
            node.send_output(
                "teleop_control",
                pa.array([{"type": "emergency_stop"}]),
                {},
            )
            send_inference_status(
                node,
                loading_stage="error",
                inference_mode="custom",
                policy_name=custom_backend_module,
                model_loaded=False,
                error_message=str(e),
            )
            print("[lerobot_inference] Custom backend inference failed:")
            traceback.print_exc()
            return

    # ----- LEROBOT MODE -----
    elif mode == "lerobot":
        try:
            import torch

            # Build observation dict
            obs = {}
            for cam_name in latest_frames:
                if cam_name not in camera_names:
                    continue
                obs_key = camera_mapping.get(
                    cam_name, f"observation.images.{cam_name}"
                )
                frame = latest_frames[cam_name]
                # BGR -> RGB, HWC -> CHW, uint8 -> float32 [0,1]
                rgb = frame[:, :, ::-1]
                chw = np.transpose(rgb, (2, 0, 1))
                tensor = torch.tensor(
                    chw.copy(), dtype=torch.float32
                ) / 255.0
                obs[obs_key] = tensor

            # State
            obs["observation.state"] = torch.tensor(
                latest_state, dtype=torch.float32
            )

            # Task instruction
            if task_instruction:
                obs["task"] = task_instruction

            # Add batch dimension
            obs = {
                k: v.unsqueeze(0) if isinstance(v, torch.Tensor) else v
                for k, v in obs.items()
            }

            # Preprocess
            obs = preprocessor(obs)

            # Inference
            with torch.inference_mode():
                action_chunk = policy.predict_action_chunk(obs)

            # Postprocess
            action_chunk = postprocessor(action_chunk)

            # Convert to list-of-lists
            actions = action_chunk.squeeze(0).cpu().numpy().tolist()

            inference_ms = (time.perf_counter() - start) * 1000

            # Clamp
            actions, max_clamp_deg = clamp_actions(actions, joint_limits)

            # DOF padding if needed
            if actions and len(actions[0]) < joint_count:
                for i, action in enumerate(actions):
                    pad_count = joint_count - len(action)
                    pad_values = latest_state[-pad_count:] if latest_state else [0.0] * pad_count
                    actions[i] = action + list(pad_values)

        except Exception as e:
            node.send_output(
                "teleop_control",
                pa.array([{"type": "emergency_stop"}]),
                {},
            )
            send_inference_status(
                node,
                loading_stage="error",
                inference_mode="lerobot",
                policy_name=effective_policy_path,
                model_loaded=False,
                error_message=str(e),
            )
            print("[lerobot_inference] LeRobot inference failed:")
            traceback.print_exc()
            return

    if actions is None:
        return

    # Send action chunk in DummyVla Arrow format
    chunk_data = pa.array(
        [
            {
                "timestamp_ns": int(time.time() * 1e9),
                "actions": actions,
                "chunk_size": len(actions),
                "inference_hz": 1000.0 / inference_ms if inference_ms > 0 else 0,
            }
        ]
    )
    node.send_output("action_chunk", chunk_data, {})

    # Send inference status with GPU metrics
    gpu_metrics = sample_gpu_metrics()
    policy_name = (
        effective_policy_path
        if mode == "lerobot"
        else (custom_backend_module if mode == "custom" else "dummy")
    )
    send_inference_status(
        node,
        inference_ms=round(inference_ms, 1),
        chunk_size=len(actions),
        actions_per_sec=round(len(actions) / (inference_ms / 1000.0), 1)
        if inference_ms > 0
        else 0,
        inference_mode=mode,
        policy_name=policy_name,
        model_loaded=True,
        loading_stage="ready",
        max_clamp_deg=max_clamp_deg,
        error_message=None,
        **gpu_metrics,
    )

    # Log slow inference
    if inference_ms > 500:
        print(
            f"[lerobot_inference] SLOW inference: {inference_ms:.0f}ms"
        )


if __name__ == "__main__":
    main()
