# Phase 5: Multi-Operator Auth - Research

**Researched:** 2026-02-10
**Domain:** Multi-user session management in Tauri (Rust) + React
**Confidence:** HIGH

## Summary

This phase extends the existing single-operator auth system (Phase 2b) to support multiple cached operators on a single station with fast switching. The existing architecture is well-structured for this extension: the `SessionFile` is already a simple JSON file at `{app_data_dir}/auth/session.json`, the `StationAuthState` enum cleanly separates station identity from operator identity, and the `ApiClient` token state is behind a `Mutex<Option<TokenState>>` that can be swapped atomically.

The core challenge is evolving from a single `session.json` file to a multi-entry session store, building an operator picker UI for the login screen, and wiring the "switch operator" flow to swap tokens without disrupting station-level background tasks (heartbeat, uploads, offline sync). The existing `keyring` crate (v3.6) already supports multiple entries per service by varying the `user` parameter, which maps naturally to per-operator credential storage.

**Primary recommendation:** Replace the single `session.json` with a `sessions.json` array file (or per-operator JSON files), add a `cached_operators` table to the existing SQLite database for the picker UI, and keep the keyring storage for station identity only (refresh tokens are not sensitive enough to warrant keychain complexity per-operator).

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- Operator picker UX: Claude's discretion on layout style (avatar list, card grid, etc.) -- match existing Verlet design system
- Operator picker UX: Claude's discretion on cache limit (reasonable number of recent operators)
- Each cached entry has a remove action (swipe or X button) to clear that operator's stored token and remove from list
- Selecting a cached operator attempts silent refresh token validation -- if valid, go straight to dashboard (no password needed)
- Password entry only required when refresh token has expired or is missing
- Recording blocks switch: if an operator is mid-recording, they must stop or discard before switching -- no auto-save
- No confirmation dialog when switching (no active recording) -- instant switch
- Claude's discretion on where the "switch operator" action lives in the UI
- After switching, stay on the same collection/view if the new operator is also assigned to it; otherwise go to their task queue
- Claude's discretion on refresh token lifetime (pick reasonable duration)
- Claude's discretion on data isolation model and token storage approach
- Upload queue is station-level: Operator A's pending uploads continue uploading in the background while Operator B is active
- Offline queue entries are stamped with the operator who created them -- they drain with that operator's identity, not the currently active operator
- Any authenticated operator can log in on any approved station (no station-level operator restrictions)
- Claude's discretion on remote deactivation behavior (force logout vs graceful)
- Claude's discretion on offline operator switching (trust cached tokens vs require connectivity)
- Offline API calls preserve the original operator's identity -- episode metadata, heartbeats, sync calls are attributed to whoever created them

### Claude's Discretion
- Operator picker layout and visual design
- Cache size limit
- Token storage architecture (single encrypted store vs per-operator entries)
- Data isolation model (per-operator vs station-level episode visibility)
- Refresh token lifetime
- "Switch operator" UI placement
- Remote deactivation handling
- Offline switching policy

### Deferred Ideas (OUT OF SCOPE)
None -- discussion stayed within phase scope
</user_constraints>

## Standard Stack

### Core (already in project)
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| `keyring` | 3.6 | OS keychain access | Already used for station signing key; supports multi-entry via varying `user` param |
| `tokio-rusqlite` | 0.6 | Async SQLite | Already used for upload queue, offline sync, episodes |
| `serde_json` | 1.x | JSON serialization | Already used for session file |
| `zustand` | (current) | React state management | Already used for authStore |
| `lucide-react` | (current) | Icons | Already used throughout UI |

### Supporting (already in project)
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| `chrono` | 0.4 | Timestamps | Already used -- for `last_used_at` in cached operator entries |
| `uuid` | 1.x | UUID generation | Already used -- for cache entry IDs |

