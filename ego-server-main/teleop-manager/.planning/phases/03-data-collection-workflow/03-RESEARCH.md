# Phase 3: Data Collection Workflow - Research

**Researched:** 2026-02-08
**Domain:** Tauri Rust backend (S3 upload, SQLite offline queue, heartbeat), React frontend (task queue UI, episode history, upload progress), FastAPI backend (existing endpoints integration)
**Confidence:** HIGH

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

#### Task queue & selection
- Task list grouped by priority (e.g., "High priority" / "Normal" sections)
- Selecting a task opens a dedicated full-screen task/recording view with setup instructions, camera preview, and controls
- Free recording allowed without a task assignment (preserves Phase 2a behavior for unassigned episodes)

#### Recording experience
- After finishing an episode, show a review screen with episode summary (duration, frames, etc.) and a discard option before advancing to next episode
- Task pre-selects cameras but operator can toggle/rearrange within the session
- Hard readiness gate when starting a task (cameras live, robot connected, task loaded) -- but individual episodes within a task don't re-check
- Episode counter shows total: "Episode 12 of 50" so operator sees progress toward task completion

#### Episode history & status
- Both task-scoped and global history: task screen shows recent episodes for that task; separate tab/view shows all episodes across all tasks
- Operators can delete episodes and re-record specific episode indices (before upload)
- Failed metadata push shown as subtle indicator ("N pending syncs" badge), not alarming notifications

#### Upload & offline behavior
- Both per-episode upload indicators in history AND a global upload summary panel visible somewhere in the app
- Offline state shown as status bar icon/badge -- visible but not disruptive to the recording workflow
- Upload queue auto-drains when connectivity returns (no operator confirmation needed)

### Claude's Discretion
- Task card information density (what info per task at a glance)
- Episode state granularity (how many states to expose vs. simplify)
- Upload bandwidth throttling strategy (whether to throttle during recording)
- Loading/empty states for task list and history views

### Deferred Ideas (OUT OF SCOPE)
None -- discussion stayed within phase scope
</user_constraints>

## Summary

Phase 3 is the most technically dense phase in the project. It spans five major domains: (1) task queue fetching and UI, (2) task-driven recording integration with IPC protocol extension, (3) episode history and metadata push to the API, (4) S3 multipart upload engine to MinIO with SHA-256 manifests, and (5) offline resilience via local SQLite queue for both API calls and upload persistence. Additionally, a background heartbeat mechanism reports station status every 5 seconds.

The project already has substantial infrastructure in place: the Tauri app has a working API client with Ed25519 signing and token refresh (`api_client/client.rs`), the IPC protocol supports recording start/stop with dataset_path and episode_index (`ipc_protocol.rs`), and the FastAPI backend has full CRUD for collections, episodes, uploads, and a batch sync endpoint (`/api/v1/sync/push`). The key new Rust-side work is: (a) a `set_task_context` IPC message, (b) the `s3_pusher.rs` module using `aws-sdk-s3`, (c) local SQLite via `tokio-rusqlite` for upload queue and offline API call persistence, and (d) a heartbeat background task. On the frontend, the main new work is task list/selection views, the episode review flow, episode history, and upload progress indicators.

The standard approach is to use `aws-sdk-s3` (v1.x, currently ~1.121.0) configured with a custom endpoint URL pointing at MinIO, `tokio-rusqlite` (wrapper around rusqlite for async Tokio compatibility) for local SQLite persistence, and `sha2` (already in Cargo.toml) for per-file SHA-256 manifest computation. The frontend adds new Zustand stores (taskStore, uploadStore) following the established pattern of separate stores per update frequency.

**Primary recommendation:** Build the S3 upload engine and SQLite offline queue as self-contained Rust modules (`s3_pusher.rs`, `offline_queue.rs`) that communicate with the rest of the app via channels and Tauri events, following the same background-task pattern already used by `ipc_client.rs`.

## Standard Stack

### Core (Rust -- new dependencies)

| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| `aws-sdk-s3` | ~1.121 | S3 multipart upload to MinIO | Official AWS SDK for Rust; MinIO-compatible via `endpoint_url()` override |
| `aws-config` | ~1.x | AWS SDK configuration | Required companion crate for aws-sdk-s3 credential/region config |
| `aws-smithy-types` | ~1.x | ByteStream for upload parts | Required for `ByteStream::read_from()` file streaming |
| `tokio-rusqlite` | ~0.6 | Async SQLite for upload queue + offline sync | Wraps rusqlite for tokio; runs SQLite on dedicated thread to avoid blocking |

### Core (Rust -- already in Cargo.toml)

