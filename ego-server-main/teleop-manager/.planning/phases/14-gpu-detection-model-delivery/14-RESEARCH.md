# Phase 14: GPU Detection & Model Checkpoint Delivery - Research

**Researched:** 2026-02-14
**Domain:** NVIDIA GPU detection (NVML), model checkpoint registry, MinIO/HuggingFace Hub download with progress, GPU capability gating
**Confidence:** HIGH

## Summary

This phase adds four capabilities: (1) NVIDIA GPU detection on the station (Tauri/Rust), (2) model checkpoint registration in the webapp, (3) on-demand checkpoint download with progress on the station, and (4) GPU capability gating that prevents incompatible model-station assignments.

The codebase already has the foundational pieces in place. The `stations` table already has a `gpu_info JSONB` column. The `models` table already has `name`, `version`, `checkpoint_path`, `model_type`, `config`, and `min_vram_mb` columns. The heartbeat payload already has a `gpu_status` field (currently set to `None`). The webapp station detail page already renders `gpu_info` JSON when present. The s3_pusher module demonstrates the existing pattern for MinIO interaction with progress events in Tauri.

The primary new work is: (a) adding `nvml-wrapper` to the Tauri app for GPU detection, (b) expanding the Model schema to support both MinIO and HuggingFace sources, (c) creating a model download service on the station (Rust for MinIO, Python subprocess for HuggingFace Hub), (d) building the Models webapp page, and (e) adding VRAM gating logic to the API and webapp.

**Primary recommendation:** Use `nvml-wrapper` (Rust NVML bindings) for GPU detection in the Tauri app -- it dynamically loads libnvml at runtime and gracefully handles no-GPU systems. For HuggingFace downloads, shell out to `huggingface-cli download` from Tauri since the HF ecosystem is Python-only. For MinIO downloads, reuse the existing `aws-sdk-s3` client already in the Tauri app.

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- Dedicated top-level Models page in the webapp sidebar (first-class entity, not inline in task wizard)
- Both checkpoint sources from day one: MinIO path and HuggingFace repo_id
- Rich metadata at registration: name, version, model type (e.g. SmolVLA/OpenPI), checkpoint source, min VRAM, description, task compatibility tags, expected input/output shape
- User-entered version string (e.g. 'v1.2', '2025-02-14') -- flexible, matches ML team conventions
- On-demand download: triggered when operator selects a model for eval, not pre-fetched
- Blocking modal with progress bar: "Downloading SmolVLA v1.2... 45% (2.1GB / 4.7GB)" -- operator waits, can cancel
- Fail immediately on download error (network, corrupt file) -- no auto-retry. Operator clicks retry manually when ready
- Integrity check after download (checksum/hash verification)
- Eval features completely hidden on stations with no GPU (invisible, not greyed out). Data collection works unchanged
- VRAM incompatibility blocks download entirely -- model doesn't appear as downloadable if station VRAM is insufficient
- API enforces GPU requirements at task assignment time -- rejects model_eval task assignment if station can't run the model
- Specific error messages: "Station X has 4GB VRAM, model Y requires 8GB. Assign to a station with sufficient GPU."
- Station picker in webapp shows GPU icon + VRAM next to each station; incompatible stations greyed out
- Non-eval tasks (data collection) unaffected -- any station can accept them regardless of GPU
- GPU loss mid-session (driver crash, thermal throttle): show warning in station UI, block new eval trials, but don't interrupt active teleop
- GPU info in existing station info/settings panel (not persistent status bar)
- Show: GPU name, total VRAM, CUDA version, plus live utilization % and VRAM usage
- Heartbeat includes static GPU info at startup plus periodic live VRAM usage and utilization
- Webapp dashboard shows GPU info in station detail view (name, VRAM, current usage) -- not in station list
- Model registration should feel like a form, not a wizard -- all fields on one page
- Download modal should be cancellable at any point with partial download cleanup
- GPU info should update in real-time when operator opens the station info panel (not stale from last heartbeat)

### Claude's Discretion
- Cache management strategy (keep all vs LRU eviction vs manual cleanup)
- GPU capability tiering model (simple min_vram vs named tiers)
- Live stats refresh interval in station UI
- Heartbeat GPU data frequency
- Download progress update granularity
- Hash/checksum algorithm for integrity verification

### Deferred Ideas (OUT OF SCOPE)
None -- discussion stayed within phase scope
</user_constraints>

## Standard Stack

### Core

| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| `nvml-wrapper` | 0.11.x | Rust NVML bindings for GPU detection | Official safe wrapper, dynamically loads libnvml (no compile-time NVIDIA dependency), graceful fallback on no-GPU systems |
| `aws-sdk-s3` | 1.x (already in Cargo.toml) | MinIO checkpoint download | Already used by s3_pusher.rs for uploads; reuse for downloads with progress callbacks |
| `huggingface_hub` | 0.32+ (Python) | HuggingFace Hub model download | Official HF library with `snapshot_download`, progress bars, caching, revision support |
| `nvidia-ml-py` | 12.x (Python) | GPU detection on Python side (inference node) | Official NVIDIA Python bindings; used by the VLA inference node in Phase 15 for runtime VRAM checks |

