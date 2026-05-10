---
phase: 14-gpu-detection-model-delivery
plan: 03
subsystem: station
tags: [s3, minio, huggingface, model-cache, sha256, tauri, rust, download]

# Dependency graph
requires:
  - phase: 14-01
    provides: Model schema with checkpoint_source, checkpoint_path, hf_repo_id, checkpoint_sha256, checkpoint_size_bytes fields
  - phase: 14-02
    provides: GPU detection module, AppState with gpu_info, nvml-wrapper dependency
provides:
  - model_cache.rs module with MinIO S3 streaming download and HuggingFace CLI subprocess download
  - SHA-256 integrity verification post-download
  - Local cache management with .complete marker and manifest.json
  - 6 Tauri commands for download lifecycle and cache management
  - ModelResponse type in station api_client for model deserialization
  - active_download CancellationToken in AppState
affects:
  - 14-04 (webapp model download UI uses these Tauri commands)
  - 14-05 (VRAM gating + model assignment can trigger download)
  - 14-06 (station eval workflow starts by ensuring model is cached)

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "S3 streaming download with ByteStream::next() for per-MB progress events"
    - "HuggingFace CLI subprocess with cancellation via child.kill()"
    - "CancellationToken pattern for download lifecycle (create/cancel/cleanup)"
    - "Cache directory layout: model_cache/{model_id}/.complete + manifest.json"
    - "Disk space pre-check requiring 2x checkpoint size before download"

key-files:
  created:
    - station/src-tauri/src/model_cache.rs
  modified:
    - station/src-tauri/src/api_client/models.rs
    - station/src-tauri/src/state.rs
    - station/src-tauri/src/commands.rs
    - station/src-tauri/src/lib.rs

key-decisions:
  - "S3 download uses ByteStream::next() for chunk-level streaming with per-MB progress emission"
  - "HuggingFace download shells out to huggingface-cli (not library) for simplicity and OS compatibility"
  - "SHA-256 hashes the largest .safetensors or .bin file for directory checkpoints"
  - "Single active_download CancellationToken prevents concurrent downloads"
  - "Disk space check requires 2x checkpoint_size_bytes (research pitfall #4)"
  - "Cache query commands (is_model_cached, get_model_cache_status) are synchronous for instant UI response"

patterns-established:
  - "Model cache directory layout: {app_data_dir}/model_cache/{model_id}/"
  - ".complete marker file for idempotent cache detection"
  - "manifest.json metadata for cache status reporting"
  - "CancellationToken in AppState for async download lifecycle"

# Metrics
duration: 6min
completed: 2026-02-15
---

# Phase 14 Plan 03: Model Checkpoint Download & Cache Summary

**S3 streaming download with per-MB progress, HuggingFace CLI subprocess, SHA-256 verification, cache management with .complete markers, and 6 Tauri commands**

## Performance

- **Duration:** 6 min
- **Started:** 2026-02-14T23:57:32Z
- **Completed:** 2026-02-15T00:03:38Z
- **Tasks:** 2
- **Files modified:** 5

## Accomplishments
- model_cache.rs module (748 lines) with dual-source download support
- MinIO/S3 streaming download using ByteStream::next() with per-MB progress events via tokio::select! and cancellation
- HuggingFace Hub download via huggingface-cli subprocess with kill-on-cancel and tqdm progress parsing
- SHA-256 integrity verification that finds and hashes the largest .safetensors/.bin file
- Cache management with .complete marker files for idempotent detection and manifest.json for metadata
- Disk space pre-check requiring 2x checkpoint size before download (research pitfall #4)
- 6 Tauri commands registered (45 -> 51 total): download_model, cancel_model_download, is_model_cached, get_model_cache_status, clear_model_cache, clear_all_model_cache
- ModelResponse type added to station api_client for model deserialization from API
- active_download CancellationToken in AppState prevents concurrent downloads

## Task Commits

Each task was committed atomically:

1. **Task 1: Create model_cache module with MinIO + HuggingFace download** - `9096293` (feat)
2. **Task 2: Tauri commands for model download, cancel, and cache management** - `d008948` (feat)

## Files Created/Modified
- `station/src-tauri/src/model_cache.rs` - Model download + cache management module (748 lines)
- `station/src-tauri/src/api_client/models.rs` - Added ModelResponse struct with all model metadata fields
- `station/src-tauri/src/state.rs` - Added active_download CancellationToken to AppState
- `station/src-tauri/src/commands.rs` - 6 new model cache Tauri commands (129 lines added)
- `station/src-tauri/src/lib.rs` - Registered model_cache module and 6 new commands

## Decisions Made
- S3 download uses ByteStream::next() for chunk-level streaming with tokio::select! for cancellation, emitting progress every 1 MB
- HuggingFace download shells out to huggingface-cli subprocess rather than using a Rust library -- simpler, matches what users already have installed
- SHA-256 verification targets the largest .safetensors or .bin file in directory checkpoints, with fallback to largest file
- Single active_download CancellationToken pattern prevents concurrent downloads at the AppState level
- Disk space pre-check requires 2x checkpoint_size_bytes available (per research pitfall #4 about extraction space)
- Cache query commands are synchronous (no async) for instant UI response

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
- Initial implementation used `body.recv()` which doesn't exist on aws-sdk-s3 ByteStream. Fixed by using `body.next()` which returns `Option<Result<Bytes, Error>>` and works correctly with tokio::select! for cancellation.

## User Setup Required

None - all dependencies already in Cargo.toml. HuggingFace download requires `huggingface-cli` to be installed on the station (standard pip install).

## Next Phase Readiness
- Model download infrastructure complete for webapp download UI (plan 14-04)
- 6 Tauri commands ready for frontend invoke() calls
- Cache status reporting ready for station info panel
- Download progress events ready for frontend progress bar

## Self-Check: PASSED