| Library | Version | Purpose | Already Present |
|---------|---------|---------|-----------------|
| `sha2` | 0.10 | SHA-256 manifest computation | Yes -- used for AES key derivation |
| `serde` / `serde_json` | 1.x | Serialization | Yes |
| `tokio` | 1.x (full features) | Async runtime | Yes |
| `uuid` | 1.x (v4, serde) | Client-generated IDs | Yes |
| `reqwest` | 0.12 (json, rustls-tls) | HTTP client | Yes (via reqwest-middleware) |

### Core (Frontend -- already in package.json)

| Library | Version | Purpose | Already Present |
|---------|---------|---------|-----------------|
| `zustand` | 5.0.11 | State management (taskStore, uploadStore) | Yes |
| `lucide-react` | 0.563 | Icons for task cards, status indicators | Yes |
| `@tauri-apps/api` | 2.10.1 | Tauri invoke + event listening | Yes |

### Supporting

| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| `hex` | ~0.4 | Encoding SHA-256 digests as hex strings | For manifest file hashes |

### Alternatives Considered

| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| `aws-sdk-s3` | `rust-s3` (simpler crate) | rust-s3 is lighter but less maintained; aws-sdk-s3 is official, battle-tested, better MinIO compat |
| `tokio-rusqlite` | `sqlx` with SQLite | sqlx is heavier, has compile-time query checking (overkill for local queue); tokio-rusqlite is minimal and cannot conflict with other sqlite deps |
| `aws-multipart-upload` | Direct `aws-sdk-s3` calls | aws-multipart-upload is v0.1.0-rc5 (pre-release); better to use official SDK directly |

**Installation (Rust):**
```toml
# Add to station/src-tauri/Cargo.toml [dependencies]
aws-sdk-s3 = { version = "1", features = ["behavior-version-latest"] }
aws-config = { version = "1", features = ["behavior-version-latest"] }
aws-smithy-types = "1"
tokio-rusqlite = "0.6"
hex = "0.4"
```

No new frontend npm packages needed -- all UI built with existing stack.

## Architecture Patterns

### Recommended New File Structure (Rust)
```
station/src-tauri/src/
  s3_pusher.rs             # S3 multipart upload engine (background tokio task)
  offline_queue.rs          # SQLite-backed offline queue for API calls + uploads
  heartbeat.rs              # Background heartbeat task (5s interval)
  task_context.rs           # Task context types + IPC set_task_context message
  ipc_protocol.rs           # EXTEND: add SetTaskContext to OutgoingMessage
  commands.rs               # EXTEND: add task, upload, heartbeat commands
  api_client/
    client.rs               # EXTEND: add collection fetch, episode push, upload registration
    models.rs               # EXTEND: add collection/episode/upload request/response types
  state.rs                  # EXTEND: add task context, upload state, connectivity state
```

### Recommended New File Structure (Frontend)
```
station/src/
  stores/
    taskStore.ts            # Task queue state + actions
    uploadStore.ts          # Upload queue state + progress tracking
  components/
    task-list.tsx           # Task queue view (grouped by priority)
    task-card.tsx           # Individual task card in list
    task-recording-view.tsx # Full-screen task/recording view
    setup-instructions.tsx  # Task setup instructions panel
    episode-review.tsx      # Post-episode review screen
    episode-history.tsx     # Episode history list (task-scoped + global)
    upload-indicator.tsx    # Per-episode upload status badge
    upload-summary.tsx      # Global upload summary panel
    connectivity-badge.tsx  # Offline/online status badge
    pending-syncs-badge.tsx # "N pending syncs" indicator
```

### Pattern 1: Background Task with Channel Communication
**What:** The S3 pusher and heartbeat run as long-lived tokio tasks spawned during Tauri setup, communicating via mpsc channels -- identical to how `ipc_client.rs` already works.
**When to use:** Any work that must run continuously in the background (uploads, heartbeats).
**Example:**
```rust
// Spawn in lib.rs setup, same pattern as IPC client
let (upload_tx, upload_rx) = tokio::sync::mpsc::channel::<UploadCommand>(32);
tauri::async_runtime::spawn(async move {
    s3_pusher::run_upload_loop(app_handle, state_clone, upload_rx, cancel_clone).await;
});
```

### Pattern 2: SQLite Queue with WAL Mode
**What:** Local SQLite database in WAL mode for concurrent reads during uploads + writes during recording. Tables: `pending_api_calls` (offline sync queue) and `upload_queue` (upload persistence).
**When to use:** Persisting any data that must survive app restart (upload queue, pending API calls).
**Example:**
```rust
// tokio-rusqlite runs SQLite on a dedicated thread
let conn = tokio_rusqlite::Connection::open(db_path).await?;
conn.call(|conn| {
    conn.execute_batch("
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS upload_queue (
            id TEXT PRIMARY KEY,
            episode_id TEXT NOT NULL,
            local_directory TEXT NOT NULL,
            s3_bucket TEXT NOT NULL,
            s3_prefix TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            total_bytes INTEGER,
            transferred_bytes INTEGER DEFAULT 0,
            manifest TEXT,  -- JSON
            attempt_count INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            last_attempt_at TEXT
        );
        CREATE TABLE IF NOT EXISTS pending_api_calls (
            id TEXT PRIMARY KEY,
            op TEXT NOT NULL,
            idempotency_key TEXT NOT NULL UNIQUE,
            payload TEXT NOT NULL,  -- JSON
            queued_at TEXT NOT NULL,
            attempt_count INTEGER DEFAULT 0
        );
    ")?;
    Ok(())
}).await?;
```

