# Fast Recording Finalization — Implementation Plan

## Problem Statement

Recording finalization for 8-10 minute episodes takes 60-120 seconds. Operators must wait idle after each recording before they can start the next one. This needs to drop to <5 seconds.

## Root Cause

All video encoding is deferred to after recording stops. For a 10-minute episode with 3 cameras at 30fps:

1. **54,000 JPEG frames** decoded in pure Rust (`image` crate, 2-5ms each)
2. **54,000 RGB→BGR pixel-by-pixel conversions** (0.5-1ms each)
3. **~48 GB of raw BGR24 data** piped through stdin to ffmpeg
4. ffmpeg re-encodes everything from scratch with libx264

This is O(episode_duration) — longer episodes = proportionally longer finalization.

## Current Architecture

```
RECORDING:
  Camera JPEG → crossbeam channel → background thread → temp .bin chunk files (every 300 frames)

FINALIZATION (the bottleneck):
  Per camera (3x parallel, scoped threads):
    Read chunk files from disk
    → Decode each JPEG (image crate) → RGB → BGR pixel loop
    → Pipe 921KB raw BGR per frame to ffmpeg stdin
    → ffmpeg: BGR→YUV→libx264 ultrafast→MP4
  Then: write parquet, update metadata JSONs
```

**Files involved:**
- `dora/operators/rust/teleop_recorder/src/encoder.rs` — ffmpeg subprocess + JPEG decode
- `dora/operators/rust/teleop_recorder/src/video_writer.rs` — chunk buffering + background thread
- `dora/operators/rust/teleop_recorder/src/lib.rs` — finalization orchestration
- `dora/operators/rust/teleop_recorder/src/parquet_writer.rs` — parquet output
- `dora/operators/rust/teleop_recorder/src/dataset.rs` — metadata JSON/JSONL

---

## Phase 1: Quick Wins (encoder.rs only)

**Goal: Cut finalization time by 50-70%.** Minimal code changes, no architectural change.

### 1a. Pipe JPEG directly to ffmpeg (eliminate Rust-side decode)

**Current:** Read chunk → decode JPEG in Rust → RGB→BGR → pipe raw BGR24 to ffmpeg
**Proposed:** Read chunk → pipe JPEG bytes directly to ffmpeg (`-f mjpeg`)

This eliminates:
- `decode_jpeg()` — 2-5ms per frame, 54,000 calls total
- RGB→BGR pixel loop — 0.5-1ms per frame
- Piping 921KB raw BGR per frame (vs ~30-50KB JPEG)

**Changes to `encoder.rs`:**

1. Change ffmpeg input format from `-f rawvideo -pix_fmt bgr24 -s WxH` to `-f mjpeg`
2. In the frame loop, write JPEG bytes directly instead of decoded BGR
3. For raw BGR frames (non-JPEG path), keep existing rawvideo behavior as fallback
4. Remove `decode_jpeg()` and `jpeg_dimensions()` from the JPEG encoding path (still needed for dimension detection on first frame only)
5. Detect dimensions from first JPEG frame using just the header (not full decode)

**New ffmpeg command:**
```
ffmpeg -y -f mjpeg -r 30 -i - \
  -c:v libx264 -preset ultrafast -crf 30 -g 2 \
  -tune zerolatency -pix_fmt yuv420p -threads 2 \
  output.mp4
```

### 1b. Update encoding parameters

**Changes to ffmpeg args in `encoder.rs`:**
- `-crf 23` → `-crf 30` (LeRobot v2.1 recommendation; no policy degradation, faster + smaller)
- Add `-g 2` (GOP size 2; required for random-access during training)
- Add `-tune zerolatency` (removes look-ahead buffer, faster startup)
- `-threads 0` → `-threads 2` (prevent CPU contention with 3 parallel cameras)

### 1c. Update dataset metadata to match

**Changes to `dataset.rs`:**
- Update `info.json` encoding metadata if CRF/GOP values are reflected there (currently only stores vcodec and pix_fmt, so no change needed)

### Expected Result

Finalization for a 10-minute episode drops from ~90s to ~30-40s. The bottleneck shifts from JPEG decode + color conversion to pure ffmpeg encoding throughput.

---

## Phase 2: Streaming Encoding (the real fix)

**Goal: Finalization drops to <2 seconds regardless of episode length.**

### Architecture Change

Instead of buffering frames to chunk files and encoding post-hoc, spawn a **long-lived ffmpeg subprocess per camera at episode start** and pipe frames during recording.