### Supporting

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| `sha2` | 0.10 (already in Cargo.toml) | SHA-256 checksum for MinIO downloads | Already used in s3_pusher.rs for upload manifests |
| `sysinfo` | 0.33 (already in Cargo.toml) | System info (CPU, disk) | Already included; does NOT provide GPU info |
| `reqwest` | 0.12 (already in Cargo.toml) | HTTP client | Already used for API calls; can fetch HF download URLs directly |

### Alternatives Considered

| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| `nvml-wrapper` (Rust) | Parsing `nvidia-smi` output | `nvidia-smi` parsing is fragile (output format changes between driver versions), slower (spawns process), and harder to get live utilization. NVML is the underlying library nvidia-smi uses. |
| `huggingface-cli` subprocess | Pure Rust HF download | HF Hub is Python-only ecosystem. The `hf_hub_download` handles cache dedup, ETag-based versioning, LFS pointers, and Xet storage. Reimplementing in Rust would be error-prone and unmaintainable. |
| `nvidia-ml-py` (Python) for station GPU detect | Use from Tauri Rust side | Station is a Tauri/Rust app. GPU detection in the station app must be Rust. Python NVML is for the VLA inference node (Phase 15). |

**Installation:**

Rust (station/src-tauri/Cargo.toml):
```toml
nvml-wrapper = "0.11"
```

Python (for HF Hub download helper):
```bash
pip install huggingface_hub>=0.32
```

## Architecture Patterns

### Recommended Project Structure Changes
```
api/
├── models/task.py              # MODIFIED: expand Model fields (description, hf_repo_id, checkpoint_source, tags, etc.)
├── schemas/model.py            # MODIFIED: expand ModelCreate/ModelResponse
├── routers/models.py           # MODIFIED: add update, delete, list-for-station (filtered by VRAM)
└── migrations/versions/        # NEW: add new Model columns

station/src-tauri/src/
├── gpu_detect.rs               # NEW: NVML GPU detection + live stats
├── model_cache.rs              # NEW: checkpoint download + cache management
├── heartbeat.rs                # MODIFIED: include GPU info in heartbeat payload
├── commands.rs                 # MODIFIED: add model download/cache commands
├── state.rs                    # MODIFIED: add GpuInfo + model cache state
└── api_client/models.rs        # MODIFIED: add Model response types

station/src/
├── components/
│   ├── gpu-info-panel.tsx       # NEW: GPU info display (real-time stats)
│   └── model-download-modal.tsx # NEW: blocking download with progress bar
├── hooks/
│   └── useGpuInfo.ts            # NEW: poll GPU stats from Tauri
└── stores/
    └── doraStore.ts             # MODIFIED: add GPU + model cache state

webapp/src/
├── pages/
│   ├── models.tsx               # NEW: top-level Models page (list + create form)
│   └── model-detail.tsx         # NEW: model detail view
├── lib/
│   ├── api/models.ts            # NEW: React Query hooks for models
│   └── types.ts                 # MODIFIED: add Model type
└── components/
    ├── layout/sidebar.tsx       # MODIFIED: add Models nav item
    └── stations/
        └── gpu-badge.tsx         # NEW: GPU icon + VRAM display for station picker
```

### Pattern 1: GPU Detection via NVML (Rust)

**What:** Use `nvml-wrapper` to detect NVIDIA GPUs at startup, collect static info (name, VRAM, CUDA compute capability, UUID), and periodically sample live metrics (utilization %, VRAM used).

**When to use:** Station startup (static info) and every heartbeat (live metrics).

**Why NVML:** It is the same C library that `nvidia-smi` uses internally. The Rust wrapper dynamically loads `libnvidia-ml.so` at runtime via `libloading` -- no compile-time NVIDIA dependency. On systems without NVIDIA drivers, `Nvml::init()` returns an error that can be caught to gracefully degrade.