### No New Dependencies Required
The existing stack fully covers this phase. No new crates or npm packages are needed. The `keyring` crate already supports multiple entries by using different `user` identifiers per entry.

## Architecture Patterns

### Current Auth Architecture (Phase 2b baseline)

```
station/src-tauri/src/
├── auth/
│   ├── mod.rs           # Re-exports
│   ├── state.rs         # StationAuthState enum (4 states)
│   ├── session.rs       # SessionFile (single JSON file)
│   └── operator.rs      # login_operator, logout_operator, try_restore_session
├── api_client/
│   ├── client.rs        # ApiClient with Mutex<Option<TokenState>>
│   └── models.rs        # LoginRequest, TokenResponse, UserResponse, etc.
├── identity/
│   ├── storage.rs       # Keyring + AES-256-GCM fallback for station signing key
│   └── config.rs        # IdentityConfig (station_id, api_url, etc.)
├── state.rs             # AppState (auth_state, api_client, db, etc.)
└── commands.rs          # initialize_auth, operator_login, operator_logout, etc.

station/src/
├── stores/authStore.ts  # Zustand store for auth state
├── components/
│   ├── auth-gate.tsx    # Root auth gate (renders SetupWizard, LoginScreen, or Dashboard)
│   └── operator-badge.tsx # Header dropdown: Switch Operator / Logout
└── lib/tauri.ts         # Type-safe invoke wrappers
```

### Key Facts About Current Implementation

1. **Session persistence**: Single `{app_data_dir}/auth/session.json` file containing `{refresh_token, operator_id, operator_name, operator_email}`. Written on login, read on startup.

2. **Token lifecycle**: Access tokens are 30-minute JWTs (HS256). Refresh tokens are 7-day UUIDs stored in PostgreSQL `sessions` table. Refresh rotates both tokens (old refresh token is deleted).

3. **ApiClient token state**: `Arc<Mutex<Option<TokenState>>>` where `TokenState = {access_token, refresh_token}`. Single-flight refresh via `refresh_lock: Arc<Mutex<()>>`. Swapped atomically on login/refresh.

4. **Session restore on startup**: `initialize_auth` loads session file, calls `api_client.set_tokens("", refresh)`, then `api_client.refresh_token()`. On failure, deletes session file and falls back to Registered state.

5. **switchOperator** in authStore currently just calls `operatorLogout()` -- it's a full logout that clears tokens and deletes the session file.

6. **Background tasks (station-level)**: Heartbeat, S3 upload loop, and offline sync all use `state.get_api_client()` which returns the *current* ApiClient Arc. They use station signature (Ed25519) for station-level endpoints and Bearer tokens for operator-level endpoints. **Critical: heartbeat uses station signature (no Bearer), S3 uploads use S3 credentials (not operator tokens), offline sync uses station signature.**

7. **Upload queue has no operator_id column**: Uploads are station-level. The `finalize_episode` command stamps `operator_id` in the `EpisodeCreate` payload sent to the API, but the local SQLite upload queue only stores `episode_id`, `collection_id`, etc.

8. **Offline API calls**: The `pending_api_calls` table stores `{op, idempotency_key, payload}`. The `payload` for `create_episode` includes `operator_id` from the auth state at finalization time. Sync push uses station signature, not Bearer tokens.

### Recommended Architecture Changes

#### 1. Multi-Session File (Rust)

Replace single `session.json` with `sessions/` directory:

```
{app_data_dir}/auth/
├── active_operator.json    # {"operator_id": "op-123"}
└── sessions/
    ├── {operator_id_1}.json  # SessionFile for operator 1
    ├── {operator_id_2}.json  # SessionFile for operator 2
    └── ...
```

Each per-operator file contains:
```json
{
  "refresh_token": "...",
  "operator_id": "op-123",
  "operator_name": "Alice",
  "operator_email": "alice@example.com",
  "last_used_at": "2026-02-10T12:00:00Z",
  "avatar_url": null
}
```

