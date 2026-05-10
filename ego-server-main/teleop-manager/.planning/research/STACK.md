# Technology Stack -- VLA Inference & Model Evaluation

**Project:** Teleop Manager -- VLA Inference Milestone
**Researched:** 2026-02-13
**Scope:** Stack additions for VLA model inference, GPU detection, HuggingFace Hub integration, and model checkpoint management

---

## Existing Stack (DO NOT change -- validated in v1/v1.1)

| Layer | Technology | Notes |
|-------|------------|-------|
| API | FastAPI + async SQLAlchemy + PostgreSQL + Alembic | Model/Trial DB tables already exist |
| Station | Tauri v2 (Rust) + React 19 | Will need GPU detection UI |
| Dataflow | dora-rs + Python operators | VLA inference operator goes here |
| Recorder | Rust PyO3 (arrow, parquet, ffmpeg) | Unchanged |
| Storage | MinIO via aws-sdk-s3 (Rust) + boto3 (Python) | Will store checkpoints |
| DB Schema | Model(name, version, checkpoint_path, model_type[openpi/xvla/smolvla], config JSONB, min_vram_mb) | Already migrated |

---

## New Dependencies by Feature Area

### 1. VLA Inference Runtime (Dora Operator)

The VLA inference operator runs inside the Dora dataflow as a Python operator. It receives observations (images + proprioceptive state) and outputs action chunks. There are three distinct inference modes, each with different dependencies.

#### Architecture Decision: Client-Server vs. In-Process

**Recommendation: Client-server model for ALL VLA types.**

All three VLA families (OpenPI, SmolVLA/LeRobot, OpenVLA/X-VLA) already provide or naturally support a server mode. The Dora inference operator should be a lightweight client that sends observations over WebSocket/HTTP and receives action chunks. The GPU-heavy model server runs as a separate process (potentially on a different machine).

**Rationale:**
- Keeps the Dora dataflow lightweight (no PyTorch/JAX in the operator process)
- Allows model server to run on a GPU box while Dora runs on the robot PC
- Matches OpenPI's native architecture (WebSocket server + lightweight client)
- Enables hot-swapping models without restarting the dataflow
- Avoids dependency conflicts between JAX (OpenPI) and PyTorch (SmolVLA, OpenVLA, X-VLA)

#### 1A. OpenPI Inference (pi0, pi0-FAST, pi0.5)

**Server side (separate GPU process, NOT in Dora):**

OpenPI provides its own inference server. No custom server code needed.

| Dependency | Version | Purpose | Notes |
|------------|---------|---------|-------|
| openpi (full repo) | main branch | Policy server | Installed via `uv sync` in its own venv. Requires Python >=3.11. Ships with `serve_policy.py` script |
| JAX + CUDA | jax[cuda12]==0.5.3 | JAX backend (default) | Primary inference backend. ~8GB VRAM minimum |
| PyTorch | torch==2.7.1 | PyTorch backend (alternative) | Available since Sept 2025. Needs patched transformers |
| transformers | 4.53.2 | Model weights loading | Pinned version in openpi |

**Server launch:**
```bash
# From openpi repo root
uv run scripts/serve_policy.py policy:checkpoint \
  --policy.config=pi0_fast_droid \
  --policy.dir=/path/to/checkpoint
```

Server listens on port 8000 via WebSocket.

**Client side (in Dora operator venv):**

| Library | Version | Purpose | Why |
|---------|---------|---------|-----|
| `openpi-client` | 0.1.0 | WebSocket policy client | Lightweight: only needs numpy, pillow, websockets, msgpack, dm-tree. Python >=3.7. Install from openpi repo `packages/openpi-client/` |

**Client usage:**
```python
from openpi_client import websocket_client_policy as wcp

client = wcp.WebsocketClientPolicy(host="gpu-box", port=8000)
observation = {
    "observation/image": image_224x224_uint8,
    "observation/wrist_image": wrist_224x224_uint8,
    "observation/state": proprioceptive_array,
    "prompt": "pick up the red block",
}
result = client.infer(observation)
action_chunk = result["actions"]  # shape: (action_horizon, action_dim)
```

**OpenPI model variants:**

| Model | Parameters | VRAM (Inference) | Checkpoint Source |
|-------|-----------|------------------|-------------------|
| pi0 base | ~4B (PaliGemma 3B + action expert) | >8 GB | `gs://openpi-assets` or HuggingFace `lerobot/pi0_base` |
| pi0-FAST | ~4B | >8 GB (higher compute, ~4-5x slower) | `gs://openpi-assets` |
| pi0.5 | ~4B | >8 GB | `gs://openpi-assets` |