**Example:**
```rust
// station/src-tauri/src/gpu_detect.rs
use nvml_wrapper::Nvml;
use serde::Serialize;

#[derive(Debug, Clone, Serialize, Default)]
pub struct GpuInfo {
    pub available: bool,
    pub name: String,
    pub uuid: String,
    pub vram_total_mb: u64,
    pub cuda_compute_major: i32,
    pub cuda_compute_minor: i32,
    pub driver_version: String,
    pub cuda_driver_version: String,
}

#[derive(Debug, Clone, Serialize, Default)]
pub struct GpuLiveStats {
    pub vram_used_mb: u64,
    pub vram_free_mb: u64,
    pub utilization_gpu_pct: u32,
    pub utilization_mem_pct: u32,
    pub temperature_c: u32,
    pub power_usage_mw: u32,
}

/// Detect NVIDIA GPU at startup. Returns None if no GPU found.
pub fn detect_gpu() -> Option<GpuInfo> {
    let nvml = Nvml::init().ok()?;
    let device_count = nvml.device_count().ok()?;
    if device_count == 0 {
        return None;
    }
    let device = nvml.device_by_index(0).ok()?;
    let mem = device.memory_info().ok()?;
    let cc = device.cuda_compute_capability().ok()?;
    let driver = nvml.sys_driver_version().unwrap_or_default();
    let cuda_ver = nvml.sys_cuda_driver_version().unwrap_or(0);

    Some(GpuInfo {
        available: true,
        name: device.name().unwrap_or_default(),
        uuid: device.uuid().unwrap_or_default(),
        vram_total_mb: mem.total / (1024 * 1024),
        cuda_compute_major: cc.major,
        cuda_compute_minor: cc.minor,
        driver_version: driver,
        cuda_driver_version: format!("{}.{}", cuda_ver / 1000, (cuda_ver % 1000) / 10),
    })
}

/// Sample live GPU stats. Call from heartbeat loop.
pub fn sample_live_stats() -> Option<GpuLiveStats> {
    let nvml = Nvml::init().ok()?;
    let device = nvml.device_by_index(0).ok()?;
    let mem = device.memory_info().ok()?;
    let util = device.utilization_rates().ok()?;
    let temp = device.temperature(nvml_wrapper::enum_wrappers::device::TemperatureSensor::Gpu).unwrap_or(0);
    let power = device.power_usage().unwrap_or(0);

    Some(GpuLiveStats {
        vram_used_mb: mem.used / (1024 * 1024),
        vram_free_mb: mem.free / (1024 * 1024),
        utilization_gpu_pct: util.gpu,
        utilization_mem_pct: util.memory,
        temperature_c: temp,
        power_usage_mw: power,
    })
}
```

### Pattern 2: Heartbeat GPU Data (Tiered Frequency)

**What:** Include GPU static info on first heartbeat after startup, then only live stats on subsequent heartbeats. The API stores static info in `station.gpu_info` (persisted) and live stats in the heartbeat payload (ephemeral).

**When to use:** Every heartbeat (5-second interval, already configured).

**Example heartbeat payload evolution:**
```json
// First heartbeat after startup (or when GPU state changes)
{
    "status": "active",
    "gpu_status": {
        "static": {
            "name": "NVIDIA RTX 4090",
            "uuid": "GPU-abc123...",
            "vram_total_mb": 24576,
            "cuda_compute": "8.9",
            "driver_version": "550.127.05",
            "cuda_version": "12.4"
        },
        "live": {
            "vram_used_mb": 512,
            "vram_free_mb": 24064,
            "utilization_gpu_pct": 0,
            "utilization_mem_pct": 2,
            "temperature_c": 38,
            "power_mw": 15000
        }
    }
}

// Subsequent heartbeats (live stats only)
{
    "status": "active",
    "gpu_status": {
        "live": {
            "vram_used_mb": 8192,
            "vram_free_mb": 16384,
            "utilization_gpu_pct": 75,
            "utilization_mem_pct": 33,
            "temperature_c": 72,
            "power_mw": 250000
        }
    }
}
```

### Pattern 3: Model Schema Extension

**What:** Expand the existing `Model` DB model to support both MinIO and HuggingFace sources with rich metadata.

**Current columns:** id, name, version, checkpoint_path, model_type, config, min_vram_mb, created_by, created_at, updated_at.

**New columns:**
```python
# In api/models/task.py (Model class)
description: Mapped[str | None] = mapped_column(Text, nullable=True)
checkpoint_source: Mapped[str] = mapped_column(
    String(20), nullable=False, default="minio"
)  # "minio" or "huggingface"
hf_repo_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
hf_revision: Mapped[str | None] = mapped_column(String(255), nullable=True)
checkpoint_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
checkpoint_size_bytes: Mapped[int | None] = mapped_column(sa.BigInteger, nullable=True)
tags: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
input_shape: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
output_shape: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
is_active: Mapped[bool] = mapped_column(Boolean, server_default="true", nullable=False)
```

### Pattern 4: MinIO Checkpoint Download (Reuse s3_pusher Pattern)

**What:** Download model checkpoint files from MinIO to a local cache directory, with per-chunk progress events emitted to the Tauri frontend.

**When to use:** When `checkpoint_source == "minio"` and the model is not already cached locally.

**Why reuse s3_pusher pattern:** The s3_pusher.rs already demonstrates the exact pattern needed -- S3 client creation, streaming downloads, progress events via `app_handle.emit()`, and SHA-256 verification. The download is the reverse operation.

**Example download flow:**
```rust
// Download model checkpoint from MinIO
async fn download_from_minio(
    client: &aws_sdk_s3::Client,
    bucket: &str,
    key: &str,
    local_path: &Path,
    app_handle: &tauri::AppHandle,
    model_id: &str,
    expected_size: u64,
) -> Result<(), DownloadError> {
    let resp = client.get_object()
        .bucket(bucket)
        .key(key)
        .send()
        .await?;

    let content_length = resp.content_length().unwrap_or(0) as u64;
    let mut body = resp.body;
    let mut file = tokio::fs::File::create(local_path).await?;
    let mut downloaded: u64 = 0;

    while let Some(chunk) = body.try_next().await? {
        file.write_all(&chunk).await?;
        downloaded += chunk.len() as u64;

        // Emit progress every ~1MB
        let _ = app_handle.emit("model:download-progress", &DownloadProgress {
            model_id: model_id.to_string(),
            downloaded_bytes: downloaded,
            total_bytes: content_length,
        });
    }
    Ok(())
}
```