The `active_operator.json` tracks which operator is currently active. On startup, load this to determine which session to restore.

**Why files instead of SQLite**: Session files are small, rarely written (only on login/switch), and the existing pattern already works. Reusing the same directory layout is simpler than adding another SQLite table. The file-per-operator approach also makes cleanup trivial (delete the file).

**Cache limit**: 10 operators maximum. When a new operator logs in and the cache is full, evict the least-recently-used entry (by `last_used_at`).

#### 2. CachedOperator List for Picker UI

Add a Tauri command `get_cached_operators()` that reads the `sessions/` directory and returns a list of cached operator entries (id, name, email, last_used_at). This list drives the operator picker.

```rust
#[derive(Debug, Clone, Serialize)]
pub struct CachedOperator {
    pub operator_id: String,
    pub operator_name: String,
    pub operator_email: String,
    pub last_used_at: String,
}
```

#### 3. Token Swap on Switch

The critical path for "switch operator":

```
1. Check recording state -- block if recording
2. Clear current operator's access token from ApiClient
3. Save current operator's refresh token to their session file (it may have rotated)
4. Load target operator's session file
5. Call api_client.set_tokens("", target_refresh_token)
6. Call api_client.refresh_token() -- silent validation
7a. SUCCESS: Update auth_state to OperatorLoggedIn with target operator
7b. FAIL: Remove target from cache, show password entry
8. Update active_operator.json
```

The `ApiClient` itself does NOT need to be recreated -- it uses station-level signing middleware that doesn't change between operators. Only the `tokens` field (access + refresh) gets swapped.

#### 4. Login Screen Evolution

The login screen (currently in `auth-gate.tsx`) gets an operator picker above the login form:

```
┌──────────────────────────────────┐
│         Teleop Station           │
│       Operator sign in           │
│                                  │
│  ┌─────────────────────────────┐ │
│  │ Station Name    fp:abc123...│ │
│  └─────────────────────────────┘ │
│                                  │
│  Recent operators:               │
│  ┌──────────────────────────┐   │
│  │ 👤 Alice  alice@ex.com  ✕│   │
│  │ 👤 Bob    bob@ex.com    ✕│   │
│  └──────────────────────────┘   │
│                                  │
│  ────── or sign in manually ─── │
│                                  │
│  Email: [________________]       │
│  Password: [________________]    │
│  [         Sign In         ]     │
└──────────────────────────────────┘
```

Tapping a cached operator triggers silent token refresh. If valid, instant login. If expired, the email field pre-fills and only the password field shows.

### Anti-Patterns to Avoid

- **Don't store access tokens on disk**: Access tokens are short-lived (30min) and should only live in ApiClient memory. Only refresh tokens are persisted.
- **Don't recreate the ApiClient on switch**: The ApiClient's signing middleware and HTTP client are station-level. Only swap the token state.
- **Don't add an operator_id column to the upload queue**: Uploads are station-level (user decision). The operator identity is already captured in the episode's `operator_id` at finalization time.
- **Don't block the S3 upload loop during operator switch**: The upload loop uses S3 credentials (MINIO_*), not operator Bearer tokens.
- **Don't use keyring for per-operator refresh tokens**: The keyring is overkill for refresh tokens (they're rotated and expire). File storage is sufficient. Reserve keyring for the station signing key (long-lived, sensitive).

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Token refresh with retry | Custom retry logic | Existing `ApiClient.refresh_token()` | Already has single-flight mutex, 401 retry |
| Recording state check | Manual Dora IPC query | `app_state.status.lock().unwrap().recording.is_recording` | Already tracked in AppState |
| File-based session CRUD | In-memory-only cache | `SessionFile` pattern (save/load/delete) | Already proven, crash-safe |
| Operator identity in API calls | Separate token per background task | Existing EpisodeCreate.operator_id stamp | Already captured at finalization time |

## Common Pitfalls