```
NEW RECORDING:
  Camera JPEG → crossbeam channel → background thread → pipe to ffmpeg stdin (real-time)
  ffmpeg writes MP4 incrementally with -movflags frag_keyframe+empty_moov

NEW FINALIZATION:
  Close ffmpeg stdin pipes (parallel, per camera)  → <1s
  Wait for ffmpeg processes to exit                → <1s
  Write parquet file                               → <0.5s
  Update metadata JSONs                            → <0.2s
  TOTAL: <2s
```

### 2a. Refactor `BufferedVideoWriter` (`video_writer.rs`)

**Remove:**
- `flush_chunk()` — no more chunk files
- `read_chunk()` in encoder.rs — no more chunk reading
- `chunk_paths: Arc<Mutex<Vec<PathBuf>>>` — no more chunk tracking
- `temp_dir: Arc<TempDir>` — no more temp directory
- `CHUNK_SIZE`, `BUFFER_FRAMES` constants — no more chunking

**Add:**
- `ffmpeg_process: Option<Child>` — long-lived ffmpeg subprocess
- `ffmpeg_stdin: Option<ChildStdin>` — pipe for writing frames
- Spawn ffmpeg at `new()` time with output path known upfront

**Modify `writer_loop()`:**
- Instead of accumulating frames and flushing to chunk files, receive frames from channel and write JPEG bytes directly to ffmpeg stdin
- Keep the crossbeam channel as a small buffer (64 frames) for backpressure smoothing between dora thread and pipe-writing thread
- The background thread now does: `recv frame → write to ffmpeg stdin`

**Modify `finalize()`:**
- Signal thread to stop (existing)
- Join thread (existing)
- Close ffmpeg stdin → triggers flush
- Wait for ffmpeg process exit
- Check exit status
- No more `H264Encoder::encode_chunks()` call

**Modify `new()` signature:**
- Needs `output_path: PathBuf` at creation time (currently only known at finalize time)
- This means the caller (`RecordingSession::start_episode()`) must compute the video output path upfront

### 2b. Update `RecordingSession` (`lib.rs`)

**Modify `start_episode()`:**
- Compute video output paths for each camera at episode start (not at finalize time)
- Problem: `episode_index` is not known at start_episode time — it's passed to `finalize(episode_index)`
- **Solution A:** Pass `episode_index` to `start_episode()` (requires API change in Python)
- **Solution B:** Use a temp path during recording, rename at finalize time
- **Solution A is cleaner** — the recorder_node.py already knows the episode_index at start time

**Modify `finalize()`:**
- Remove video encoding block (scoped threads + encode_chunks)
- Replace with: close all ffmpeg processes (parallel), wait for exit
- Keep: parquet writing, metadata updates (unchanged)
- The scoped thread block becomes much simpler — just closing pipes and waiting

**Modify Python API (`start_episode` signature):**
```python
# Before:
session.start_episode()
# After:
session.start_episode(episode_index)
```

### 2c. Update `recorder_node.py`

- Pass `episode_index` to `session.start_episode(episode_index)` (it already has this value)
- No other changes needed — `push_frame()`, `push_state()`, `push_action()` APIs unchanged

### 2d. ffmpeg subprocess configuration

**Per-camera ffmpeg command (spawned at episode start):**
```
ffmpeg -y -f mjpeg -r 30 -i - \
  -c:v libx264 -preset ultrafast -crf 30 -g 2 \
  -tune zerolatency -pix_fmt yuv420p -threads 2 \
  -movflags frag_keyframe+empty_moov \
  {dataset}/videos/chunk-000/observation.images.{camera}/episode_{index:06d}.mp4
```

Key flags:
- `-f mjpeg -i -`: Accept JPEG frames on stdin
- `-movflags frag_keyframe+empty_moov`: Fragmented MP4 for crash safety — file is decodable even if recording is interrupted
- `-threads 2`: Limit per-camera threads (3 cameras x 2 = 6 threads total, reasonable)

### 2e. Handle `discard()` cleanly

When an episode is discarded:
- Kill ffmpeg processes (SIGTERM)
- Delete partially-written MP4 files
- Currently `discard()` just drops the BufferedVideoWriter — need to also kill ffmpeg

### 2f. Error handling

- If ffmpeg exits unexpectedly during recording, detect via broken pipe on stdin write
- Log error, set error state, allow graceful recovery
- If ffmpeg is not available, fall back to chunk-based approach (Phase 1)

### Expected Result

Finalization for ANY episode length (1 minute or 60 minutes) takes <2 seconds. The encoding work is amortized across the recording duration instead of concentrated at finalization.

---

## Phase 3: Hardware Encoder Detection (optional, opportunistic)

**Goal: 2-5x encoding speedup on machines with compatible GPUs.**

### 3a. Add encoder detection

At `RecordingSession::new()` or first `start_episode()`, probe available hardware encoders:

```rust
fn detect_best_encoder() -> (&'static str, Vec<String>) {
    // Returns (encoder_name, extra_ffmpeg_args)

    // Try VAAPI (Intel/AMD iGPU, most common on Linux stations)
    if probe_encoder("h264_vaapi") {
        return ("h264_vaapi", vec![
            "-vaapi_device", "/dev/dri/renderD128",
            "-vf", "format=nv12,hwupload",
        ]);
    }

    // Try NVENC (NVIDIA GPU)
    if probe_encoder("h264_nvenc") {
        return ("h264_nvenc", vec!["-preset", "p1"]);
    }

    // Fallback: software encoding
    ("libx264", vec!["-preset", "ultrafast"])
}

fn probe_encoder(name: &str) -> bool {
    Command::new("ffmpeg")
        .args(["-f", "lavfi", "-i", "nullsrc=s=640x480:d=0.1",
               "-c:v", name, "-f", "null", "-"])
        .stdout(Stdio::null()).stderr(Stdio::null())
        .status().map(|s| s.success()).unwrap_or(false)
}
```

### 3b. Cache detection result

Store the detected encoder in `RecordingSession` so probing only happens once per session creation.

### 3c. Use detected encoder in ffmpeg args

Replace hardcoded `-c:v libx264 -preset ultrafast` with the detected encoder + args.

---

## Implementation Order

```
Phase 1a: JPEG piping          (encoder.rs)           ~1 hour
Phase 1b: Encoding params      (encoder.rs)           ~15 min
Phase 1c: Metadata update      (dataset.rs)           ~15 min
  → TEST: Build recorder, run test_full_stack, verify MP4s are valid
  → BENCHMARK: Compare finalization time before/after

Phase 2a: Refactor writer      (video_writer.rs)      ~2 hours
Phase 2b: Update session       (lib.rs)               ~1 hour
Phase 2c: Update Python API    (recorder_node.py)     ~30 min
Phase 2d: ffmpeg config        (video_writer.rs)      ~30 min
Phase 2e: Discard handling     (video_writer.rs)      ~30 min
Phase 2f: Error handling       (video_writer.rs)      ~30 min
  → TEST: Full recording cycle, verify MP4s, test discard, test crash recovery
  → BENCHMARK: Finalization should be <2s for any episode length

Phase 3: Hardware detection    (encoder.rs, lib.rs)   ~1 hour
  → TEST: Verify fallback works on machines without GPU
```

## Testing Strategy

### Unit Tests (cargo test --lib)
- `test_writer_creation` — verify ffmpeg spawns correctly
- `test_push_frame` — verify frames pipe to ffmpeg without error
- `test_finalize` — verify MP4 is produced and valid
- `test_discard` — verify cleanup on discard

### Integration Tests (test_full_stack.yaml)
- Run full recording with dummy cameras
- Verify all 3 MP4 files produced and playable
- Verify parquet schema matches LeRobot v2.1
- Verify metadata JSONs are correct
- Time the finalization and assert <5s

### Manual Tests
- Record a real 5-minute episode with hardware cameras
- Verify video quality is acceptable at CRF 30
- Verify finalization time with streaming encoding
- Test kill -9 during recording — verify fMP4 is partially decodable

## Risks and Mitigations

| Risk | Mitigation |
|------|-----------|
| ffmpeg subprocess dies during recording | Detect broken pipe, fall back to chunk-based |
| `-f mjpeg` rejects malformed JPEGs | Camera JPEG quality 85 is well-formed; add error frame skipping |
| CRF 30 quality too low for some users | Make CRF configurable via env var (default 30) |
| `-movflags frag_keyframe+empty_moov` incompatible with LeRobot | LeRobot reads MP4 via ffmpeg anyway; fMP4 is compatible |
| `start_episode(episode_index)` API change breaks callers | recorder_node.py already has the index; MockRecordingSession needs update |
| Hardware encoder produces different quality | CRF/bitrate settings normalized; visual diff acceptable for training |
| Thread contention from 3 parallel ffmpeg processes | `-threads 2` per camera limits total to 6 CPU threads |

## Success Criteria

- [x] Phase 1: Finalization time for 10-min episode < 40s (down from ~90s) — DONE (prior work: encode_mjpeg path + CRF 30 + GOP 2)
- [x] Phase 2: Finalization time for ANY episode length < 5s — DONE (e931b2b: streaming encoding)
- [x] All existing tests pass — 18/18 cargo test --lib
- [ ] MP4 files playable in VLC and readable by LeRobot — needs manual verification with hardware
- [x] Parquet schema unchanged (LeRobot v2.1 compatible)
- [ ] No frame drops during normal recording (3 cameras, 30fps)
- [ ] Graceful handling of ffmpeg crash during recording