### Pattern 3: MinIO Client Configuration
**What:** `aws-sdk-s3` client configured with custom endpoint URL and path-style addressing for MinIO compatibility.
**When to use:** All S3 operations against MinIO.
**Example:**
```rust
use aws_sdk_s3::config::{Credentials, Region, Builder};
use aws_sdk_s3::Client;

let creds = Credentials::new(
    &config.minio_access_key,
    &config.minio_secret_key,
    None, None, "static",
);

let s3_config = Builder::new()
    .endpoint_url(&config.minio_endpoint)  // e.g. "http://minio.local:9000"
    .region(Region::new("us-east-1"))      // MinIO requires a region, any value works
    .credentials_provider(creds)
    .force_path_style(true)                // Required for MinIO (no virtual-hosted buckets)
    .build();

let client = Client::from_conf(s3_config);
```

### Pattern 4: Multipart Upload with Progress Tracking
**What:** Split files into 5-10MB chunks, upload in parallel, emit Tauri events for each chunk completion.
**When to use:** Uploading episode files (parquet, video) to MinIO.
**Example:**
```rust
const CHUNK_SIZE: u64 = 10 * 1024 * 1024; // 10MB

async fn upload_file_multipart(
    client: &Client,
    bucket: &str,
    key: &str,
    local_path: &Path,
    app_handle: &AppHandle,
    episode_id: &str,
) -> Result<String, UploadError> {
    let file_size = tokio::fs::metadata(local_path).await?.len();
    let chunk_count = (file_size + CHUNK_SIZE - 1) / CHUNK_SIZE;

    let create_resp = client
        .create_multipart_upload()
        .bucket(bucket)
        .key(key)
        .send()
        .await?;

    let upload_id = create_resp.upload_id().unwrap();
    let mut completed_parts = Vec::new();

    for i in 0..chunk_count {
        let offset = i * CHUNK_SIZE;
        let length = std::cmp::min(CHUNK_SIZE, file_size - offset);

        let stream = ByteStream::read_from()
            .path(local_path)
            .offset(offset)
            .length(Length::Exact(length))
            .build()
            .await?;

        let part_number = (i as i32) + 1;
        let upload_resp = client
            .upload_part()
            .bucket(bucket)
            .key(key)
            .upload_id(upload_id)
            .body(stream)
            .part_number(part_number)
            .send()
            .await?;

        completed_parts.push(
            CompletedPart::builder()
                .e_tag(upload_resp.e_tag.unwrap_or_default())
                .part_number(part_number)
                .build(),
        );

        // Emit progress event to frontend
        let _ = app_handle.emit("upload:progress", UploadProgress {
            episode_id: episode_id.to_string(),
            bytes_transferred: offset + length,
            total_bytes: file_size,
            part: part_number as u32,
            total_parts: chunk_count as u32,
        });
    }

    let completed = CompletedMultipartUpload::builder()
        .set_parts(Some(completed_parts))
        .build();

    client
        .complete_multipart_upload()
        .bucket(bucket)
        .key(key)
        .upload_id(upload_id)
        .multipart_upload(completed)
        .send()
        .await?;

    Ok(upload_id.to_string())
}
```

### Pattern 5: IPC Protocol Extension for set_task_context
**What:** Add `SetTaskContext` variant to `OutgoingMessage` enum, matching the protocol spec.
**When to use:** When operator selects a task from the queue.
**Example:**
```rust
// Add to OutgoingMessage enum in ipc_protocol.rs
#[serde(rename = "set_task_context")]
SetTaskContext {
    v: u32,
    id: String,
    ts: i64,
    task_id: String,
    dataset_name: String,
    task_description: String,
    target_episodes: u32,
    cameras: Vec<String>,
},

// Constructor
pub fn set_task_context(
    task_id: String,
    dataset_name: String,
    task_description: String,
    target_episodes: u32,
    cameras: Vec<String>,
) -> Self {
    OutgoingMessage::SetTaskContext {
        v: 1,
        id: new_request_id(),
        ts: now_ms(),
        task_id,
        dataset_name,
        task_description,
        target_episodes,
        cameras,
    }
}
```