### Pattern 5: HuggingFace Hub Download (Python Subprocess)

**What:** Download model checkpoints from HuggingFace Hub using the `huggingface-cli` command-line tool, parsing stdout for progress. Run as a Tauri-managed child process that can be cancelled.

**When to use:** When `checkpoint_source == "huggingface"`.

**Why subprocess, not pure Rust:** The HF Hub ecosystem (LFS pointer resolution, Xet storage, content-addressable caching, ETag-based dedup) is deeply Python. Reimplementing in Rust would be fragile and unmaintainable. The CLI tool provides progress output that can be parsed.

**Example:**
```rust
// Shell out to huggingface-cli for download
use std::process::Stdio;
use tokio::process::Command;
use tokio::io::{AsyncBufReadExt, BufReader};

async fn download_from_hf(
    repo_id: &str,
    revision: Option<&str>,
    local_dir: &Path,
    app_handle: &tauri::AppHandle,
    model_id: &str,
    cancel: CancellationToken,
) -> Result<PathBuf, DownloadError> {
    let mut cmd = Command::new("huggingface-cli");
    cmd.arg("download")
       .arg(repo_id)
       .arg("--local-dir").arg(local_dir);

    if let Some(rev) = revision {
        cmd.arg("--revision").arg(rev);
    }

    cmd.stdout(Stdio::piped())
       .stderr(Stdio::piped());

    let mut child = cmd.spawn()?;

    // Parse stderr for progress (tqdm outputs to stderr)
    let stderr = child.stderr.take().unwrap();
    let reader = BufReader::new(stderr);
    let mut lines = reader.lines();

    tokio::select! {
        _ = cancel.cancelled() => {
            child.kill().await.ok();
            // Clean up partial download
            tokio::fs::remove_dir_all(local_dir).await.ok();
            Err(DownloadError::Cancelled)
        }
        result = child.wait() => {
            let status = result?;
            if !status.success() {
                return Err(DownloadError::ProcessFailed(status.code()));
            }
            Ok(local_dir.to_path_buf())
        }
    }
}
```

### Pattern 6: VRAM Gating in API

**What:** The API enforces GPU requirements at two points: (a) task assignment (reject `model_eval` task assignment if station lacks sufficient VRAM) and (b) model listing for a station (filter out models the station cannot run).

**Example:**
```python
# In api/routers/collections.py or task assignment service
async def validate_station_gpu_for_model(
    station: Station,
    model: Model,
) -> None:
    """Raise HTTPException if station can't run the model."""
    if model.min_vram_mb is None:
        return  # No VRAM requirement specified

    gpu_info = station.gpu_info or {}
    if not gpu_info.get("available", False):
        raise HTTPException(
            status_code=422,
            detail=f"Station '{station.name}' has no GPU. Model '{model.name}' requires a GPU with {model.min_vram_mb}MB VRAM."
        )

    station_vram = gpu_info.get("vram_total_mb", 0)
    if station_vram < model.min_vram_mb:
        raise HTTPException(
            status_code=422,
            detail=f"Station '{station.name}' has {station_vram}MB VRAM. Model '{model.name}' requires {model.min_vram_mb}MB. Assign to a station with sufficient GPU."
        )

# New endpoint: GET /api/v1/models?station_id=X (filtered by station VRAM)
@router.get("/for-station/{station_id}", response_model=list[ModelResponse])
async def list_models_for_station(
    station_id: str,
    db: AsyncSession = Depends(get_db),
):
    station = await get_station_or_404(db, station_id)
    all_models = (await db.execute(select(Model).where(Model.is_active == True))).scalars().all()

    station_vram = (station.gpu_info or {}).get("vram_total_mb", 0)
    return [m for m in all_models if m.min_vram_mb is None or m.min_vram_mb <= station_vram]
```

### Anti-Patterns to Avoid

- **Running HF Hub downloads in Rust:** The HuggingFace ecosystem is deeply Python. Attempting to reimplement `snapshot_download` logic in Rust (LFS resolution, ETag caching, Xet storage) will create a maintenance burden and miss upstream improvements.

- **Pre-fetching checkpoints to all stations:** The decision is on-demand download. Pre-fetching wastes bandwidth and storage on stations that may never run eval.

- **Storing GPU info only in heartbeat events:** GPU static info (name, VRAM, UUID) must be persisted in `station.gpu_info` column for the API to enforce VRAM gating even when the station is offline. Heartbeat events are ephemeral.

- **Using `nvidia-smi` output parsing:** nvidia-smi output format varies between driver versions and locales. NVML provides a stable programmatic API.