### Pitfall 1: Refresh Token Rotation During Switch
**What goes wrong:** The API rotates refresh tokens on every `/auth/refresh` call (deletes old, issues new). If the station holds a stale refresh token for a cached operator, the refresh will fail with 401.
**Why it happens:** Between operator switches, the same operator may log in on another station, causing their refresh token to rotate.
**How to avoid:** When refresh fails for a cached operator, gracefully degrade to password entry. Don't crash or clear the entire cache.
**Warning signs:** 401 on refresh for a previously-cached operator.

### Pitfall 2: Race Between Switch and Background Tasks
**What goes wrong:** Background tasks (heartbeat, offline sync) read `state.get_api_client()` which returns the current ApiClient. If we swap tokens mid-request, in-flight requests may use the wrong operator's token.
**Why it happens:** Token swap is not atomic across all in-flight requests.
**How to avoid:** This is actually safe because: (a) heartbeat uses station signature (no Bearer), (b) S3 upload uses S3 credentials (no Bearer), (c) offline sync uses station signature. The only Bearer-token endpoints are called from Tauri commands (synchronous from the user's perspective). Background tasks don't use Bearer tokens.
**Warning signs:** None expected -- but verify by auditing all uses of `authed_get/authed_post/authed_patch`.

### Pitfall 3: Stale Auth State After Switch
**What goes wrong:** Zustand stores (taskStore, uploadStore) may hold stale references to the previous operator's collections or tasks after switching.
**Why it happens:** Stores initialize data on mount and don't re-fetch on operator change.
**How to avoid:** On operator switch, clear task context and refetch collections. The task store should react to `auth.status` changes and reload. Upload store is station-level (correct behavior -- uploads continue).
**Warning signs:** Previous operator's collections showing for the new operator.

### Pitfall 4: Session File Write Conflicts
**What goes wrong:** If the app crashes between saving one session file and updating `active_operator.json`, the active pointer may be stale.
**Why it happens:** Two filesystem operations aren't atomic.
**How to avoid:** Write the session file first, then update `active_operator.json`. On startup, if `active_operator.json` points to a missing session file, fall back to Registered state.
**Warning signs:** Post-crash startup showing wrong operator or no operator.

### Pitfall 5: Offline Switching with Expired Tokens
**What goes wrong:** Station is offline, operator tries to switch to a cached operator whose refresh token has actually expired server-side (but the station can't verify because it's offline).
**Why it happens:** Refresh token validation requires API connectivity.
**How to avoid:** Allow offline switching -- trust the cached token. When the station comes back online, the first API call will trigger a 401, which will trigger the existing refresh-on-401 flow. If refresh fails, show the token expiry banner.
**Warning signs:** TokenExpired banner appearing after coming online.

## Code Examples

### Pattern 1: Reading Multiple Session Files

```rust
// auth/session.rs -- new method
impl SessionFile {
    /// Load all cached operator sessions from `{app_data_dir}/auth/sessions/`.
    pub fn load_all(app_data_dir: &Path) -> Result<Vec<Self>, SessionError> {
        let sessions_dir = app_data_dir.join("auth").join("sessions");
        if !sessions_dir.exists() {
            return Ok(Vec::new());
        }

        let mut sessions = Vec::new();
        for entry in std::fs::read_dir(&sessions_dir).map_err(|e| {
            SessionError::Io(format!("Failed to read sessions dir: {e}"))
        })? {
            let entry = entry.map_err(|e| {
                SessionError::Io(format!("Failed to read dir entry: {e}"))
            })?;
            if entry.path().extension().map_or(false, |ext| ext == "json") {
                let contents = std::fs::read_to_string(entry.path()).map_err(|e| {
                    SessionError::Io(format!("Failed to read session file: {e}"))
                })?;
                if let Ok(session) = serde_json::from_str::<Self>(&contents) {
                    sessions.push(session);
                }
            }
        }

        // Sort by last_used_at descending (most recent first)
        sessions.sort_by(|a, b| b.last_used_at.cmp(&a.last_used_at));
        Ok(sessions)
    }

    /// Save this session to `{app_data_dir}/auth/sessions/{operator_id}.json`.
    pub fn save_for_operator(&self, app_data_dir: &Path) -> Result<(), SessionError> {
        let sessions_dir = app_data_dir.join("auth").join("sessions");
        std::fs::create_dir_all(&sessions_dir).map_err(|e| {
            SessionError::Io(format!("Failed to create sessions dir: {e}"))
        })?;

        let path = sessions_dir.join(format!("{}.json", self.operator_id));
        let json = serde_json::to_string_pretty(self).map_err(|e| {
            SessionError::Io(format!("Failed to serialize session: {e}"))
        })?;

        std::fs::write(&path, json).map_err(|e| {
            SessionError::Io(format!("Failed to write session file: {e}"))
        })?;

        Ok(())
    }
}
```

### Pattern 2: Switch Operator Command

```rust
#[tauri::command]
pub async fn switch_operator(
    app_state: State<'_, Arc<AppState>>,
    operator_id: String,
) -> Result<AuthStateSnapshot, CommandError> {
    // 1. Block if recording
    {
        let status = app_state.status.lock().unwrap();
        if status.recording.is_recording {
            return Err(CommandError {
                code: "RECORDING_ACTIVE".to_string(),
                message: "Stop or discard the current recording before switching operators".to_string(),
            });
        }
    }

    let api_client = app_state.get_api_client()?;
    let app_data_dir = app_state.app_data_dir.clone();

    // 2. Save current operator's refreshed token (may have rotated)
    if let Some(current_refresh) = api_client.get_refresh_token().await {
        let auth = app_state.auth_state.lock().unwrap();
        if let StationAuthState::OperatorLoggedIn { operator_id: current_id, operator_name, operator_email, .. } = &*auth {
            let session = SessionFile {
                refresh_token: current_refresh,
                operator_id: current_id.clone(),
                operator_name: operator_name.clone(),
                operator_email: operator_email.clone(),
                last_used_at: chrono::Utc::now().to_rfc3339(),
            };
            session.save_for_operator(&app_data_dir).ok();
        }
    }

    // 3. Load target operator's session
    let target_session = SessionFile::load_for_operator(&app_data_dir, &operator_id)
        .map_err(|e| CommandError {
            code: "SESSION_LOAD_ERROR".to_string(),
            message: format!("Failed to load session for operator: {e}"),
        })?
        .ok_or_else(|| CommandError {
            code: "SESSION_NOT_FOUND".to_string(),
            message: "No cached session found for this operator".to_string(),
        })?;

    // 4. Attempt silent token refresh
    api_client.set_tokens(String::new(), target_session.refresh_token.clone()).await;
    match api_client.refresh_token().await {
        Ok(()) => {
            // 5. Success -- update auth state
            let (station_id, station_name, fingerprint) = extract_station_info(&app_state)?;
            app_state.set_auth_state(StationAuthState::OperatorLoggedIn {
                station_id, station_name, fingerprint,
                operator_id: target_session.operator_id.clone(),
                operator_name: target_session.operator_name.clone(),
                operator_email: target_session.operator_email.clone(),
            });
            // Update last_used_at
            let mut updated = target_session;
            updated.last_used_at = chrono::Utc::now().to_rfc3339();
            updated.save_for_operator(&app_data_dir).ok();
            Ok(app_state.get_auth_snapshot())
        }
        Err(_) => {
            // 6. Refresh failed -- clear this cached session, fall back to Registered
            SessionFile::delete_for_operator(&app_data_dir, &operator_id).ok();
            api_client.logout().await;
            let (station_id, station_name, fingerprint) = extract_station_info(&app_state)?;
            app_state.set_auth_state(StationAuthState::Registered {
                station_id, station_name, fingerprint,
            });
            Err(CommandError {
                code: "TOKEN_EXPIRED".to_string(),
                message: "Session expired. Please sign in with your password.".to_string(),
            })
        }
    }
}
```

### Pattern 3: Operator Picker Component

```tsx
// Matches the existing Verlet design system: Card-based layout with
// ghost-variant interactive items, monospace accents for IDs.
function OperatorPicker({
  operators,
  onSelect,
  onRemove,
}: {
  operators: CachedOperator[];
  onSelect: (id: string) => void;
  onRemove: (id: string) => void;
}) {
  if (operators.length === 0) return null;

  return (
    <div className="space-y-1.5">
      <p className="text-[12px] font-medium text-muted-foreground">
        Recent operators
      </p>
      {operators.map((op) => (
        <button
          key={op.operator_id}
          className="w-full flex items-center gap-3 rounded-lg border border-border
                     px-3 py-2.5 hover:bg-surface transition-colors text-left group"
          onClick={() => onSelect(op.operator_id)}
        >
          <div className="flex size-8 items-center justify-center rounded-full
                          bg-highlight/10 shrink-0">
            <User className="size-4 text-highlight" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-[13px] font-medium truncate">
              {op.operator_name}
            </div>
            <div className="text-[11px] text-muted-foreground truncate">
              {op.operator_email}
            </div>
          </div>
          <button
            className="opacity-0 group-hover:opacity-100 transition-opacity p-1
                       rounded hover:bg-destructive/10"
            onClick={(e) => { e.stopPropagation(); onRemove(op.operator_id); }}
          >
            <X className="size-3.5 text-muted-foreground" />
          </button>
        </button>
      ))}
    </div>
  );
}
```

### Pattern 4: Auth Store Extension

```typescript
interface AuthStore {
  // ... existing fields ...
  cachedOperators: CachedOperator[];

  // New actions
  loadCachedOperators: () => Promise<void>;
  switchToOperator: (operatorId: string) => Promise<void>;
  removeCachedOperator: (operatorId: string) => Promise<void>;
}
```

## State of the Art

| Old Approach (Phase 2b) | New Approach (Phase 5) | Impact |
|--------------------------|------------------------|--------|
| Single session.json | Per-operator session files in sessions/ dir | Multiple cached operators |
| switchOperator = logout | switchOperator = token swap + state transition | Instant switch without password |
| LoginScreen (form only) | LoginScreen with operator picker + form | Fast selection of cached operators |
| Session restore: single attempt | Session restore: last active operator | Smart startup behavior |

## Discretion Recommendations

### Cache Size Limit
**Recommendation: 10 operators.**
Rationale: Lab environments rarely have more than 5-10 operators per station. 10 provides ample room without cluttering the picker. LRU eviction keeps the list relevant.

### Token Storage Architecture
**Recommendation: Per-operator JSON files in `{app_data_dir}/auth/sessions/`.**
Rationale: Refresh tokens rotate on every use and expire after 7 days (current setting). They're not permanent secrets. File storage matches the existing `session.json` pattern, is simple to implement, and is trivially debuggable. Keyring per-operator adds complexity without meaningful security benefit (the tokens expire).

### Refresh Token Lifetime
**Recommendation: Keep existing 7 days (current `refresh_token_expire_days = 7`).**
Rationale: 7 days is standard for mobile/desktop apps. Most stations are used daily, so tokens won't expire between shifts. For long breaks, operators re-enter their password -- this is expected UX.

### Data Isolation Model
**Recommendation: Station-level episode visibility (no per-operator isolation).**
Rationale: All operators on a station see the same local episodes and upload queue. This matches the existing behavior and the user decision that uploads are station-level. The API already handles per-operator collection assignment via `/api/v1/my/collections` (Bearer-authed, returns only that operator's assignments).

### "Switch Operator" UI Placement
**Recommendation: Keep it in the OperatorBadge dropdown (header), and add the operator picker to the login screen.**
Rationale: The OperatorBadge dropdown already has "Switch Operator" and "Logout". Currently "Switch Operator" calls logout. Change it to navigate to the operator picker screen (which shows cached operators + manual login). This keeps the existing UI pattern and adds the picker where it naturally belongs.

### Remote Deactivation Handling
**Recommendation: Graceful degradation -- next API call gets 401, triggers refresh, refresh fails (user deactivated), show token expiry banner with "Sign in as different operator" action.**
Rationale: No push channel exists. The station discovers deactivation on the next authed API call. This matches the existing `tokenExpired` banner pattern.

### Offline Switching Policy
**Recommendation: Allow offline switching -- trust cached tokens.**
Rationale: The station may be in a lab with intermittent connectivity. Operators need to switch without waiting for API validation. The token will be validated when the station comes online (next authed API call). If the token has been revoked server-side, the existing 401 -> refresh -> fail flow handles it.

## Migration Path

### Backward Compatibility
The new per-operator session files coexist with the old single `session.json`. On startup:

1. Check for `auth/sessions/` directory (new format)
2. If missing, check for `auth/session.json` (old format)
3. If old format found, migrate it to `auth/sessions/{operator_id}.json` and delete the old file
4. Set `active_operator.json` to the migrated operator's ID

This ensures a seamless upgrade from Phase 2b to Phase 5.

## Open Questions

1. **Collection view persistence across operator switch**
   - What we know: User decided "stay on the same collection/view if the new operator is also assigned to it; otherwise go to their task queue"
   - What's unclear: How to determine if the new operator is assigned to the current collection without an API call (which may fail offline)
   - Recommendation: After switch, fetch collections for new operator. If the current collection_id is in their list, stay. Otherwise, clear task context and show task list. If offline, clear task context (safe default).

2. **Heartbeat operator_id reporting**
   - What we know: Heartbeat currently reports station status but doesn't include operator_id in the payload
   - What's unclear: Should the heartbeat include the active operator's ID for dashboard visibility?
   - Recommendation: Add `current_operator_id` to HeartbeatPayload. This is informational only and doesn't affect auth.

## Sources

### Primary (HIGH confidence)
- Codebase analysis: `station/src-tauri/src/auth/` -- session.rs, state.rs, operator.rs
- Codebase analysis: `station/src-tauri/src/api_client/client.rs` -- ApiClient token management
- Codebase analysis: `station/src-tauri/src/identity/storage.rs` -- keyring usage pattern
- Codebase analysis: `station/src-tauri/src/commands.rs` -- operator_login, operator_logout, initialize_auth
- Codebase analysis: `station/src/stores/authStore.ts` -- Zustand store, switchOperator action
- Codebase analysis: `station/src/components/auth-gate.tsx` -- LoginScreen, AuthGate routing
- Codebase analysis: `station/src/components/operator-badge.tsx` -- OperatorBadge dropdown
- Codebase analysis: `api/routers/auth.py` -- login, refresh (token rotation), me
- Codebase analysis: `api/services/auth_service.py` -- token lifetimes
- Codebase analysis: `api/config.py` -- access_token_expire_minutes=30, refresh_token_expire_days=7
- Codebase analysis: `api/models/user.py` -- User model with is_active flag

### Secondary (MEDIUM confidence)
- Prior decisions from STATE.md: `02b-04`, `02b-05`, `02b-06` documented auth architecture decisions

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH -- no new dependencies, fully covered by existing crates/packages
- Architecture: HIGH -- extends existing patterns (SessionFile, AuthState, ApiClient) in straightforward ways
- Pitfalls: HIGH -- identified from direct codebase analysis, not speculation

**Research date:** 2026-02-10
**Valid until:** 2026-03-10 (stable domain, no external dependency changes expected)