### Pattern 6: Zustand Store for Task Queue (Frontend)
**What:** Separate store for task data, fetched from API, drives task list and recording views.
**When to use:** All task-related state in the frontend.
**Example:**
```typescript
// stores/taskStore.ts
interface TaskStore {
  collections: Collection[];
  selectedCollection: Collection | null;
  taskDetails: Record<string, Task>; // cached by task_id
  isLoading: boolean;
  error: string | null;

  fetchCollections: () => Promise<void>;
  selectCollection: (collection: Collection) => Promise<void>;
  clearSelection: () => void;
}
```

### Pattern 7: Heartbeat Background Task
**What:** A tokio task that sends a signed heartbeat to the API every 5 seconds, including station status, version info, and upload queue depth.
**When to use:** Runs continuously while the app is active and has an API client configured.
**Example:**
```rust
async fn heartbeat_loop(
    api_client: Arc<ApiClient>,
    state: Arc<AppState>,
    cancel: CancellationToken,
) {
    let mut interval = tokio::time::interval(Duration::from_secs(5));
    loop {
        tokio::select! {
            _ = cancel.cancelled() => break,
            _ = interval.tick() => {
                let payload = build_heartbeat_payload(&state);
                if let Err(e) = api_client.send_heartbeat(&payload).await {
                    log::warn!("Heartbeat failed: {e}");
                    // Don't crash -- heartbeat is best-effort
                }
            }
        }
    }
}
```

### Anti-Patterns to Avoid
- **Blocking tokio runtime with SQLite:** Never call `rusqlite::Connection` directly in an async context. Always use `tokio-rusqlite` which runs operations on a dedicated thread.
- **Uploading during recording without throttling:** Recommendation: pause or throttle uploads while `is_recording == true` to avoid I/O contention on the station disk. Resume at full speed when recording stops.
- **Per-byte progress updates:** Emit upload progress events per-chunk (every 5-10MB), not per-byte. The frontend only needs ~10-20 updates per file, not thousands.
- **Storing MinIO credentials in frontend code:** Credentials must stay in Rust backend, never exposed to the webview.
- **Using a single Zustand store for everything:** Keep taskStore, uploadStore, doraStore, and authStore separate per the established project pattern.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| S3 multipart upload | Custom HTTP PUT with chunking | `aws-sdk-s3` CreateMultipartUpload/UploadPart/CompleteMultipartUpload | Handles retries, ETags, part numbering, Content-MD5 validation |
| SHA-256 file hashing | Manual byte reading | `sha2::Sha256` with streaming `update()` calls in 8KB chunks | Correct, efficient, already in Cargo.toml |
| Async SQLite | `rusqlite` with `spawn_blocking` | `tokio-rusqlite` crate | Purpose-built wrapper, handles the dedicated-thread pattern correctly |
| Exponential backoff | Manual sleep doubling | `tokio::time::sleep(Duration::from_secs(base * 2.pow(attempt)))` with jitter | Simple enough to inline, but must cap at max backoff and add jitter |
| MinIO endpoint config | Custom HTTP client | `aws-sdk-s3` with `.endpoint_url()` + `.force_path_style(true)` | Official SDK handles all S3 protocol quirks (auth signing, chunked encoding, etc.) |
| Offline sync queue | In-memory Vec | SQLite table persisted to disk | Must survive app restart -- in-memory is unacceptable |
| UUID generation | Sequential IDs | `uuid::Uuid::new_v4()` (already used) | Client-generated UUIDs enable offline-first idempotent operations |

**Key insight:** The upload pipeline has many edge cases (partial uploads, network interruptions, app crashes mid-upload, orphaned multipart uploads) that the S3 SDK and SQLite persistence handle inherently. Building any of this from scratch would be weeks of work for an inferior result.

## Common Pitfalls

### Pitfall 1: MinIO `force_path_style` Requirement
**What goes wrong:** S3 requests fail with DNS resolution errors or 403 Forbidden when using default virtual-hosted-style bucket addressing (e.g., `bucket.minio.local:9000`).
**Why it happens:** MinIO uses path-style addressing (`minio.local:9000/bucket/key`), not virtual-hosted-style. The AWS SDK defaults to virtual-hosted.
**How to avoid:** Always set `.force_path_style(true)` in the S3 config builder.
**Warning signs:** DNS errors referencing `bucketname.endpoint` in logs.

### Pitfall 2: SQLite WAL Mode for Concurrent Access
**What goes wrong:** `database is locked` errors when the upload loop reads the queue while a recording completion writes to it.
**Why it happens:** SQLite default journal mode only allows one writer at a time and blocks readers during writes.
**How to avoid:** Set `PRAGMA journal_mode=WAL` immediately after opening the connection. WAL allows concurrent readers and one writer.
**Warning signs:** Intermittent "database is locked" errors during simultaneous recording + uploading.