- **Storing checkpoints in the MinIO dataset bucket:** Model checkpoints should use a separate bucket prefix (`models/`) from episode data to avoid namespace collisions and enable separate access controls.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| NVIDIA GPU detection | Parse `nvidia-smi` stdout | `nvml-wrapper` crate (Rust) | Stable API, no output parsing, handles no-GPU gracefully, live utilization stats |
| HuggingFace model download | HTTP GET + manual LFS resolution | `huggingface-cli download` subprocess | HF handles LFS, CDN, caching, dedup, ETag, Xet -- reimplementing is error-prone |
| MinIO download with progress | Custom HTTP streaming | `aws-sdk-s3::Client::get_object()` with streaming body | Already have the S3 client configured in s3_pusher.rs |
| SHA-256 file hashing | Custom implementation | `sha2` crate (already in Cargo.toml) | Already used in s3_pusher.rs for upload manifest hashing |
| Model cache path management | Ad-hoc path construction | Structured cache dir: `{app_data}/model_cache/{model_id}/{version}/` | Consistent, easy to enumerate, easy to delete |
| Progress event emission | Custom WebSocket protocol | `app_handle.emit("model:download-progress", payload)` (Tauri events) | Already the established pattern for upload:progress events |

## Common Pitfalls

### Pitfall 1: NVML Init Failure on No-GPU Systems

**What goes wrong:** `Nvml::init()` panics or causes an unrecoverable error on stations without NVIDIA drivers, breaking the entire app.
**Why it happens:** The `nvml-wrapper` dynamically loads `libnvidia-ml.so`. If the driver isn't installed, the library doesn't exist.
**How to avoid:** `Nvml::init()` returns `Result<Nvml, NvmlError>`. Always use `.ok()` or `.is_err()` and set `GpuInfo.available = false`. The station app must boot normally without GPU.
**Warning signs:** App crashes on non-GPU development machines or CI.

### Pitfall 2: NVML Handle Lifetime and Thread Safety

**What goes wrong:** Calling NVML from multiple threads causes segfaults or stale data.
**Why it happens:** The NVML library is thread-safe for queries but the Rust wrapper's `Nvml` struct lifetime is tied to the init handle. Creating multiple `Nvml::init()` calls is expensive.
**How to avoid:** Call `Nvml::init()` once at startup, store as `Option<Nvml>` in AppState (or a lazy_static). For live stats in the heartbeat loop, create a short-lived `Nvml` per call (it is cheap enough at 5-second intervals). Alternatively, sample GPU stats in a dedicated function called from the heartbeat task.
**Warning signs:** High CPU from repeated NVML init; or crashes from concurrent access.

### Pitfall 3: HuggingFace Download Partial Cleanup

**What goes wrong:** Cancelling a HuggingFace download leaves partial files in the cache directory, and subsequent download attempts think the model is already cached.
**Why it happens:** `snapshot_download` uses an internal cache with metadata files. A killed process may leave these in an inconsistent state.
**How to avoid:** Use `--local-dir` (not the default HF cache) so we control the directory completely. On cancellation, `rm -rf` the entire local dir. On next attempt, the directory won't exist, so download starts fresh. The `.cache/huggingface/` metadata dir inside `local_dir` is the key -- removing the whole dir removes it.
**Warning signs:** "File already cached" messages when the model files are actually corrupt.

### Pitfall 4: Model Checkpoint Size Exceeds Available Disk

**What goes wrong:** A 10GB model download fills the disk, causing the OS to become unresponsive.
**Why it happens:** Model checkpoints are large (SmolVLA ~1-2GB, OpenPI ~4-8GB, larger models 10-30GB).
**How to avoid:** Before starting download, check available disk space using `sysinfo` (already in Cargo.toml). Compare against `model.checkpoint_size_bytes`. Require at least 2x the checkpoint size (download temp + final). Show warning in UI: "This model requires 8GB, you have 12GB free."
**Warning signs:** Disk full errors mid-download; OS becomes sluggish.

### Pitfall 5: Heartbeat GPU Info Before GPU Detection Completes

**What goes wrong:** First few heartbeats send `gpu_status: null` before GPU detection runs, and the API clears `gpu_info` in the DB.
**Why it happens:** Heartbeat starts immediately on app launch. GPU detection may take 100-500ms.
**How to avoid:** Run GPU detection synchronously during Tauri `setup()` before starting the heartbeat loop. Store the static `GpuInfo` in AppState immediately. The heartbeat loop reads from AppState.
**Warning signs:** Station appears without GPU in the dashboard for a few seconds after boot.

### Pitfall 6: Model Type Enum Extensibility

**What goes wrong:** Adding a new model type requires a database migration to alter the PostgreSQL ENUM.
**Why it happens:** `model_type` is defined as a Postgres ENUM in the initial migration.
**How to avoid:** The existing codebase already uses `create_constraint=False` on the SQLAlchemy Enum, which means PostgreSQL doesn't enforce the enum values. New values can be added with `ALTER TYPE model_type ADD VALUE 'new_type'`. This is a simple migration but needs awareness.
**Warning signs:** Inserting a new model type fails with "invalid input value for enum model_type".

### Pitfall 7: MinIO Bucket Prefix Collision