Checkpoints auto-download to `~/.cache/openpi` (override via `OPENPI_DATA_HOME` env var). LeRobot HuggingFace versions are safetensors format, ~8 GB on disk (F32) or ~4 GB (BF16).

**Confidence:** HIGH -- verified from [OpenPI GitHub repo](https://github.com/Physical-Intelligence/openpi), [remote inference docs](https://github.com/Physical-Intelligence/openpi/blob/main/docs/remote_inference.md), and [openpi-client pyproject.toml](https://github.com/Physical-Intelligence/openpi/blob/main/packages/openpi-client/pyproject.toml).

---

#### 1B. SmolVLA Inference (LeRobot Framework)

**Server side (custom lightweight server, separate GPU process):**

SmolVLA runs via the LeRobot framework. Unlike OpenPI, it does NOT ship its own inference server -- LeRobot provides a training/eval CLI, not a server. We need to wrap SmolVLA in a simple HTTP/WebSocket server.

| Dependency | Version | Purpose | Notes |
|------------|---------|---------|-------|
| `lerobot[smolvla]` | >=0.4.3 | LeRobot framework with SmolVLA policy | `pip install lerobot[smolvla]`. Includes PyTorch, transformers, SmolVLM2 backbone |
| `torch` | >=2.2.0 | PyTorch runtime | Pulled in by lerobot |
| `transformers` | latest | HuggingFace model loading | Pulled in by lerobot |

**SmolVLA inference code pattern:**
```python
import torch
from lerobot.common.policies.smolvla.modeling_smolvla import SmolVLAPolicy
from lerobot.common.policies.factory import make_pre_post_processors

policy = SmolVLAPolicy.from_pretrained("lerobot/smolvla_base").to("cuda").eval()
preprocess, postprocess = make_pre_post_processors(
    policy.config, "lerobot/smolvla_base",
    preprocessor_overrides={"device_processor": {"device": "cuda"}},
)

# Inference: observation dict -> preprocessed -> policy -> action chunk
observation = {"observation.images.front": image_tensor, "observation.state": state_tensor}
batch = preprocess(observation)
with torch.no_grad():
    action_chunk = policy.predict_action_chunk(batch)
actions = postprocess(action_chunk)
```

**SmolVLA model specs:**

| Model | Parameters | VRAM (Inference) | Checkpoint Size | Notes |
|-------|-----------|------------------|-----------------|-------|
| smolvla_base | 450M (350M VLM + 100M action expert) | ~2 GB (can run on CPU) | ~900 MB (BF16 safetensors) | SmolVLM2-500M backbone + SigLIP vision encoder |

SmolVLA is the smallest VLA available. Key advantage: can run on CPU or consumer GPU. Designed for fine-tuning on 50+ episodes.

**Important config note:** `n_action_steps` must be set to 50 for inference (not the default 1).

**Client side (in Dora operator):** Same lightweight HTTP/WebSocket client as we build for the generic server.

**Confidence:** HIGH -- verified from [SmolVLA blog](https://huggingface.co/blog/smolvla), [SmolVLA docs](https://huggingface.co/docs/lerobot/smolvla), [HuggingFace model card](https://huggingface.co/lerobot/smolvla_base).

---

#### 1C. OpenVLA / X-VLA Inference (HuggingFace Transformers)

**Server side (custom server, separate GPU process):**

Both OpenVLA and X-VLA use HuggingFace `transformers` AutoModel pattern. They share the same inference approach.

| Dependency | Version | Purpose | Notes |
|------------|---------|---------|-------|
| `transformers` | >=4.40.0 | Model loading (AutoModelForVision2Seq / AutoModel) | Both models use `trust_remote_code=True` |
| `torch` | >=2.2.0 | PyTorch runtime | BFloat16 inference recommended |
| `flash-attn` | >=2.0 | Flash Attention 2 (optional) | 2x speedup for OpenVLA. Requires CUDA compat |
| `accelerate` | latest | Model sharding for large models | Required by X-VLA |
| `timm` | latest | Vision backbone (OpenVLA only) | Pulled by OpenVLA |
| `Pillow` | >=9.0 | Image preprocessing | Standard |

**OpenVLA inference:**
```python
from transformers import AutoModelForVision2Seq, AutoProcessor
import torch

processor = AutoProcessor.from_pretrained("openvla/openvla-7b", trust_remote_code=True)
vla = AutoModelForVision2Seq.from_pretrained(
    "openvla/openvla-7b",
    attn_implementation="flash_attention_2",
    torch_dtype=torch.bfloat16,
    low_cpu_mem_usage=True,
    trust_remote_code=True
).to("cuda:0")

inputs = processor("pick up the red block", image).to("cuda:0", dtype=torch.bfloat16)
action = vla.predict_action(**inputs, unnorm_key="bridge_orig", do_sample=False)
```

**X-VLA inference:**
```python
from transformers import AutoModel, AutoProcessor

model = AutoModel.from_pretrained("2toINF/X-VLA-WidowX", trust_remote_code=True)
processor = AutoProcessor.from_pretrained("2toINF/X-VLA-WidowX", trust_remote_code=True)
# Built-in server mode:
model.run(processor, host="0.0.0.0", port=8000)
# Client sends POST to http://host:8000/act with observation payload
```

**Model specs comparison:**

| Model | Parameters | VRAM (Inference) | Checkpoint Size | Action Format |
|-------|-----------|------------------|-----------------|---------------|
| OpenVLA-7B | 7B | ~15 GB (BF16) | ~14 GB (BF16 safetensors) | 7-dim (6 DOF + gripper) |
| X-VLA-0.9B | 0.9B | ~4 GB (BF16, estimated) | ~2 GB (BF16 safetensors) | 20-dim (3D pos + 6D rot + gripper + pad) |

**X-VLA has built-in HTTP server mode** (`model.run(processor, host, port)`) that exposes a `/act` endpoint. This is convenient and means X-VLA can be launched without writing custom server code.

**Confidence:** HIGH for OpenVLA -- verified from [OpenVLA GitHub](https://github.com/openvla/openvla). MEDIUM for X-VLA -- verified from [X-VLA GitHub](https://github.com/2toinf/X-VLA), but VRAM estimate is based on parameter count, not direct measurement.

---

#### 1D. Octo (Lower Priority)

Octo is JAX-only (no PyTorch port) and uses a different paradigm (diffusion policy, much smaller models). It is from the pre-VLA era and is being superseded by the models above.

| Model | Parameters | VRAM | Notes |
|-------|-----------|------|-------|
| Octo-Small | 27M | <2 GB | JAX only. Superseded by SmolVLA |
| Octo-Base | 93M | ~2 GB | JAX only. Superseded by pi0 |

**Recommendation: Defer Octo support.** SmolVLA covers the small-model niche better (PyTorch, actively maintained, better performance). If Octo is needed later, it would require a JAX runtime (conflicting with PyTorch models) and its own server container.

**Confidence:** MEDIUM -- [Octo GitHub](https://github.com/octo-models/octo) has not been updated recently. SmolVLA outperforms Octo on benchmarks per [SmolVLA paper](https://arxiv.org/abs/2506.01844).

---

### 2. Unified VLA Inference Server

**Recommendation: Build a thin VLA server abstraction.**

Since OpenPI already has its own server and X-VLA has a built-in one, we only need to build a custom server for SmolVLA (and potentially OpenVLA). The Dora operator should be a generic client that speaks a common protocol.

**Architecture:**

```
                                    +------------------+
                                    | OpenPI Server    |  (built-in, port 8000)
                                    | (JAX or PyTorch) |
  +------------------+              +------------------+
  | Dora VLA         |  WebSocket   +------------------+
  | Inference        | -----------> | SmolVLA Server   |  (custom, wraps LeRobot policy)
  | Operator         |  or HTTP     | (PyTorch)        |
  | (lightweight     |              +------------------+
  |  client only)    |              +------------------+
  +------------------+              | X-VLA Server     |  (built-in, port 8000)
                                    | (PyTorch)        |
                                    +------------------+
                                    +------------------+
                                    | OpenVLA Server   |  (custom, wraps transformers)
                                    | (PyTorch)        |
                                    +------------------+
```

**New library for Dora VLA operator (client side):**

| Library | Version | Purpose | Why |
|---------|---------|---------|-----|
| `openpi-client` | 0.1.0 | OpenPI WebSocket client | Direct from openpi repo. Lightweight deps (numpy, websockets, msgpack, pillow, dm-tree) |
| `websockets` | >=13.0 | WebSocket client for custom servers | Already in API deps; add to dora operator venv |
| `httpx` | >=0.27.0 | HTTP client for X-VLA /act endpoint | Already in API deps; add to dora operator venv |

The Dora operator itself should NOT have torch, transformers, JAX, or any heavy ML dependencies. It is purely a network client.

**New library for custom VLA server (separate venv/container):**

| Library | Version | Purpose | Why |
|---------|---------|---------|-----|
| `lerobot[smolvla]` | >=0.4.3 | SmolVLA inference | Full LeRobot install with SmolVLA extras |
| `fastapi` | >=0.115.0 | HTTP server wrapper | Reuse existing API pattern. Wrap SmolVLA/OpenVLA in a FastAPI endpoint |
| `websockets` | >=13.0 | WebSocket server (OpenPI-compatible protocol) | Optional: match OpenPI's WebSocket protocol for uniformity |
| `transformers` | >=4.40.0 | OpenVLA model loading | HuggingFace AutoModel |
| `torch` | >=2.2.0 | PyTorch runtime | Shared by SmolVLA and OpenVLA |
| `flash-attn` | >=2.0 | Flash Attention 2 (OpenVLA) | Optional but recommended for 7B model |

**Confidence:** HIGH -- this architecture matches OpenPI's documented approach and avoids coupling heavy ML deps to the Dora dataflow.

---

### 3. GPU Detection

#### 3A. Rust (Tauri Station App)

The station app needs to detect GPUs for model compatibility checking (does this station have enough VRAM for the selected model?).

| Crate | Version | Purpose | Why |
|-------|---------|---------|-----|
| `nvml-wrapper` | 0.11.0 | NVIDIA GPU detection, VRAM query | Safe Rust wrapper for NVML. 2.9M+ downloads. MIT/Apache-2.0. Dynamically loads libnvml.so, gracefully fails if no NVIDIA GPU |

**Add to `station/src-tauri/Cargo.toml`:**
```toml
nvml-wrapper = "0.11"
```

**Usage:**
```rust
use nvml_wrapper::Nvml;

fn detect_gpus() -> Vec<GpuInfo> {
    let nvml = match Nvml::init() {
        Ok(n) => n,
        Err(_) => return vec![], // No NVIDIA driver installed
    };
    let count = nvml.device_count().unwrap_or(0);
    (0..count).filter_map(|i| {
        let device = nvml.device_by_index(i).ok()?;
        let name = device.name().ok()?;
        let mem = device.memory_info().ok()?;
        Some(GpuInfo {
            index: i,
            name,
            total_vram_mb: (mem.total / 1_048_576) as u32,
            free_vram_mb: (mem.free / 1_048_576) as u32,
        })
    }).collect()
}
```

**Important:** Call `Nvml::init()` once at app startup and store the instance (initialization is expensive -- loads function symbols from libnvml.so). The init gracefully returns an error if no NVIDIA driver is present, so the app works on GPU-less machines.

**Alternative considered and rejected:**

| Approach | Why Not |
|----------|---------|
| Shell out to `nvidia-smi` | Parsing XML/text output is fragile. NVML is what nvidia-smi uses internally |
| `sysinfo` crate (already installed) | Does NOT report GPU info -- only CPU, memory, disk, network |

**Confidence:** HIGH -- [nvml-wrapper docs](https://docs.rs/nvml-wrapper/0.11.0/nvml_wrapper/) verified. 0.11.0 is latest stable. NVML is the standard API for GPU queries.

#### 3B. Python (Dora Operator / VLA Server)

| Library | Version | Purpose | Why |
|---------|---------|---------|-----|
| `nvidia-ml-py` | >=13.590.48 | GPU detection from Python | Official NVIDIA bindings. Same NVML library underneath. Latest release Jan 2026 |

**Usage:**
```python
import pynvml

pynvml.nvmlInit()
count = pynvml.nvmlDeviceGetCount()
for i in range(count):
    handle = pynvml.nvmlDeviceGetHandleByIndex(i)
    name = pynvml.nvmlDeviceGetName(handle)
    mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
    print(f"GPU {i}: {name}, {mem.total // 1048576} MB total, {mem.free // 1048576} MB free")
pynvml.nvmlShutdown()
```

**Alternative considered:**

| Library | Why Not |
|---------|---------|
| `pynvml` (PyPI) | Deprecated in favor of `nvidia-ml-py` |
| `nvidia-ml-py3` | Deprecated, redirect to `nvidia-ml-py` |
| `torch.cuda.get_device_properties()` | Requires PyTorch imported -- too heavy for the lightweight Dora operator. Fine for the VLA server process that already has torch |
| `py3nvml` | Third-party wrapper, less maintained than official nvidia-ml-py |

**Note:** In the VLA server (which already loads PyTorch), `torch.cuda` is fine for VRAM checks. Use `nvidia-ml-py` only in the lightweight Dora operator or API where we want GPU info without importing torch.

**Confidence:** HIGH -- [nvidia-ml-py on PyPI](https://pypi.org/project/nvidia-ml-py/) verified. Version 13.590.48 released Jan 22, 2026.

---

### 4. HuggingFace Hub Integration

#### 4A. Python (API / VLA Server)

| Library | Version | Purpose | Why |
|---------|---------|---------|-----|
| `huggingface-hub` | >=1.4.1 | Download checkpoints, list models, manage cache | Official HuggingFace Python client. Latest: 1.4.1 (Feb 6, 2026). Python >=3.9 |

**Add to `api/pyproject.toml`:**
```toml
"huggingface-hub>=1.4.0",
```

**Key API functions:**

```python
from huggingface_hub import snapshot_download, hf_hub_download

# Download entire model repo (all safetensors, config, etc.)
local_dir = snapshot_download(
    repo_id="lerobot/smolvla_base",
    cache_dir="/data/models/cache",
    local_dir="/data/models/smolvla_base",
)

# Download single file
path = hf_hub_download(
    repo_id="openvla/openvla-7b",
    filename="model.safetensors",
    cache_dir="/data/models/cache",
)
```

**Cache behavior:** Files cached in `~/.cache/huggingface/hub/` by default. Override with `HF_HOME` or `cache_dir` parameter. Re-downloads are skipped if file already cached (ETag-based).

**Authentication:** For private models, set `HF_TOKEN` env var or call `huggingface_hub.login()`.

**Usage in our system:**
1. API endpoint receives model registration with `hf_repo_id`
2. API calls `snapshot_download()` to pull checkpoint to local storage
3. API uploads to MinIO bucket (or uses local path if same machine)
4. VLA server loads from local path

**Confidence:** HIGH -- [huggingface-hub PyPI](https://pypi.org/project/huggingface-hub/) verified. 1.4.1 is latest.

#### 4B. Rust (Tauri Station App)

| Crate | Version | Purpose | Why |
|-------|---------|---------|-----|
| `hf-hub` | 0.4.3 | Download checkpoints from HF Hub | Official HuggingFace Rust client. Tokio async support. Cache compatible with Python huggingface_hub |

**Add to `station/src-tauri/Cargo.toml`:**
```toml
hf-hub = { version = "0.4", default-features = false, features = ["tokio", "rustls-tls"] }
```

**Usage:**
```rust
use hf_hub::api::tokio::Api;

let api = Api::new()?;
let repo = api.model("lerobot/smolvla_base".to_string());
let model_path = repo.get("model.safetensors").await?;
```

**HOWEVER -- Recommendation: Delegate to Python API, do NOT download from Tauri.**

The Tauri station app should NOT directly download multi-GB model checkpoints. Instead:
1. Station UI shows available models (fetched from API)
2. User selects model to deploy
3. API handles the download (Python `huggingface_hub`) and stores in MinIO
4. Station pulls checkpoint from MinIO to local disk

This keeps the download/caching logic centralized and avoids duplicating HF Hub auth in two languages.

**Use `hf-hub` in Rust only if:** Station needs to download directly (e.g., offline mode, no API connectivity).

**Confidence:** MEDIUM -- [hf-hub crate](https://crates.io/crates/hf-hub) is official but self-described as "internal/external tool" with "potential changing grounds." Version 0.4.3 is 6 months old. The crate works but is less mature than the Python client.

---

### 5. Model Checkpoint Storage

#### Checkpoint Sizes by Model Type

| Model | Format | Approximate Size | Notes |
|-------|--------|-----------------|-------|
| SmolVLA (450M) | safetensors | ~900 MB (BF16), ~1.8 GB (F32) | Smallest. Fits on any storage |
| X-VLA (0.9B) | safetensors | ~2 GB (BF16) | Moderate |
| pi0/pi0-FAST/pi0.5 (~4B) | safetensors (HF) or msgpack (OpenPI native) | ~8 GB (BF16), ~16 GB (F32) | OpenPI native format uses GCS buckets; HF version is safetensors |
| OpenVLA-7B | safetensors | ~14 GB (BF16) | Largest. Needs careful storage planning |

#### Storage Format Notes

- **safetensors** is the standard for HuggingFace models. Fast loading, memory-mapped, safe (no pickle).
- **OpenPI native checkpoints** use Orbax (JAX checkpoint format) stored on Google Cloud Storage. The HuggingFace/LeRobot versions are converted to safetensors.
- **ONNX** is NOT used by any of these VLA models. Do not plan for ONNX export.
- **PyTorch .pt/.pth files** are legacy. All modern models use safetensors.

#### MinIO Bucket Design

**Recommendation: Single `models` bucket with prefix-based organization.**

```
models/
  smolvla/
    smolvla_base/
      v1/
        model.safetensors
        config.json
        preprocessor_config.json
    smolvla_custom_finetune/
      v1/
        model.safetensors
        ...
  openpi/
    pi0_base/
      v1/
        checkpoint/          (full checkpoint directory)
    pi0_fast_droid/
      v1/
        checkpoint/
  openvla/
    openvla-7b/
      v1/
        model.safetensors
        ...
  xvla/
    xvla-widowx/
      v1/
        model.safetensors
        ...
```

**Key design decisions:**
- One bucket, not per-model-type buckets (simpler IAM, simpler client code)
- Version prefix (`v1/`) allows storing multiple checkpoint versions
- `checkpoint_path` in DB Model table stores the MinIO key prefix (e.g., `models/smolvla/smolvla_base/v1/`)
- VLA server downloads checkpoint from MinIO to local disk before loading into GPU memory (models cannot be loaded directly from S3)

**Storage capacity planning:**
- 10 SmolVLA checkpoints: ~9 GB
- 5 pi0 checkpoints: ~40 GB
- 2 OpenVLA checkpoints: ~28 GB
- Total for a typical deployment: ~80-100 GB

MinIO bucket should have at least 200 GB allocated for model storage.

**Confidence:** HIGH -- checkpoint sizes estimated from parameter counts and verified against HuggingFace model card listings. MinIO bucket design follows existing patterns in the codebase (dataset storage already uses prefix-based organization).

---

## Summary: All New Dependencies

### Dora Operator Venv (Lightweight VLA Client)

| Library | Version | Purpose |
|---------|---------|---------|
| `openpi-client` | 0.1.0 | OpenPI WebSocket policy client (install from openpi repo) |
| `websockets` | >=13.0 | WebSocket client for custom VLA servers |
| `httpx` | >=0.27.0 | HTTP client for X-VLA /act endpoint |
| `nvidia-ml-py` | >=13.590.48 | GPU detection (without importing torch) |

These are ALL lightweight. No torch, no transformers, no JAX. Total added footprint: <10 MB.

### VLA Server Venv (Heavy, GPU Process -- Separate from Dora)

**Option A: SmolVLA/OpenVLA server (PyTorch-based)**

| Library | Version | Purpose |
|---------|---------|---------|
| `lerobot[smolvla]` | >=0.4.3 | SmolVLA policy inference |
| `transformers` | >=4.40.0 | OpenVLA model loading |
| `torch` | >=2.2.0 | PyTorch runtime (pulled by lerobot) |
| `flash-attn` | >=2.0 | Flash Attention for OpenVLA (optional) |
| `accelerate` | latest | X-VLA model loading |
| `fastapi` | >=0.115.0 | HTTP server wrapper |
| `uvicorn[standard]` | >=0.30.0 | ASGI server |
| `websockets` | >=13.0 | WebSocket server |
| `huggingface-hub` | >=1.4.0 | Model download |

**Option B: OpenPI server (JAX-based) -- uses openpi's own venv, no custom deps needed**

OpenPI's `serve_policy.py` is self-contained. Install openpi repo with `uv sync` and run.

**CRITICAL: These two venvs must be separate.** JAX and PyTorch coexistence is possible but fragile. OpenPI pins `jax[cuda12]==0.5.3` and `torch==2.7.1` together, but this is unusual and not recommended for production. Keep OpenPI in its own environment.

### API (`api/pyproject.toml`)

| Library | Version | Purpose |
|---------|---------|---------|
| `huggingface-hub` | >=1.4.0 | Download model checkpoints from HF Hub |
| `nvidia-ml-py` | >=13.590.48 | GPU inventory reporting (station GPU info via API) |

```diff
 dependencies = [
     "fastapi>=0.115.0",
     ...
     "boto3>=1.42.44",
+    "huggingface-hub>=1.4.0",
+    "nvidia-ml-py>=13.590.48",
 ]
```

### Station Rust (`station/src-tauri/Cargo.toml`)

| Crate | Version | Purpose |
|-------|---------|---------|
| `nvml-wrapper` | 0.11 | GPU detection, VRAM query |

```diff
 [dependencies]
 ...
 sysinfo = "0.33"
+nvml-wrapper = "0.11"
```

**Do NOT add `hf-hub` to Cargo.toml** -- delegate HF downloads to the API.

### Station Frontend (`station/package.json`)

**No new npm dependencies.** GPU info display and model selection UI use existing React components.

---

## What NOT to Add (and Why)

| Technology | Why Not |
|------------|---------|
| `torch` / `transformers` in Dora operator venv | VLA inference is GPU-heavy; keep it in a separate server process. Dora operator should be a lightweight network client |
| `jax` in any shared venv | JAX is only for OpenPI, which has its own venv. Do not mix JAX and PyTorch |
| `hf-hub` (Rust crate) in Tauri | Delegate checkpoint downloads to the API. Avoid duplicating HF auth and caching logic in two languages |
| `onnxruntime` | No VLA model supports ONNX export. Safetensors is the standard |
| `triton-inference-server` | Overkill for single-model serving. Our VLA server is much simpler (one model loaded at a time) |
| `vLLM` | Designed for LLM text generation, not VLA action prediction. Different output format |
| `TensorRT` | Model-specific optimization. Could be added later for production latency, but premature for initial integration |
| Octo support | JAX-only, superseded by SmolVLA. Defer unless specifically requested |
| `pynvml` (PyPI) | Deprecated. Use `nvidia-ml-py` instead |
| `nvidia-ml-py3` | Deprecated. Use `nvidia-ml-py` |
| `py3nvml` | Third-party wrapper, less maintained than official nvidia-ml-py |
| Docker for VLA servers (initially) | Start with bare venv process management. Containerize later when deployment patterns are proven |
| OpenPI PyTorch mode (initially) | JAX is the primary, tested backend. PyTorch mode requires patched transformers and is less mature. Use JAX for OpenPI, PyTorch for everything else |

---

## VRAM Requirements Summary

This table is critical for the station UI to show model compatibility.

| Model | Min VRAM (BF16) | Recommended VRAM | Can Run on CPU? | Notes |
|-------|-----------------|------------------|-----------------|-------|
| SmolVLA (450M) | ~2 GB | 4 GB | Yes (slow) | Runs on laptop GPUs, even MacBook |
| X-VLA (0.9B) | ~4 GB | 8 GB | Not practical | Flow-matching architecture |
| pi0 / pi0.5 (~4B) | ~8 GB | 12 GB | No | PaliGemma 3B + action expert |
| pi0-FAST (~4B) | ~8 GB | 16 GB | No | 4-5x higher compute than pi0 due to autoregressive decoding |
| OpenVLA (7B) | ~15 GB | 24 GB | No | Largest model. RTX 4090 or A100 |

**Quantization options (future optimization):**
- 4-bit quantization can reduce VRAM by ~4x (e.g., OpenVLA 7B from 15 GB to ~4 GB)
- `bitsandbytes` library provides INT4/INT8 quantization for transformers models
- Not recommended for initial integration (adds complexity, may affect action quality)

---

## Integration Points with Existing Stack

### Model Registration Flow

```
[Dashboard/Station UI]          [API]                          [MinIO]
Create Model form -----------> POST /api/v1/models
  (name, type, hf_repo_id)     |
                                v
                           Create DB record
                           (Model table, existing)
                                |
                                v
                           Download checkpoint
                           (huggingface_hub.snapshot_download)
                                |
                                v
                           Upload to MinIO -----------------> models/{type}/{name}/{ver}/
                           Update checkpoint_path in DB
```

### VLA Inference Flow (Runtime)

```
[Station Tauri]              [Dora Dataflow]                [VLA Server]
Start Trial -----IPC-------> control_node.py
                              |
                              v
                         inference_operator.py
                         (lightweight client)
                              |
                              | WebSocket/HTTP
                              v
                         GPU box (same or remote)
                              |
                              v
                         serve_policy.py (OpenPI)
                         --- OR ---
                         smolvla_server.py (custom)
                         --- OR ---
                         model.run() (X-VLA built-in)
                              |
                              v
                         action_chunk returned
                              |
                              v
                         inference_operator.py
                         forwards to follower_node
```

### GPU Detection Flow

```
[Station Tauri]                           [API]
nvml-wrapper::Nvml::init() ---------> POST /api/v1/stations/register
detect_gpus() -> GpuInfo[]               { gpu_info: [...] }
                                          |
                                          v
                                     Station record updated
                                     with GPU inventory
                                          |
                                          v
                                     Model compatibility check:
                                     model.min_vram_mb <= station.gpu_vram_mb
```

---

## Version Compatibility Matrix

| Package | Current | Required for VLA | Where Installed |
|---------|---------|------------------|-----------------|
| Python | 3.12 | >=3.11 | All venvs |
| torch | not installed | >=2.2.0 | VLA server venv only |
| transformers | not installed | >=4.40.0 | VLA server venv only |
| lerobot | not installed | >=0.4.3 | VLA server venv (SmolVLA) |
| huggingface-hub | not installed | >=1.4.0 | API venv, VLA server venv |
| nvidia-ml-py | not installed | >=13.590.48 | API venv, Dora operator venv |
| openpi-client | not installed | 0.1.0 | Dora operator venv |
| nvml-wrapper | not installed | 0.11 | station/src-tauri/Cargo.toml |
| websockets | 13.0 (API) | >=13.0 | Dora operator venv (new) |
| httpx | 0.27.0 (API) | >=0.27.0 | Dora operator venv (new) |
| fastapi | 0.115.0 (API) | >=0.115.0 | VLA server venv |
| jax[cuda12] | not installed | 0.5.3 | OpenPI venv only (isolated) |

---

## Confidence Assessment

| Area | Confidence | Reason |
|------|------------|--------|
| OpenPI inference pattern | HIGH | Verified from GitHub repo, remote inference docs, client pyproject.toml |
| SmolVLA inference pattern | HIGH | Verified from HuggingFace blog, docs, model card |
| OpenVLA inference pattern | HIGH | Verified from GitHub repo, HuggingFace model page |
| X-VLA inference pattern | MEDIUM | Verified from GitHub, but VRAM estimate unconfirmed |
| GPU detection (Rust) | HIGH | nvml-wrapper 0.11.0 docs verified, mature crate |
| GPU detection (Python) | HIGH | nvidia-ml-py v13.590.48 verified on PyPI |
| HuggingFace Hub (Python) | HIGH | huggingface-hub 1.4.1 verified on PyPI |
| HuggingFace Hub (Rust) | MEDIUM | hf-hub 0.4.3 works but self-described as not yet stable |
| Checkpoint sizes | MEDIUM | Estimated from parameter counts; SmolVLA and OpenVLA verified from model cards |
| Client-server architecture | HIGH | Matches OpenPI's documented approach; standard for GPU inference |

---

## Sources

### HIGH Confidence (Official Repositories and Documentation)
- [OpenPI GitHub](https://github.com/Physical-Intelligence/openpi) -- Full repo including pyproject.toml (Python >=3.11, JAX 0.5.3, torch 2.7.1)
- [OpenPI Remote Inference Docs](https://github.com/Physical-Intelligence/openpi/blob/main/docs/remote_inference.md) -- WebSocket server/client architecture
- [openpi-client pyproject.toml](https://github.com/Physical-Intelligence/openpi/blob/main/packages/openpi-client/pyproject.toml) -- Lightweight deps: numpy, websockets, msgpack, pillow, dm-tree
- [SmolVLA Blog](https://huggingface.co/blog/smolvla) -- Architecture (450M params, SmolVLM2 backbone, SigLIP vision encoder, 100M action expert)
- [SmolVLA Docs](https://huggingface.co/docs/lerobot/smolvla) -- Installation (`pip install -e ".[smolvla]"`), training, evaluation
- [SmolVLA Model Card](https://huggingface.co/lerobot/smolvla_base) -- safetensors format, config
- [OpenVLA GitHub](https://github.com/openvla/openvla) -- 7B params, ~15 GB VRAM BF16, AutoModelForVision2Seq API
- [X-VLA GitHub](https://github.com/2toinf/X-VLA) -- 0.9B params, AutoModel API, built-in HTTP server
- [nvml-wrapper docs](https://docs.rs/nvml-wrapper/0.11.0/nvml_wrapper/) -- Rust NVML API
- [nvidia-ml-py PyPI](https://pypi.org/project/nvidia-ml-py/) -- v13.590.48, Jan 2026
- [huggingface-hub PyPI](https://pypi.org/project/huggingface-hub/) -- v1.4.1, Feb 2026
- [hf-hub crate](https://crates.io/crates/hf-hub) -- v0.4.3, official HuggingFace Rust client
- [lerobot PyPI](https://pypi.org/project/lerobot/) -- v0.4.3, Jan 2026
- [Pi0 HuggingFace Blog](https://huggingface.co/blog/pi0) -- PyTorch/LeRobot port details, PaliGemma backbone
- [Pi0 Collection](https://huggingface.co/collections/lerobot/pi0) -- 4B parameter models

### MEDIUM Confidence (Verified WebSearch)
- [Octo GitHub](https://github.com/octo-models/octo) -- 27M/93M params, JAX-only
- [OpenVLA-OFT](https://github.com/moojink/openvla-oft) -- Fine-tuning VRAM requirements (~27 GB LoRA)
- [Physical Intelligence Blog](https://www.pi.website/blog/openpi) -- OpenPI release context
- [SmolVLA Paper](https://arxiv.org/abs/2506.01844) -- Benchmark comparisons