### Pitfall 3: Multipart Upload Cleanup on Failure
**What goes wrong:** Orphaned multipart uploads consume storage on MinIO indefinitely.
**Why it happens:** If the app crashes between `CreateMultipartUpload` and `CompleteMultipartUpload`, the partial upload is never cleaned up.
**How to avoid:** (a) Store the upload_id in SQLite so it can be aborted on retry, (b) Set MinIO lifecycle rule to abort incomplete multipart uploads after 7 days.
**Warning signs:** Steadily growing MinIO disk usage with no corresponding completed uploads.

### Pitfall 4: Tokio Runtime Blocking from SHA-256 Computation
**What goes wrong:** Hashing large video files (100MB+) blocks the tokio runtime, causing heartbeat and upload progress to stall.
**Why it happens:** SHA-256 is CPU-intensive; running it in an async context blocks the worker thread.
**How to avoid:** Run SHA-256 computation in `tokio::task::spawn_blocking` or in the `tokio-rusqlite` thread pool.
**Warning signs:** Heartbeat intervals becoming irregular during manifest computation.

### Pitfall 5: Upload Progress Event Flooding
**What goes wrong:** Frontend becomes sluggish during uploads due to thousands of progress events per second.
**Why it happens:** Emitting a Tauri event for every byte transferred overwhelms the webview event loop.
**How to avoid:** Emit progress events per-chunk (every 5-10MB) or at most every 500ms via a debounce.
**Warning signs:** UI frame drops during active uploads.

### Pitfall 6: Offline Queue Growing Unbounded
**What goes wrong:** If the station is offline for days, the SQLite pending_api_calls table grows very large and the first sync takes minutes.
**Why it happens:** Every heartbeat and episode metadata push gets queued.
**How to avoid:** (a) Don't queue heartbeats offline -- they are ephemeral, (b) Set a reasonable max queue size, (c) Batch drain with the existing `/api/v1/sync/push` endpoint which handles multiple operations atomically.
**Warning signs:** Station reconnect causing minutes-long sync delays.

### Pitfall 7: Accidentally Uploading During Active Recording
**What goes wrong:** Disk I/O contention between recording (writing) and uploading (reading + network) causes dropped frames.
**Why it happens:** Both operations hit the same disk, and recording is latency-sensitive.
**How to avoid:** Throttle or pause uploads during active recording. Resume when `recordingState == "idle"`. At minimum, limit upload concurrency to 1 file during recording.
**Warning signs:** Dropped frames or increased recording duration when uploads are active.

### Pitfall 8: aws-sdk-s3 Requires Specific Feature Flags
**What goes wrong:** Compilation errors or missing types.
**Why it happens:** The `behavior-version-latest` feature flag is required to use the latest API behavior version.
**How to avoid:** Always include `features = ["behavior-version-latest"]` for both `aws-sdk-s3` and `aws-config`.
**Warning signs:** Deprecation warnings or missing method errors during compilation.

## Code Examples

### SHA-256 Manifest Computation
```rust
// Source: sha2 crate docs + Rust Cookbook
use sha2::{Sha256, Digest};
use std::path::Path;

async fn compute_file_sha256(path: &Path) -> Result<String, std::io::Error> {
    let path = path.to_owned();
    tokio::task::spawn_blocking(move || {
        let mut file = std::fs::File::open(&path)?;
        let mut hasher = Sha256::new();
        let mut buffer = [0u8; 8192];
        loop {
            let n = std::io::Read::read(&mut file, &mut buffer)?;
            if n == 0 { break; }
            hasher.update(&buffer[..n]);
        }
        Ok(hex::encode(hasher.finalize()))
    }).await.unwrap()
}

/// Build a manifest for all files in an episode directory
async fn build_episode_manifest(episode_dir: &Path) -> Result<EpisodeManifest, ManifestError> {
    let mut files = Vec::new();
    let mut total_bytes = 0u64;

    for entry in walkdir::WalkDir::new(episode_dir) {
        let entry = entry?;
        if entry.file_type().is_file() {
            let path = entry.path();
            let relative = path.strip_prefix(episode_dir)?;
            let size = entry.metadata()?.len();
            let sha256 = compute_file_sha256(path).await?;

            files.push(ManifestFile {
                relative_path: relative.to_string_lossy().to_string(),
                size_bytes: size,
                sha256,
                s3_key: String::new(), // filled in during upload
                s3_etag: String::new(), // filled in after upload
            });
            total_bytes += size;
        }
    }

    Ok(EpisodeManifest {
        files,
        total_files: files.len(),
        total_bytes,
        computed_at: chrono::Utc::now().to_rfc3339(),
        station_id: String::new(), // filled in by caller
        recorder_git_sha: env!("CARGO_PKG_VERSION").to_string(),
    })
}
```