**What goes wrong:** Model checkpoints uploaded to MinIO collide with episode data paths.
**Why it happens:** Both use the same bucket. If `checkpoint_path` is just `"smolvla-v1/"`, it could conflict with a dataset named "smolvla-v1".
**How to avoid:** Use a dedicated prefix: `models/{model_id}/` for checkpoints. The `checkpoint_path` field should store the full S3 key prefix (e.g., `models/abc123-uuid/smolvla-v1.2/`).
**Warning signs:** Model files appearing in dataset listings; dataset files being mistaken for model files.

## Code Examples

### GPU Detection Module (Rust)

```rust
// station/src-tauri/src/gpu_detect.rs
// Source: nvml-wrapper docs (https://docs.rs/nvml-wrapper)

use nvml_wrapper::Nvml;
use serde::Serialize;

#[derive(Debug, Clone, Serialize, Default)]
pub struct GpuStaticInfo {
    pub available: bool,
    pub name: String,
    pub uuid: String,
    pub vram_total_mb: u64,
    pub cuda_compute_major: i32,
    pub cuda_compute_minor: i32,
    pub driver_version: String,
    pub cuda_version: String,
}

#[derive(Debug, Clone, Serialize, Default)]
pub struct GpuLiveStats {
    pub vram_used_mb: u64,
    pub vram_free_mb: u64,
    pub utilization_gpu_pct: u32,
    pub utilization_mem_pct: u32,
    pub temperature_c: u32,
}

/// Detect GPU at startup. Safe to call on no-GPU systems.
pub fn detect_gpu() -> GpuStaticInfo {
    match try_detect_gpu() {
        Some(info) => info,
        None => GpuStaticInfo::default(), // available = false
    }
}

fn try_detect_gpu() -> Option<GpuStaticInfo> {
    let nvml = Nvml::init().ok()?;
    let count = nvml.device_count().ok()?;
    if count == 0 { return None; }

    let dev = nvml.device_by_index(0).ok()?;
    let mem = dev.memory_info().ok()?;
    let cc = dev.cuda_compute_capability().ok()?;
    let driver = nvml.sys_driver_version().unwrap_or_default();
    let cuda_raw = nvml.sys_cuda_driver_version().unwrap_or(0);

    Some(GpuStaticInfo {
        available: true,
        name: dev.name().unwrap_or_default(),
        uuid: dev.uuid().unwrap_or_default(),
        vram_total_mb: mem.total / (1024 * 1024),
        cuda_compute_major: cc.major,
        cuda_compute_minor: cc.minor,
        driver_version: driver,
        cuda_version: format!("{}.{}", cuda_raw / 1000, (cuda_raw % 1000) / 10),
    })
}

/// Sample live GPU metrics. Returns None if GPU unavailable.
pub fn get_live_stats() -> Option<GpuLiveStats> {
    let nvml = Nvml::init().ok()?;
    let dev = nvml.device_by_index(0).ok()?;
    let mem = dev.memory_info().ok()?;
    let util = dev.utilization_rates().ok()?;
    let temp = dev.temperature(
        nvml_wrapper::enum_wrappers::device::TemperatureSensor::Gpu
    ).unwrap_or(0);

    Some(GpuLiveStats {
        vram_used_mb: mem.used / (1024 * 1024),
        vram_free_mb: mem.free / (1024 * 1024),
        utilization_gpu_pct: util.gpu,
        utilization_mem_pct: util.memory,
        temperature_c: temp,
    })
}
```

### Heartbeat GPU Integration

```rust
// Modified build_payload in heartbeat.rs
async fn build_payload(state: &Arc<AppState>) -> HeartbeatPayload {
    // ... existing recording/teleop/upload_queue code ...

    // GPU: static info on first heartbeat, live stats always
    let gpu_status = {
        let gpu_static = state.gpu_info.lock().clone();
        if gpu_static.available {
            let live = gpu_detect::get_live_stats();
            let mut payload = serde_json::json!({});

            // Include static info if this is the first heartbeat
            // or if it hasn't been sent yet
            if !state.gpu_static_sent.load(Ordering::Relaxed) {
                payload["static"] = serde_json::to_value(&gpu_static).unwrap_or_default();
                state.gpu_static_sent.store(true, Ordering::Relaxed);
            }

            if let Some(stats) = live {
                payload["live"] = serde_json::to_value(&stats).unwrap_or_default();
            }
            Some(payload)
        } else {
            None
        }
    };

    HeartbeatPayload {
        status: station_status.to_string(),
        teleop_status: None,
        recording_status: Some(recording_state),
        disk_usage: None,
        upload_queue: Some(upload_queue),
        gpu_status,
    }
}
```

### API Heartbeat Handler Update

```python
# Modified process_heartbeat in api/services/station_service.py
async def process_heartbeat(
    db: AsyncSession,
    station: Station,
    payload: dict,
) -> StationEvent:
    now = datetime.now(timezone.utc)
    station.last_heartbeat = now
    station.status = payload.get("status", "active")

    # Persist GPU static info if present
    gpu_status = payload.get("gpu_status")
    if gpu_status and "static" in gpu_status:
        station.gpu_info = gpu_status["static"]

    event = StationEvent(
        station_id=station.id,
        event_type="heartbeat",
        payload=payload,
    )
    db.add(event)
    await db.commit()
    await db.refresh(station)
    return event
```