### API Client Extensions for Collections
```rust
// Add to api_client/client.rs

/// Fetch collections assigned to the current operator.
pub async fn get_my_collections(&self) -> Result<Vec<CollectionResponse>, ApiClientError> {
    let url = format!("{}/api/v1/my/collections", self.base_url);
    let resp = self.authed_get(&url).await?;
    self.parse_response(resp).await
}

/// Get task details (template) by ID.
pub async fn get_task(&self, task_id: &str) -> Result<TaskResponse, ApiClientError> {
    let url = format!("{}/api/v1/tasks/{}", self.base_url, task_id);
    let resp = self.authed_get(&url).await?;
    self.parse_response(resp).await
}

/// Create an episode record in the API.
pub async fn create_episode(&self, episode: &EpisodeCreate) -> Result<EpisodeResponse, ApiClientError> {
    let url = format!("{}/api/v1/episodes", self.base_url);
    let resp = self.authed_post(&url, episode).await?;
    self.parse_response(resp).await
}

/// Update an episode (status, frame_count, duration_secs, etc.).
pub async fn update_episode(&self, id: &str, update: &EpisodeUpdate) -> Result<EpisodeResponse, ApiClientError> {
    let url = format!("{}/api/v1/episodes/{}", self.base_url, id);
    let resp = self.authed_patch(&url, update).await?;
    self.parse_response(resp).await
}

/// Register an upload with the API.
pub async fn create_upload(&self, upload: &UploadCreate) -> Result<UploadResponse, ApiClientError> {
    let url = format!("{}/api/v1/dataset-uploads", self.base_url);
    let resp = self.authed_post(&url, upload).await?;
    self.parse_response(resp).await
}

/// Update upload progress/status.
pub async fn update_upload(&self, id: &str, update: &UploadUpdate) -> Result<UploadResponse, ApiClientError> {
    let url = format!("{}/api/v1/dataset-uploads/{}", self.base_url, id);
    let resp = self.authed_patch(&url, update).await?;
    self.parse_response(resp).await
}

/// Send heartbeat to the API (station-sig auth, no Bearer needed).
pub async fn send_heartbeat(&self, station_id: &str, payload: &serde_json::Value) -> Result<(), ApiClientError> {
    let url = format!("{}/api/v1/stations/{}/heartbeat", self.base_url, station_id);
    let resp = self.client.post(&url).json(payload).send().await?;
    if resp.status().is_success() {
        Ok(())
    } else {
        Err(ApiClientError::Api {
            status: resp.status().as_u16(),
            detail: "Heartbeat failed".to_string(),
        })
    }
}

/// Push offline-queued operations in batch.
pub async fn sync_push(&self, req: &SyncPushRequest) -> Result<SyncPushResponse, ApiClientError> {
    let url = format!("{}/api/v1/sync/push", self.base_url);
    // Station-sig auth (no Bearer needed for sync push)
    let resp = self.client.post(&url).json(req).send().await?;
    self.parse_response(resp).await
}
```

### Tauri Command for Task Context + Readiness Gate
```rust
// Add to commands.rs

/// Fetch assigned collections from the API. Returns them sorted by priority.
#[tauri::command]
pub async fn fetch_collections(
    app_state: State<'_, Arc<AppState>>,
) -> Result<Vec<CollectionResponse>, CommandError> {
    let api_client = app_state.get_api_client()?;
    api_client.get_my_collections().await
        .map_err(|e| app_state.api_err(e, "fetch collections"))
}

/// Select a task: validate readiness gate, set IPC task context.
#[tauri::command]
pub async fn select_task(
    app_state: State<'_, Arc<AppState>>,
    collection_id: String,
    task_id: String,
    dataset_name: String,
    task_description: String,
    target_episodes: u32,
    cameras: Vec<String>,
) -> Result<(), CommandError> {
    // Readiness gate: check connection + lease + cameras
    {
        let status = app_state.status.lock().unwrap();
        if status.connection_status != "connected" {
            return Err(CommandError {
                code: "NOT_CONNECTED".to_string(),
                message: "Robot must be connected to start a task".to_string(),
            });
        }
        if !status.lease.held {
            return Err(CommandError {
                code: "LEASE_NOT_HELD".to_string(),
                message: "Control lease required to start a task".to_string(),
            });
        }
    }

    // Send set_task_context to IPC
    let tx = get_ipc_tx(&app_state)?;
    let msg = OutgoingMessage::set_task_context(
        task_id, dataset_name, task_description, target_episodes, cameras,
    );
    let (_resp_tx, _resp_rx) = oneshot::channel();
    tx.send(IpcCommand::Send(msg, _resp_tx)).await
        .map_err(|e| CommandError {
            code: "SEND_FAILED".to_string(),
            message: format!("Failed to send set_task_context: {}", e),
        })?;

    Ok(())
}
```

### MinIO Docker Compose Configuration
```yaml
# docker-compose.minio.yml
services:
  minio:
    image: minio/minio:latest
    ports:
      - "9000:9000"   # S3 API
      - "9001:9001"   # Console
    environment:
      MINIO_ROOT_USER: teleop-admin
      MINIO_ROOT_PASSWORD: changeme-in-production
    volumes:
      - minio-data:/data
    command: server /data --console-address ":9001"
    healthcheck:
      test: ["CMD", "mc", "ready", "local"]
      interval: 5s
      timeout: 5s
      retries: 5

  # One-time bucket + lifecycle setup
  minio-setup:
    image: minio/mc:latest
    depends_on:
      minio:
        condition: service_healthy
    entrypoint: >
      /bin/sh -c "
      mc alias set myminio http://minio:9000 teleop-admin changeme-in-production &&
      mc mb --ignore-existing myminio/teleop-staging &&
      mc ilm import myminio/teleop-staging < /lifecycle.json
      "
    volumes:
      - ./minio-lifecycle.json:/lifecycle.json:ro

volumes:
  minio-data:
```

### MinIO Lifecycle Policy
```json
{
  "Rules": [
    {
      "ID": "abort-incomplete-multipart-uploads",
      "Status": "Enabled",
      "Filter": {},
      "AbortIncompleteMultipartUpload": {
        "DaysAfterInitiation": 7
      }
    }
  ]
}
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| `rusoto_s3` for Rust S3 | `aws-sdk-s3` (official SDK) | 2023 (rusoto deprecated) | Must use aws-sdk-s3; rusoto is unmaintained |
| NFS/SMB mounts for file transfer | S3 multipart upload to MinIO | Project decision (PLATFORM_DESIGN.md) | No frozen mounts, built-in integrity, parallel uploads |
| Single monolithic Zustand store | Separate stores per update frequency | Phase 2a decision | taskStore and uploadStore follow this pattern |
| MinIO on Docker Hub | MinIO Chainguard Container or direct download | Oct 2025 (MinIO stopped publishing to Docker Hub) | Use `minio/minio:latest` from quay.io or direct download |

**Deprecated/outdated:**
- `rusoto` crate: Deprecated since 2023, replaced by official `aws-sdk-s3`
- `minio-rs` crate: MinIO's own Rust SDK exists but is less mature than `aws-sdk-s3`; the official AWS SDK with endpoint override is the community standard for MinIO in Rust

## Claude's Discretion Recommendations

### Task Card Information Density
**Recommendation:** Show task name, priority badge, progress bar ("12/50"), and due date (if set). Omit description on the card -- show it in the full-screen task view. This keeps the list scannable.
```
[HIGH] Pick red cup          12/50 episodes  Due: Feb 15
[    ] Sort widgets           0/30 episodes
```

### Episode State Granularity
**Recommendation:** Expose 4 states to the operator: Recording, Completed, Uploading, Uploaded. Map internal states (finalizing, pending, uploading, completed, verified) to these 4 visual states. The operator does not need to know about "finalizing" or "verified" -- those are implementation details.
| Internal State | Operator-Visible State | Icon |
|----------------|----------------------|------|
| recording | Recording | Spinning circle |
| finalizing | Completed | Checkmark (brief flash) |
| completed (upload pending) | Completed | Checkmark |
| uploading | Uploading | Upload arrow with progress |
| completed + uploaded | Uploaded | Cloud checkmark |
| failed (upload) | Completed + retry badge | Checkmark + warning dot |
| discarded | (hidden from list) | -- |

### Upload Bandwidth Throttling
**Recommendation:** Throttle uploads to 1 concurrent file with 5MB chunks during active recording. When idle, increase to 3 concurrent files with 10MB chunks. This prevents I/O contention without requiring complex bandwidth limiting.
```rust
let max_concurrent = if is_recording { 1 } else { 3 };
let chunk_size = if is_recording { 5 * 1024 * 1024 } else { 10 * 1024 * 1024 };
```

### Loading/Empty States
**Recommendation:**
- Task list loading: Skeleton cards (3 placeholders)
- Task list empty: "No tasks assigned. Ask your manager to assign a collection." with illustration
- Episode history loading: Skeleton rows
- Episode history empty (task-scoped): "No episodes recorded yet. Start recording to begin."
- Episode history empty (global): "No recording history. Select a task to begin."

## Open Questions

1. **MinIO endpoint configuration at runtime**
   - What we know: The station needs MinIO endpoint URL + credentials to upload. The API could provide these via a config endpoint, or they could be stored in the station's identity config.
   - What's unclear: Whether MinIO credentials should be provisioned per-station (more secure) or shared (simpler for MVP). Whether the API should issue presigned URLs or give stations direct credentials.
   - Recommendation: For MVP, store MinIO credentials in the station's identity config (`IdentityConfig`), set during initial setup. A future improvement could have the API issue time-limited STS credentials.

2. **Episode finalization detection from Dora**
   - What we know: The recorder_node finalizes episodes to disk (parquet + video files). The station app needs to know when a finalization is complete to queue the upload.
   - What's unclear: Whether the status broadcast's `recording.state == "idle"` is sufficient to detect finalization, or if we need a new IPC message `episode_finalized { episode_dir: "..." }`.
   - Recommendation: Use the existing `status` broadcast. When recording.state transitions from "finalizing" to "idle", the episode at `recording.dataset_path` with `recording.episode_index` is finalized. The station can then compute the manifest and queue the upload.

3. **S3 key prefix strategy for datasets**
   - What we know: PLATFORM_DESIGN.md specifies `s3://teleop-staging/{dataset_name}/data/chunk-000/episode_NNNNNN.parquet`.
   - What's unclear: Whether the dataset_name is the collection's dataset_name field, or derived from task + station.
   - Recommendation: Use the collection's `dataset_name` field as the S3 prefix root. This matches the LeRobot dataset naming convention and is already present in the API schema.