### Model Cache Directory Structure

```
{app_data_dir}/model_cache/
├── {model_id}/
│   ├── {version}/
│   │   ├── checkpoint/           # actual model files
│   │   │   ├── model.safetensors
│   │   │   ├── config.json
│   │   │   └── tokenizer.json
│   │   ├── manifest.json         # {sha256, size, source, downloaded_at}
│   │   └── .complete             # marker file: download finished + verified
│   └── ...
└── cache_index.json              # {model_id: {version: {path, size, last_used}}}
```

### Download Progress Event

```rust
// Tauri event for download progress (emitted to station frontend)
#[derive(Clone, Serialize)]
pub struct DownloadProgress {
    pub model_id: String,
    pub model_name: String,
    pub model_version: String,
    pub downloaded_bytes: u64,
    pub total_bytes: u64,
    pub status: String,  // "downloading", "verifying", "complete", "failed", "cancelled"
    pub error_message: Option<String>,
}
```

### Webapp Model Type

```typescript
// webapp/src/lib/types.ts
export type ModelType = "openpi" | "xvla" | "smolvla";
export type CheckpointSource = "minio" | "huggingface";

export interface Model {
  id: string;
  name: string;
  version: string | null;
  description: string | null;
  model_type: ModelType;
  checkpoint_source: CheckpointSource;
  checkpoint_path: string | null;  // MinIO key prefix
  hf_repo_id: string | null;       // HuggingFace repo
  hf_revision: string | null;
  checkpoint_sha256: string | null;
  checkpoint_size_bytes: number | null;
  min_vram_mb: number | null;
  tags: string[] | null;
  input_shape: Record<string, unknown> | null;
  output_shape: Record<string, unknown> | null;
  config: Record<string, unknown> | null;
  is_active: boolean;
  created_by: string | null;
  created_at: string;
}
```

## Discretion Recommendations

### Cache Management: Manual Cleanup with Size Tracking

**Recommendation:** Keep all downloaded models (no automatic eviction). Show total cache size in station settings. Provide a "Clear Cache" button per model and a "Clear All" button. Rationale: model checkpoints are expensive to download (multi-GB, potentially slow network). Automatic eviction risks deleting a model right before an eval session. Manual cleanup gives operators control.

```
Station Settings > Model Cache
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
SmolVLA v1.2     2.1 GB    [Delete]
OpenPI v3.0      8.4 GB    [Delete]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Total: 10.5 GB              [Clear All]
```

### GPU Capability Tiering: Simple min_vram Comparison

**Recommendation:** Use `Model.min_vram_mb` directly, not named tiers. The CONTEXT.md decision says "simple min_vram" is Claude's discretion. Direct comparison is clearest:
- `station.gpu_info.vram_total_mb >= model.min_vram_mb` --> compatible
- No tiers table, no tier names, no mapping layer. Each model specifies its own VRAM requirement.
- If a model doesn't specify `min_vram_mb`, it is assumed compatible with any GPU.

### Live Stats Refresh Interval: 2 seconds

**Recommendation:** When the station info panel is open, poll GPU live stats every 2 seconds via a Tauri command. This is fast enough for real-time feel without overwhelming the GPU query API. NVML queries take <1ms so this is negligible overhead.

### Heartbeat GPU Data Frequency: Every Heartbeat (5s)

**Recommendation:** Include GPU live stats in every heartbeat. The data is tiny (~100 bytes JSON). Static info sent once (on first heartbeat or after reconnect). Live stats (VRAM used, utilization %) every 5s. This matches the heartbeat interval already in place.

### Download Progress Granularity: Every 1MB or 1 second

**Recommendation:** Emit a download progress event every 1MB of data received OR every 1 second, whichever comes first. For a 4.7GB model at 100MB/s, this produces ~47 events total (reasonable). For slow connections (10MB/s), the 1-second fallback ensures the UI stays responsive.

### Checksum Algorithm: SHA-256

**Recommendation:** Use SHA-256 for integrity verification. Rationale:
- Already used throughout the codebase (`sha2` crate in s3_pusher.rs for upload manifests)
- Industry standard for file integrity verification
- HuggingFace Hub uses SHA-256 internally for content-addressed storage
- MinIO supports `Content-MD5` but SHA-256 is more robust
- Store in `Model.checkpoint_sha256` column

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| Parse `nvidia-smi` stdout for GPU info | NVML C library bindings (via nvml-wrapper) | Always (NVML predates nvidia-smi) | Stable API, no parsing, live metrics |
| `hf_transfer` for fast HF downloads | `hf_xet` (Xet storage, chunk-based dedup) | huggingface_hub 0.32+ (2025) | Faster downloads, automatic with latest pip install |
| `pynvml` (community wrapper) | `nvidia-ml-py` (official NVIDIA package) | 2025 (pynvml deprecated) | Official support, NVML 13.590+ functions |
| MD5 checksums for file integrity | SHA-256 | Industry-wide shift | Collision-resistant, standard in ML artifact management |