4. **Heartbeat payload when API is unreachable**
   - What we know: Heartbeats should be sent every 5s. If the API is down, they should be dropped (not queued).
   - What's unclear: How many consecutive heartbeat failures before showing an offline indicator to the operator.
   - Recommendation: Show offline indicator after 3 consecutive failed heartbeats (15 seconds). Clear it on the first successful heartbeat.

## Sources

### Primary (HIGH confidence)
- Project codebase: `station/src-tauri/Cargo.toml`, `station/src-tauri/src/lib.rs`, `station/src-tauri/src/state.rs`, `station/src-tauri/src/commands.rs`, `station/src-tauri/src/api_client/client.rs`, `station/src-tauri/src/ipc_protocol.rs` -- current app architecture and patterns
- Project codebase: `api/routers/uploads.py`, `api/routers/sync.py`, `api/routers/collections.py`, `api/routers/episodes.py` -- existing API endpoints
- `PLATFORM_DESIGN.md` -- S3 key structure, manifest format, upload pipeline design, heartbeat payload spec
- [aws-sdk-s3 docs.rs](https://docs.rs/aws-sdk-s3/latest/aws_sdk_s3/) -- v1.121.0, multipart upload API
- [AWS SDK for Rust S3 examples](https://docs.aws.amazon.com/sdk-for-rust/latest/dg/rust_s3_code_examples.html) -- official multipart upload code examples
- [MinIO lifecycle rules blog (2026-01-28)](https://oneuptime.com/blog/post/2026-01-28-minio-lifecycle-rules/view) -- AbortIncompleteMultipartUpload configuration

### Secondary (MEDIUM confidence)
- [AWS SDK S3 with MinIO Rust Gist](https://gist.github.com/u-na-gi/92f04daf62d16d8b8f11dffd7c2c02d3) -- endpoint_url + force_path_style configuration pattern verified by multiple Rust forum posts
- [Rust Forum: Using AWS SDK S3 with MinIO](https://users.rust-lang.org/t/using-aws-sdk-s3-with-minio/99274) -- community-confirmed MinIO compatibility approach
- [tokio-rusqlite on lib.rs](https://lib.rs/crates/tokio-rusqlite) -- async SQLite wrapper, actively maintained
- [Tauri v2 background async tasks](https://sneakycrow.dev/blog/2024-05-12-running-async-tasks-in-tauri-v2) -- pattern for spawning background tokio tasks with event emission
- [Zustand persist middleware docs](https://zustand.docs.pmnd.rs/integrations/persisting-store-data) -- for offline state persistence

### Tertiary (LOW confidence)
- [aws-multipart-upload crate](https://docs.rs/aws-multipart-upload/latest/aws_multipart_upload/) -- v0.1.0-rc5, pre-release; NOT recommended for use but documented as alternative
- MinIO Docker Hub deprecation (Oct 2025 notice) -- may affect image sourcing

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH -- aws-sdk-s3, tokio-rusqlite, sha2 are well-established crates with official documentation and community validation
- Architecture: HIGH -- patterns directly extend existing project patterns (background tasks, channel communication, separate stores); verified against current codebase
- Pitfalls: HIGH -- based on common issues documented in multiple forum posts and official docs (force_path_style, WAL mode, blocking SHA-256)
- MinIO deployment: MEDIUM -- lifecycle rules verified via recent (Jan 2026) blog post; Docker image sourcing may have changed
- Upload bandwidth throttling: MEDIUM -- recommendation based on general I/O contention principles, not specific benchmarks

**Research date:** 2026-02-08
**Valid until:** 2026-03-08 (30 days -- stable domain, crate versions may update)