**Deprecated/outdated:**
- `pynvml` PyPI package: deprecated, now depends on official `nvidia-ml-py`
- `hf_transfer`: deprecated in favor of `hf_xet` (included with huggingface_hub >= 0.32)
- `py3nvml`: unmaintained third-party wrapper

## Open Questions

1. **HuggingFace Hub authentication for private models**
   - What we know: Public HF repos need no token. Private repos need an HF token.
   - What's unclear: Where to store the HF token on the station. Environment variable? Station settings? API-provisioned?
   - Recommendation: For Phase 14, support only public HF repos (which covers SmolVLA). Store HF token as an optional environment variable (`HF_TOKEN`). Add UI-based token management in a later phase if needed.

2. **Multi-file model checkpoints**
   - What we know: Some models have a single `.safetensors` file. Others have sharded weights (`model-00001-of-00003.safetensors`), tokenizer files, config files, etc.
   - What's unclear: For MinIO source, does `checkpoint_path` point to a single file or a directory prefix?
   - Recommendation: For MinIO, `checkpoint_path` is a prefix (directory). Download all files under that prefix. For HuggingFace, `snapshot_download` handles this automatically.

3. **Model checkpoint size at registration time**
   - What we know: The manager enters model metadata. `checkpoint_size_bytes` is useful for progress bars and disk space checks.
   - What's unclear: How does the manager know the checkpoint size? They'd have to check MinIO or HF Hub manually.
   - Recommendation: For MinIO, auto-detect size by listing objects under the prefix (HEAD requests). For HuggingFace, provide a "Check Size" button that calls the HF API to get total repo size. Store in `checkpoint_size_bytes`.

4. **GPU loss detection granularity**
   - What we know: Decision says "show warning, block new eval trials, don't interrupt teleop" on GPU loss.
   - What's unclear: How often to check for GPU availability. Every heartbeat (5s)? Only when entering eval mode?
   - Recommendation: Check on every heartbeat (the NVML call is cheap). If `Nvml::init()` or `device_by_index(0)` fails when it previously succeeded, emit a `gpu:lost` Tauri event and set a `gpu_available` flag to false in AppState. The UI reacts to this event.

## Sources

### Primary (HIGH confidence)
- Codebase analysis: `station/src-tauri/src/heartbeat.rs` -- existing heartbeat pattern with `gpu_status: None` field
- Codebase analysis: `station/src-tauri/src/s3_pusher.rs` -- S3 client creation, progress events, SHA-256 hashing
- Codebase analysis: `api/models/task.py` -- existing Model table with core fields
- Codebase analysis: `api/schemas/station.py` -- HeartbeatPayload with `gpu_status` field
- Codebase analysis: `api/models/station.py` -- Station with `gpu_info` JSONB column
- Codebase analysis: `webapp/src/pages/station-detail.tsx` -- existing GPU info rendering
- [nvml-wrapper crate docs](https://docs.rs/nvml-wrapper) -- Nvml::init(), Device methods, MemoryInfo struct
- [HuggingFace Hub download docs](https://huggingface.co/docs/huggingface_hub/guides/download) -- hf_hub_download, snapshot_download API reference

### Secondary (MEDIUM confidence)
- [nvml-wrapper GitHub](https://github.com/rust-nvml/nvml-wrapper) -- v0.11, supports NVML v12, MSRV 1.60
- [HuggingFace Hub file_download reference](https://huggingface.co/docs/huggingface_hub/en/package_reference/file_download) -- tqdm_class, local_dir, dry_run parameters
- [nvidia-ml-py PyPI](https://pypi.org/project/nvidia-ml-py/) -- official NVIDIA Python NVML bindings (v13+)
- `.planning/research/ARCHITECTURE.md` -- GPU info in heartbeat design, VLA node architecture
- `.planning/research/PITFALLS.md` -- CUDA OOM prevention, GPU tiering, model VRAM requirements

### Tertiary (LOW confidence)
- [Nightfall AI Model Integrity Guide](https://www.nightfall.ai/ai-security-101/model-integrity-verification) -- SHA-256 checksum verification best practices

## Metadata

**Confidence breakdown:**
- GPU detection (nvml-wrapper): HIGH -- verified API via official docs, crate is actively maintained, dynamic loading handles no-GPU gracefully
- Model schema extension: HIGH -- direct codebase analysis, additive migration on existing table
- MinIO download: HIGH -- reuses existing s3_pusher pattern (already proven in production)
- HuggingFace download: MEDIUM -- subprocess approach is pragmatic but relies on CLI output parsing for progress; alternative is to accept no granular progress for HF downloads
- VRAM gating: HIGH -- simple numeric comparison, existing `gpu_info` and `min_vram_mb` columns
- Webapp Models page: HIGH -- follows existing page patterns (Tasks, Stations, etc.)
- Cache management: MEDIUM -- manual cleanup is simplest but untested at scale

**Research date:** 2026-02-14
**Valid until:** 2026-03-15 (stable -- GPU detection and model download patterns don't change frequently)
